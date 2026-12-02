"""Repositories for conversations, messages and long-term memories."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.memory.models import Conversation, Memory, Message

# --------------------------------------------------------------------------- #
# Conversations / messages (short-term memory)
# --------------------------------------------------------------------------- #


class ConversationStore:
    def __init__(self, session: AsyncSession):
        self.s = session

    async def create(self, title: str = "New conversation") -> Conversation:
        conv = Conversation(title=title[:200])
        self.s.add(conv)
        await self.s.commit()
        return conv

    async def get(self, conversation_id: int) -> Conversation:
        conv = await self.s.get(Conversation, conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation {conversation_id} not found")
        return conv

    async def list(self, limit: int = 50, offset: int = 0) -> list[Conversation]:
        res = await self.s.execute(
            select(Conversation).order_by(Conversation.updated_at.desc()).limit(limit).offset(offset)
        )
        return list(res.scalars())

    async def rename(self, conversation_id: int, title: str) -> Conversation:
        conv = await self.get(conversation_id)
        conv.title = title[:200]
        await self.s.commit()
        return conv

    async def delete(self, conversation_id: int) -> None:
        conv = await self.get(conversation_id)
        await self.s.delete(conv)
        await self.s.commit()

    async def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        status: str = "complete",
    ) -> Message:
        conv = await self.get(conversation_id)
        msg = Message(conversation_id=conv.id, role=role, content=content, provider=provider, model=model, status=status)
        self.s.add(msg)
        conv.updated_at = datetime.now(UTC)
        await self.s.commit()
        return msg

    async def messages(self, conversation_id: int) -> list[Message]:
        await self.get(conversation_id)
        res = await self.s.execute(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id))
        return list(res.scalars())

    async def search(self, query: str, limit: int = 8, exclude_conversation: int | None = None) -> list[dict]:
        """Keyword search across past user/assistant messages (FTS5, BM25 ranked)."""
        q = fts_query(query)
        if q is None:
            return []
        rows = await self.s.execute(
            text(
                "SELECT m.id, m.conversation_id, m.role, c.title, m.created_at, "
                "snippet(messages_fts, 0, '[', ']', ' … ', 18) AS snip "
                "FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid "
                "JOIN conversations c ON c.id = m.conversation_id "
                "WHERE messages_fts MATCH :q AND m.role IN ('user','assistant') "
                "AND (:ex IS NULL OR m.conversation_id != :ex) "
                "ORDER BY bm25(messages_fts) LIMIT :lim"
            ),
            {"q": q, "ex": exclude_conversation, "lim": limit},
        )
        return [
            {"message_id": r[0], "conversation_id": r[1], "role": r[2], "conversation": r[3], "at": str(r[4])[:16], "snippet": r[5]}
            for r in rows
        ]

    async def recent_messages(self, conversation_id: int, limit: int) -> list[Message]:
        res = await self.s.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.role.in_(("user", "assistant")))
            .order_by(Message.id.desc())
            .limit(limit)
        )
        return list(reversed(list(res.scalars())))


# --------------------------------------------------------------------------- #
# Long-term memories
# --------------------------------------------------------------------------- #

_STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does for from had has have how i i'm if in into is it
    its me my no not of on or our please so than that the their them then there these they this to too us was
    we were what when where which who why will with would you your ace hey tell about know""".split()
)
# Split on non-alphanumerics exactly like FTS5's unicode61 tokenizer does
# (so "dog's" -> "dog", "s"), otherwise quoted phrases would never match.
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def fts_query(text_in: str, max_terms: int = 12) -> str | None:
    """Turn free text into a safe FTS5 OR-query. Every term is double-quoted, so
    user input can never inject FTS operators."""
    terms: list[str] = []
    for w in _WORD.findall(text_in.lower()):
        if len(w) < 2 or w in _STOPWORDS or w in terms:
            continue
        terms.append(w)
        if len(terms) >= max_terms:
            break
    if not terms:
        return None
    return " OR ".join('"' + t.replace('"', "") + '"' for t in terms)


class MemoryStore:
    def __init__(self, session: AsyncSession):
        self.s = session

    def _not_expired(self):
        return or_(Memory.expires_at.is_(None), Memory.expires_at > datetime.now(UTC))

    async def create(
        self,
        content: str,
        *,
        category: str = "other",
        source: str = "user",
        importance: int = 3,
        expires_at: datetime | None = None,
    ) -> Memory:
        mem = Memory(content=content.strip(), category=category, source=source, importance=importance, expires_at=expires_at)
        self.s.add(mem)
        await self.s.commit()
        return mem

    async def get(self, memory_id: int) -> Memory:
        mem = await self.s.get(Memory, memory_id)
        if mem is None:
            raise NotFoundError(f"Memory {memory_id} not found")
        return mem

    async def list(self, *, category: str | None = None, query: str | None = None, limit: int = 200) -> list[Memory]:
        stmt = select(Memory).where(self._not_expired())
        if category:
            stmt = stmt.where(Memory.category == category)
        if query:
            stmt = stmt.where(Memory.content.ilike(f"%{query}%"))
        res = await self.s.execute(stmt.order_by(Memory.updated_at.desc()).limit(limit))
        return list(res.scalars())

    async def update(self, memory_id: int, **fields) -> Memory:
        mem = await self.get(memory_id)
        for k, v in fields.items():
            if v is None and k != "expires_at":  # expires_at=None explicitly clears expiry
                continue
            setattr(mem, k, v.strip() if isinstance(v, str) and k == "content" else v)
        await self.s.commit()
        await self.s.refresh(mem)
        return mem

    async def delete(self, memory_id: int) -> None:
        mem = await self.get(memory_id)
        await self.s.delete(mem)
        await self.s.commit()

    async def delete_all(self) -> int:
        res = await self.s.execute(delete(Memory))
        await self.s.commit()
        return res.rowcount or 0

    async def purge_expired(self) -> int:
        res = await self.s.execute(delete(Memory).where(Memory.expires_at.is_not(None), Memory.expires_at <= datetime.now(UTC)))
        await self.s.commit()
        return res.rowcount or 0

    async def count(self) -> int:
        return (await self.s.execute(select(func.count(Memory.id)).where(self._not_expired()))).scalar_one()

    async def recall(self, query_text: str, limit: int) -> list[Memory]:
        """Keyword recall ranked by BM25 relevance, then importance.
        Phase 2 replaces/augments this with vector similarity."""
        if limit <= 0:
            return []
        q = fts_query(query_text)
        if q is None:
            return []
        # Over-fetch candidates by relevance, then apply expiry through the ORM so the
        # datetime comparison uses SQLAlchemy's own storage format.
        rows = await self.s.execute(
            text(
                "SELECT m.id FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                "WHERE memories_fts MATCH :q "
                "ORDER BY bm25(memories_fts) - (m.importance * 0.3) LIMIT :lim"
            ),
            {"q": q, "lim": limit * 3},
        )
        ids = [r[0] for r in rows]
        if not ids:
            return []
        res = await self.s.execute(select(Memory).where(Memory.id.in_(ids), self._not_expired()))
        by_id = {m.id: m for m in res.scalars()}
        return [by_id[i] for i in ids if i in by_id][:limit]

    async def list_by_ids(self, ids: list[int]) -> list[Memory]:
        if not ids:
            return []
        res = await self.s.execute(select(Memory).where(Memory.id.in_(ids), self._not_expired()))
        return list(res.scalars())

    async def core_memories(self, limit: int = 5) -> list[Memory]:
        """High-importance preferences that should always be in context."""
        res = await self.s.execute(
            select(Memory)
            .where(self._not_expired(), Memory.importance >= 5)
            .order_by(Memory.updated_at.desc())
            .limit(limit)
        )
        return list(res.scalars())
