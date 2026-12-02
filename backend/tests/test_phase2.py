"""Semantic memory, tools safety, wake word, events WebSocket, migrations."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.memory.database import SCHEMA_VERSION, Database
from app.memory.service import MemoryService
from app.tools.builtin.calculator import CalcError, safe_calculate
from app.voice.wake import match_wake

from .conftest import TOKEN, FakeEmbedder

# Starlette's TestClient sends Host: testserver for websockets; ACE only accepts loopback hosts.
WS_HOST = {"host": "127.0.0.1"}
NAMES = ["ace"]


# ------------------------------------------------------------------ semantic memory
@pytest.fixture
async def semantic(services):
    emb = FakeEmbedder()
    svc = MemoryService(services.db.sessionmaker, emb, services.events, min_similarity=0.6)
    return svc, emb


async def test_semantic_recall_finds_paraphrases(semantic):
    svc, _ = semantic
    await svc.create("My dog is called Bruno")
    await svc.create("I study electronics engineering")
    await svc.create("I prefer dark mode")
    hits = await svc.recall("what is my pet's name?", 3)  # no shared keyword with the memory
    assert [h.memory.content for h in hits] == ["My dog is called Bruno"]
    assert hits[0].similarity and hits[0].similarity > 0.9 and not hits[0].keyword
    assert await svc.recall("capital of France", 3) == []  # unrelated: nothing injected


async def test_semantic_falls_back_to_keywords_when_embedder_down(semantic):
    svc, emb = semantic
    await svc.create("My dog is called Bruno")
    emb.fail = True
    hits = await svc.recall("Bruno", 3)
    assert [h.memory.content for h in hits] == ["My dog is called Bruno"]
    assert svc.semantic_error == "fake embedder down"


async def test_backfill_and_reindex_on_update(semantic):
    svc, emb = semantic
    emb.fail = True
    m = await svc.create("My dog is called Bruno")  # stored, not indexed
    assert (await svc.index_stats())["indexed"] == 0
    emb.fail = False
    assert await svc.backfill() == 1
    assert (await svc.index_stats()) | {} == {**(await svc.index_stats()), "indexed": 1, "total": 1}
    await svc.update(m.id, content="I study at college")
    hits = await svc.recall("what am I studying", 3)
    assert hits and hits[0].memory.id == m.id


async def test_memory_events_published(semantic, services):
    svc, _ = semantic
    q = services.events.subscribe()
    m = await svc.create("fact")
    await svc.delete(m.id)
    got = [q.get_nowait()["action"] for _ in range(2)]
    assert got == ["create", "delete"]


# ------------------------------------------------------------------ calculator safety
@pytest.mark.parametrize(
    "expr,value",
    [("1234 * 5678 + 91", 7006743), ("2^10", 1024), ("sqrt(16) + abs(-2)", 6.0), ("(1+2)*3/4", 2.25), ("factorial(5)", 120)],
)
def test_calculator(expr, value):
    assert safe_calculate(expr) == value


@pytest.mark.parametrize(
    "expr",
    [
        "9**9**9",  # exponent DoS
        "__import__('os').system('calc')",
        "().__class__.__bases__",
        "open('x')",
        "factorial(100000)",
        "1/0",
        "x" * 300,
        "lambda: 1",
    ],
)
def test_calculator_rejects_dangerous_input(expr):
    with pytest.raises(CalcError):
        safe_calculate(expr)


# ------------------------------------------------------------------ wake word
@pytest.mark.parametrize(
    "text,command",
    [
        ("Ace", None),
        ("Ace.", None),
        ("Ace?", None),
        ("Hey ACE", None),
        ("Hey, Ace.", None),
        ("Hi Ace!", None),
        ("Hello Ace.", None),
        ("Okay ACE.", None),
        ("Hey there, Ace.", None),
        ("A.C.E.", None),
        ("Ace, what time is it?", "what time is it"),
        ("Hey ACE, what time is it?", "what time is it"),
        ("Um, hey ace open my notes", "open my notes"),
        ("Hello Ace, how are you?", "how are you"),
        # measured Whisper mishearings, accepted only after a greeting
        ("High ACE", None),
        ("Hi A's", None),
        ("Hey Ease.", None),
        ("Hiais, what's the weather like?", "what's the weather like"),
        ("A low ACE, how are you?", "how are you"),
        ("Hi Ace, What's The Time?", "What's The Time"),
    ],
)
def test_wake_detected(text, command):
    r = match_wake(text, NAMES)
    assert r.detected, text
    assert r.command == command


@pytest.mark.parametrize(
    "text",
    [
        "Hey, what's the case?", "Hey Jason, come here.", "I need some space", "They ace the test",
        "The ace of spades", "I'm going to ace this exam", "Hello, how are you?", "Hi there", "Okay",
        "That's an ace move", "", "Face it", "Base model",
        # greeting + common word: must NOT trigger
        "Hey, as I said", "Hi, race you there", "Hello, nice to meet you", "Hey, it's me", "Okay, yes", "Peace!",
        "Nice", "Yes?", "Ice cream please", "Ease up a bit",
    ],
)
def test_wake_rejects_near_misses(text):
    assert not match_wake(text, NAMES).detected, text


async def test_wake_endpoint_never_returns_transcript_without_detection(client, services, monkeypatch):
    from app.voice.wake import WakeResult

    async def fake_detect(_audio):
        return WakeResult(False, "private words")

    monkeypatch.setattr(services.wake, "detect", fake_detect)
    r = await client.post("/api/voice/wake", files={"audio": ("c.wav", b"RIFF" + b"\x00" * 600, "audio/wav")})
    assert r.json() == {"detected": False, "command": None}


# ------------------------------------------------------------------ events websocket
def test_ws_requires_ticket_and_streams_events(settings, services):
    app = create_app(settings, services)
    with TestClient(app, base_url="http://127.0.0.1") as tc:
        tc.headers["Authorization"] = f"Bearer {TOKEN}"
        with pytest.raises(Exception):
            with tc.websocket_connect("/api/ws", headers=WS_HOST) as ws:
                ws.receive_json()
        ticket = tc.post("/api/ws-ticket").json()["ticket"]
        with tc.websocket_connect(f"/api/ws?ticket={ticket}", headers=WS_HOST) as ws:
            assert ws.receive_json()["type"] == "hello"
            r = tc.post("/api/control/pause", json={"paused": True})
            assert r.json() == {"paused": True}
            ev = ws.receive_json()
            assert ev["type"] == "automation.paused" and ev["paused"] is True
        # a forged Host header is refused even with a valid ticket
        t2 = tc.post("/api/ws-ticket").json()["ticket"]
        with pytest.raises(Exception):
            with tc.websocket_connect(f"/api/ws?ticket={t2}", headers={"host": "evil.example"}) as ws:
                ws.receive_json()
        # tickets are single-use
        with pytest.raises(Exception):
            with tc.websocket_connect(f"/api/ws?ticket={ticket}", headers=WS_HOST) as ws:
                ws.receive_json()


async def test_tool_permission_api(client):
    tools = (await client.get("/api/tools")).json()
    names = {t["name"]: t for t in tools}
    assert names["forget_memory"]["risk_label"] == "sensitive" and names["save_memory"]["always_confirm"]
    r = await client.put("/api/tools/calculate", json={"enabled": False})
    assert r.json() == {"name": "calculate", "enabled": False}
    assert (await client.put("/api/tools/nope", json={"enabled": False})).status_code == 404
    audit = (await client.get("/api/audit")).json()
    assert audit[0]["action"] == "permission.revoke"


async def test_emergency_stop_endpoint(client):
    r = await client.post("/api/control/stop")
    assert r.json() == {"cancelled_runs": 0, "denied_actions": 0}


# ------------------------------------------------------------------ migrations
async def test_migrations_idempotent_and_upgrade_v1(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = Database(path)
    await db.init()
    await db.close()
    # simulate a Phase 1 database: version 1, no messages_fts
    con = sqlite3.connect(path)
    for trg in ("messages_ai", "messages_ad", "messages_au"):
        con.execute(f"DROP TRIGGER {trg}")
    con.execute("DROP TABLE messages_fts")
    con.execute("UPDATE schema_meta SET value='1' WHERE key='version'")
    con.execute("INSERT INTO conversations(id, title, created_at, updated_at) VALUES (1,'old','2026-01-01','2026-01-01')")
    con.execute("INSERT INTO messages(conversation_id, role, content, status, created_at) VALUES (1,'user','legacy quantum message','complete','2026-01-01')")
    con.commit()
    con.close()

    db = Database(path)
    await db.init()
    await db.init()  # idempotent
    from app.memory.store import ConversationStore

    async with db.sessionmaker() as s:
        rows = await ConversationStore(s).search("quantum")
    assert rows and rows[0]["conversation"] == "old"  # existing history was indexed
    con = sqlite3.connect(path)
    assert con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0] == str(SCHEMA_VERSION)
    con.close()
    await db.close()
