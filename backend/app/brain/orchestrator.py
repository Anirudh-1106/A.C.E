"""Central orchestrator: turns one user utterance into a streamed, verified reply.

Pipeline per request:
  1. Intent (deterministic): explicit memory commands are executed without a model
     and verified before ACE confirms them.
  2. Context: persona, date/time, core and recalled memories (hybrid semantic +
     keyword), recent history.
  3. Agent loop (at most N steps): the model streams text and/or tool calls. Each call:
        validate args -> permission manager -> (approval) -> execute -> verify -> audit
     The result goes back to the model. Untrusted results taint the run, so further
     non-read-only actions need approval.
  4. Persist the reply (complete / interrupted / error) and tool records.

The brain never executes anything itself. Tools only run through the registry,
after the permission manager allows them.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import anyio
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.brain.intent import Intent, classify, tool_groups
from app.brain.prompts import build_system_prompt, wrap_tool_result
from app.brain.providers.base import ChatMessage, ToolCall, ToolsUnsupported, args_as_dict
from app.brain.router import ModelRouter
from app.core.config import Settings
from app.core.errors import AceError, ProviderUnavailable
from app.core.logging import get_logger
from app.memory.service import MemoryService
from app.memory.store import ConversationStore
from app.security import audit
from app.security.approvals import ApprovalBroker
from app.security.permissions import Decision, PermissionManager
from app.tools.base import RISK_LABELS
from app.tools.context import ToolContext
from app.tools.registry import ToolRegistry

log = get_logger("brain")


def _title_from(text: str) -> str:
    t = " ".join(text.split())
    return (t[:57] + "...") if len(t) > 60 else t or "New conversation"


@dataclass
class ChatEvent:
    type: str
    data: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, **self.data}


class Run:
    """One in-flight generation. Cancelled by the emergency stop."""

    def __init__(self) -> None:
        self.id = secrets.token_hex(6)
        self.cancelled = anyio.Event()


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        sessionmaker: async_sessionmaker,
        router: ModelRouter,
        memory: MemoryService,
        tools: ToolRegistry,
        permissions: PermissionManager,
        approvals: ApprovalBroker,
        *,
        files=None,
        web=None,
        browser=None,
        apps=None,
    ):
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.router = router
        self.memory = memory
        self.tools = tools
        self.permissions = permissions
        self.approvals = approvals
        self.files = files
        self.web = web
        self.browser = browser
        self.apps = apps
        self.runs: dict[str, Run] = {}

    def cancel_all(self) -> int:
        for r in self.runs.values():
            r.cancelled.set()
        return len(self.runs)

    # ------------------------------------------------------------------ public
    async def stream_reply(self, user_text: str, conversation_id: int | None = None) -> AsyncIterator[ChatEvent]:
        run = Run()
        self.runs[run.id] = run
        try:
            # aclosing: when the client aborts, close the inner generator *now*, so its
            # finally-block persists the partial reply deterministically (not at GC time).
            async with aclosing(self._stream(run, user_text.strip(), conversation_id)) as events:
                async for ev in events:
                    yield ev
        finally:
            self.runs.pop(run.id, None)

    # ------------------------------------------------------------------ internals
    async def _stream(self, run: Run, user_text: str, conversation_id: int | None) -> AsyncIterator[ChatEvent]:
        intent = classify(user_text)

        async with self.sessionmaker() as s:
            convs = ConversationStore(s)
            conv = await convs.get(conversation_id) if conversation_id else await convs.create(_title_from(user_text))
            conv_id = conv.id
            user_msg = await convs.add_message(conv_id, "user", user_text)

        saved_fact: str | None = None
        if intent.intent == Intent.MEMORY_COMMAND and intent.memory_fact:
            mem = await self.memory.create(intent.memory_fact, category="personal", source="chat_explicit")
            saved_fact = mem.content
            yield ChatEvent("memory_saved", {"memory": {"id": mem.id, "content": mem.content, "category": mem.category}})

        core = await self.memory.core()
        hits = await self.memory.recall(user_text, self.settings.memory_recall_limit)
        recalled = [h.memory for h in hits]
        async with self.sessionmaker() as s:
            history = await ConversationStore(s).recent_messages(conv_id, self.settings.history_window)

        tools_on = self.settings.tools_enabled and not self.permissions.paused
        enabled = {t.name for t in self.tools.all() if self.permissions.is_enabled(t.name)}
        groups = tool_groups(user_text)
        tool_specs = self.tools.specs(enabled, groups) if tools_on and enabled else None

        routes = await self.router.routes(intent.intent)
        route = routes[0]
        yield ChatEvent(
            "start",
            {
                "conversation_id": conv_id,
                "user_message_id": user_msg.id,
                "provider": route.provider.name,
                "model": route.model,
                "intent": intent.intent.value,
                "route": route.reason,
                "recalled_memory_ids": [m.id for m in recalled],
                "tools": sorted(t["function"]["name"] for t in tool_specs) if tool_specs else [],
                "tool_groups": sorted(groups),
            },
        )

        system = build_system_prompt(
            now=datetime.now().astimezone(), core=core, recalled=recalled, memory_saved=saved_fact, tools_enabled=bool(tool_specs)
        )
        messages: list[ChatMessage] = [ChatMessage("system", system)]
        messages += [ChatMessage(m.role, m.content) for m in history if m.role in ("user", "assistant") and m.content]  # type: ignore[arg-type]

        ctx = ToolContext(
            self.settings, self.sessionmaker, self.memory, files=self.files, web=self.web, browser=self.browser,
            apps=self.apps, conversation_id=conv_id,
        )
        parts: list[str] = []
        tool_records: list[dict[str, Any]] = []
        status = "interrupted"
        error: AceError | None = None
        route_idx = 0

        try:
            step = 0
            while step < self.settings.max_tool_steps:
                step += 1
                final_step = step == self.settings.max_tool_steps
                calls: list[ToolCall] = []
                step_text: list[str] = []
                produced = False
                try:
                    stream = route.provider.stream_chat(messages, tools=None if final_step else tool_specs, model=route.model)
                    async with aclosing(stream) as items:
                        async for item in items:
                            if run.cancelled.is_set():
                                break
                            produced = True
                            if isinstance(item, ToolCall):
                                calls.append(item)
                            else:
                                parts.append(item)
                                step_text.append(item)
                                yield ChatEvent("delta", {"text": item})
                except ToolsUnsupported:
                    tool_specs = None
                    step -= 1
                    yield ChatEvent("notice", {"message": f"{route.model} cannot use tools - answering without them."})
                    continue
                except ProviderUnavailable:
                    # Fail over only if nothing has been produced yet in this request.
                    if not produced and not parts and route_idx + 1 < len(routes):
                        route_idx += 1
                        route = routes[route_idx]
                        step -= 1
                        yield ChatEvent("notice", {"message": f"Primary model unavailable - switched to {route.label}."})
                        continue
                    raise

                if run.cancelled.is_set():
                    break
                if not calls:
                    status = "complete"
                    break

                messages.append(ChatMessage("assistant", "".join(step_text), tool_calls=tuple(calls)))
                for call in calls:
                    async for ev in self._run_tool(run, call, ctx, tool_records):
                        if isinstance(ev, ChatMessage):
                            messages.append(ev)
                        else:
                            yield ev
                    if run.cancelled.is_set():
                        break
                if run.cancelled.is_set():
                    break
            else:
                status = "complete"
        except AceError as e:
            status, error = "error", e
            log.warning("generation failed: %s", e.message)
        finally:
            text = "".join(parts).strip()
            with anyio.CancelScope(shield=True):
                msg_id = None
                async with self.sessionmaker() as s:
                    store = ConversationStore(s)
                    for rec in tool_records:
                        await store.add_message(conv_id, "tool", json.dumps(rec, ensure_ascii=False), status="complete")
                    if text or status == "error" or tool_records:
                        msg = await store.add_message(
                            conv_id, "assistant", text, provider=route.provider.name, model=route.model, status=status
                        )
                        msg_id = msg.id
            log.info("reply %s", status, extra={"ctx": {"conversation": conv_id, "chars": len(text), "tools": len(tool_records)}})

        if error is not None:
            yield ChatEvent("error", {"code": error.code, "message": error.message, "message_id": msg_id})
        else:
            yield ChatEvent("done", {"message_id": msg_id, "status": status, "conversation_id": conv_id})

    async def _run_tool(
        self, run: Run, call: ToolCall, ctx: ToolContext, records: list[dict[str, Any]]
    ) -> AsyncIterator[ChatEvent | ChatMessage]:
        """Validate -> permission -> approval -> execute -> verify -> audit.
        Yields UI events and, last, the tool ChatMessage for the model."""
        tool = self.tools.get(call.name)
        raw_args = args_as_dict(call.arguments)
        base = {"call_id": call.id, "tool": call.name}

        def tool_msg(content: str) -> ChatMessage:
            return ChatMessage("tool", content, tool_call_id=call.id, name=call.name)

        if tool is None:
            yield ChatEvent("tool_result", {**base, "ok": False, "outcome": "unknown_tool", "summary": "Unknown tool"})
            yield tool_msg(wrap_tool_result(f"There is no tool named '{call.name}'.", ok=False, untrusted=False))
            return

        try:
            args = self.tools.parse_args(tool, raw_args)
        except ValueError as e:
            yield ChatEvent("tool_result", {**base, "ok": False, "outcome": "invalid_args", "summary": str(e)})
            yield tool_msg(wrap_tool_result(f"Call rejected: {e}", ok=False, untrusted=False))
            return

        summary = tool.describe_call(args)
        risk = tool.effective_risk(args)
        yield ChatEvent("tool_call", {**base, "args": args.model_dump(), "risk": risk, "risk_label": RISK_LABELS[risk], "summary": summary})

        verdict = self.permissions.evaluate(tool, tainted=ctx.tainted, args=args)
        outcome = "executed"
        verdict_reason = verdict.reason
        if verdict.decision == Decision.CONFIRM:
            action = self.approvals.create(
                tool=tool.name, risk=risk, summary=summary, args=args.model_dump(), reason=verdict.reason,
                conversation_id=ctx.conversation_id,
            )
            yield ChatEvent("approval_required", {**base, "action": action.public()})
            try:
                async with anyio.create_task_group() as tg:
                    async def _watch_cancel() -> None:
                        await run.cancelled.wait()
                        self.approvals.decide(action.id, False)

                    tg.start_soon(_watch_cancel)
                    decision = await self.approvals.wait(action)
                    tg.cancel_scope.cancel()
            except anyio.get_cancelled_exc_class():
                # Client disconnected / emergency stop while waiting: still audit the attempt.
                with anyio.CancelScope(shield=True):
                    async with self.sessionmaker() as s:
                        await audit.record(
                            s, actor="ace", action=f"tool.{tool.name}", target=summary[:200], risk=risk,
                            outcome="denied", detail="cancelled before approval",
                        )
                raise
            yield ChatEvent("approval_resolved", {**base, "action_id": action.id, "approved": decision.approved, "reason": decision.reason})
            if not decision.approved:
                outcome = "denied"
                reason = {"timeout": "no response from the user (timed out)", "emergency_stop": "emergency stop"}.get(
                    decision.reason, "the user declined"
                )
                verdict_reason = reason
        elif verdict.decision == Decision.DENY:
            outcome = "denied"
            verdict_reason = verdict.reason

        if outcome == "denied":
            async with self.sessionmaker() as s:
                await audit.record(s, actor="ace", action=f"tool.{tool.name}", target=summary[:200], risk=risk, outcome="denied", detail=verdict_reason)
            records.append({"tool": tool.name, "summary": summary, "ok": False, "outcome": "denied", "reason": verdict_reason})
            yield ChatEvent("tool_result", {**base, "ok": False, "outcome": "denied", "summary": f"Not run: {verdict_reason}"})
            yield tool_msg(wrap_tool_result(f"NOT EXECUTED - {verdict_reason}. Tell the user; do not retry.", ok=False, untrusted=False))
            return

        result = await self.tools.execute(tool, args, ctx, self.settings.tool_timeout_s)
        if result.untrusted:
            ctx.tainted = True
        async with self.sessionmaker() as s:
            await audit.record(
                s, actor="ace", action=f"tool.{tool.name}", target=summary[:200], risk=risk,
                outcome="success" if result.ok else "failure", detail=None if result.ok else result.content[:300],
            )
        short = result.content if len(result.content) <= 160 else result.content[:157] + "..."
        records.append({"tool": tool.name, "summary": summary, "ok": result.ok, "outcome": "executed", "result": short})
        yield ChatEvent("tool_result", {**base, "ok": result.ok, "outcome": "executed", "summary": short, "data": result.data})
        yield tool_msg(wrap_tool_result(result.content, ok=result.ok, untrusted=result.untrusted))
