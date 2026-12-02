"""Phase 3 tools: files, applications, windows, keyboard, web and browser.

Risk policy (enforced by the permission manager, see SECURITY.md):
  read/search/list ................ 1  (file contents, web pages and browser text are UNTRUSTED)
  create folder / move / copy / new file / open app / open URL / undo ... 2
      (escalated to 3 = approval for large batches or folder organisation)
  delete (to Recycle Bin), close window, type text, press keys,
  browser click / type ............ 3  (always asks)
There is no permanent delete, no shell, no overwrite.
"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path

import anyio
from pydantic import BaseModel, Field

from app.core.errors import AceError
from app.system import desktop
from app.tools.base import READ_ONLY, REVERSIBLE, SENSITIVE, Tool, ToolResult
from app.tools.context import ToolContext

BULK_MOVE_LIMIT = 3  # more files than this in one call needs approval


def _fail(e: Exception) -> ToolResult:
    msg = e.message if isinstance(e, AceError) else str(e)
    return ToolResult.fail(msg)


# =========================================================================== files
class PathArg(BaseModel):
    path: str = Field(min_length=1, max_length=1024, description="Absolute path inside a granted folder, or relative to the first granted folder")


class NoArgs(BaseModel):
    pass


async def _granted(_a: NoArgs, ctx: ToolContext) -> ToolResult:
    grants = await ctx.files.grants()  # type: ignore[union-attr]
    if not grants:
        return ToolResult(ok=True, content="No folders are granted yet. The user can grant folders in System → Files.")
    lines = [f"- {g['path']} ({'read/write' if g['writable'] else 'read-only'})" for g in grants]
    return ToolResult(ok=True, content="Folders ACE may access:\n" + "\n".join(lines), data={"grants": grants})


list_granted = Tool("list_granted_folders", "List the folders the user has allowed ACE to access.", NoArgs, _granted,  # type: ignore[arg-type]
                    READ_ONLY, group="files", summarize=lambda _a: "List granted folders")


async def _list(a: PathArg, ctx: ToolContext) -> ToolResult:
    try:
        d, items, total = await ctx.files.list_dir(a.path)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    body = "\n".join(i.line() for i in items) or "(empty)"
    more = f"\n… and {total - len(items)} more" if total > len(items) else ""
    return ToolResult(ok=True, content=f"Contents of {d} ({total} items):\n{body}{more}",
                      data={"path": str(d), "count": total}, untrusted=True)


list_folder = Tool("list_folder", "List files and subfolders of a folder.", PathArg, _list, READ_ONLY,  # type: ignore[arg-type]
                   group="files", summarize=lambda a: f"List {a.path}")  # type: ignore[attr-defined]


class SearchFilesArgs(BaseModel):
    query: str = Field(default="", max_length=200, description="Part of the file name (case-insensitive)")
    folder: str | None = Field(default=None, description="Folder to search in (default: all granted folders)")
    extension: str | None = Field(default=None, max_length=12, description="e.g. 'pdf'")


async def _search(a: SearchFilesArgs, ctx: ToolContext) -> ToolResult:
    try:
        found = await ctx.files.search(a.query, a.folder, a.extension)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    if not found:
        return ToolResult(ok=True, content="No matching files found.")
    return ToolResult(ok=True, content="Matching files:\n" + "\n".join(f"- {f.path}" for f in found),
                      data={"count": len(found)}, untrusted=True)


search_files = Tool("search_files", "Find files by name and/or extension inside the granted folders.", SearchFilesArgs, _search,  # type: ignore[arg-type]
                    READ_ONLY, group="files",
                    summarize=lambda a: f"Search files for '{a.query}'" + (f" (*.{a.extension})" if a.extension else ""))  # type: ignore[attr-defined]


async def _read(a: PathArg, ctx: ToolContext) -> ToolResult:
    try:
        p, text, truncated = await ctx.files.read_text(a.path)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content=f"File {p}:\n{text}" + ("\n…[truncated]" if truncated else ""),
                      data={"path": str(p)}, untrusted=True)


read_text_file = Tool("read_text_file", "Read a text file (txt, md, csv, code…) inside the granted folders.", PathArg, _read,  # type: ignore[arg-type]
                      READ_ONLY, group="files", summarize=lambda a: f"Read {a.path}")  # type: ignore[attr-defined]


async def _mkdir(a: PathArg, ctx: ToolContext) -> ToolResult:
    try:
        batch, p = await ctx.files.mkdir(a.path)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    ok = p.is_dir()
    return ToolResult(ok=ok, content=f"Created folder {p} (verified)" if ok else f"Folder {p} was not created",
                      data={"batch": batch, "path": str(p)})


create_folder = Tool("create_folder", "Create a new folder inside a granted folder.", PathArg, _mkdir, REVERSIBLE,  # type: ignore[arg-type]
                     group="files", summarize=lambda a: f"Create folder {a.path}")  # type: ignore[attr-defined]


class Move(BaseModel):
    source: str = Field(min_length=1, max_length=1024)
    destination: str = Field(min_length=1, max_length=1024, description="New path, or an existing folder to move into")


class MoveArgs(BaseModel):
    moves: list[Move] = Field(min_length=1, max_length=500)


async def _move(a: MoveArgs, ctx: ToolContext) -> ToolResult:
    try:
        batch, done = await ctx.files.move([(m.source, m.destination) for m in a.moves])  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    verified = all(d.exists() and not s.exists() for s, d in done)
    lines = "\n".join(f"- {s.name} → {d}" for s, d in done[:20])
    return ToolResult(ok=verified, content=f"Moved {len(done)} item(s){' (verified)' if verified else ' - VERIFICATION FAILED'}:\n{lines}"
                      + "\nThis can be undone.", data={"batch": batch, "count": len(done)})


move_files = Tool(
    "move_files", "Move or rename files/folders inside granted folders. Never overwrites. Can be undone.", MoveArgs, _move,  # type: ignore[arg-type]
    REVERSIBLE, group="files",
    summarize=lambda a: (f"Move {a.moves[0].source} → {a.moves[0].destination}" if len(a.moves) == 1  # type: ignore[attr-defined]
                         else f"Move {len(a.moves)} items (e.g. {Path(a.moves[0].source).name} → {a.moves[0].destination})"),  # type: ignore[attr-defined]
    escalate=lambda a: SENSITIVE if len(a.moves) > BULK_MOVE_LIMIT else REVERSIBLE,  # type: ignore[attr-defined]
)


class CopyArgs(BaseModel):
    source: str = Field(min_length=1, max_length=1024)
    destination: str = Field(min_length=1, max_length=1024)


async def _copy(a: CopyArgs, ctx: ToolContext) -> ToolResult:
    try:
        batch, dst = await ctx.files.copy(a.source, a.destination)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=dst.exists(), content=f"Copied to {dst} (verified)", data={"batch": batch})


copy_file = Tool("copy_file", "Copy a file inside granted folders. Never overwrites.", CopyArgs, _copy, REVERSIBLE,  # type: ignore[arg-type]
                 group="files", summarize=lambda a: f"Copy {a.source} → {a.destination}")  # type: ignore[attr-defined]


class WriteArgs(BaseModel):
    path: str = Field(min_length=1, max_length=1024, description="New file path (must not exist)")
    content: str = Field(max_length=100_000)


async def _write(a: WriteArgs, ctx: ToolContext) -> ToolResult:
    try:
        batch, p = await ctx.files.write_text(a.path, a.content)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    ok = p.exists() and p.read_text(encoding="utf-8") == a.content
    return ToolResult(ok=ok, content=f"Created {p} ({len(a.content)} characters, verified)" if ok else "File write could not be verified",
                      data={"batch": batch})


write_text_file = Tool("create_text_file", "Create a NEW text file with the given content (never overwrites).", WriteArgs, _write,  # type: ignore[arg-type]
                       REVERSIBLE, group="files", summarize=lambda a: f"Create file {a.path} ({len(a.content)} chars)")  # type: ignore[attr-defined]


class DeleteArgs(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)


async def _delete(a: DeleteArgs, ctx: ToolContext) -> ToolResult:
    try:
        batch, done = await ctx.files.trash(a.paths)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    gone = all(not p.exists() for p in done)
    return ToolResult(ok=gone, content=f"Moved {len(done)} item(s) to the Recycle Bin"
                      + (" (verified)." if gone else " - some items still exist!") + " They can be restored from the Recycle Bin.",
                      data={"batch": batch})


delete_files = Tool("delete_files", "Move files/folders to the Recycle Bin (recoverable). Always asks the user.", DeleteArgs, _delete,  # type: ignore[arg-type]
                    SENSITIVE, group="files",
                    summarize=lambda a: f"Recycle {a.paths[0]}" if len(a.paths) == 1 else f"Recycle {len(a.paths)} items (e.g. {a.paths[0]})")  # type: ignore[attr-defined]


class OrganizeArgs(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    apply: bool = Field(default=False, description="false = only show the plan; true = perform it (asks the user)")


async def _organize(a: OrganizeArgs, ctx: ToolContext) -> ToolResult:
    try:
        d, plan = await ctx.files.organize_plan(a.path)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    if not plan:
        return ToolResult(ok=True, content=f"Nothing to organise in {d}: no loose files.")
    groups: dict[str, int] = {}
    for _s, dst in plan:
        groups[dst.parent.name] = groups.get(dst.parent.name, 0) + 1
    summary = ", ".join(f"{k}: {v}" for k, v in sorted(groups.items()))
    if not a.apply:
        return ToolResult(ok=True, content=f"Plan for {d}: move {len(plan)} files into subfolders ({summary}). "
                          "Nothing was changed. To perform it, call organize_folder with apply=true (the user will be asked).",
                          data={"plan": len(plan)})
    try:
        batch, done = await ctx.files.move([(str(s), str(t)) for s, t in plan])  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    verified = all(t.exists() for _s, t in done)
    return ToolResult(ok=verified, content=f"Organised {d}: moved {len(done)} files ({summary})"
                      + (" (verified). This can be undone." if verified else " - VERIFICATION FAILED"), data={"batch": batch})


organize_folder = Tool(
    "organize_folder", "Sort loose files in a folder into subfolders by type (Images, Documents, …). Plan first, then apply.",
    OrganizeArgs, _organize, READ_ONLY, group="files",  # type: ignore[arg-type]
    summarize=lambda a: f"{'Organise' if a.apply else 'Plan organising'} {a.path} by file type",  # type: ignore[attr-defined]
    escalate=lambda a: SENSITIVE if a.apply else READ_ONLY,  # type: ignore[attr-defined]
)


async def _undo(_a: NoArgs, ctx: ToolContext) -> ToolResult:
    batch = await ctx.files.last_batch()  # type: ignore[union-attr]
    if not batch:
        return ToolResult.fail("There is no file change to undo.")
    try:
        notes = await ctx.files.undo(batch)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content="Undone: " + ("; ".join(notes) or "nothing to reverse"), data={"batch": batch})


undo_file_change = Tool("undo_last_file_change", "Undo ACE's most recent file change (move/copy/new file/new folder).", NoArgs, _undo,  # type: ignore[arg-type]
                        REVERSIBLE, group="files", summarize=lambda _a: "Undo the last file change")


async def _open_folder(a: PathArg, ctx: ToolContext) -> ToolResult:
    try:
        p = ctx.files.resolve(a.path, must_exist=True)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    target = p if p.is_dir() else p.parent
    await anyio.to_thread.run_sync(lambda: os.startfile(str(target)))  # noqa: S606
    return ToolResult(ok=True, content=f"Opened {target} in File Explorer.")


open_folder = Tool("open_folder", "Show a granted folder (or a file's folder) in File Explorer.", PathArg, _open_folder,  # type: ignore[arg-type]
                   REVERSIBLE, group="files", summarize=lambda a: f"Open {a.path} in Explorer")  # type: ignore[attr-defined]


# =========================================================================== apps & windows
class AppArgs(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="Application name as in the Start Menu, e.g. 'Notepad', 'Spotify'")


async def _open_app(a: AppArgs, ctx: ToolContext) -> ToolResult:
    entry, suggestions = await anyio.to_thread.run_sync(ctx.apps.find, a.name)  # type: ignore[union-attr]
    if entry is None:
        if suggestions:
            return ToolResult.fail(f"'{a.name}' is ambiguous or not found. Did you mean: {', '.join(suggestions)}?")
        return ToolResult.fail(f"No launchable app named '{a.name}' (shells, installers and system tools are not allowed).")
    before = {w.hwnd for w in await anyio.to_thread.run_sync(desktop.list_windows)}
    try:
        await anyio.to_thread.run_sync(desktop.launch, entry)
    except OSError as e:
        return ToolResult.fail(f"Could not start {entry.name}: {e.strerror or e}")
    new_titles: list[str] = []
    for _ in range(16):  # verify: wait up to ~4s for a new window
        await anyio.sleep(0.25)
        now = await anyio.to_thread.run_sync(desktop.list_windows)
        new_titles = [w.title for w in now if w.hwnd not in before]
        if new_titles:
            break
    if new_titles:
        return ToolResult(ok=True, content=f"Started {entry.name} (window detected: '{new_titles[0]}').", data={"app": entry.name})
    return ToolResult(ok=True, content=f"Asked Windows to start {entry.name}; no new window appeared yet (it may still be loading or was already open).",
                      data={"app": entry.name})


open_application = Tool("open_application", "Start an installed application from the Start Menu.", AppArgs, _open_app,  # type: ignore[arg-type]
                        REVERSIBLE, group="apps", summarize=lambda a: f"Open {a.name}")  # type: ignore[attr-defined]


async def _list_windows(_a: NoArgs, _ctx: ToolContext) -> ToolResult:
    wins = await anyio.to_thread.run_sync(desktop.list_windows)
    return ToolResult(ok=True, content="Open windows:\n" + "\n".join(f"- {w.title}" for w in wins[:40]) if wins else "No open windows.",
                      untrusted=True)  # titles can contain page/document text


list_windows = Tool("list_windows", "List the titles of open application windows.", NoArgs, _list_windows,  # type: ignore[arg-type]
                    READ_ONLY, group="apps", summarize=lambda _a: "List open windows")


class WindowArgs(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Window title or a unique part of it")


async def _focus(a: WindowArgs, _ctx: ToolContext) -> ToolResult:
    w, options = await anyio.to_thread.run_sync(desktop.find_window, a.title)
    if w is None:
        return ToolResult.fail(f"No unique window matches '{a.title}'. Open windows: {', '.join(options)}")
    ok = await anyio.to_thread.run_sync(desktop.focus_window, w)
    return ToolResult(ok=ok, content=f"Brought '{w.title}' to the front." if ok else f"Windows did not allow focusing '{w.title}'.")


focus_window = Tool("focus_window", "Bring an open window to the front.", WindowArgs, _focus, REVERSIBLE,  # type: ignore[arg-type]
                    group="apps", summarize=lambda a: f"Focus window '{a.title}'")  # type: ignore[attr-defined]


async def _close(a: WindowArgs, _ctx: ToolContext) -> ToolResult:
    w, options = await anyio.to_thread.run_sync(desktop.find_window, a.title)
    if w is None:
        return ToolResult.fail(f"No unique window matches '{a.title}'. Open windows: {', '.join(options)}")
    if "a.c.e" in w.title.lower():
        return ToolResult.fail("ACE will not close its own window.")
    await anyio.to_thread.run_sync(desktop.wait_responsive, w, 10.0)
    closed = await anyio.to_thread.run_sync(desktop.close_window, w)
    return ToolResult(ok=closed, content=f"Closed '{w.title}' (verified)." if closed
                      else f"Asked '{w.title}' to close, but after 8 seconds it is still open (it may be asking to save, or still busy). Not confirmed closed.")


close_window = Tool("close_window", "Close an application window (like clicking X). Asks the user first.", WindowArgs, _close,  # type: ignore[arg-type]
                    SENSITIVE, group="apps", summarize=lambda a: f"Close window '{a.title}'")  # type: ignore[attr-defined]


class TypeArgs(BaseModel):
    window_title: str = Field(min_length=1, max_length=200, description="Window to type into (it is focused first)")
    text: str = Field(min_length=1, max_length=5000)


async def _type(a: TypeArgs, _ctx: ToolContext) -> ToolResult:
    w, options = await anyio.to_thread.run_sync(desktop.find_window, a.window_title)
    if w is None:
        return ToolResult.fail(f"No unique window matches '{a.window_title}'. Open windows: {', '.join(options)}")
    if "a.c.e" in w.title.lower():
        return ToolResult.fail("ACE will not type into its own window.")
    if not await anyio.to_thread.run_sync(desktop.wait_responsive, w, 10.0):
        return ToolResult.fail(f"'{w.title}' is not responding, so nothing was typed.")
    if not await anyio.to_thread.run_sync(desktop.focus_window, w):
        return ToolResult.fail(f"Could not focus '{w.title}', so nothing was typed.")
    await anyio.to_thread.run_sync(desktop.type_text, a.text)
    return ToolResult(ok=True, content=f"Typed {len(a.text)} characters into '{w.title}'.")


type_text = Tool("type_text", "Type text into a specific application window. Asks the user first.", TypeArgs, _type,  # type: ignore[arg-type]
                 SENSITIVE, group="keyboard",
                 summarize=lambda a: f"Type into '{a.window_title}': \"{a.text[:60]}{'…' if len(a.text) > 60 else ''}\"")  # type: ignore[attr-defined]


class KeysArgs(BaseModel):
    window_title: str = Field(min_length=1, max_length=200)
    keys: str = Field(min_length=1, max_length=40, description="Shortcut like 'ctrl+s' or 'enter'")


async def _keys(a: KeysArgs, _ctx: ToolContext) -> ToolResult:
    try:
        desktop.parse_combo(a.keys)
    except ValueError as e:
        return ToolResult.fail(str(e))
    w, options = await anyio.to_thread.run_sync(desktop.find_window, a.window_title)
    if w is None:
        return ToolResult.fail(f"No unique window matches '{a.window_title}'. Open windows: {', '.join(options)}")
    if "a.c.e" in w.title.lower():
        return ToolResult.fail("ACE will not send keys to its own window.")
    if not await anyio.to_thread.run_sync(desktop.wait_responsive, w, 10.0):
        return ToolResult.fail(f"'{w.title}' is not responding, so no keys were sent.")
    if not await anyio.to_thread.run_sync(desktop.focus_window, w):
        return ToolResult.fail(f"Could not focus '{w.title}', so no keys were sent.")
    await anyio.to_thread.run_sync(desktop.press_combo, a.keys)
    return ToolResult(ok=True, content=f"Pressed {a.keys} in '{w.title}'.")


press_keys = Tool("press_keys", "Press a keyboard shortcut in a specific window. Asks the user first.", KeysArgs, _keys,  # type: ignore[arg-type]
                  SENSITIVE, group="keyboard", summarize=lambda a: f"Press {a.keys} in '{a.window_title}'")  # type: ignore[attr-defined]


# =========================================================================== web
class SearchWebArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)


async def _web_search(a: SearchWebArgs, ctx: ToolContext) -> ToolResult:
    try:
        results = await ctx.web.search(a.query)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    if not results:
        return ToolResult(ok=True, content="The search returned no results.", untrusted=True)
    lines = [f"{i + 1}. {r.title}\n   {r.url}\n   {r.snippet}" for i, r in enumerate(results)]
    return ToolResult(ok=True, content="Web search results (cite the links you use):\n" + "\n".join(lines),
                      data={"results": [r.__dict__ for r in results]}, untrusted=True)


web_search = Tool("web_search", "Search the web (DuckDuckGo). Returns titles, links and snippets.", SearchWebArgs, _web_search,  # type: ignore[arg-type]
                  READ_ONLY, group="web", summarize=lambda a: f"Search the web for '{a.query}'")  # type: ignore[attr-defined]


class UrlArgs(BaseModel):
    url: str = Field(min_length=8, max_length=2000, description="Full http(s) URL")


async def _fetch(a: UrlArgs, ctx: ToolContext) -> ToolResult:
    try:
        page = await ctx.web.fetch(a.url)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content=f"Page: {page.title}\nURL: {page.url}\n\n{page.text}" + ("\n…[truncated]" if page.truncated else ""),
                      data={"url": page.url, "title": page.title}, untrusted=True)


read_webpage = Tool("read_webpage", "Read the main text of a web page.", UrlArgs, _fetch, READ_ONLY,  # type: ignore[arg-type]
                    group="web", summarize=lambda a: f"Read {a.url}")  # type: ignore[attr-defined]


async def _open_url(a: UrlArgs, _ctx: ToolContext) -> ToolResult:
    from app.system.web import check_url

    try:
        url = await check_url(a.url)
    except AceError as e:
        return _fail(e)
    ok = await anyio.to_thread.run_sync(webbrowser.open, url)
    return ToolResult(ok=bool(ok), content=f"Opened {url} in the default browser." if ok else "The default browser could not be opened.")


open_url = Tool("open_url", "Open a link in the user's default web browser.", UrlArgs, _open_url, REVERSIBLE,  # type: ignore[arg-type]
                group="web", summarize=lambda a: f"Open {a.url} in your browser")  # type: ignore[attr-defined]


# =========================================================================== browser automation
def _snap_text(s) -> str:
    els = "\n".join(
        f"[{e['ref']}] {e['tag']}{'(' + e['type'] + ')' if e['type'] else ''} \"{e['label']}\"" for e in s.elements
    )
    return f"Page: {s.title}\nURL: {s.url}\n\nInteractive elements:\n{els or '(none)'}\n\nText:\n{s.text[:3500]}"


async def _b_open(a: UrlArgs, ctx: ToolContext) -> ToolResult:
    try:
        s = await ctx.browser.open(a.url)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content=_snap_text(s), data={"url": s.url}, untrusted=True)


browser_open = Tool("browser_open", "Open a page in ACE's visible automation browser and read it (elements get refs like e3).",
                    UrlArgs, _b_open, REVERSIBLE, group="browser", summarize=lambda a: f"Open {a.url} in the automation browser")  # type: ignore[arg-type, attr-defined]


async def _b_read(_a: NoArgs, ctx: ToolContext) -> ToolResult:
    try:
        s = await ctx.browser.read()  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content=_snap_text(s), untrusted=True)


browser_read = Tool("browser_read", "Re-read the current page in the automation browser.", NoArgs, _b_read, READ_ONLY,  # type: ignore[arg-type]
                    group="browser", summarize=lambda _a: "Read the current browser page")


class RefArgs(BaseModel):
    ref: str = Field(pattern=r"^e\d{1,3}$", description="Element ref from browser_read, e.g. 'e3'")
    description: str = Field(default="", max_length=120, description="What the element is (shown to the user for approval)")


async def _b_click(a: RefArgs, ctx: ToolContext) -> ToolResult:
    try:
        s = await ctx.browser.click(a.ref)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content="Clicked. Now:\n" + _snap_text(s), untrusted=True)


browser_click = Tool("browser_click", "Click an element on the automation browser page. Asks the user first.", RefArgs, _b_click,  # type: ignore[arg-type]
                     SENSITIVE, group="browser", summarize=lambda a: f"Click {a.ref}" + (f" ({a.description})" if a.description else ""))  # type: ignore[attr-defined]


class BTypeArgs(BaseModel):
    ref: str = Field(pattern=r"^e\d{1,3}$")
    text: str = Field(max_length=2000)
    submit: bool = Field(default=False, description="Press Enter afterwards")
    description: str = Field(default="", max_length=120)


async def _b_type(a: BTypeArgs, ctx: ToolContext) -> ToolResult:
    try:
        s = await ctx.browser.type(a.ref, a.text, a.submit)  # type: ignore[union-attr]
    except AceError as e:
        return _fail(e)
    return ToolResult(ok=True, content="Typed. Now:\n" + _snap_text(s), untrusted=True)


browser_type = Tool("browser_type", "Type into a field on the automation browser page (never passwords). Asks the user first.",
                    BTypeArgs, _b_type, SENSITIVE, group="browser",  # type: ignore[arg-type]
                    summarize=lambda a: f"Type \"{a.text[:50]}\" into {a.ref}{' and submit' if a.submit else ''}"  # type: ignore[attr-defined]
                    + (f" ({a.description})" if a.description else ""))  # type: ignore[attr-defined]


async def _b_close(_a: NoArgs, ctx: ToolContext) -> ToolResult:
    await ctx.browser.close()  # type: ignore[union-attr]
    return ToolResult(ok=True, content="Closed the automation browser.")


browser_close = Tool("browser_close", "Close ACE's automation browser.", NoArgs, _b_close, READ_ONLY,  # type: ignore[arg-type]
                     group="browser", summarize=lambda _a: "Close the automation browser")


COMPUTER_TOOLS = [
    list_granted, list_folder, search_files, read_text_file, create_folder, move_files, copy_file, write_text_file,
    delete_files, organize_folder, undo_file_change, open_folder,
    open_application, list_windows, focus_window, close_window,
    type_text, press_keys,
    web_search, read_webpage, open_url,
    browser_open, browser_read, browser_click, browser_type, browser_close,
]
