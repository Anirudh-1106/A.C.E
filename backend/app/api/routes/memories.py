"""User-controlled long-term memory: view, create, edit, export, delete."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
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
async def create_memory(body: MemoryIn, s: AsyncSession = Depends(db_session)):
    mem = await MemoryStore(s).create(
        body.content, category=body.category, importance=body.importance, expires_at=body.expires_at, source="user"
    )
    await audit.record(s, actor="user", action="memory.create", target=f"memory:{mem.id}", risk=2, outcome="success")
    return mem


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory(memory_id: int, body: MemoryUpdate, s: AsyncSession = Depends(db_session)):
    mem = await MemoryStore(s).update(memory_id, **body.model_dump(exclude_unset=True))
    await audit.record(s, actor="user", action="memory.update", target=f"memory:{memory_id}", risk=2, outcome="success")
    return mem


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: int, s: AsyncSession = Depends(db_session)) -> None:
    await MemoryStore(s).delete(memory_id)
    await audit.record(s, actor="user", action="memory.delete", target=f"memory:{memory_id}", risk=2, outcome="success")


@router.delete("", status_code=200)
async def delete_all_memories(confirm: str = Query(default=""), s: AsyncSession = Depends(db_session)) -> dict:
    # Destructive (category 4): needs an explicit confirmation token in the request.
    if confirm != "DELETE_ALL":
        raise ValidationFailed("Deleting all memories requires confirm=DELETE_ALL")
    n = await MemoryStore(s).delete_all()
    await audit.record(s, actor="user", action="memory.delete_all", risk=4, outcome="success", detail=f"{n} items")
    return {"deleted": n}
