"""Fixture search provider and web pages for T7 tests. All content is synthetic."""

from __future__ import annotations

import json
from typing import Any

import httpx

from chat_harness.config import WebSettings
from chat_harness.search.pipeline import WebSearch

KEY = "tvly-fixture-key"
PROVIDER = "https://search.fixture.invalid"

PAGE_A = "https://docs.fixture.example/llama/releases"
PAGE_B = "https://news.fixture.example/b11669"
PAGE_MISSING = "https://gone.fixture.example/page"

HTML_A = """<!doctype html><html><head><title>llama.cpp releases</title>
<meta property="article:published_time" content="2026-10-01T09:00:00Z"></head>
<body><nav>Home | Blog | Login</nav><script>var tracking = "zzscript";</script>
<header>Site header zzheader</header>
<h1>llama.cpp releases</h1>
<p>The b11669 release of llama.cpp added an erase action for server slots.</p>
<h2>Downloads</h2>
<table><tr><th>Build</th><th>Date</th></tr><tr><td>b11669</td><td>2026-10-01</td></tr></table>
<aside>Related posts zzaside</aside><footer>Copyright zzfooter</footer></body></html>"""

HTML_B = """<html><head><title>Release notes digest</title>
<script type="application/ld+json">{"@type": "NewsArticle", "datePublished": "2026-10-02"}</script></head>
<body><article><h1>Digest</h1><p>Build b11669 shipped with slot erase and a faster tokenizer endpoint.</p>
<p>Unrelated paragraph about gardening and raised beds.</p></article></body></html>"""


def settings(**overrides: Any) -> WebSettings:
    # Fixture policy values, not measurements.
    values: dict[str, Any] = dict(
        base_url=PROVIDER, max_results=5, max_pages=4, concurrent_fetches=3, search_timeout_s=5,
        fetch_timeout_s=5, max_page_bytes=200_000, max_redirects=3, max_query_chars=400, passage_words=60,
        max_passages=12, search_cache_ttl_s=60, page_cache_ttl_s=60,
        # Fixtures keep D9 trigger 2 off unless a test turns it on (T19 Stage B): the T7–T18 tests measure
        # the passages as fitted, and many fixture questions name things the fixture pages do not.
        coverage_trigger="off",
    )
    values.update(overrides)
    return WebSettings.model_validate(values)


def result(url: str, title: str, content: str | None, score: float = 0.5, **extra: Any) -> dict[str, Any]:
    return {"url": url, "title": title, "content": content, "score": score, **extra}


RESULTS = [
    result(PAGE_A, "llama.cpp releases", "b11669 release notes"),
    result(PAGE_B, "Release notes digest", "Build b11669 shipped"),
    result(PAGE_MISSING, "Gone page", "Snippet: b11669 added slot erase according to this mirror"),
]


def fake_tavily(results: list[dict] | None = None, *, status: int = 200, body: Any = None):
    """Answers like Tavily's /search (as recalled; see the UNVERIFIED note in search/tavily.py)."""

    async def handler(request: httpx.Request) -> httpx.Response:
        if body is not None:
            return httpx.Response(status, content=body if isinstance(body, bytes) else json.dumps(body).encode())
        if status != 200:
            return httpx.Response(status, json={"detail": {"error": f"fixture error with key {KEY}"}})
        return httpx.Response(200, json={"query": json.loads(request.content)["query"],
                                         "results": RESULTS if results is None else results})

    return handler


def fake_pages(pages: dict[str, Any] | None = None):
    """Serves fixture pages by URL: (status, headers, body) or an HTML string."""
    pages = {PAGE_A: HTML_A, PAGE_B: HTML_B} if pages is None else pages

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        page = pages.get(url)
        if page is None:
            return httpx.Response(404, headers={"content-type": "text/html"}, content=b"not found")
        if isinstance(page, str):
            return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, content=page.encode())
        status, headers, content = page
        return httpx.Response(status, headers=headers, content=content)

    return handler


class Recording(httpx.AsyncBaseTransport):
    """Keeps every request (search or page fetch) it passes to a fixture handler."""

    def __init__(self, handler) -> None:
        self.inner = httpx.MockTransport(handler)
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.requests.append(request)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        pass  # each client closes its transport on exit; the fixture keeps it usable

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]

    def body(self, index: int = -1) -> dict:
        return json.loads(self.requests[index].content)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def web(search=None, pages=None, *, environ=None, clock=None, **overrides) -> tuple[WebSearch, Recording, Recording]:
    searches = Recording(search or fake_tavily())
    fetches = Recording(pages if callable(pages) else fake_pages(pages))
    pipeline = WebSearch(
        settings(**overrides), search_transport=searches, fetch_transport=fetches,
        environ={"TAVILY_API_KEY": KEY} if environ is None else environ, clock=clock or Clock(),
    )
    return pipeline, searches, fetches
