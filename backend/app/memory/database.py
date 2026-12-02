"""Async SQLAlchemy engine/session setup and versioned schema migrations."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.logging import get_logger
from app.memory.models import Base

log = get_logger("db")

# Ordered migrations: (version, [SQL statements]). ORM tables are created by
# metadata.create_all. Migrations cover raw SQL (FTS indexes, triggers) and
# changes to existing tables. Never edit a released migration; append a new one.
MIGRATIONS: list[tuple[int, list[str]]] = [
    (
        1,
        [
            """CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                content, content='memories', content_rowid='id', tokenize='porter unicode61')""",
            """CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content); END""",
            """CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content); END""",
            """CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF content ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
                INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content); END""",
        ],
    ),
    (
        2,
        [
            # Full-text index over conversation messages (for search_conversations).
            """CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                content, content='messages', content_rowid='id', tokenize='porter unicode61')""",
            """CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
                INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content); END""",
            """CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
                INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.id, old.content); END""",
            """CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE OF content ON messages BEGIN
                INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.id, old.content);
                INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content); END""",
            "INSERT INTO messages_fts(messages_fts) VALUES ('rebuild')",
        ],
    ),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


async def _current_version(conn: AsyncConnection) -> int:
    await conn.execute(text("CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"))
    row = (await conn.execute(text("SELECT value FROM schema_meta WHERE key='version'"))).first()
    return int(row[0]) if row else 0


class Database:
    def __init__(self, db_path: Path | str):
        url = "sqlite+aiosqlite:///:memory:" if str(db_path) == ":memory:" else f"sqlite+aiosqlite:///{Path(db_path).as_posix()}"
        self.engine: AsyncEngine = create_async_engine(url, future=True)

        @event.listens_for(self.engine.sync_engine, "connect")
        def _pragmas(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            current = await _current_version(conn)
            for version, statements in MIGRATIONS:
                if version <= current:
                    continue
                for stmt in statements:
                    await conn.execute(text(stmt))
                await conn.execute(
                    text("INSERT INTO schema_meta(key, value) VALUES ('version', :v) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value"),
                    {"v": str(version)},
                )
                log.info("applied migration", extra={"ctx": {"version": version}})

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as s:
            yield s

    async def close(self) -> None:
        await self.engine.dispose()
