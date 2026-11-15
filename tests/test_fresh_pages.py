"""A question about now reads pages checked now (T37, DECISIONS D39), on fixture transports.

Stage A, `[web] fresh_pages = "recheck"`: a turn whose message has a recency word rechecks each page copy before
using it. Stage B, `[web] result_dates = "snippets"`: the search request asks for each result's date, which goes
on snippet sources only, marked as the provider's. With the defaults every request is what it was.

Stage A's tests need a page that changes between two turns, so they run on fixtures only.
"""

from __future__ import annotations

import datetime as dt

import httpx
import pytest

from chat_harness.search.pipeline import PROVIDER_DATE, source_dates
from chat_harness.search.routing import WebMode, route
from support import fake_chat_server, fake_llama_server
from test_web_api import events, serving
from web_support import HTML_A, PAGE_A, Clock, fake_tavily, result, settings, web

pytestmark = pytest.mark.anyio
AS_OF = dt.datetime(2026, 11, 14, 12, 0, 0, tzinfo=dt.timezone.utc)
STATUS = "https://status.fixture.example/zorblat"
OTHER = "https://mirror.fixture.example/zorblat"
FRESH = "What is the latest zorblat release?"
PLAIN = "What is the zorblat release numbered 4.1?"  # no recency word
LIFETIMES = {"page_cache_ttl_s": 21600, "search_cache_ttl_s": 3600}  # the example config's, as policy values
HTML = {"content-type": "text/html"}


def status_page(version: str) -> str:
    return (f"<html><head><title>Zorblat status</title></head><body><p>The latest zorblat release is {version}, "
            "the status page says.</p></body></html>")


def found(*urls: str, date: object = "2026-11-01") -> list[dict]:
    return [result(u, "Zorblat status", "zorblat release status", published_date=date) for u in urls]


async def two_turns(text: str = FRESH, **overrides):
    """The same message twice, ten minutes apart; the page changes in between."""
    pages, clock = {STATUS: status_page("4.1")}, Clock()
    pipeline, searches, fetches = web(fake_tavily(found(STATUS)), pages, clock=clock, **LIFETIMES, **overrides)
    routed = route(text, WebMode.ON, max_query_chars=400)
    first = await pipeline.run(routed, text, as_of=AS_OF)
    pages[STATUS] = status_page("4.2")
    clock.now += 600
    second = await pipeline.run(routed, text, as_of=AS_OF)
    return first, second, searches, fetches


def sent_text(turn) -> str:
    return turn.block(turn.candidates)


# --- Stage A: a fresh lookup rechecks its pages ---------------------------------------------------------


async def test_by_default_a_fresh_question_is_searched_again_but_its_page_copy_is_not_checked():
    first, second, searches, fetches = await two_turns()
    assert first.route.fresh and len(searches.requests) == 2 and len(fetches.requests) == 1
    assert second.fetches[0].status == "cached" and "release is 4.1" in sent_text(second)


async def test_recheck_asks_the_site_again_and_sends_what_the_page_says_now():
    first, second, searches, fetches = await two_turns(fresh_pages="recheck")
    assert len(searches.requests) == 2 and len(fetches.requests) == 2
    assert second.fetches[0].status == "fetched"
    assert "release is 4.2" in sent_text(second) and "4.1" not in sent_text(second)


@pytest.mark.parametrize("form", ["cached", "recheck"])
async def test_a_question_without_a_recency_word_reuses_the_copy_either_way(form):
    first, second, searches, fetches = await two_turns(PLAIN, fresh_pages=form)
    assert not first.route.fresh
    assert (len(searches.requests), len(fetches.requests)) == (1, 1)  # both caches serve the second turn
    assert second.fetches[0].status == "cached" and "release is 4.1" in sent_text(second)


async def test_an_unchanged_page_is_confirmed_with_a_conditional_request_and_keeps_its_fetch_time():
    async def serve(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304, headers={"etag": '"v1"'})
        return httpx.Response(200, headers={**HTML, "etag": '"v1"'}, content=status_page("4.1").encode())

    clock = Clock()
    pipeline, _, fetches = web(fake_tavily(found(STATUS)), serve, clock=clock, fresh_pages="recheck", **LIFETIMES)
    routed = route(FRESH, WebMode.ON, max_query_chars=400)
    first = await pipeline.run(routed, FRESH, as_of=AS_OF)
    clock.now += 600
    second = await pipeline.run(routed, FRESH, as_of=AS_OF)
    assert [r.headers.get("if-none-match") for r in fetches.requests] == [None, '"v1"']
    assert second.fetches[0].status == "revalidated"
    assert second.candidates[0].fetched_at == first.candidates[0].fetched_at  # when its text was received
    assert sent_text(second) == sent_text(first)


async def test_a_recheck_that_fails_sends_the_old_copy_and_says_so():
    pages, clock = {STATUS: status_page("4.1")}, Clock()
    pipeline, _, fetches = web(fake_tavily(found(STATUS, OTHER)), pages, clock=clock, fresh_pages="recheck",
                               unread_page="next_result", max_pages=1, **LIFETIMES)
    routed = route(FRESH, WebMode.ON, max_query_chars=400)
    await pipeline.run(routed, FRESH, as_of=AS_OF)
    pages[STATUS] = (503, HTML, b"down")
    pages[OTHER] = status_page("9.9")
    clock.now += 600
    second = await pipeline.run(routed, FRESH, as_of=AS_OF)
    note = second.fetches[0]
    assert (note.status, note.reason) == ("stale", "http_503")
    page = next(p for p in second.candidates if not p.snippet)
    assert "release is 4.1" in page.text and source_dates(page).startswith("Old copy fetched ")
    assert "rechecking it failed" in source_dates(page)
    assert fetches.urls.count(OTHER) == 0  # T36: an old copy is read, so its place is not given away


def servers():
    return {"local": fake_llama_server(), "hosted": fake_chat_server()}


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_rechecked_text_reaches_the_model_and_a_retry_requests_nothing(tmp_path, binding):
    pages = {STATUS: status_page("4.1")}
    async with serving(tmp_path, search=fake_tavily(found(STATUS)), pages=pages,
                       web_settings={"fresh_pages": "recheck", **LIFETIMES}, **servers()) as h:
        one = await h.conversation(web_mode="auto")
        await h.send(one, FRESH, binding)
        assert "release is 4.1" in h.last_user(binding)
        pages[STATUS] = status_page("4.2")
        two = await h.conversation(web_mode="auto")
        response = await h.send(two, FRESH, binding)
        assert events(response)[-1][0] == "completed"
        sent = h.last_user(binding)
        assert "release is 4.2" in sent and "4.1" not in sent
        requests = (len(h.searches.requests), len(h.fetches.requests))
        assert requests == (2, 2)
        pages[STATUS] = status_page("4.3")
        retried = await h.client.post(f"/api/conversations/{two}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user(binding) == sent  # the passages the turn was admitted with
        assert (len(h.searches.requests), len(h.fetches.requests)) == requests


# --- Stage B: the provider's dates, on the provider's snippets ------------------------------------------

BODY_BEFORE = {"max_results": 5, "search_depth": "basic", "topic": "general", "include_answer": False,
               "include_raw_content": False, "include_images": False}
UNDATED = "https://undated.fixture.example/zorblat"
UNREAD = "https://unread.fixture.example/zorblat"
DATED_PAGES = {PAGE_A: HTML_A, UNDATED: status_page("4.1")}  # PAGE_A states 2026-10-01T09:00:00Z; UNREAD is a 404


def dated_results(date: object = "2026-11-01") -> list[dict]:
    return [result(PAGE_A, "llama.cpp releases", "b11669 zorblat release notes", published_date=date),
            result(UNDATED, "Zorblat status", "zorblat release status", published_date=date),
            result(UNREAD, "Zorblat mirror", "the zorblat release is mirrored here", published_date=date)]


async def dated_turn(date: object = "2026-11-01", **overrides):
    pipeline, searches, _ = web(fake_tavily(dated_results(date)), DATED_PAGES, **overrides)
    text = "Which zorblat release does b11669 name?"
    turn = await pipeline.run(route(text, WebMode.ON, max_query_chars=400), text, as_of=AS_OF)
    by_url = {s.url: s.passages[0] for s in turn.sources}
    return turn, searches, by_url


async def test_by_default_the_search_request_is_what_it_was_and_a_date_sent_anyway_is_used_as_before():
    turn, searches, by_url = await dated_turn()
    assert searches.body() == {"query": "Which zorblat release does b11669 name?", **BODY_BEFORE}
    assert source_dates(by_url[UNREAD]) == "Search snippet; the page itself was not read; published 2026-11-01"
    assert source_dates(by_url[UNDATED]).endswith("; published 2026-11-01")  # the fill-in, as before T37
    assert "(per the search provider)" not in turn.block(turn.candidates)


async def test_snippets_asks_for_dates_and_shows_one_only_on_a_snippet_marked_as_the_providers():
    turn, searches, by_url = await dated_turn(result_dates="snippets")
    assert searches.body() == {"query": "Which zorblat release does b11669 name?", **BODY_BEFORE,
                               "include_published_date": True}
    assert source_dates(by_url[UNREAD]) == ("Search snippet; the page itself was not read; "
                                           "published 2026-11-01 (per the search provider)")
    assert "published" not in source_dates(by_url[UNDATED])  # a read page shows no date it does not state
    assert "published 2026-10-01T09:00:00Z" in source_dates(by_url[PAGE_A])  # its own, not the provider's
    assert "2026-11-01" not in source_dates(by_url[PAGE_A])
    assert turn.block(turn.candidates).count("(per the search provider)") == 1


@pytest.mark.parametrize("date", [None, "", 20261101])
async def test_a_result_without_a_usable_date_is_a_snippet_without_one(date):
    _, _, by_url = await dated_turn(date, result_dates="snippets")
    assert source_dates(by_url[UNREAD]) == "Search snippet; the page itself was not read"


async def test_a_long_provider_date_is_cut_and_still_says_whose_it_is():
    long = "Saturday, 1 November 2026 at 09:00:00 Coordinated Universal Time"
    _, _, by_url = await dated_turn(long, result_dates="snippets")
    line = source_dates(by_url[UNREAD])
    assert line.endswith(f"published {long[:40]}{PROVIDER_DATE}") and long[:41] not in line


async def test_switching_dates_on_does_not_reuse_a_search_cached_without_them():
    pipeline, searches, _ = web(fake_tavily(dated_results()), DATED_PAGES, **LIFETIMES)
    text = "Which zorblat release does b11669 name?"
    routed = route(text, WebMode.ON, max_query_chars=400)
    await pipeline.run(routed, text, as_of=AS_OF)
    again = await pipeline.run(routed, text, as_of=AS_OF)
    assert again.search_cached and len(searches.requests) == 1
    pipeline.apply(settings(result_dates="snippets", **LIFETIMES))  # as the page's switch does
    switched = await pipeline.run(routed, text, as_of=AS_OF)
    assert not switched.search_cached and len(searches.requests) == 2
    assert searches.body()["include_published_date"] is True


async def test_a_retry_after_a_restart_resends_the_providers_date_line(tmp_path):
    line = "Search snippet; the page itself was not read; published 2026-11-01 (per the search provider)"
    form = {"result_dates": "snippets"}
    plan, chat = iter(["fail"]), fake_llama_server()

    async def flaky(request):
        if request.url.path.endswith("/chat/completions") and next(plan, "ok") == "fail":
            return httpx.Response(503, headers={"content-type": "text/plain"}, content=b"")
        return await chat(request)

    async with serving(tmp_path, search=fake_tavily(dated_results()), pages=DATED_PAGES, web_settings=form,
                       local=flaky) as h:
        conversation = await h.conversation(web_mode="on")
        await h.send(conversation, "Which zorblat release does b11669 name?", "local")
        sent = h.last_user("local")
        assert line in sent
    async with serving(tmp_path, search=fake_tavily(dated_results()), pages=DATED_PAGES, local=flaky) as h:
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")  # the default setting now
        assert events(retried)[-1][0] == "completed"
        assert h.last_user("local") == sent and (h.searches.requests, h.fetches.requests) == ([], [])


# --- the page's switches ----------------------------------------------------------------------------------


async def test_both_switches_change_the_next_turn_and_refuse_an_unknown_value(tmp_path):
    async with serving(tmp_path, search=fake_tavily(dated_results()), pages=DATED_PAGES, **servers()) as h:
        view = (await h.client.get("/api/settings")).json()["web"]
        assert (view["fresh_pages"], view["result_dates"]) == ("cached", "off")
        for body in ({"fresh_pages": "always"}, {"result_dates": "pages"}):
            assert (await h.client.patch("/api/settings", json={"web": body})).status_code == 400
        changed = await h.client.patch("/api/settings", json={"web": {"fresh_pages": "recheck",
                                                                    "result_dates": "snippets"}})
        assert changed.status_code == 200
        assert {"web.fresh_pages", "web.result_dates"} <= set(changed.json()["changed"])
        conversation = await h.conversation(web_mode="on")
        await h.send(conversation, "Which zorblat release does b11669 name?", "local")
        assert h.searches.body()["include_published_date"] is True
        assert "(per the search provider)" in h.last_user("local")
