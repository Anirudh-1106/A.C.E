"""Central orchestrator: turns one user utterance into a streamed, persisted reply.

Phase 1 pipeline:
  1. Resolve or create the conversation, then save the user message.
  2. Handle explicit memory commands ("remember that ...") deterministically, with
     no model in the loop, and verify the write.
  3. Build context: persona, date/time, core and recalled memories, recent history window.
  4. Stream from the active provider, then save the reply (marked interrupted or
     error when it doesn't complete).

Phase 2 adds intent recognition, tool calls through the permission manager and
plan/execute/verify loops at step 3/4.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import anyio
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.brain.prompts import build_system_prompt
from app.brain.providers.base import ChatMessage
from app.brain.providers.registry import ProviderRegistry
from app.core.config import Settings
from app.core.errors import AceError
from app.core.logging import get_logger
from app.memory.store import ConversationStore, MemoryStore
from app.security import audit

log = get_logger("brain")

_REMEMBER = re.compile(
    r"^\s*(?:(?:hey\s+)?ace[\s,:]+)?(?:please\s+)?(?:remember|note|memori[sz]e)\s+(?:that\s+)?(?P<fact>.{3,})$",
    re.IGNORECASE | re.DOTALL,
)


def extract_memory_command(text: str) -> str | None:
    m = _REMEMBER.match(text)
    if not m:
        return None
    fact = m.group("fact").strip().rstrip(".!").strip()
    # "remember me / remember this?" is not a fact
    if len(fact) < 3 or fact.endswith("?"):
        return None
    return fact[:1000]


def _title_from(text: str) -> str:
    t = " ".join(text.split())
    return (t[:57] + "...") if len(t) > 60 else t or "New conversation"


@dataclass
class ChatEvent:
    type: str
    data: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, **self.data}


class Orchestrator:
    def __init__(self, settings: Settings, sessionmaker: async_sessionmaker, providers: ProviderRegistry):
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.providers = providers

    async def stream_reply(self, user_text: str, conversation_id: int | None = None) -> AsyncIterator[ChatEvent]:
        provider = self.providers.active
        user_text = user_text.strip()

        # ---- 1/2: persistence + deterministic memory command -------------------
        async with self.sessionmaker() as s:
            convs = ConversationStore(s)
            conv = await convs.get(conversation_id) if conversation_id else await convs.create(_title_from(user_text))
            conv_id = conv.id
            user_msg = await convs.add_message(conv_id, "user", user_text)

            saved_fact: str | None = None
            if fact := extract_memory_command(user_text):
                mems = MemoryStore(s)
                mem = await mems.create(fact, category="personal", source="chat_explicit", importance=3)
                verified = await mems.get(mem.id)  # verify the write before claiming it
                saved_fact = verified.content
                await audit.record(s, actor="user", action="memory.create", target=f"memory:{mem.id}", risk=2, outcome="success")
                yield ChatEvent("memory_saved", {"memory": {"id": mem.id, "content": mem.content, "category": mem.category}})

            # ---- 3: context ------------------------------------------------------
            mems = MemoryStore(s)
            core = await mems.core_memories()
            recalled = await mems.recall(user_text, self.settings.memory_recall_limit)
            history = await convs.recent_messages(conv_id, self.settings.history_window)

        yield ChatEvent(
            "start",
            {
                "conversation_id": conv_id,
                "user_message_id": user_msg.id,
                "provider": provider.name,
                "model": provider.model,
                "recalled_memory_ids": [m.id for m in recalled],
            },
        )

        system = build_system_prompt(now=datetime.now().astimezone(), core=core, recalled=recalled, memory_saved=saved_fact)
        messages = [ChatMessage("system", system)]
        messages += [ChatMessage(m.role, m.content) for m in history if m.role in ("user", "assistant") and m.content]  # type: ignore[arg-type]

        # ---- 4: generation ---------------------------------------------------------
        parts: list[str] = []
        status = "interrupted"  # becomes complete/error explicitly; anything else = cancelled
        error: AceError | None = None
        try:
            async for delta in provider.stream_chat(messages):
                parts.append(delta)
                yield ChatEvent("delta", {"text": delta})
            status = "complete"
        except AceError as e:
            status, error = "error", e
            log.warning("generation failed: %s", e.message)
        finally:
            text = "".join(parts).strip()
            # Persist even if the client disconnected (task cancelled): shield the write.
            with anyio.CancelScope(shield=True):
                msg_id = None
                if text or status == "error":
                    async with self.sessionmaker() as s:
                        msg = await ConversationStore(s).add_message(
                            conv_id,
                            "assistant",
                            text,
                            provider=provider.name,
                            model=provider.model,
                            status=status,
                        )
                        msg_id = msg.id
            log.info("reply %s", status, extra={"ctx": {"conversation": conv_id, "chars": len(text)}})

        if error is not None:
            yield ChatEvent("error", {"code": error.code, "message": error.message, "message_id": msg_id})
        else:
            yield ChatEvent("done", {"message_id": msg_id, "status": status, "conversation_id": conv_id})
