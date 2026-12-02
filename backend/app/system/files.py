"""Scoped file operations with an undo journal.

Rules:
* Every path is resolved and checked against granted folders (system/paths.py).
* Nothing is ever overwritten: an existing destination fails the operation.
* Multi-file moves are validated up front. If one fails midway, the moves
  already done are rolled back, so the folder is never left half-organised.
* Deletion sends to the Windows Recycle Bin (recoverable). There is no permanent delete.
* Every change is journaled in ``file_ops`` under a batch id. ``undo(batch)``
  reverses moves, copies, created folders and created files.
"""

from __future__ import annotations

import os
import secrets
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anyio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import NotFoundError, ValidationFailed
from app.memory.models import FileOp, GrantedFolder
from app.system.paths import ScopeError, resolve_in_scope, validate_grant

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "$recycle.bin", "system volume information"}
CATEGORIES: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".tif", ".tiff", ".ico"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".epub"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Installers": {".exe", ".msi", ".msix", ".appx"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"},
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv"},
    "Code": {".py", ".js", ".ts", ".tsx", ".html", ".css", ".json", ".ipynb", ".c", ".cpp", ".h", ".java", ".rs", ".go", ".sql"},
}
TEXT_MAX_BYTES = 200_000


def category_for(name: str) -> str:
    ext = Path(name).suffix.lower()
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "Other"


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return f"{n:.1f} TB"


@dataclass
class Entry:
    name: str
    path: str
    kind: str  # file | folder
    size: int
    modified: str

    def line(self) -> str:
        return f"{'[DIR] ' if self.kind == 'folder' else ''}{self.name}" + (f"  ({_fmt_size(self.size)})" if self.kind == "file" else "")


class FileService:
    def __init__(self, sessionmaker: async_sessionmaker, protected: list[Path], blocked: list[Path] | None = None):
        self.sessionmaker = sessionmaker
        self.protected = [p.resolve() for p in protected]
        self.blocked = blocked  # None = system defaults (tests inject [])
        self._roots: list[tuple[Path, bool]] = []

    # ------------------------------------------------------------ grants
    async def load(self) -> None:
        async with self.sessionmaker() as s:
            rows = (await s.execute(select(GrantedFolder).order_by(GrantedFolder.id))).scalars()
            self._roots = [(Path(r.path), r.writable) for r in rows]

    async def grants(self) -> list[dict]:
        async with self.sessionmaker() as s:
            rows = (await s.execute(select(GrantedFolder).order_by(GrantedFolder.id))).scalars()
            return [{"id": r.id, "path": r.path, "writable": r.writable, "exists": Path(r.path).is_dir()} for r in rows]

    async def grant(self, path: str, writable: bool = True) -> dict:
        p = validate_grant(path, self.protected, self.blocked)
        async with self.sessionmaker() as s:
            existing = (await s.execute(select(GrantedFolder).where(GrantedFolder.path == str(p)))).scalar_one_or_none()
            if existing:
                existing.writable = writable
                row = existing
            else:
                row = GrantedFolder(path=str(p), writable=writable)
                s.add(row)
            await s.commit()
            out = {"id": row.id, "path": row.path, "writable": row.writable, "exists": True}
        await self.load()
        return out

    async def revoke(self, grant_id: int) -> None:
        async with self.sessionmaker() as s:
            row = await s.get(GrantedFolder, grant_id)
            if row is None:
                raise NotFoundError("Grant not found")
            await s.delete(row)
            await s.commit()
        await self.load()

    @property
    def roots(self) -> list[Path]:
        return [r for r, _ in self._roots]

    def resolve(self, path: str, *, must_exist: bool = False, write: bool = False) -> Path:
        p = resolve_in_scope(path, self.roots, self.protected, must_exist=must_exist)
        if write:
            root = next((r for r, _ in self._roots if p == r or p.is_relative_to(r)), None)
            if root is None or not dict(self._roots)[root]:
                raise ScopeError(f"'{root}' is granted read-only")
            if p in self.roots:
                raise ScopeError("A granted folder itself cannot be moved, renamed or deleted")
        return p

    # ------------------------------------------------------------ read-only
    async def list_dir(self, path: str, limit: int = 200) -> tuple[Path, list[Entry], int]:
        d = self.resolve(path, must_exist=True)
        if not d.is_dir():
            raise ValidationFailed(f"Not a folder: {d}")

        def _run():
            items = []
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat()
                    except OSError:
                        continue
                    items.append(Entry(e.name, e.path, "folder" if e.is_dir() else "file", st.st_size,
                                       datetime.fromtimestamp(st.st_mtime, UTC).isoformat(timespec="seconds")))
            items.sort(key=lambda x: (x.kind != "folder", x.name.lower()))
            return items

        items = await anyio.to_thread.run_sync(_run)
        return d, items[:limit], len(items)

    async def search(self, query: str, root: str | None = None, ext: str | None = None, limit: int = 40) -> list[Entry]:
        bases = [self.resolve(root, must_exist=True)] if root else self.roots
        if not bases:
            raise ScopeError("No folders are granted to ACE yet. Grant one in System → Files.")
        q = query.lower().strip()
        ext = (ext or "").lower().strip()
        if ext and not ext.startswith("."):
            ext = "." + ext

        def _run():
            found: list[Entry] = []
            deadline = time.monotonic() + 6.0
            scanned = 0
            for base in bases:
                stack = [base]
                while stack and len(found) < limit and scanned < 50_000 and time.monotonic() < deadline:
                    cur = stack.pop()
                    try:
                        with os.scandir(cur) as it:
                            for e in it:
                                scanned += 1
                                if e.is_dir(follow_symlinks=False):
                                    if e.name.lower() not in SKIP_DIRS and not e.name.startswith("."):
                                        stack.append(Path(e.path))
                                    continue
                                name = e.name.lower()
                                if (not q or q in name) and (not ext or name.endswith(ext)):
                                    st = e.stat()
                                    found.append(Entry(e.name, e.path, "file", st.st_size,
                                                       datetime.fromtimestamp(st.st_mtime, UTC).isoformat(timespec="seconds")))
                                    if len(found) >= limit:
                                        break
                    except OSError:
                        continue
            return found

        return await anyio.to_thread.run_sync(_run)

    async def read_text(self, path: str) -> tuple[Path, str, bool]:
        p = self.resolve(path, must_exist=True)
        if not p.is_file():
            raise ValidationFailed(f"Not a file: {p}")

        def _run():
            with open(p, "rb") as f:
                data = f.read(TEXT_MAX_BYTES + 1)
            if b"\x00" in data[:8000]:
                raise ValidationFailed("This looks like a binary file; only text files can be read")
            return data[:TEXT_MAX_BYTES].decode("utf-8", errors="replace"), len(data) > TEXT_MAX_BYTES

        text, truncated = await anyio.to_thread.run_sync(_run)
        return p, text, truncated

    # ------------------------------------------------------------ journal
    async def _journal(self, batch: str, ops: list[tuple[str, str | None, str | None]]) -> None:
        async with self.sessionmaker() as s:
            for op, src, dst in ops:
                s.add(FileOp(batch=batch, op=op, src=src, dst=dst))
            await s.commit()

    # ------------------------------------------------------------ changes
    async def mkdir(self, path: str) -> tuple[str, Path]:
        p = self.resolve(path, write=True)
        if p.exists():
            raise ValidationFailed(f"Already exists: {p}")
        if not p.parent.is_dir():
            raise ValidationFailed(f"Parent folder does not exist: {p.parent}")
        await anyio.to_thread.run_sync(p.mkdir)
        batch = secrets.token_hex(6)
        await self._journal(batch, [("mkdir", None, str(p))])
        return batch, p

    async def move(self, pairs: list[tuple[str, str]], *, create_dirs: bool = True) -> tuple[str, list[tuple[Path, Path]]]:
        if not pairs:
            raise ValidationFailed("Nothing to move")
        plan: list[tuple[Path, Path]] = []
        targets: set[Path] = set()
        for src_s, dst_s in pairs:
            src = self.resolve(src_s, must_exist=True, write=True)
            dst = self.resolve(dst_s, write=True)
            if dst.is_dir():  # moving into an existing folder
                dst = dst / src.name
            if dst.exists() or dst in targets:
                raise ValidationFailed(f"Destination already exists (nothing is overwritten): {dst}")
            if src.is_dir() and (dst == src or dst.is_relative_to(src)):
                raise ValidationFailed(f"Cannot move a folder into itself: {src}")
            targets.add(dst)
            plan.append((src, dst))

        done: list[tuple[Path, Path]] = []
        created: list[Path] = []

        def _run():
            try:
                for src, dst in plan:
                    if not dst.parent.exists():
                        if not create_dirs:
                            raise ValidationFailed(f"Folder does not exist: {dst.parent}")
                        dst.parent.mkdir(parents=True)
                        created.append(dst.parent)
                    shutil.move(str(src), str(dst))
                    done.append((src, dst))
            except Exception:
                for s_, d_ in reversed(done):  # roll back
                    try:
                        shutil.move(str(d_), str(s_))
                    except OSError:
                        pass
                for c in reversed(created):
                    try:
                        c.rmdir()
                    except OSError:
                        pass
                raise

        await anyio.to_thread.run_sync(_run)
        batch = secrets.token_hex(6)
        await self._journal(batch, [("mkdir", None, str(c)) for c in created] + [("move", str(s), str(d)) for s, d in done])
        return batch, done

    async def copy(self, src_s: str, dst_s: str) -> tuple[str, Path]:
        src = self.resolve(src_s, must_exist=True)
        if not src.is_file():
            raise ValidationFailed("Only files can be copied")
        dst = self.resolve(dst_s, write=True)
        if dst.is_dir():
            dst = dst / src.name
        if dst.exists():
            raise ValidationFailed(f"Destination already exists (nothing is overwritten): {dst}")
        await anyio.to_thread.run_sync(shutil.copy2, str(src), str(dst))
        batch = secrets.token_hex(6)
        await self._journal(batch, [("copy", str(src), str(dst))])
        return batch, dst

    async def write_text(self, path: str, content: str) -> tuple[str, Path]:
        p = self.resolve(path, write=True)
        if p.exists():
            raise ValidationFailed(f"File already exists (nothing is overwritten): {p}")
        if not p.parent.is_dir():
            raise ValidationFailed(f"Folder does not exist: {p.parent}")
        if len(content.encode()) > TEXT_MAX_BYTES:
            raise ValidationFailed("Content too large")
        await anyio.to_thread.run_sync(lambda: p.write_text(content, encoding="utf-8"))
        batch = secrets.token_hex(6)
        await self._journal(batch, [("write", None, str(p))])
        return batch, p

    async def trash(self, paths: list[str]) -> tuple[str, list[Path]]:
        from send2trash import send2trash

        targets = [self.resolve(x, must_exist=True, write=True) for x in paths]

        def _run():
            for t in targets:
                send2trash(str(t))

        await anyio.to_thread.run_sync(_run)
        batch = secrets.token_hex(6)
        await self._journal(batch, [("trash", str(t), None) for t in targets])
        return batch, targets

    # ------------------------------------------------------------ undo / history
    async def history(self, limit: int = 30) -> list[dict]:
        async with self.sessionmaker() as s:
            rows = list((await s.execute(select(FileOp).order_by(FileOp.id.desc()).limit(500))).scalars())
        batches: dict[str, dict] = {}
        for r in rows:
            b = batches.setdefault(r.batch, {"batch": r.batch, "at": r.created_at.isoformat(timespec="seconds"), "ops": [], "status": r.status})
            b["ops"].append({"op": r.op, "src": r.src, "dst": r.dst, "status": r.status})
            if r.status != "done":
                b["status"] = r.status
        out = list(batches.values())[:limit]
        for b in out:
            b["undoable"] = b["status"] == "done" and any(o["op"] != "trash" for o in b["ops"])
        return out

    async def last_batch(self) -> str | None:
        async with self.sessionmaker() as s:
            row = (
                await s.execute(select(FileOp).where(FileOp.status == "done", FileOp.op != "trash").order_by(FileOp.id.desc()).limit(1))
            ).scalar_one_or_none()
            return row.batch if row else None

    async def undo(self, batch: str) -> list[str]:
        from send2trash import send2trash

        async with self.sessionmaker() as s:
            ops = list((await s.execute(select(FileOp).where(FileOp.batch == batch).order_by(FileOp.id.desc()))).scalars())
            if not ops:
                raise NotFoundError("No such file operation")
            if any(o.status != "done" for o in ops):
                raise ValidationFailed("This operation was already undone")
            notes: list[str] = []

            def _run():
                for o in ops:  # reverse order
                    if o.op == "move" and o.src and o.dst:
                        if Path(o.src).exists():
                            raise ValidationFailed(f"Cannot undo: something now exists at {o.src}")
                        if not Path(o.dst).exists():
                            raise ValidationFailed(f"Cannot undo: {o.dst} no longer exists")
                        shutil.move(o.dst, o.src)
                        notes.append(f"moved back {Path(o.dst).name}")
                    elif o.op == "mkdir" and o.dst:
                        d = Path(o.dst)
                        if d.exists() and not any(d.iterdir()):
                            d.rmdir()
                            notes.append(f"removed empty folder {d.name}")
                    elif o.op in ("copy", "write") and o.dst:
                        if Path(o.dst).exists():
                            send2trash(o.dst)  # recoverable, never a hard delete
                            notes.append(f"moved {Path(o.dst).name} to Recycle Bin")
                    elif o.op == "trash":
                        notes.append(f"{Path(o.src or '').name}: restore it from the Recycle Bin")

            await anyio.to_thread.run_sync(_run)
            for o in ops:
                o.status = "undone"
            await s.commit()
        return list(notes)

    # ------------------------------------------------------------ planning
    async def organize_plan(self, path: str) -> tuple[Path, list[tuple[Path, Path]]]:
        d = self.resolve(path, must_exist=True)  # moves are re-checked for write access when applied
        if not d.is_dir():
            raise ValidationFailed(f"Not a folder: {d}")

        def _run():
            moves = []
            with os.scandir(d) as it:
                for e in it:
                    if e.is_file(follow_symlinks=False) and not e.name.startswith("."):
                        cat = category_for(e.name)
                        target = d / cat / e.name
                        if not target.exists():
                            moves.append((Path(e.path), target))
            return sorted(moves, key=lambda m: (m[1].parent.name, m[0].name.lower()))

        return d, await anyio.to_thread.run_sync(_run)
