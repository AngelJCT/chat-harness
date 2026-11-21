"""Controlled T37/T39 sources. No transport in this module can reach the network.

Dates and elapsed cache time are fixture inputs, never reported as measured latency.
T39 fixes the candidate order after extraction: this diagnoses packing, not ranking.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace

import httpx

from chat_harness.config import WebSettings
from chat_harness.search.fetch import Fetcher
from chat_harness.search.pipeline import WebSearch

AS_OF = dt.datetime(2026, 11, 15, 12, tzinfo=dt.timezone.utc)
PAGE = "https://status.example/zorblat"
OTHER = "https://independent.example/zorblat"
LARGE = "https://archive.example/zorblat"
MODIFIED = "Sat, 14 Nov 2026 12:00:00 GMT"
QUESTIONS = {
    "en": {"fresh": "What is the latest zorblat release?", "plain": "Search the web for the zorblat release.",
           "fit": "Search the web: What is the zorblat gasket torque?"},
    "es": {"fresh": "¿Cuál es la última versión de zorblat hoy?", "plain": "Busca en la web la versión de zorblat.",
           "fit": "Busca en la web: ¿Cuál es el par de apriete de la junta de zorblat?"},
}


def settings(**overrides) -> WebSettings:
    # Diagnostic policy values, not measurements or changes to the app's config.
    return WebSettings(**{
        "base_url": "https://api.tavily.com", "api_key_env": "DIAGNOSTIC_FIXTURE_KEY", "timezone": "UTC",
        "max_results": 3, "max_pages": 2, "concurrent_fetches": 1,
        "search_timeout_s": 5, "fetch_timeout_s": 5, "max_page_bytes": 100_000,
        "max_redirects": 0, "max_query_chars": 400, "passage_words": 250, "max_passages": 4,
        "search_cache_ttl_s": 3600, "page_cache_ttl_s": 21600, "coverage_trigger": "off",
        **overrides,
    })


class ControlledSearch(WebSearch):
    def __init__(self, sources: Sources, **overrides) -> None:
        self.sources = sources
        configured = settings(**overrides)
        search = httpx.MockTransport(sources.search)
        fetch = httpx.MockTransport(sources.fetch)
        super().__init__(configured, search_transport=search, fetch_transport=fetch,
                         environ={configured.api_key_env: "synthetic-key"}, clock=lambda: sources.elapsed)
        self.fetcher = Fetcher(configured, transport=fetch, clock=lambda: sources.elapsed,
                               now=lambda: AS_OF + dt.timedelta(seconds=sources.elapsed))

    async def run(self, route, text, *, as_of, **kwargs):
        result = await super().run(route, text, as_of=AS_OF, **kwargs)
        if self.sources.case == "fit":
            # Preserve the actual extracted Passage objects so stored aliases match by identity.
            result = replace(result, candidates=tuple(p for url in (LARGE, PAGE)
                                                       for s in result.sources if s.url == url for p in s.passages))
        return result


class Sources:
    def __init__(self, case: str = "changed", language: str = "en") -> None:
        self.case, self.language = case, language
        self.elapsed = 0.0  # controlled cache clock, not a wall-clock observation
        self.version = "4.1"
        self.searches: list[dict] = []
        self.fetches: list[dict] = []

    def advance(self) -> None:
        self.elapsed += 600  # still within the fixture TTL
        if self.case not in ("etag", "last_modified", "failed"):
            self.version = "4.2"

    def pipeline(self, **overrides) -> ControlledSearch:
        if self.case == "replacement":
            overrides = {"unread_page": "next_result", "max_pages": 1, **overrides}
        if self.case == "second_search":
            overrides = {"corroboration": "search", **overrides}
        return ControlledSearch(self, **overrides)

    def snapshot(self) -> tuple[int, int]:
        return len(self.searches), len(self.fetches)

    def traffic(self, before: tuple[int, int] = (0, 0)) -> dict:
        searches, pages = self.searches[before[0]:], self.fetches[before[1]:]
        return {"fixture_search_dispatches": len(searches), "fixture_page_dispatches": len(pages),
                "fixture_search_requests": searches, "fixture_page_requests": pages}

    async def search(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        # Never record even the synthetic key, or use the user's environment for search.
        self.searches.append({k: v for k, v in body.items() if k != "api_key"})
        urls = [PAGE]
        if self.case == "fit":
            urls = [LARGE, PAGE]
        elif self.case == "replacement":
            urls = [OTHER, PAGE]
        elif self.case == "second_search" and body.get("exclude_domains"):
            urls = [OTHER]
        results = [{"url": url, "title": "Zorblat", "content": "zorblat release versión gasket junta"}
                   for url in urls]
        return httpx.Response(200, json={"query": body["query"], "results": results})

    async def fetch(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.fetches.append({"url": url, "if_none_match": request.headers.get("if-none-match"),
                             "if_modified_since": request.headers.get("if-modified-since")})
        if url not in (PAGE, OTHER, LARGE):
            return httpx.Response(404)
        if self.case == "replacement" and url == OTHER:
            return httpx.Response(404)
        if self.case == "failed" and self.elapsed:
            return httpx.Response(503)
        headers = {"content-type": "text/html"}
        if self.case == "last_modified":
            headers["last-modified"] = MODIFIED
            if request.headers.get("if-modified-since") == MODIFIED:
                return httpx.Response(304, headers=headers)
        else:
            headers["etag"] = f'"{self.version}"'
            if request.headers.get("if-none-match") == headers["etag"]:
                return httpx.Response(304, headers=headers)
        if self.case == "fit":
            text = ("Zorblat archive gasket junta: " + "archived-record " * 128 if url == LARGE else
                    ("The zorblat gasket torque is 40 Nm." if self.language == "en" else
                     "El par de apriete de la junta de zorblat es 40 Nm."))
        elif self.case == "second_search" and url == PAGE:
            text = "Zorblat publishes release announcements in this directory."
        elif self.language == "en":
            text = f"The latest zorblat release is {self.version}, according to this synthetic status page."
        else:
            text = f"La última versión de zorblat es {self.version}, según esta página sintética de estado."
        return httpx.Response(200, headers=headers, text=f"<html><body><p>{text}</p></body></html>")
