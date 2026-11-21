"""Bounded page fetching (T7, blueprint §7): public HTTP(S) only, with a page cache.

Every connection goes to an address that was resolved and checked as public
before connecting, so a redirect or a name that resolves to loopback, a
private network, link-local (cloud metadata), or another non-global address
is refused. Redirects are followed by hand, each hop checked again, up to the
configured count. Each page has one deadline for all its hops, a byte cap on
the decoded body, and an allowed content type. Environment proxies are
ignored, since a proxy would make the address check meaningless.

The page cache is keyed by URL without its fragment. A fresh entry is reused;
an expired one with validators is revalidated, and a 304 keeps the body with
a new check time. A failed recheck may return the old copy, marked stale. A
cache read never changes when the page was fetched. With `recheck` (T37) a
fresh entry is rechecked the same way instead of being reused.

Every outcome that is not a clean read carries a reason class from `REASONS`
(T36): a fixed list, so a run's unread pages can be counted by cause. The
text detail beside it is unchanged.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import socket
import time
from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpcore
import httpx

from chat_harness.cache import BoundedCache, text_bytes
from chat_harness.config import WebSettings

_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
_REDIRECTS = (301, 302, 303, 307, 308)
_HEADERS = {
    "User-Agent": "chat-harness/0 (personal research assistant)",
    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
}
_REFUSED = "refused: "
# T36: why a page was not read, as one of a fixed list. `http_<code>` stands for every status that is not 200.
# "no_text" is set by the pipeline, for a page that was fetched and held no passage.
REASONS = ("http_<code>", "content_type", "timeout", "connect", "redirects", "refused", "no_text", "other")

Resolver = Callable[[str, int], Awaitable[list[str]]]


def public_address(address: str) -> bool:
    """Whether connecting to this address reaches the public internet."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64 well-known prefix
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None and not public_address(str(embedded)):
            return False
    return ip.is_global and not ip.is_multicast


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


class PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Connects only to addresses checked as public; TLS still verifies the original host name."""

    def __init__(self, resolve: Resolver = _resolve, inner: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._resolve = resolve
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            addresses = await self._resolve(host, port)
        except OSError as exc:
            raise httpcore.ConnectError(f"{host} did not resolve: {exc}") from None
        if not addresses:
            raise httpcore.ConnectError(f"{host} did not resolve")
        private = [a for a in addresses if not public_address(a)]
        if private:
            raise httpcore.ConnectError(f"{_REFUSED}{host} resolves to a non-public address ({private[0]})")
        error: Exception | None = None
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    address, port, timeout=timeout, local_address=local_address, socket_options=socket_options
                )
            except httpcore.ConnectError as exc:
                error = exc
        raise error

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError(f"{_REFUSED}unix sockets are not fetched")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class PublicOnlyTransport(httpx.AsyncHTTPTransport):
    def __init__(self, backend: httpcore.AsyncNetworkBackend | None = None) -> None:
        super().__init__(retries=0, trust_env=False)
        # httpx 0.28 builds its connection pool without a network-backend option, so the
        # pool is rebuilt with the checking backend; handle_async_request uses self._pool.
        # UNVERIFIED: that private attribute is the pool on httpx 0.28.1 / httpcore 1.0.9 only.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(), retries=0, network_backend=backend or PublicOnlyBackend()
        )


@dataclass(frozen=True)
class Body:
    url: str  # where the body came from, after redirects
    content_type: str
    charset: str | None
    data: bytes
    truncated: bool
    fetched_at: str  # UTC, when this body was received
    checked_at: str  # UTC, when it was last confirmed current
    etag: str | None
    last_modified: str | None


@dataclass(frozen=True)
class Fetched:
    url: str  # as requested, without its fragment
    status: str  # fetched | cached | revalidated | stale | failed | refused
    detail: str | None = None
    body: Body | None = None
    reason: str | None = None  # T36: a class from REASONS for failed, refused and stale; None for a clean read

    @property
    def ok(self) -> bool:
        return self.body is not None


class FetchFailed(Exception):
    def __init__(self, message: str, reason: str = "other") -> None:
        super().__init__(message)
        self.reason = reason


def cache_key(url: str) -> str:
    parts = urlsplit(url)
    _ = parts.port  # urlsplit defers validation of malformed/out-of-range ports until this property is read
    return urlunsplit(parts._replace(fragment=""))


def _utc(now: dt.datetime) -> str:
    return now.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


class Fetcher:
    def __init__(
        self,
        settings: WebSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._clock = clock
        self._now = now
        self.wrap: Callable[[httpx.AsyncBaseTransport], httpx.AsyncBaseTransport] | None = None  # T42: a recorder
        # Expired pages remain eligible for revalidation/stale fallback until
        # LRU eviction. A TTL expiration alone must not destroy that evidence.
        self._cache: BoundedCache[str, tuple[float, Body]] = BoundedCache(
            max_entries=settings.page_cache_max_entries, max_bytes=settings.page_cache_max_bytes,
        )

    async def fetch_all(self, urls: Iterable[str], *, recheck: bool = False) -> list[Fetched]:
        """Fetch pages concurrently within the configured bound, keeping the given order. Offline
        (`[web] enabled = false`, T21) nothing is requested: every URL is refused here, whoever asked.
        `recheck` (T37): a copy within its lifetime is rechecked as an expired one is, not reused."""
        if not self.settings.enabled:
            return [Fetched(url, "refused", "offline ([web] enabled = false)", reason="refused") for url in urls]
        limit = asyncio.Semaphore(self.settings.concurrent_fetches)
        transport = self._transport or PublicOnlyTransport()
        if self.wrap is not None:
            transport = self.wrap(transport)
        async with httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(self.settings.fetch_timeout_s), follow_redirects=False,
            trust_env=False, headers=_HEADERS,
        ) as client:

            async def one(url: str) -> Fetched:
                async with limit:
                    return await self.fetch(client, url, recheck=recheck)

            return list(await asyncio.gather(*(one(u) for u in urls)))

    async def fetch(self, client: httpx.AsyncClient, url: str, *, recheck: bool = False) -> Fetched:
        key, old = url, None
        try:
            key = cache_key(url)
            if urlsplit(key).scheme not in ("http", "https") or not urlsplit(key).hostname:
                return Fetched(key, "refused", "only http and https URLs are fetched", reason="refused")
            cached = self._cache.get(key)
            if cached is not None and not recheck and self._clock() < cached[0]:
                return Fetched(key, "cached", None, cached[1])
            old = None if cached is None else cached[1]
            async with asyncio.timeout(self.settings.fetch_timeout_s):
                body, rechecked = await self._get(client, key, old)
        except (ValueError, httpx.InvalidURL):
            return Fetched(key, "refused", "invalid HTTP URL", reason="refused")
        except (FetchFailed, TimeoutError, httpx.HTTPError) as exc:
            detail = _failure(exc, self.settings.fetch_timeout_s)
            status = "refused" if detail.startswith(_REFUSED) else "failed"
            reason = "refused" if status == "refused" else _reason(exc)
            detail = detail.removeprefix(_REFUSED)
            if old is not None and status == "failed":
                return Fetched(key, "stale", f"recheck failed: {detail}", old, reason)
            return Fetched(key, status, detail, reason=reason)
        size = len(body.data) + text_bytes(key, body.url, body.content_type, body.charset,
                                         body.fetched_at, body.checked_at, body.etag, body.last_modified)
        self._cache.put(key, (self._clock() + self.settings.page_cache_ttl_s, body), size=size)
        return Fetched(key, "revalidated" if rechecked else "fetched", None, body)

    async def _get(self, client: httpx.AsyncClient, url: str, old: Body | None) -> tuple[Body, bool]:
        """The page's body, and whether it is the old body confirmed by a 304."""
        headers = {}
        if old is not None and old.url == url:
            if old.etag:
                headers["If-None-Match"] = old.etag
            if old.last_modified:
                headers["If-Modified-Since"] = old.last_modified
        for _ in range(self.settings.max_redirects + 1):
            async with client.stream("GET", url, headers=headers) as response:
                if response.status_code in _REDIRECTS and response.headers.get("location"):
                    url = cache_key(urljoin(url, response.headers["location"]))
                    if urlsplit(url).scheme not in ("http", "https"):
                        raise FetchFailed(f"{_REFUSED}a redirect leads to a non-HTTP URL")
                    headers = {}
                    continue
                if response.status_code == 304 and old is not None and headers:
                    return replace(old, checked_at=_utc(self._now())), True
                if response.status_code != 200:
                    raise FetchFailed(f"HTTP {response.status_code}", f"http_{response.status_code}")
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if content_type not in _TYPES:
                    raise FetchFailed(f"content type {content_type or 'unknown'} is not fetched", "content_type")
                data, truncated = bytearray(), False
                async for chunk in response.aiter_bytes():
                    room = self.settings.max_page_bytes - len(data)
                    data += chunk[:room]
                    if len(chunk) > room:
                        truncated = True
                        break
                stamp = _utc(self._now())
                return Body(
                    url=url, content_type=content_type, charset=response.charset_encoding, data=bytes(data),
                    truncated=truncated, fetched_at=stamp, checked_at=stamp,
                    etag=response.headers.get("etag"), last_modified=response.headers.get("last-modified"),
                ), False
        raise FetchFailed(f"more than {self.settings.max_redirects} redirects", "redirects")


def _failure(exc: BaseException, deadline: float) -> str:
    if isinstance(exc, TimeoutError):
        return f"did not finish within {deadline:g} s"
    if isinstance(exc, FetchFailed):
        return str(exc)
    return str(exc) if str(exc).startswith(_REFUSED) else f"{type(exc).__name__}: {exc}"


def _reason(exc: BaseException) -> str:
    """The class of a failure that is not a refusal (T36)."""
    # UNVERIFIED: which httpx exception a real failure raises (DNS, TLS, a reset) was seen on fixture
    # transports only; a class here is the exception's type, not a diagnosis.
    if isinstance(exc, FetchFailed):
        return exc.reason
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        return "connect"
    return "other"
