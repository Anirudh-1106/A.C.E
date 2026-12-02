"""MemoryService: the single entry point for long-term memory.

Every create, update and delete goes through here (HTTP routes, chat commands and
tools alike), so the semantic index, the audit log and the live events stay
consistent.

Recall is hybrid:
  * keyword: FTS5 BM25 (exact terms, names)
  * semantic: cosine similarity over local embeddings (paraphrases, e.g.
    "what's my pet called" -> "My dog is called Bruno")
The two rankings are fused with Reciprocal Rank Fusion. A semantic-only hit must
clear ``min_similarity``, so unrelated memories are never injected into context.
If the embedder is unavailable, recall falls back to keyword search alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AceError
from app.core.events import EventBus
from app.core.logging import get_logger
from app.memory.embeddings import Embedder
from app.memory.models import Memory, MemoryVector
from app.memory.store import MemoryStore
from app.security import audit

log = get_logger("memory")

RRF_K = 60


@dataclass
class RecallHit:
    memory: Memory
    score: float
    similarity: float | None
    keyword: bool


class VectorCache:
    """In-memory matrix of memory vectors, reloaded when the table changes."""

    def __init__(self) -> None:
        self.fingerprint: tuple | None = None
        self.ids: np.ndarray = np.zeros(0, dtype=np.int64)
        self.matrix: np.ndarray = np.zeros((0, 0), dtype=np.float32)

    async def load(self, s: AsyncSession, model: str) -> None:
        fp = (
            await s.execute(
                select(func.count(MemoryVector.memory_id), func.max(MemoryVector.updated_at)).where(
                    MemoryVector.model == model
                )
            )
        ).one()
        fp = (model, fp[0], str(fp[1]))
        if fp == self.fingerprint:
            return
        rows = (await s.execute(select(MemoryVector.memory_id, MemoryVector.vector).where(MemoryVector.model == model))).all()
        if rows:
            self.ids = np.array([r[0] for r in rows], dtype=np.int64)
            self.matrix = np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
        else:
            self.ids = np.zeros(0, dtype=np.int64)
            self.matrix = np.zeros((0, 0), dtype=np.float32)
        self.fingerprint = fp


class MemoryService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker,
        embedder: Embedder | None,
        events: EventBus,
        *,
        min_similarity: float = 0.50,
    ):
        self.sessionmaker = sessionmaker
        self.embedder = embedder
        self.events = events
        self.min_similarity = min_similarity
        self._cache = VectorCache()
        self.semantic_error: str | None = None

    # ---------------------------------------------------------------- indexing
    async def _index(self, s: AsyncSession, mem: Memory) -> bool:
        if self.embedder is None:
            return False
        try:
            vec = (await self.embedder.embed([mem.content], "document"))[0]
        except AceError as e:
            self.semantic_error = e.message
            log.warning("memory not indexed: %s", e.message)
            return False
        self.semantic_error = None
        row = await s.get(MemoryVector, mem.id)
        if row is None:
            row = MemoryVector(memory_id=mem.id, model=self.embedder.model, dim=vec.shape[0], vector=vec.tobytes())
            s.add(row)
        else:
            row.model, row.dim, row.vector = self.embedder.model, vec.shape[0], vec.tobytes()
            row.updated_at = datetime.now().astimezone()
        await s.commit()
        return True

    async def backfill(self) -> int:
        """Embed memories that have no vector for the current model."""
        if self.embedder is None:
            return 0
        async with self.sessionmaker() as s:
            indexed = select(MemoryVector.memory_id).where(MemoryVector.model == self.embedder.model)
            missing = list((await s.execute(select(Memory).where(Memory.id.not_in(indexed)))).scalars())
            if not missing:
                return 0
            try:
                vecs = await self.embedder.embed([m.content for m in missing], "document")
            except AceError as e:
                self.semantic_error = e.message
                log.warning("backfill skipped: %s", e.message)
                return 0
            await s.execute(delete(MemoryVector).where(MemoryVector.memory_id.in_([m.id for m in missing])))
            for m, v in zip(missing, vecs, strict=True):
                s.add(MemoryVector(memory_id=m.id, model=self.embedder.model, dim=v.shape[0], vector=v.tobytes()))
            await s.commit()
            self.semantic_error = None
            log.info("memory backfill", extra={"ctx": {"indexed": len(missing)}})
            return len(missing)

    async def index_stats(self) -> dict:
        async with self.sessionmaker() as s:
            total = await MemoryStore(s).count()
            vectors = 0
            if self.embedder is not None:
                vectors = (
                    await s.execute(select(func.count()).select_from(MemoryVector).where(MemoryVector.model == self.embedder.model))
                ).scalar_one()
        return {
            "enabled": self.embedder is not None,
            "model": self.embedder.model if self.embedder else None,
            "indexed": vectors,
            "total": total,
            "error": self.semantic_error,
        }

    # ---------------------------------------------------------------- mutations
    async def create(
        self,
        content: str,
        *,
        category: str = "other",
        importance: int = 3,
        source: str = "user",
        actor: str = "user",
        expires_at: datetime | None = None,
    ) -> Memory:
        async with self.sessionmaker() as s:
            store = MemoryStore(s)
            mem = await store.create(content, category=category, source=source, importance=importance, expires_at=expires_at)
            mem = await store.get(mem.id)  # verify the write
            await self._index(s, mem)
            await audit.record(s, actor=actor, action="memory.create", target=f"memory:{mem.id}", risk=2, outcome="success")  # type: ignore[arg-type]
        self.events.publish("memory.changed", action="create", id=mem.id)
        return mem

    async def update(self, memory_id: int, *, actor: str = "user", **fields) -> Memory:
        async with self.sessionmaker() as s:
            mem = await MemoryStore(s).update(memory_id, **fields)
            if "content" in fields and fields["content"] is not None:
                await self._index(s, mem)
            await audit.record(s, actor=actor, action="memory.update", target=f"memory:{memory_id}", risk=2, outcome="success")  # type: ignore[arg-type]
        self.events.publish("memory.changed", action="update", id=memory_id)
        return mem

    async def delete(self, memory_id: int, *, actor: str = "user") -> None:
        async with self.sessionmaker() as s:
            await MemoryStore(s).delete(memory_id)
            await audit.record(s, actor=actor, action="memory.delete", target=f"memory:{memory_id}", risk=2, outcome="success")  # type: ignore[arg-type]
        self.events.publish("memory.changed", action="delete", id=memory_id)

    async def delete_all(self, *, actor: str = "user") -> int:
        async with self.sessionmaker() as s:
            n = await MemoryStore(s).delete_all()
            await audit.record(s, actor=actor, action="memory.delete_all", risk=4, outcome="success", detail=f"{n} items")  # type: ignore[arg-type]
        self.events.publish("memory.changed", action="delete_all", id=None)
        return n

    # ---------------------------------------------------------------- recall
    async def recall(
        self, query: str, limit: int, *, min_similarity: float | None = None, relative_window: float = 0.12
    ) -> list[RecallHit]:
        """Hybrid recall. A semantic hit must clear ``min_similarity`` AND lie within
        ``relative_window`` of the best hit. Real embedding scores overlap (measured with
        nomic-embed-text: relevant 0.51-0.77, unrelated up to ~0.48), so a relative margin
        keeps weak-but-real matches without flooding the context."""
        if limit <= 0 or not query.strip():
            return []
        floor = self.min_similarity if min_similarity is None else min_similarity
        async with self.sessionmaker() as s:
            store = MemoryStore(s)
            keyword = await store.recall(query, limit * 2)
            sims: dict[int, float] = {}
            semantic_rank: list[int] = []
            if self.embedder is not None:
                try:
                    q = (await self.embedder.embed([query], "query"))[0]
                    await self._cache.load(s, self.embedder.model)
                    if self._cache.matrix.size:
                        scores = self._cache.matrix @ q
                        order = np.argsort(-scores)[: limit * 2]
                        for i in order:
                            sims[int(self._cache.ids[i])] = float(scores[i])
                        best = float(scores[order[0]]) if len(order) else 0.0
                        semantic_rank = [
                            int(self._cache.ids[i]) for i in order if scores[i] >= floor and scores[i] >= best - relative_window
                        ]
                    self.semantic_error = None
                except AceError as e:
                    self.semantic_error = e.message
                    log.warning("semantic recall unavailable: %s", e.message)

            fused: dict[int, float] = {}
            for rank, m in enumerate(keyword):
                fused[m.id] = fused.get(m.id, 0.0) + 1.0 / (RRF_K + rank + 1)
            for rank, mid in enumerate(semantic_rank):
                fused[mid] = fused.get(mid, 0.0) + 1.0 / (RRF_K + rank + 1)
            if not fused:
                return []

            by_id = {m.id: m for m in keyword}
            missing = [i for i in fused if i not in by_id]
            if missing:
                for m in await store.list_by_ids(missing):
                    by_id[m.id] = m
            kw_ids = {m.id for m in keyword}
            hits = [
                RecallHit(by_id[i], score, sims.get(i), i in kw_ids)
                for i, score in sorted(fused.items(), key=lambda kv: -kv[1])
                if i in by_id
            ]
            return hits[:limit]

    async def core(self, limit: int = 5) -> list[Memory]:
        async with self.sessionmaker() as s:
            return await MemoryStore(s).core_memories(limit)
