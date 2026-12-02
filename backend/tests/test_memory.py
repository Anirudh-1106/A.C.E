from datetime import UTC, datetime, timedelta

import httpx

from app.memory.store import MemoryStore, fts_query


def test_fts_query_is_injection_safe():
    q = fts_query('python" OR content:* NEAR(a b) -- drop')
    assert q is not None
    # every term is individually quoted; no bare operators survive
    for part in q.split(" OR "):
        assert part.startswith('"') and part.endswith('"')
    assert fts_query("the and of") is None


async def test_memory_crud_and_export(client: httpx.AsyncClient):
    r = await client.post("/api/memories", json={"content": "I prefer dark mode", "category": "preference", "importance": 4})
    assert r.status_code == 201
    mid = r.json()["id"]

    r = await client.patch(f"/api/memories/{mid}", json={"content": "I prefer dark mode everywhere"})
    assert r.json()["content"] == "I prefer dark mode everywhere"

    r = await client.get("/api/memories", params={"category": "preference"})
    assert [m["id"] for m in r.json()] == [mid]

    r = await client.get("/api/memories/export")
    assert r.json()["format"] == "ace-memories/v1" and len(r.json()["memories"]) == 1
    assert "attachment" in r.headers["content-disposition"]

    assert (await client.delete(f"/api/memories/{mid}")).status_code == 204
    assert (await client.get("/api/memories")).json() == []


async def test_invalid_memory_rejected(client: httpx.AsyncClient):
    assert (await client.post("/api/memories", json={"content": ""})).status_code == 422
    assert (await client.post("/api/memories", json={"content": "x", "category": "hacker"})).status_code == 422
    assert (await client.post("/api/memories", json={"content": "x", "importance": 9})).status_code == 422


async def test_delete_all_requires_confirmation(client: httpx.AsyncClient):
    await client.post("/api/memories", json={"content": "a fact"})
    r = await client.delete("/api/memories")
    assert r.status_code == 422
    r = await client.delete("/api/memories", params={"confirm": "DELETE_ALL"})
    assert r.json() == {"deleted": 1}


async def test_recall_ranks_and_respects_expiry(services):
    async with services.db.sessionmaker() as s:
        store = MemoryStore(s)
        await store.create("My dog is called Bruno", category="personal")
        await store.create("I study electronics engineering", category="personal")
        await store.create("Old temporary note about dogs", expires_at=datetime.now(UTC) - timedelta(days=1))
        hits = await store.recall("what is my dog's name?", 5)
        assert [m.content for m in hits] == ["My dog is called Bruno"]
        assert await store.purge_expired() == 1


async def test_memory_survives_restart(settings, services):
    async with services.db.sessionmaker() as s:
        await MemoryStore(s).create("persist me")
    await services.db.close()

    from app.memory.database import Database

    db2 = Database(settings.db_path)
    await db2.init()
    async with db2.sessionmaker() as s:
        assert [m.content for m in await MemoryStore(s).list()] == ["persist me"]
        assert [m.content for m in await MemoryStore(s).recall("persist", 3)] == ["persist me"]
    await db2.close()
