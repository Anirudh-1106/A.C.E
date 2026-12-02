"""Phase 2 built-in tools: time, memory and conversation search."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.errors import NotFoundError
from app.memory.store import ConversationStore
from app.tools.base import READ_ONLY, REVERSIBLE, SENSITIVE, Tool, ToolResult
from app.tools.context import ToolContext


# ---------------------------------------------------------------- time
class NoArgs(BaseModel):
    pass


async def _now(_args: NoArgs, _ctx: ToolContext) -> ToolResult:
    now = datetime.now().astimezone()
    text = now.strftime("%A, %d %B %Y, %H:%M:%S %Z (UTC%z)")
    return ToolResult(ok=True, content=f"Current local date and time: {text}", data={"iso": now.isoformat()})


get_datetime = Tool(
    name="get_current_datetime",
    description="Get the exact current local date, time, weekday and timezone.",
    args_model=NoArgs,
    handler=_now,  # type: ignore[arg-type]
    risk=READ_ONLY,
    summarize=lambda _a: "Check the current date and time",
)


# ---------------------------------------------------------------- memory
class SearchMemoryArgs(BaseModel):
    query: str = Field(min_length=1, max_length=300, description="What to look for in the user's saved memories")
    limit: int = Field(default=5, ge=1, le=20)


async def _search_memory(args: SearchMemoryArgs, ctx: ToolContext) -> ToolResult:
    hits = await ctx.memory.recall(args.query, args.limit)
    if not hits:
        return ToolResult(ok=True, content="No saved memories match.", data={"results": []})
    lines = [f"[id {h.memory.id}] ({h.memory.category}) {h.memory.content}" for h in hits]
    return ToolResult(
        ok=True,
        content="Saved memories:\n" + "\n".join(lines),
        data={"results": [{"id": h.memory.id, "content": h.memory.content} for h in hits]},
    )


search_memory = Tool(
    name="search_memory",
    description="Search the user's saved long-term memories (preferences, personal facts, projects). Returns ids.",
    args_model=SearchMemoryArgs,
    handler=_search_memory,  # type: ignore[arg-type]
    risk=READ_ONLY,
    summarize=lambda a: f'Search memories for "{a.query}"',  # type: ignore[attr-defined]
)


class SaveMemoryArgs(BaseModel):
    content: str = Field(
        min_length=3, max_length=1000, description="Concise fact about the user, e.g. 'Allergic to peanuts' or 'Prefers metric units'"
    )
    category: Literal["preference", "personal", "project", "fact", "other"] = "other"
    importance: int = Field(default=3, ge=1, le=5, description="5 = always relevant")


async def _save_memory(args: SaveMemoryArgs, ctx: ToolContext) -> ToolResult:
    mem = await ctx.memory.create(
        args.content, category=args.category, importance=args.importance, source="ace_suggested", actor="ace"
    )
    return ToolResult(
        ok=True,
        content=f"Saved and verified memory id {mem.id}: {mem.content}",
        data={"id": mem.id, "content": mem.content},
    )


save_memory = Tool(
    name="save_memory",
    description=(
        "Propose saving a durable fact about the user to long-term memory. The user must approve it. "
        "Only use for stable, useful facts the user shared (not for questions or temporary details)."
    ),
    args_model=SaveMemoryArgs,
    handler=_save_memory,  # type: ignore[arg-type]
    risk=REVERSIBLE,
    always_confirm=True,  # personal data is stored only with explicit approval
    summarize=lambda a: f'Remember: "{a.content}" ({a.category}, importance {a.importance})',  # type: ignore[attr-defined]
)


class ForgetMemoryArgs(BaseModel):
    memory_id: int = Field(ge=1, description="Id from search_memory")


async def _forget_memory(args: ForgetMemoryArgs, ctx: ToolContext) -> ToolResult:
    try:
        await ctx.memory.delete(args.memory_id, actor="ace")
    except NotFoundError:
        return ToolResult.fail(f"Memory {args.memory_id} does not exist.")
    async with ctx.sessionmaker() as s:  # verify the deletion
        from app.memory.store import MemoryStore

        try:
            await MemoryStore(s).get(args.memory_id)
            return ToolResult.fail(f"Memory {args.memory_id} still exists after deletion attempt.")
        except NotFoundError:
            pass
    return ToolResult(ok=True, content=f"Memory {args.memory_id} deleted (verified).", data={"id": args.memory_id})


forget_memory = Tool(
    name="forget_memory",
    description="Delete one saved memory by id (find the id with search_memory first). Requires user approval.",
    args_model=ForgetMemoryArgs,
    handler=_forget_memory,  # type: ignore[arg-type]
    risk=SENSITIVE,
    summarize=lambda a: f"Delete memory #{a.memory_id}",  # type: ignore[attr-defined]
)


# ---------------------------------------------------------------- conversations
class SearchConversationsArgs(BaseModel):
    query: str = Field(min_length=1, max_length=300, description="Keywords to find in earlier conversations")
    limit: int = Field(default=6, ge=1, le=15)


async def _search_conversations(args: SearchConversationsArgs, ctx: ToolContext) -> ToolResult:
    async with ctx.sessionmaker() as s:
        rows = await ConversationStore(s).search(args.query, args.limit, exclude_conversation=ctx.conversation_id)
    if not rows:
        return ToolResult(ok=True, content="No earlier conversations match.", data={"results": []})
    lines = [f"- {r['at']} \"{r['conversation']}\" ({r['role']}): {r['snippet']}" for r in rows]
    # Past transcripts can contain text that originated elsewhere: treat as untrusted.
    return ToolResult(ok=True, content="Earlier conversation excerpts:\n" + "\n".join(lines), data={"results": rows}, untrusted=True)


search_conversations = Tool(
    name="search_conversations",
    description="Search earlier conversations with the user by keywords (what was discussed before).",
    args_model=SearchConversationsArgs,
    handler=_search_conversations,  # type: ignore[arg-type]
    risk=READ_ONLY,
    summarize=lambda a: f'Search past conversations for "{a.query}"',  # type: ignore[attr-defined]
)


BUILTIN_TOOLS = [get_datetime, search_memory, save_memory, forget_memory, search_conversations]
