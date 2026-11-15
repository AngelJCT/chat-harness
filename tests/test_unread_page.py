"""A page that cannot be read gives its place to the next result (T36, DECISIONS D38), on fixture transports.

`[web] unread_page = "snippet"` (the default) is the behavior before T36: a failed page keeps its place and goes
as its search snippet. `"next_result"` requests the next result not yet requested, in one more round at most.
Every page that was not read cleanly carries a reason class, and an evaluation run record lists them.

These tests need pages that fail, so they run on fixtures only; nothing here is runnable against a live binding.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json

import httpx
import pytest

from chat_harness.evaluation.report import _page_lines, harness_summary
from chat_harness.evaluation.run import ARM_WEB_ON, run_harness
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.search.fetch import REASONS, Fetcher
from chat_harness.search.routing import WebMode, route
from support import fake_chat_server, fake_llama_server
from test_eval_harness import harness
from test_web_api import events, serving
from web_support import Clock, Recording, fake_tavily, result, settings, web

pytestmark = pytest.mark.anyio
AS_OF = dt.datetime(2026, 11, 14, 12, 0, 0, tzinfo=dt.timezone.utc)
ASKED = "What is the zorblat gasket torque?"
HTML = {"content-type": "text/html"}


def url(i: int) -> str:
    return f"https://site{i}.fixture.example/gasket"


def page(i: int) -> str:
    return (f"<html><head><title>Page {i}</title></head><body><p>The zorblat gasket torque is {i}0 Nm, "
            f"says site {i}.</p></body></html>")


def results(n: int) -> list[dict]:
    return [result(url(i), f"Result {i}", f"snippet {i}: zorblat gasket torque") for i in range(1, n + 1)]


FORBIDDEN = (403, HTML, b"forbidden")
PDF = (200, {"content-type": "application/pdf"}, b"%PDF-1.7")
NO_TEXT = "<html><head><title>App</title></head><body><script>render()</script><nav>Home</nav></body></html>"
# Five results; the second answers 403 and the third is a PDF: the brief's reproduction.
PAGES = {url(1): page(1), url(2): FORBIDDEN, url(3): PDF, url(4): page(4), url(5): page(5)}


def sites(urls) -> list[int]:
    return [int(u.split("//site")[1].split(".")[0]) for u in urls]


async def turn(pages: dict, n: int = 5, *, text: str = ASKED, mode: WebMode = WebMode.ON, search=None, **overrides):
    pipeline, searches, fetches = web(search or fake_tavily(results(n)), pages, **overrides)
    got = await pipeline.run(route(text, mode, max_query_chars=400), text, as_of=AS_OF)
    return got, searches, fetches


def kinds(got) -> dict[int, str]:
    return {sites([s.url])[0]: "snippet" if s.passages[0].snippet else "page" for s in got.sources}


# --- the replacement round ------------------------------------------------------------------------


async def test_by_default_a_failed_page_keeps_its_place_and_the_next_result_is_not_requested():
    got, _, fetches = await turn(PAGES)
    assert sites(fetches.urls) == [1, 2, 3, 4]
    assert kinds(got) == {1: "page", 4: "page", 2: "snippet", 3: "snippet", 5: "snippet"}
    assert [(f.status, f.reason, f.replacement) for f in got.fetches] == [
        ("fetched", None, False), ("failed", "http_403", False), ("failed", "content_type", False),
        ("fetched", None, False)]


async def test_the_next_result_is_requested_once_in_the_place_of_a_page_not_read():
    got, searches, fetches = await turn(PAGES, unread_page="next_result")
    assert sites(fetches.urls) == [1, 2, 3, 4, 5]  # one spare result for two unread pages: one replacement
    assert len(searches.requests) == 1  # the replacement comes from the results already returned
    assert kinds(got) == {1: "page", 4: "page", 5: "page", 2: "snippet", 3: "snippet"}  # the unread stay snippets
    assert [(sites([f.url])[0], f.replacement) for f in got.fetches] == [(1, False), (2, False), (3, False),
                                                                        (4, False), (5, True)]
    assert any("site 5" in p.text for p in got.candidates)


async def test_a_replacement_that_fails_is_not_replaced_and_no_page_is_requested_twice():
    pages = {url(1): page(1), url(2): FORBIDDEN, url(3): page(3), url(4): page(4), url(5): FORBIDDEN,
             url(6): page(6)}
    got, _, fetches = await turn(pages, 6, unread_page="next_result")
    assert sites(fetches.urls) == [1, 2, 3, 4, 5]  # result 6 would be a third round
    assert kinds(got)[5] == "snippet" and kinds(got)[6] == "snippet"
    assert got.fetches[-1].replacement and got.fetches[-1].reason == "http_403"


async def test_pages_read_stay_within_max_pages_and_requests_within_the_results():
    pages = {url(i): FORBIDDEN for i in (1, 2, 3)} | {url(i): page(i) for i in (4, 5, 6, 7, 8)}
    got, _, fetches = await turn(pages, 8, unread_page="next_result")
    assert sites(fetches.urls) == [1, 2, 3, 4, 5, 6, 7]  # three unread, so three more; result 8 is not needed
    read = [f for f in got.fetches if f.status == "fetched" and f.reason is None]
    assert len(read) == 4 == len([k for k in kinds(got).values() if k == "page"])  # max_pages of the fixture


async def test_a_fetched_page_with_no_text_gives_its_place_and_says_why():
    pages = {url(1): NO_TEXT, url(2): page(2), url(3): page(3), url(4): page(4), url(5): page(5)}
    off, _, fetched_off = await turn(pages)
    assert sites(fetched_off.urls) == [1, 2, 3, 4]
    assert (off.fetches[0].status, off.fetches[0].reason) == ("fetched", "no_text")  # recorded either way
    on, _, fetched_on = await turn(pages, unread_page="next_result")
    assert sites(fetched_on.urls) == [1, 2, 3, 4, 5]
    assert kinds(on) == {2: "page", 3: "page", 4: "page", 5: "page", 1: "snippet"}


async def test_an_old_copy_kept_after_a_failed_recheck_is_read_and_is_not_replaced():
    pages, clock = {url(i): page(i) for i in range(1, 6)}, Clock()
    pipeline, _, fetches = web(fake_tavily(results(5)), pages, clock=clock, unread_page="next_result")
    routed = route(ASKED, WebMode.ON, max_query_chars=400)
    await pipeline.run(routed, ASKED, as_of=AS_OF)
    assert sites(fetches.urls) == [1, 2, 3, 4]
    clock.now += 120  # past the fixture's page and search TTLs
    pages[url(2)] = (500, HTML, b"down")
    again = await pipeline.run(routed, ASKED, as_of=AS_OF)
    assert sites(fetches.urls)[4:] == [1, 2, 3, 4]  # rechecked; result 5 is still not requested
    stale = again.fetches[1]
    assert (stale.status, stale.reason, stale.replacement) == ("stale", "http_500", False)
    assert kinds(again)[2] == "page"


async def test_a_supplied_page_that_fails_is_replaced_only_when_the_turn_is_searched():
    supplied = "https://own.fixture.example/manual"
    text = f"Search for the zorblat gasket torque and read {supplied}"
    pages = {**{url(i): page(i) for i in range(1, 6)}, supplied: FORBIDDEN}
    got, _, fetches = await turn(pages, text=text, unread_page="next_result")
    assert got.route.search and fetches.urls[0] == supplied
    assert sites(fetches.urls[1:]) == [1, 2, 3, 4]  # the supplied page took a place; result 4 takes it back
    assert (got.fetches[0].status, got.fetches[0].reason) == ("failed", "http_403")  # reported as before
    assert got.fetches[-1].replacement

    alone = f"Summarize {supplied}"
    unsearched, searches, fetches = await turn(pages, text=alone, mode=WebMode.AUTO, unread_page="next_result")
    assert not unsearched.route.search and searches.requests == [] and fetches.urls == [supplied]
    assert "could not be fetched" in unsearched.why_none()


def second_search():
    """The first search finds three pages of one site; the second, with that site excluded, two of another."""
    one = [result(f"https://alpha.example/{i}", f"Alpha {i}", "zorblat gasket torque") for i in (1, 2, 3)]
    other = [result(f"https://beta.example/{i}", f"Beta {i}", "zorblat gasket torque") for i in (1, 2)]

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json={"query": body["query"],
                                         "results": other if body.get("exclude_domains") else one})

    text = "<html><head><title>{0}</title></head><body><p>The zorblat gasket torque is 40 Nm, says {0}.</p></body></html>"
    pages = {"https://alpha.example/1": FORBIDDEN, **{f"https://alpha.example/{i}": text.format(f"alpha {i}") for i in (2, 3)},
             **{f"https://beta.example/{i}": text.format(f"beta {i}") for i in (1, 2)}}
    return handler, pages


@pytest.mark.parametrize("form, extra", [("snippet", []), ("next_result", ["https://beta.example/1"])])
async def test_the_second_searchs_room_counts_pages_read_only_when_replacing(form, extra):
    search, pages = second_search()
    got, searches, fetches = await turn(pages, search=search, max_pages=3, corroboration="search", unread_page=form)
    assert len(searches.requests) == 2 and got.second.status == "ok"
    assert fetches.urls[3:] == extra  # before T36 the failed request had used the third place
    read = [f for f in got.fetches if f.status == "fetched"]
    assert len(read) == (3 if extra else 2)  # never more than max_pages


async def test_offline_nothing_is_requested_in_either_round():
    got, searches, fetches = await turn(PAGES, unread_page="next_result", enabled=False)
    assert (searches.requests, fetches.requests) == ([], []) and got.search_status == "failed"


# --- the reason classes -----------------------------------------------------------------------------


async def test_every_outcome_that_is_not_a_clean_read_has_a_class_from_the_fixed_list():
    async def serve(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/slow":
            await asyncio.sleep(5)
        if path == "/down":
            raise httpx.ConnectError("connection refused by the fixture")
        if path == "/reset":
            raise httpx.ReadError("reset by the fixture")
        if path == "/loop":
            return httpx.Response(302, headers={"location": "/loop"})
        if path == "/away":
            return httpx.Response(302, headers={"location": "ftp://files.example/x"})
        if path == "/pdf":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        if path == "/gone":
            return httpx.Response(404, headers=HTML, content=b"gone")
        return httpx.Response(200, headers=HTML, content=b"<p>fine</p>")

    fetcher = Fetcher(settings(fetch_timeout_s=0.2), transport=Recording(serve))
    paths = ["ok", "gone", "pdf", "slow", "down", "reset", "loop", "away"]
    got = await fetcher.fetch_all([f"https://x.example/{p}" for p in paths] + ["ftp://x.example/file", "http://[broken"])
    assert [(f.status, f.reason) for f in got] == [
        ("fetched", None), ("failed", "http_404"), ("failed", "content_type"), ("failed", "timeout"),
        ("failed", "connect"), ("failed", "other"), ("failed", "redirects"), ("refused", "refused"),
        ("refused", "refused"), ("refused", "refused")]
    fixed = {r for r in REASONS if r != "http_<code>"}
    assert all(f.reason is None or f.reason in fixed or f.reason.startswith("http_") for f in got)
    assert [f.detail for f in got[1:3]] == ["HTTP 404", "content type application/pdf is not fetched"]  # unchanged

    (private,) = await Fetcher(settings()).fetch_all(["http://127.0.0.1:9/secret"])  # the real address check
    assert (private.status, private.reason) == ("refused", "refused")


# --- through the API: the request, the stored turn, a retry, the switch -----------------------------


def servers():
    return {"local": fake_llama_server(), "hosted": fake_chat_server()}


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_replacement_pages_passages_reach_the_model_and_a_retry_requests_nothing(tmp_path, binding):
    async with serving(tmp_path, search=fake_tavily(results(5)), pages=PAGES,
                       web_settings={"unread_page": "next_result"}, **servers()) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, binding)
        assert events(response)[-1][0] == "completed"
        sent = h.last_user(binding)
        assert f"URL: {url(5)}" in sent and "says site 5" in sent
        assert f"URL: {url(2)}" in sent and "the page itself was not read" in sent  # still a snippet source
        described = next(d for k, d in events(response) if k == "turn")
        assert "3/5 pages read" in described["context"]
        assert [(f["reason"], f["replacement"]) for f in described["web"]["fetches"]] == [
            (None, False), ("http_403", False), ("content_type", False), (None, False), (None, True)]
        assert h.store.last_turn(conversation).web.pages_read == 3
        requested = len(h.fetches.requests)
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user(binding) == sent and len(h.fetches.requests) == requested


async def test_with_the_default_the_fifth_page_is_in_no_request(tmp_path):
    async with serving(tmp_path, search=fake_tavily(results(5)), pages=PAGES, **servers()) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        sent = h.last_user("local")
        assert "says site 5" not in sent and "snippet 5" in sent  # as before T36: its snippet only
        assert sites(h.fetches.urls) == [1, 2, 3, 4]
        assert "2/4 pages read" in next(d for k, d in events(response) if k == "turn")["context"]


async def test_the_page_switch_changes_the_next_turn_and_refuses_an_unknown_value(tmp_path):
    async with serving(tmp_path, search=fake_tavily(results(5)), pages=PAGES, **servers()) as h:
        assert (await h.client.get("/api/settings")).json()["web"]["unread_page"] == "snippet"
        refused = await h.client.patch("/api/settings", json={"web": {"unread_page": "always"}})
        assert refused.status_code == 400
        changed = await h.client.patch("/api/settings", json={"web": {"unread_page": "next_result"}})
        assert changed.status_code == 200 and changed.json()["web"]["unread_page"] == "next_result"
        assert "web.unread_page" in changed.json()["changed"]
        conversation = await h.conversation(web_mode="on")
        await h.send(conversation, ASKED, "local")
        assert sites(h.fetches.urls) == [1, 2, 3, 4, 5]


# --- the run record and the report ------------------------------------------------------------------

SET = """
[[question]]
id = "en-stable-01"
language = "en"
category = "stable"
question = "What is the zorblat gasket torque?"
gold = ["10 Nm"]
status = "confirmed"
"""


async def test_a_run_record_lists_each_page_with_its_class_and_the_report_counts_them(tmp_path):
    async with harness(tmp_path, search=fake_tavily(results(5)), pages=PAGES,
                       web_settings={"unread_page": "next_result"}) as (controller, _, _):
        questions = parse_question_set(SET).confirmed()
        records = [r async for r in run_harness(controller, "local", ARM_WEB_ON, questions)]
    fetches = records[0]["harness"]["fetches"]
    assert [(sites([f["url"]])[0], f["status"], f["reason"], f["replacement"]) for f in fetches] == [
        (1, "fetched", None, False), (2, "failed", "http_403", False), (3, "failed", "content_type", False),
        (4, "fetched", None, False), (5, "fetched", None, True)]
    assert fetches[1]["detail"] == "HTTP 403"
    pages = harness_summary(records)["pages"]
    assert (pages["requested"], pages["read"], pages["replacements"], pages["replacements_read"]) == (5, 3, 1, 1)
    assert dict(pages["reasons"]) == {"http_403": 1, "content_type": 1}
    lines = "\n".join(_page_lines(pages))
    assert "3 of 5 requested were read" in lines and "| http_403 | 1 |" in lines
    assert "| site2.fixture.example | 1 |" in lines

    before = [{**r, "harness": {k: v for k, v in r["harness"].items() if k != "fetches"}} for r in records]
    assert harness_summary(before)["pages"] is None and _page_lines(None) == []  # a record from before T36 reads
