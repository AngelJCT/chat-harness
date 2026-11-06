"""Page parsing runs off the event loop (search.pipeline), so other requests keep running while pages are read.

Synthetic fixture pages only (web_support).
"""

from __future__ import annotations

import datetime as dt
import threading

import pytest

from chat_harness.search import pipeline as module
from chat_harness.search.routing import WebMode, route
from web_support import PAGE_A, PAGE_B, web

pytestmark = pytest.mark.anyio

AS_OF = dt.datetime(2026, 10, 25, 18, 3, 12, tzinfo=dt.timezone.utc)


async def test_pages_are_extracted_off_the_event_loop_thread(monkeypatch):
    loop_thread = threading.get_ident()
    seen: list[tuple[str, int]] = []
    real = module.extract

    def recording(body):
        seen.append((body.url, threading.get_ident()))
        return real(body)

    monkeypatch.setattr(module, "extract", recording)
    pipeline, _, _ = web()
    text = "What did b11669 add?"
    turn = await pipeline.run(route(text, WebMode.AUTO, max_query_chars=400), text, as_of=AS_OF)
    assert sorted(url for url, _ in seen) == sorted([PAGE_A, PAGE_B])
    assert all(thread != loop_thread for _, thread in seen)
    assert {p.url for p in turn.candidates} >= {PAGE_A, PAGE_B}  # the thread's result reaches the turn
