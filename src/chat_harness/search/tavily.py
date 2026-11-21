"""Tavily search client (T7): one query, one request, no retries.

The generated answer is off and raw page content is not requested: pages go
through the harness's own bounded fetch path. Any error, timeout, or malformed
response is a failed search, never an empty one. The key comes from the
environment variable the configuration names; it is never logged or echoed.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from chat_harness.config import WebSettings
from chat_harness.domain import HarnessError

_DETAIL_LIMIT = 300
# Seen live on 2026-10-25: POST /search with a Bearer key returns
# results[{url, title, content, score, raw_content, id}], and a refused key is HTTP 401.
# UNVERIFIED: published_date, absent from every general-topic result seen; read when present. Tavily's API
# reference as read on 2026-11-14: it is returned only when the request sets `include_published_date`
# (boolean, default false), and is null when no date is detected. T37 sets it under
# `[web] result_dates = "snippets"`. UNVERIFIED: the date's format, and that parameter on the live provider.
# `exclude_domains` (T22's second search) is in Tavily's API reference as read on 2026-11-10: an array of up
# to 150 domains. UNVERIFIED: that a domain also excludes its subdomains (the reference does not say), so the
# caller sends the site and each host it saw; and the parameter has not been sent to the live provider.
_SEARCH_PATH = "/search"


class SearchFailed(HarnessError):
    pass


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str | None
    snippet: str | None  # the provider's extract, shown as a snippet when the page is not fetched
    published: str | None  # as the provider states it


class TavilyClient:
    def __init__(
        self,
        settings: WebSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._environ = os.environ if environ is None else environ
        self.wrap: Callable[[httpx.AsyncBaseTransport], httpx.AsyncBaseTransport] | None = None  # T42: a recorder

    @property
    def host(self) -> str:
        """Where queries go: the destination recorded with each searched turn."""
        return urlsplit(self.settings.base_url).hostname or self.settings.base_url

    def parameters(self) -> dict[str, Any]:
        """The effective search parameters besides the query; the search cache keys on them. With
        `[web] result_dates = "snippets"` (T37) the provider is asked for each result's date; without it the
        request is what it was."""
        dates = {"include_published_date": True} if self.settings.result_dates == "snippets" else {}
        return {
            "max_results": self.settings.max_results,
            "search_depth": "basic",
            "topic": "general",
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            **dates,
        }

    def missing_key(self) -> str | None:
        """Why no query can be sent, when the key is not in the environment."""
        if self._environ.get(self.settings.api_key_env):
            return None
        return f"environment variable {self.settings.api_key_env} is not set"

    async def search(self, query: str, *, exclude_domains: Sequence[str] = ()) -> list[SearchResult]:
        """One request. `exclude_domains`: T22's second search asks for results from anywhere else; without
        it the request body is what it was before T22."""
        if not self.settings.enabled:  # T21: offline is enforced where the request would be made
            raise SearchFailed("offline ([web] enabled = false); nothing was sent")
        key = self._environ.get(self.settings.api_key_env)
        if not key:
            raise SearchFailed(f"environment variable {self.settings.api_key_env} is not set; nothing was sent")
        url = self.settings.base_url.rstrip("/") + _SEARCH_PATH
        transport = self._transport or httpx.AsyncHTTPTransport(retries=0)
        if self.wrap is not None:
            transport = self.wrap(transport)
        timeout = httpx.Timeout(self.settings.search_timeout_s)
        try:
            async with asyncio.timeout(self.settings.search_timeout_s):
                async with httpx.AsyncClient(
                    transport=transport, timeout=timeout, follow_redirects=False, trust_env=False
                ) as client:
                    response = await client.post(
                        url,
                        json={"query": query, **self.parameters(),
                              **({"exclude_domains": list(exclude_domains)} if exclude_domains else {})},
                        headers={"Authorization": f"Bearer {key}"},
                    )
        except TimeoutError:
            raise SearchFailed(f"the search did not finish within {self.settings.search_timeout_s:g} s") from None
        except httpx.HTTPError as exc:
            detail = str(exc).replace(key, "[key]")
            raise SearchFailed(f"the search request failed: {type(exc).__name__}: {detail}") from None
        if response.status_code != 200:
            raise SearchFailed(_http_failure(response, key))
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise SearchFailed("the search provider's response is not JSON") from None
        return _results(body, key)


def _http_failure(response: httpx.Response, key: str) -> str:
    detail = response.text.replace(key, "[key]")[:_DETAIL_LIMIT].strip()
    meaning = {401: "the key was refused", 429: "rate limited"}.get(response.status_code)
    text = f"the search provider answered HTTP {response.status_code}"
    if meaning:
        text += f" ({meaning})"
    return f"{text}: {detail}" if detail else text


def _results(body: Any, key: str) -> list[SearchResult]:
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise SearchFailed("the search provider's response has no results list")
    results, seen = [], set()
    for entry in body["results"]:
        if not isinstance(entry, dict):
            raise SearchFailed("the search provider's results list holds something other than results")
        url = entry.get("url")
        if not isinstance(url, str):
            continue
        url = url.replace(key, "[key]")  # a provider echo must not send the credential on to a page
        if url in seen:
            continue  # nothing to cite without a usable, distinct URL
        try:
            parts = urlsplit(url)
            _ = parts.port  # also rejects a nonnumeric or out-of-range port
            if parts.scheme not in ("http", "https") or not httpx.URL(url).host:
                continue
        except (ValueError, httpx.InvalidURL):
            continue
        seen.add(url)
        results.append(
            SearchResult(
                url=url,
                title=_text(entry.get("title"), key),
                snippet=_text(entry.get("content"), key),
                published=_text(entry.get("published_date"), key),
            )
        )
    return results


def _text(value: Any, key: str) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.replace(key, "[key]").split())
    return value or None
