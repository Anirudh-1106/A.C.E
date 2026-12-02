"""User-controlled long-term memory: view, create, edit, export, delete, search."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Services, db_session, services
from app.api.schemas import MemoryCategory, MemoryIn, MemoryOut, MemoryUpdate
from app.core.errors import ValidationFailed
from app.memory.store import MemoryStore
from app.security import audit

router = APIRouter(prefix="/memories", tags=["memory"])


@router.get("", response_model=list[MemoryOut])
async def list_memories(
    category: MemoryCategory | None = None,
    q: str | None = Query(default=None, max_length=200),
    s: AsyncSession = Depends(db_session),
):
    return await MemoryStore(s).list(category=category, query=q)


@router.get("/search")
async def search_memories(
    q: str = Query(min_length=1, max_length=300), limit: int = Query(default=8, ge=1, le=30), svc: Services = Depends(services)
) -> list[dict]:
    """Hybrid semantic + keyword recall, the same retrieval ACE uses in conversation."""
    # Explicit user search: looser floor, wider window. Results are ranked and scored in the UI.
    hits = await svc.memory.recall(q, limit, min_similarity=0.42, relative_window=0.2)
    return [
        {**MemoryOut.model_validate(h.memory).model_dump(mode="json"), "score": round(h.score, 4),
         "similarity": None if h.similarity is None else round(h.similarity, 3), "keyword": h.keyword}
        for h in hits
    ]


@router.get("/index")
async def index_status(svc: Services = Depends(services)) -> dict:
    return await svc.memory.index_stats()


@router.post("/index/rebuild")
async def rebuild_index(svc: Services = Depends(services)) -> dict:
    n = await svc.memory.backfill()
    return {"indexed": n, **(await svc.memory.index_stats())}


@router.get("/export")
async def export_memories(s: AsyncSession = Depends(db_session)) -> JSONResponse:
    mems = await MemoryStore(s).list(limit=100_000)
    await audit.record(s, actor="user", action="memory.export", outcome="success", detail=f"{len(mems)} items")
    payload = {
        "format": "ace-memories/v1",
        "exported_at": datetime.now(UTC).isoformat(),
        "memories": [MemoryOut.model_validate(m).model_dump(mode="json") for m in mems],
    }
    return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="ace-memories.json"'})


@router.post("", response_model=MemoryOut, status_code=201)
async def create_memory(body: MemoryIn, svc: Services = Depends(services)):
    return await svc.memory.create(
        body.content, category=body.category, importance=body.importance, expires_at=body.expires_at, source="user"
    )


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory(memory_id: int, body: MemoryUpdate, svc: Services = Depends(services)):
    return await svc.memory.update(memory_id, **body.model_dump(exclude_unset=True))


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: int, svc: Services = Depends(services)) -> None:
    await svc.memory.delete(memory_id)


@router.delete("", status_code=200)
async def delete_all_memories(confirm: str = Query(default=""), svc: Services = Depends(services)) -> dict:
    # Destructive (category 4): needs an explicit confirmation token in the request.
    if confirm != "DELETE_ALL":
        raise ValidationFailed("Deleting all memories requires confirm=DELETE_ALL")
    return {"deleted": await svc.memory.delete_all()}
