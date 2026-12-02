import json

import httpx

from app.core.errors import ProviderUnavailable
from app.memory.store import ConversationStore

from .conftest import FakeProvider


async def _stream(client: httpx.AsyncClient, message: str, conversation_id: int | None = None) -> list[dict]:
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    r = await client.post("/api/chat/stream", json=body)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line.strip()]


async def test_chat_streams_and_persists(client: httpx.AsyncClient, fake: FakeProvider):
    events = await _stream(client, "Hello ACE")
    types = [e["type"] for e in events]
    assert types[0] == "start" and types[-1] == "done"
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "Hello, I am ACE."
    conv_id = events[0]["conversation_id"]

    r = await client.get(f"/api/conversations/{conv_id}")
    msgs = r.json()["messages"]
    assert [(m["role"], m["content"], m["status"]) for m in msgs] == [
        ("user", "Hello ACE", "complete"),
        ("assistant", "Hello, I am ACE.", "complete"),
    ]
    assert r.json()["title"] == "Hello ACE"


async def test_history_is_sent_to_model(client: httpx.AsyncClient, fake: FakeProvider):
    first = await _stream(client, "My name is Tony")
    conv_id = first[0]["conversation_id"]
    await _stream(client, "What is my name?", conv_id)
    sent = fake.calls[-1]
    assert sent[0].role == "system"
    assert [m.content for m in sent[1:]] == ["My name is Tony", "Hello, I am ACE.", "What is my name?"]


async def test_unknown_conversation_404(client: httpx.AsyncClient):
    r = await client.post("/api/chat/stream", json={"message": "hi", "conversation_id": 9999})
    assert r.status_code == 404


async def test_message_length_limit(client: httpx.AsyncClient, settings):
    r = await client.post("/api/chat/stream", json={"message": "x" * (settings.max_message_chars + 1)})
    assert r.status_code == 422


async def test_explicit_memory_command_saved_and_recalled(client: httpx.AsyncClient, fake: FakeProvider):
    events = await _stream(client, "Remember that my favourite language is Rust.")
    saved = [e for e in events if e["type"] == "memory_saved"]
    assert saved and saved[0]["memory"]["content"] == "my favourite language is Rust"
    assert "memory was saved and verified" in fake.calls[-1][0].content

    mems = (await client.get("/api/memories")).json()
    assert len(mems) == 1 and mems[0]["source"] == "chat_explicit"

    # New conversation: recall should inject the memory into the system prompt.
    events = await _stream(client, "Which language should I use for my project? I like Rust")
    assert events[0]["recalled_memory_ids"] == [mems[0]["id"]]
    assert "my favourite language is Rust" in fake.calls[-1][0].content


async def test_questions_are_not_memory_commands(client: httpx.AsyncClient):
    events = await _stream(client, "Do you remember what I said?")
    assert not [e for e in events if e["type"] == "memory_saved"]


async def test_provider_failure_reported_honestly(client: httpx.AsyncClient, services):
    failing = FakeProvider(chunks=[], error=ProviderUnavailable("Cannot reach Ollama"))
    failing.name = "failing"
    services.providers.register(failing)
    services.providers.active_name = "failing"
    events = await _stream(client, "hi")
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "provider_unavailable"
    async with services.db.sessionmaker() as s:
        msgs = await ConversationStore(s).messages(events[0]["conversation_id"])
    assert msgs[-1].role == "assistant" and msgs[-1].status == "error"


async def test_cancellation_persists_partial_reply(services, fake: FakeProvider):
    fake.chunks = ["one ", "two ", "three ", "four"]
    gen = services.orchestrator.stream_reply("count")
    got = []
    async for ev in gen:
        got.append(ev)
        if ev.type == "delta" and ev.data["text"] == "two ":
            break
    await gen.aclose()  # what happens when the HTTP client aborts
    conv_id = got[0].data["conversation_id"]
    async with services.db.sessionmaker() as s:
        msgs = await ConversationStore(s).messages(conv_id)
    assert msgs[-1].content == "one two" and msgs[-1].status == "interrupted"


async def test_conversation_rename_and_delete(client: httpx.AsyncClient):
    events = await _stream(client, "hello")
    cid = events[0]["conversation_id"]
    r = await client.patch(f"/api/conversations/{cid}", json={"title": "Greeting"})
    assert r.json()["title"] == "Greeting"
    assert (await client.delete(f"/api/conversations/{cid}")).status_code == 204
    assert (await client.get(f"/api/conversations/{cid}")).status_code == 404
    audit = (await client.get("/api/audit")).json()
    assert audit[0]["action"] == "conversation.delete"
