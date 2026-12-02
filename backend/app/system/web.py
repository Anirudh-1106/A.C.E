"""Web access: search and page reading (free, no API keys), with SSRF protection.

* Only http(s) URLs.
* Every hostname is resolved and rejected if *any* address is loopback, private,
  link-local, multicast, reserved or unspecified. This stops page content or
  the model from steering ACE at the local backend, the router, or cloud
  metadata endpoints. Redirects are followed manually and re-checked at each hop.
* Responses are size-limited, and only text/HTML is read.
* All returned content is untrusted: the agent marks the run tainted.
* CAPTCHAs and access controls are never bypassed; a block is reported as a failure.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from app.core.errors import ProviderError, ValidationFailed

MAX_BYTES = 2_000_000
MAX_TEXT = 8000
# Honest identification. Claiming to be a specific browser triggers bot challenges and is misleading.
UA = "Mozilla/5.0 (compatible; ACE-Assistant/0.3; personal desktop assistant)"


class BlockedURL(ValidationFailed):
    code = "blocked_url"


def ip_is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved or a.is_unspecified)


def check_url_syntax(url: str) -> tuple[str, str]:
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https"):
        raise BlockedURL("Only http(s) links are allowed")
    host = (u.hostname or "").strip(".").lower()
    if not host:
        raise BlockedURL("URL has no host")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"):
        raise BlockedURL("Local network addresses are not allowed")
    if u.username or u.password:
        raise BlockedURL("URLs with embedded credentials are not allowed")
    return u.geturl(), host


async def check_url(url: str) -> str:
    url, host = check_url_syntax(url)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise BlockedURL(f"Cannot resolve host '{host}'") from e
    addrs = {i[4][0] for i in infos}
    if not addrs or not all(ip_is_public(a) for a in addrs):
        raise BlockedURL("This address points into the local network and is blocked")
    return url


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "iframe", "template"}
    BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "tr", "br", "div", "section", "article", "pre", "blockquote", "td"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        out, blank = [], False
        for line in lines:
            if not line:
                if not blank:
                    out.append("")
                blank = True
            elif len(line) > 2:
                out.append(line)
                blank = False
        return "\n".join(out).strip()


@dataclass
class Page:
    url: str
    title: str
    text: str
    truncated: bool


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


class WebClient:
    def __init__(self, timeout_s: float = 15.0):
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s, connect=8.0), follow_redirects=False, headers={"User-Agent": UA, "Accept-Language": "en"}
        )

    async def _get(self, url: str, *, method: str = "GET", data: dict | None = None) -> httpx.Response:
        for _ in range(6):
            url = await check_url(url)
            req = self._client.build_request(method, url, data=data)
            resp = await self._client.send(req, stream=True)
            if resp.is_redirect:
                loc = resp.headers.get("location", "")
                await resp.aclose()
                url, method, data = urljoin(url, loc), "GET", None
                continue
            return resp
        raise ProviderError("Too many redirects")

    async def fetch(self, url: str) -> Page:
        try:
            resp = await self._get(url)
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not load page: {type(e).__name__}") from e
        try:
            if resp.status_code >= 400:
                raise ProviderError(f"Page returned HTTP {resp.status_code}")
            ctype = resp.headers.get("content-type", "")
            if not any(t in ctype for t in ("text/html", "text/plain", "application/xhtml")):
                raise ProviderError(f"Unsupported content type '{ctype.split(';')[0]}'")
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                if len(buf) > MAX_BYTES:
                    break
        finally:
            await resp.aclose()
        body = bytes(buf[:MAX_BYTES]).decode(resp.encoding or "utf-8", errors="replace")
        if "text/plain" in ctype:
            title, text = "", body
        else:
            ex = _TextExtractor()
            ex.feed(body)
            title, text = " ".join(ex.title.split()), ex.text()
        return Page(str(resp.url), title, text[:MAX_TEXT], len(text) > MAX_TEXT)

    async def search(self, query: str, limit: int = 6) -> list[SearchResult]:
        """DuckDuckGo HTML endpoint: free, no key. Results are untrusted."""
        try:
            resp = await self._get("https://html.duckduckgo.com/html/", method="POST", data={"q": query})
            body = (await resp.aread()).decode("utf-8", errors="replace")
            await resp.aclose()
        except httpx.HTTPError as e:
            raise ProviderError(f"Search unavailable: {type(e).__name__}") from e
        if resp.status_code != 200 or "anomaly" in body.lower() and "result__a" not in body:
            raise ProviderError("The search provider is rate-limiting requests right now. Try again in a minute.")
        results: list[SearchResult] = []
        for m in re.finditer(
            r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?(?:class="result__snippet"[^>]*>(.*?)</a>|</div>)',
            body,
            re.S,
        ):
            href, title, snippet = m.group(1), m.group(2), m.group(3) or ""
            if "uddg=" in href:
                href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
            if href.startswith("//"):
                href = "https:" + href
            if "duckduckgo.com/y.js" in href:  # ads
                continue
            clean = lambda x: html.unescape(re.sub(r"<[^>]+>", "", x)).strip()  # noqa: E731
            results.append(SearchResult(clean(title), href, clean(snippet)))
            if len(results) >= limit:
                break
        return results

    async def aclose(self) -> None:
        await self._client.aclose()
