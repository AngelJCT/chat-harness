"""T14 cache lifecycle and payload preservation, using synthetic web transports."""

from __future__ import annotations

import datetime as dt

import pytest

from chat_harness.cache import BoundedCache
from chat_harness.config import WebSettings
from chat_harness.search.fetch import Fetcher
from chat_harness.search.routing import Route, WebMode
from web_support import Clock, Recording, fake_pages, fake_tavily, result, settings, web

AS_OF = dt.datetime(2026, 11, 5, tzinfo=dt.timezone.utc)


def test_lru_replacement_byte_accounting_and_oversized_entries():
    cache = BoundedCache(max_entries=2, max_bytes=10)
    cache.put("a", "first", size=4)
    cache.put("b", "second", size=4)
    assert cache.get("a") == "first"  # a becomes the most recently used
    cache.put("c", "third", size=4)
    assert cache.get("b") is None and cache.payload_bytes == 8
    cache.put("a", "larger replacement", size=7)
    assert cache.get("c") is None and cache.payload_bytes == 7
    cache.put("b", "small", size=2)
    cache.put("a", "oversized replacement", size=11)
    assert cache.get("a") is None and cache.get("b") == "small"
    assert len(cache) == 1 and cache.payload_bytes == 2
    cache.prune(lambda value: value == "small")
    assert len(cache) == cache.payload_bytes == 0


@pytest.mark.parametrize("entries, byte_limit", [(0, 10), (2, 0)])
def test_zero_disables_retention(entries, byte_limit):
    cache = BoundedCache(max_entries=entries, max_bytes=byte_limit)
    cache.put("key", "current result", size=0)
    assert cache.get("key") is None and len(cache) == cache.payload_bytes == 0


@pytest.mark.parametrize("field", ["page_cache_max_entries", "page_cache_max_bytes",
                                   "search_cache_max_entries", "search_cache_max_bytes"])
def test_invalid_cache_limits_are_rejected_without_breaking_existing_configs(field):
    old = settings().model_dump(exclude={"page_cache_max_entries", "page_cache_max_bytes",
                                       "search_cache_max_entries", "search_cache_max_bytes"})
    assert WebSettings.model_validate(old)
    with pytest.raises(ValueError, match=field):
        WebSettings.model_validate({**old, field: -1})


@pytest.mark.anyio
async def test_pages_obey_both_bounds_and_keep_results_already_returned():
    urls = [f"https://cache.fixture.example/{n}" for n in range(8)]
    bodies = {url: "<p>Dato íntegro: año 2009. " + "á" * 200 + "</p>" for url in urls}
    t = Recording(fake_pages(bodies))
    fetcher = Fetcher(settings(page_cache_max_entries=2, page_cache_max_bytes=1600), transport=t)
    first = (await fetcher.fetch_all([urls[0]]))[0]
    others = await fetcher.fetch_all(urls[1:])  # concurrent completion/eviction
    assert len(fetcher._cache) <= 2 and fetcher._cache.payload_bytes <= 1600
    for fetched in [first, *others]:
        assert fetched.body.data == bodies[fetched.url].encode() and not fetched.body.truncated
    again = (await fetcher.fetch_all([urls[0]]))[0]
    assert again.status == "fetched" and again.body.data == first.body.data
    assert t.urls.count(urls[0]) == 2


@pytest.mark.anyio
async def test_page_cache_lru_keeps_validators_and_stale_fallback_for_retained_entries():
    a, b, c = [f"https://cache.fixture.example/{s}" for s in "abc"]
    pages = {url: (200, {"content-type": "text/html", "etag": '"version1"'}, b"<p>opened 2009</p>")
             for url in (a, b, c)}
    t, clock = Recording(fake_pages(pages)), Clock()
    fetcher = Fetcher(settings(page_cache_max_entries=2, page_cache_ttl_s=10), transport=t, clock=clock)
    first = (await fetcher.fetch_all([a]))[0]
    await fetcher.fetch_all([b])
    assert (await fetcher.fetch_all([a + "#fragment"]))[0].status == "cached"
    await fetcher.fetch_all([c])  # b, not a, is evicted
    assert fetcher._cache.get(b) is None
    clock.now += 11
    pages[a] = (304, {}, b"")
    rechecked = (await fetcher.fetch_all([a]))[0]
    assert t.requests[-1].headers["If-None-Match"] == '"version1"'
    assert rechecked.status == "revalidated" and rechecked.body.data == first.body.data
    assert rechecked.body.fetched_at == first.body.fetched_at
    clock.now += 11
    pages[a] = (503, {}, b"")
    stale = (await fetcher.fetch_all([a]))[0]
    assert stale.status == "stale" and stale.body == rechecked.body
    assert len(fetcher._cache) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("bounds", [{"page_cache_max_bytes": 64}, {"page_cache_max_entries": 0}])
async def test_uncacheable_page_is_delivered_whole_and_refetched(bounds):
    url = "https://cache.fixture.example/large"
    content = "<p>" + "hecho completo " * 100 + "</p>"
    t = Recording(fake_pages({url: content}))
    fetcher = Fetcher(settings(**bounds), transport=t)
    for _ in range(2):
        [fetched] = await fetcher.fetch_all([url])
        assert fetched.body.data == content.encode() and not fetched.body.truncated
    assert len(t.requests) == 2 and len(fetcher._cache) == fetcher._cache.payload_bytes == 0


def lookup(query, *, fresh=False):
    return Route(WebMode.ON, True, "synthetic query", query=query, fresh=fresh)


@pytest.mark.anyio
async def test_search_lru_expiry_and_recency_bypass():
    clock = Clock()
    pipeline, t, _ = web(clock=clock, max_pages=0, search_cache_max_entries=2, search_cache_ttl_s=10)
    for query in ("query a", "query b", "query a", "query c"):
        await pipeline.run(lookup(query), query, as_of=AS_OF)
    assert len(t.requests) == 3  # a hit refreshes LRU order
    await pipeline.run(lookup("query b"), "query b", as_of=AS_OF)
    assert len(t.requests) == 4  # b was evicted
    await pipeline.run(lookup("query b", fresh=True), "query b", as_of=AS_OF)
    assert len(t.requests) == 5  # recency still bypasses retained results
    clock.now += 11
    await pipeline.run(lookup("query d"), "query d", as_of=AS_OF)
    assert len(t.requests) == 6 and len(pipeline._results) == 1  # expired search entries are removed


@pytest.mark.anyio
@pytest.mark.parametrize("byte_limit", [1, 1400])
async def test_search_byte_bound_preserves_all_current_results_and_snippets(byte_limit):
    snippet = "The synthetic museum opened in 2009. " + "á" * 300
    records = [result("https://cache.fixture.example/museum", "Museum", snippet)]
    pipeline, _, _ = web(fake_tavily(records), max_pages=0, search_cache_max_bytes=byte_limit)
    for n in range(5):
        turn = await pipeline.run(lookup(f"museum query {n}"), "museum", as_of=AS_OF)
        assert turn.results == 1 and turn.sources[0].passages[0].text == snippet
        assert turn.candidates and snippet in turn.block(turn.candidates)
        assert pipeline._results.payload_bytes <= byte_limit
    assert len(pipeline._results) == (0 if byte_limit == 1 else 1)


@pytest.mark.anyio
async def test_eviction_cannot_change_admitted_evidence_on_retry(tmp_path):
    # Cache pressure is adversarial and uses fixture transports. The existing
    # evidence/provider suites separately exercise normal live-compatible paths.
    from chat_harness.controller import Controller
    from chat_harness.storage.store import ConversationStore
    from support import adapter_for, drain, fake_chat_server, make_binding, transport

    pipeline, searches, fetches = web(search_cache_max_entries=1, page_cache_max_entries=1)
    binding = make_binding(execution={"evidence_limit_tokens": 2048})
    t = transport(fake_chat_server())
    with ConversationStore.open(tmp_path / "evidence.db", synthetic=True) as store:
        controller = Controller(store, {binding.name: binding}, make=lambda b: adapter_for(b, t), web=pipeline)
        try:
            cid = store.create_conversation(web_mode="on", memory_enabled=False).id
            first = await controller.new_turn(cid, "What did b11669 add?", binding.name)
            try:
                await drain(first.dispatch())
            finally:
                controller.release(first)
            await pipeline.run(lookup("another query"), "another query", as_of=AS_OF)
            await pipeline.fetcher.fetch_all(["https://news.fixture.example/b11669"])
            before = len(searches.requests), len(fetches.requests)
            retried = await controller.retry_turn(cid)
            try:
                assert retried.context.messages == first.context.messages
                assert retried.context.evidence == first.context.evidence
                await drain(retried.dispatch())
            finally:
                controller.release(retried)
            assert before == (len(searches.requests), len(fetches.requests))
            assert t.bodies[0]["messages"] == t.bodies[1]["messages"]
            assert store.get_turn(first.turn_id).attempts == 2
        finally:
            await controller.shutdown()
