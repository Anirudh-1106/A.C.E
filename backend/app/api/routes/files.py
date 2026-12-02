"""Folder grants and file-change history (user-controlled, audited)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Services, db_session, services
from app.security import audit

router = APIRouter(prefix="/files", tags=["files"])


class GrantIn(BaseModel):
    path: str = Field(min_length=3, max_length=1024)
    writable: bool = True


@router.get("/grants")
async def list_grants(svc: Services = Depends(services)) -> list[dict]:
    return await svc.files.grants()


@router.post("/grants", status_code=201)
async def add_grant(body: GrantIn, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    g = await svc.files.grant(body.path, body.writable)
    await audit.record(s, actor="user", action="permission.grant_folder", target=g["path"][:200], risk=2, outcome="success",
                       detail="read/write" if g["writable"] else "read-only")
    svc.events.publish("permissions.changed", tool="files", enabled=True)
    return g


@router.delete("/grants/{grant_id}", status_code=204)
async def remove_grant(grant_id: int, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> None:
    await svc.files.revoke(grant_id)
    await audit.record(s, actor="user", action="permission.revoke_folder", target=f"grant:{grant_id}", outcome="success")
    svc.events.publish("permissions.changed", tool="files", enabled=False)


@router.get("/history")
async def history(limit: int = 30, svc: Services = Depends(services)) -> list[dict]:
    return await svc.files.history(min(max(limit, 1), 100))


@router.post("/history/{batch}/undo")
async def undo(batch: str, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    notes = await svc.files.undo(batch)
    await audit.record(s, actor="user", action="files.undo", target=f"batch:{batch}", risk=2, outcome="success")
    return {"batch": batch, "notes": notes}


@router.get("/apps")
async def apps(svc: Services = Depends(services)) -> dict:
    """Applications ACE is able to launch (Start Menu, minus blocked categories)."""
    import anyio

    names = await anyio.to_thread.run_sync(svc.apps.names)
    return {"count": len(names), "apps": names}
