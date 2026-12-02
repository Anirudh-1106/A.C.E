"""Chat streaming and conversation history."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Services, db_session, services
from app.api.schemas import ChatRequest, ConversationDetail, ConversationOut, ConversationRename, MessageOut
from app.core.errors import ValidationFailed
from app.memory.store import ConversationStore
from app.security import audit

router = APIRouter(tags=["chat"])


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)
) -> StreamingResponse:
    """Stream the reply as NDJSON events: memory_saved? -> start -> delta* -> done|error.
    Aborting the HTTP request cancels generation, and partial text is saved as 'interrupted'."""
    if len(body.message) > svc.settings.max_message_chars:
        raise ValidationFailed(f"Message too long (max {svc.settings.max_message_chars} characters)")
    if body.conversation_id is not None:
        await ConversationStore(s).get(body.conversation_id)  # 404 before streaming starts

    async def gen() -> AsyncIterator[bytes]:
        async for ev in svc.orchestrator.stream_reply(body.message, body.conversation_id):
            yield (json.dumps(ev.as_dict(), ensure_ascii=False) + "\n").encode()

    return StreamingResponse(
        gen(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(limit: int = 50, offset: int = 0, s: AsyncSession = Depends(db_session)):
    return await ConversationStore(s).list(limit=min(max(limit, 1), 200), offset=max(offset, 0))


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: int, s: AsyncSession = Depends(db_session)):
    store = ConversationStore(s)
    conv = await store.get(conversation_id)
    msgs = await store.messages(conversation_id)
    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[MessageOut.model_validate(m) for m in msgs],
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(conversation_id: int, body: ConversationRename, s: AsyncSession = Depends(db_session)):
    return await ConversationStore(s).rename(conversation_id, body.title)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: int, s: AsyncSession = Depends(db_session)) -> None:
    await ConversationStore(s).delete(conversation_id)
    await audit.record(
        s, actor="user", action="conversation.delete", target=f"conversation:{conversation_id}", risk=2, outcome="success"
    )
