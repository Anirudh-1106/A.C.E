"""Agent control: pending approvals, tool permissions, pause, emergency stop and
the live event WebSocket."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Services, db_session, services
from app.core.errors import NotFoundError
from app.security import audit
from app.tools.base import RISK_LABELS

router = APIRouter(tags=["control"])


class Decision(BaseModel):
    approve: bool


class ToolToggle(BaseModel):
    enabled: bool


class PauseBody(BaseModel):
    paused: bool


@router.get("/actions/pending")
async def pending_actions(svc: Services = Depends(services)) -> list[dict]:
    return svc.approvals.pending()


@router.post("/actions/{action_id}")
async def decide_action(action_id: str, body: Decision, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    if not svc.approvals.decide(action_id, body.approve):
        raise NotFoundError("No pending action with that id (it may have expired)")
    await audit.record(s, actor="user", action="action.approve" if body.approve else "action.deny", target=action_id, outcome="success")
    return {"id": action_id, "approved": body.approve}


@router.get("/tools")
async def list_tools(svc: Services = Depends(services)) -> list[dict]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "risk": t.risk,
            "risk_label": RISK_LABELS[t.risk],
            "always_confirm": t.always_confirm,
            "enabled": svc.permissions.is_enabled(t.name),
        }
        for t in svc.tools.all()
    ]


@router.put("/tools/{name}")
async def toggle_tool(name: str, body: ToolToggle, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    if svc.tools.get(name) is None:
        raise NotFoundError(f"Unknown tool '{name}'")
    await svc.permissions.set_enabled(name, body.enabled)
    await audit.record(s, actor="user", action="permission.grant" if body.enabled else "permission.revoke", target=f"tool:{name}", outcome="success")
    return {"name": name, "enabled": body.enabled}


@router.get("/control")
async def control_state(svc: Services = Depends(services)) -> dict:
    return {
        "paused": svc.permissions.paused,
        "active_runs": len(svc.orchestrator.runs),
        "pending_actions": len(svc.approvals.pending()),
        "tools_enabled": svc.settings.tools_enabled,
    }


@router.post("/control/pause")
async def pause(body: PauseBody, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    await svc.permissions.set_paused(body.paused)
    if body.paused:
        svc.approvals.deny_all()
    await audit.record(s, actor="user", action="automation.pause" if body.paused else "automation.resume", risk=1, outcome="success")
    return {"paused": body.paused}


@router.post("/control/stop")
async def emergency_stop(svc: Services = Depends(services), s: AsyncSession = Depends(db_session)) -> dict:
    """Emergency stop: cancel every in-flight generation and deny all pending actions."""
    denied = svc.approvals.deny_all(emergency=True)
    cancelled = svc.orchestrator.cancel_all()
    svc.events.publish("control.stopped", cancelled=cancelled, denied=denied)
    await audit.record(s, actor="user", action="emergency_stop", risk=1, outcome="success", detail=f"runs={cancelled} denied={denied}")
    return {"cancelled_runs": cancelled, "denied_actions": denied}


@router.post("/ws-ticket")
async def ws_ticket(svc: Services = Depends(services)) -> dict:
    return {"ticket": svc.tickets.issue(), "expires_in": int(svc.tickets.ttl_s)}


@router.websocket("/ws")
async def events_ws(ws: WebSocket) -> None:
    svc: Services = ws.app.state.services
    if not svc.tickets.redeem(ws.query_params.get("ticket")):
        await ws.close(code=4401)
        return
    await ws.accept()
    q = svc.events.subscribe()
    await ws.send_json({"type": "hello", "paused": svc.permissions.paused, "pending": svc.approvals.pending()})

    async def pump() -> None:
        while True:
            await ws.send_json(await q.get())

    sender = asyncio.create_task(pump())
    try:
        while True:  # client pings keep the socket alive; content is ignored
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sender
        svc.events.unsubscribe(q)
