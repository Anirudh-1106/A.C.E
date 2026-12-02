"""Visible, user-watchable browser automation with Playwright (Chromium).

* Runs Playwright's sync API in one dedicated thread (all calls are marshalled
  there), which avoids event-loop conflicts with the server on Windows.
* Visible window: the user sees everything ACE does and can take over, for
  example to log in. ACE never handles passwords and never bypasses CAPTCHAs.
* Every network request the page makes is checked. Requests to loopback or
  private addresses are aborted, so a page cannot pivot into the local network.
* Elements are addressed by short refs (e1, e2, …) assigned in a page snapshot,
  never by model-written selectors or scripts.
* Page content is untrusted. Clicking and typing go through approval.
"""

from __future__ import annotations

import concurrent.futures
import socket
import threading
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlparse

import anyio

from app.core.errors import ProviderError, ValidationFailed
from app.core.logging import get_logger
from app.system.web import check_url_syntax, ip_is_public

log = get_logger("browser")

SNAPSHOT_JS = r"""
(max) => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-ace-ref]').forEach(e => e.removeAttribute('data-ace-ref'));
  const els = [...document.querySelectorAll('a[href], button, input:not([type=hidden]), textarea, select, [role=button], [role=link], [role=tab], [role=menuitem], [contenteditable=true]')].filter(vis);
  const out = [];
  for (const el of els.slice(0, max)) {
    const ref = 'e' + (out.length + 1);
    el.setAttribute('data-ace-ref', ref);
    const tag = el.tagName.toLowerCase();
    const type = el.getAttribute('type') || '';
    const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    out.push({ ref, tag, type, label, href: tag === 'a' ? el.href : undefined });
  }
  const text = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').slice(0, 5000);
  return { title: document.title, url: location.href, text, elements: out };
}
"""


@lru_cache(maxsize=512)
def _host_is_public(host: str) -> bool:
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return False
    try:
        addrs = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        return True  # unresolvable: the request fails naturally
    return bool(addrs) and all(ip_is_public(a) for a in addrs)


@dataclass
class Snapshot:
    title: str
    url: str
    text: str
    elements: list[dict]


class BrowserController:
    def __init__(self, headless: bool = False):
        self.headless = headless
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="ace-browser")
        self._pw = None
        self._browser = None
        self._page = None
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    async def _call(self, fn, *args):
        fut = self._pool.submit(fn, *args)
        try:
            return await anyio.to_thread.run_sync(fut.result)
        except (ValidationFailed, ProviderError):
            raise
        except Exception as e:  # noqa: BLE001 - Playwright errors -> clean message
            raise ProviderError(f"Browser error: {str(e).splitlines()[0][:200]}") from e

    # ---- worker-thread functions -------------------------------------------------
    def _ensure(self):
        if self._page is not None and not self._page.is_closed():
            return self._page
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        if self._browser is None or not self._browser.is_connected():
            self._browser = self._pw.chromium.launch(headless=self.headless)
        ctx = self._browser.new_context(viewport={"width": 1280, "height": 860}, accept_downloads=False)

        def guard(route):
            host = urlparse(route.request.url).hostname or ""
            scheme = urlparse(route.request.url).scheme
            if scheme in ("http", "https", "ws", "wss") and not _host_is_public(host):
                log.warning("blocked local-network request from page", extra={"ctx": {"host": host}})
                return route.abort("blockedbyclient")
            return route.continue_()

        ctx.route("**/*", guard)
        self._page = ctx.new_page()
        self._page.set_default_timeout(15000)
        return self._page

    def _open(self, url: str) -> Snapshot:
        check_url_syntax(url)
        if not _host_is_public(urlparse(url).hostname or ""):
            raise ValidationFailed("This address points into the local network and is blocked")
        page = self._ensure()
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(800)
        return self._snap()

    def _snap(self) -> Snapshot:
        page = self._ensure()
        d = page.evaluate(SNAPSHOT_JS, 40)
        return Snapshot(d["title"], d["url"], d["text"], d["elements"])

    def _locator(self, ref: str):
        if not ref or not ref.startswith("e") or not ref[1:].isdigit():
            raise ValidationFailed("Use an element ref from browser_read, like 'e3'")
        loc = self._ensure().locator(f'[data-ace-ref="{ref}"]')
        if loc.count() == 0:
            raise ValidationFailed(f"Element {ref} is no longer on the page; call browser_read again")
        return loc.first

    def _click(self, ref: str) -> Snapshot:
        self._locator(ref).click()
        self._ensure().wait_for_timeout(900)
        return self._snap()

    def _type(self, ref: str, text: str, submit: bool) -> Snapshot:
        loc = self._locator(ref)
        if (loc.get_attribute("type") or "").lower() == "password":
            raise ValidationFailed("ACE never types into password fields. Please enter it yourself.")
        loc.fill(text)
        if submit:
            loc.press("Enter")
            self._ensure().wait_for_timeout(1200)
        return self._snap()

    def _close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            self._browser = None
            self._page = None
            if self._pw is not None:
                self._pw.stop()
                self._pw = None

    # ---- async API ---------------------------------------------------------------
    async def open(self, url: str) -> Snapshot:
        return await self._call(self._open, url)

    async def read(self) -> Snapshot:
        if not self.is_open:
            raise ValidationFailed("No browser page is open. Use browser_open first.")
        return await self._call(self._snap)

    async def click(self, ref: str) -> Snapshot:
        return await self._call(self._click, ref)

    async def type(self, ref: str, text: str, submit: bool = False) -> Snapshot:
        return await self._call(self._type, ref, text, submit)

    async def close(self) -> None:
        await self._call(self._close)

    def shutdown(self) -> None:
        try:
            self._pool.submit(self._close).result(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        self._pool.shutdown(wait=False)
