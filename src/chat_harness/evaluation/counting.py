"""Observe evaluation counting without changing the adapter's HTTP or cache behavior."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator, Sequence
from unittest.mock import patch

import httpx

from chat_harness.domain import Message, TokenCount
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.llama_server import METHOD, LlamaServerAdapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter


@contextmanager
def _observe_http(adapter: ChatAdapter) -> Iterator[list[str] | None]:
    """Record requests when HTTPX dispatches them, including attempts that fail."""
    if not isinstance(adapter, OpenAIChatAdapter):
        yield None
        return
    paths: list[str] = []
    make_client = adapter._client

    async def observe(request: httpx.Request) -> None:
        paths.append(request.url.path)

    def client() -> httpx.AsyncClient:
        http = make_client()
        http.event_hooks["request"].append(observe)
        return http

    with patch.object(adapter, "_client", client):
        yield paths


class CountingProbe:
    """Count and time the sequential count_input calls for one item or packing pass."""

    def __init__(self, adapter: ChatAdapter) -> None:
        self._adapter = adapter
        self._count = adapter.count_input
        self.reset()

    def reset(self) -> None:
        self.calls = 0
        self.http_requests = 0
        self.cache_hits = 0
        self.seconds = 0.0

    async def __call__(self, messages: Sequence[Message]) -> TokenCount:
        with _observe_http(self._adapter) as paths:
            started = time.monotonic()
            try:
                result = await self._count(messages)
            finally:
                self.calls += 1
                self.seconds += time.monotonic() - started
                if paths is not None:
                    self.http_requests += len(paths)
        # Native counting always renders. Only a cache hit can return a usable native count
        # after rendering without asking the tokenizer. A failed render is still a request.
        if (isinstance(self._adapter, LlamaServerAdapter) and result.method == METHOD and result.value is not None
                and paths is not None and len(paths) == 1 and paths[0].endswith("/apply-template")):
            self.cache_hits += 1
        return result

    def counts(self) -> dict[str, int | None]:
        observed = isinstance(self._adapter, OpenAIChatAdapter)
        return {"count_calls": self.calls, "count_http_requests": self.http_requests if observed else None,
                "tokenizer_cache_hits": self.cache_hits if observed else None}

    def fields(self) -> dict[str, int | float | None]:
        return {**self.counts(), "counting_s": round(self.seconds, 3)}
