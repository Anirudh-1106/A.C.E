"""Live Phase 3 tests on the real machine: Notepad, internet, Playwright, real model.
Marked integration. Each test skips when its dependency (network, Ollama) is missing."""

import asyncio
import time
from pathlib import Path

import httpx
import pytest

from app.system import desktop
from app.system.browser import BrowserController
from app.system.files import FileService
from app.system.web import WebClient

pytestmark = pytest.mark.integration


def _online() -> bool:
    try:
        httpx.get("https://example.com", timeout=5)
        return True
    except httpx.HTTPError:
        return False


async def test_notepad_launch_focus_close():
    idx = desktop.AppIndex()
    entry, _ = idx.find("notepad")
    assert entry is not None
    before = {w.hwnd for w in desktop.list_windows()}
    desktop.launch(entry)
    new = []
    for _ in range(40):
        await asyncio.sleep(0.25)
        new = [w for w in desktop.list_windows() if w.hwnd not in before and "notepad" in w.title.lower()]
        if new:
            break
    assert new, "Notepad window did not appear"
    w = new[0]
    try:
        assert desktop.wait_responsive(w, 30), "Notepad never became responsive"
        assert desktop.focus_window(w)
        assert desktop.close_window(w, timeout_s=45)  # untouched document closes without a save prompt
        assert w.hwnd not in {x.hwnd for x in desktop.list_windows()}
    finally:
        for x in new:  # never leave test windows behind on the user's desktop
            if desktop.user32.IsWindow(x.hwnd):
                desktop.wait_responsive(x, 20)
                desktop.close_window(x, timeout_s=45)


def test_app_index_has_real_apps_and_no_shells():
    idx = desktop.AppIndex()
    names = [n.lower() for n in idx.names()]
    assert "notepad" in names and len(names) > 10
    assert not any(n in ("powershell", "windows powershell", "command prompt", "terminal") for n in names)


@pytest.mark.skipif(not _online(), reason="offline")
async def test_real_web_fetch_and_search():
    wc = WebClient()
    page = await wc.fetch("https://example.com")
    assert "Example Domain" in page.title and "documentation examples" in page.text.lower()
    try:
        results = await wc.search("Python programming language")
    except Exception as e:  # rate limiting is reported, never bypassed
        pytest.skip(f"search provider unavailable: {e}")
    assert results and any("python" in r.url.lower() for r in results)
    await wc.aclose()


@pytest.mark.skipif(not _online(), reason="offline")
async def test_real_browser_open_read_click():
    b = BrowserController(headless=True)
    try:
        s = await b.open("https://example.com")
        assert s.title == "Example Domain"
        link = next(e for e in s.elements if e["tag"] == "a")
        s2 = await b.click(link["ref"])
        assert s2.url != s.url
    finally:
        await asyncio.to_thread(b.shutdown)


async def test_browser_refuses_local_network():
    b = BrowserController(headless=True)
    try:
        with pytest.raises(Exception, match="local network|Local network"):
            await b.open("http://127.0.0.1:8765/api/status")
    finally:
        await asyncio.to_thread(b.shutdown)


@pytest.fixture
async def live_agent(services, tmp_path):
    try:
        httpx.get("http://127.0.0.1:11434/api/tags", timeout=2).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("Ollama not running")
    from app.brain.providers.ollama import OllamaProvider

    p = OllamaProvider("http://127.0.0.1:11434", "qwen2.5:3b")
    services.providers._providers["ollama"] = p
    services.providers.active_name = "ollama"
    root = tmp_path / "Downloads"
    root.mkdir()
    for n in ("holiday.jpg", "invoice.pdf", "song.mp3", "notes.txt"):
        (root / n).write_bytes(b"x")
    fs = FileService(services.db.sessionmaker, protected=[services.settings.data_dir], blocked=[])
    await fs.grant(str(root))
    services.files = fs
    services.orchestrator.files = fs
    return services, root


async def test_real_model_lists_folder(live_agent):
    svc, root = live_agent
    evs = [e.as_dict() async for e in svc.orchestrator.stream_reply(f"What files are in my folder {root}?")]
    calls = [e["tool"] for e in evs if e["type"] == "tool_call"]
    assert calls and calls[0] in ("list_folder", "search_files", "list_granted_folders")
    reply = "".join(e["text"] for e in evs if e["type"] == "delta").lower()
    assert "invoice" in reply


async def test_real_model_organizes_with_approval(live_agent):
    svc, root = live_agent
    approvals = []

    async def run():
        out = []
        async for e in svc.orchestrator.stream_reply(f"Organise the folder {root} by file type now, apply it."):
            d = e.as_dict()
            out.append(d)
            if d["type"] == "approval_required":
                approvals.append(d["action"])
                svc.approvals.decide(d["action"]["id"], True)
        return out

    t0 = time.time()
    evs = await run()
    calls = [(e["tool"], e["args"]) for e in evs if e["type"] == "tool_call"]
    assert any(t in ("organize_folder", "move_files") for t, _ in calls), calls
    if any(t == "organize_folder" and a.get("apply") for t, a in calls):
        assert approvals, "applying an organisation must ask for approval"
        assert (root / "Documents" / "invoice.pdf").exists()
    assert time.time() - t0 < 120


_ = Path
