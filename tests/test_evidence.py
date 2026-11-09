"""Evidence storage, citations, and the D8 check (T8), through the HTTP API and the store, on fixtures.

The exit condition, through an OpenAI-shaped hosted binding and a llama-server
binding: every rendered citation resolves to a stored passage or is shown as
unknown; snippet and stale sources stay labeled; an earlier turn's omitted
passage or an unknown id never supports a sentence; D8 flags a number missing
from the cited passages and a number with no citation, and records the counts
per attempt; a later turn's history carries turn-scoped aliases and stubs;
after a restart a retry resends the stored passages with no search.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import sqlite3

import pytest

from chat_harness.context import Pack
from chat_harness.controller import Controller, RetryRefused
from chat_harness.domain import Exactness, Message, Role, TokenCount
from chat_harness.search.passages import Passage, Source, select
from chat_harness.search.pipeline import WebTurn, source_dates
from chat_harness.search.routing import Route, WebMode
from chat_harness.storage.store import ConversationStore, StoreRecorder, WebRecord
from chat_harness.turn import Turn
from support import adapter_for, drain, fake_chat_server, fake_llama_server, make_binding, transport
from test_web_api import ALLOWANCES, QUESTION, events, serving
from web_support import HTML_A, HTML_B, PAGE_A, PAGE_B, PAGE_MISSING, RESULTS, fake_tavily, result

pytestmark = pytest.mark.anyio

FIRST = ("The b11669 release added slot erase [S1]. It shipped in 2031 [S1]. It has 42 slots. "
         "Another build is b11670 [S9].")
SECOND = "Earlier I cited b11669 [t1:S1]. Now b11669 again [S1]."


def scripted(body: dict) -> str:
    """The first turn's answer, then the second's (the second request carries the first as history)."""
    users = sum(1 for m in body["messages"] if m["role"] == "user")
    return FIRST if users == 1 else SECOND


def servers():
    return {"hosted": fake_chat_server(reply=scripted), "local": fake_llama_server(reply=scripted)}


def completed(response) -> dict:
    return next(d for k, d in events(response) if k == "completed")


def turn_event(response) -> dict:
    return next(d for k, d in events(response) if k == "turn")


def by_alias(sources: list[dict]) -> dict[str, dict]:
    return {alias: s for s in sources for alias in s["aliases"]}


# --- exit condition -----------------------------------------------------------------------------


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_citations_resolve_checks_are_recorded_and_history_is_turn_scoped(tmp_path, binding):
    async with serving(tmp_path, **servers()) as h:
        conversation = await h.conversation()
        first = await h.send(conversation, QUESTION, binding)
        second = await h.send(conversation, QUESTION, binding)
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"]
        second_request = h.transports[binding].bodies[-1]["messages"]

    sources = by_alias(turn_event(first)["web"]["sources"])
    done = completed(first)
    assert {k: done["check"][k] for k in ("checked", "unsupported", "uncited", "unknown_citations")} == {
        "checked": 3, "unsupported": 2, "uncited": 1, "unknown_citations": 1}
    flagged = [(f["kind"], FIRST[f["start"]:f["end"]]) for f in done["check"]["flags"]]
    assert flagged == [
        ("unsupported", "It shipped in 2031 [S1]."),
        ("uncited", "It has 42 slots."),
        ("unsupported", "Another build is b11670 [S9]."),
        ("unknown_citation", "S9"),
    ]
    # Every rendered citation resolves to the source sent under that alias, or is unknown (never a link).
    resolved = [(c["alias"], c["status"], c["url"]) for c in done["citations"]]
    assert resolved == [("S1", "current", sources["S1"]["url"])] * 2 + [("S9", "unknown", None)]

    # The second request's history: the first answer with turn-scoped citations and a stub per source.
    prior = second_request[-2]["content"]
    assert prior.startswith(FIRST.replace("[S1]", "[t1:S1]").replace("[S9]", "[t1:S9]") + "\n\n")
    assert "[Sources cited above: id, title and link only. Their passages are not in this request.]" in prior
    assert f"t1:S1 {sources['S1']['title']} — {sources['S1']['url']} · " in prior
    assert "t1:S9 — no such source was sent" in prior
    assert "[S1] " in second_request[-1]["content"]  # this turn's own sources are S1... again

    # An earlier turn's source resolves but supports nothing in this answer.
    later = completed(second)
    assert (later["check"]["checked"], later["check"]["unsupported"], later["check"]["unknown_citations"]) == (2, 1, 0)
    assert [(c["turn"], c["alias"], c["status"]) for c in later["citations"]] == [(1, "S1", "earlier"), (2, "S1", "current")]
    assert "cites no passage of this turn" in later["check"]["flags"][0]["detail"]

    # Stored turns carry the same sources, check, and citations; the answer text is as written.
    assert stored[0]["answer_text"] == FIRST
    assert by_alias(stored[0]["sources"]) == sources
    assert stored[0]["check"] == done["check"] and stored[0]["citations"] == done["citations"]
    assert stored[1]["check"] == later["check"]


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_snippets_are_labeled_when_sent_and_when_stored(tmp_path, binding):
    async with serving(tmp_path, **servers()) as h:
        conversation = await h.conversation()
        live = turn_event(await h.send(conversation, QUESTION, binding))["web"]["sources"]
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]["sources"]

    for sources in (live, stored):
        [snippet] = [s for s in sources if s["url"] == PAGE_MISSING]
        assert (snippet["snippet"], snippet["fetched_at"]) == (True, None)
        assert snippet["dates"].startswith("Search snippet; the page itself was not read")
    assert live == stored


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_after_a_restart_a_retry_resends_the_stored_passages_without_searching(tmp_path, binding):
    async with serving(tmp_path, **servers()) as h:
        conversation = await h.conversation()
        await h.send(conversation, QUESTION, binding)
        sent = h.last_user(binding)

    async with serving(tmp_path, **servers()) as h:  # a restart: nothing fetched is in memory
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user(binding) == sent  # the same envelope, passages, and aliases
        assert (h.searches.requests, h.fetches.requests) == ([], [])
        assert "no new search" in turn_event(retried)["context"]


# --- snapshots ------------------------------------------------------------------------------------


def rows(tmp_path, sql: str) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(tmp_path / "chat.db")) as conn:
        return conn.execute(sql).fetchall()


GARDEN = "https://garden.fixture.example/beds"
SEARCH = fake_tavily([*RESULTS, result(GARDEN, "Raised beds", "Soil and compost")])
PAGES = {PAGE_A: HTML_A, PAGE_B: HTML_B, GARDEN: "<html><body><p>Soil, compost, and raised beds.</p></body></html>"}


async def test_whole_pages_are_stored_once_and_a_changed_page_is_a_new_snapshot(tmp_path):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, **servers()) as h:
        await h.send(await h.conversation(), QUESTION, "hosted")
        await h.send(await h.conversation(), QUESTION, "hosted")  # the same content: the same snapshots
    gardening = rows(tmp_path, "SELECT p.text FROM evidence_passages p JOIN evidence e ON e.id = p.evidence_id "
                               f"WHERE e.url = '{PAGE_B}'")
    assert any("gardening" in t for (t,) in gardening)  # never a candidate, still stored: whole pages
    assert rows(tmp_path, "SELECT url, kind, COUNT(*) FROM evidence GROUP BY url, kind ORDER BY url") == [
        (PAGE_A, "page", 1), (GARDEN, "page", 1), (PAGE_MISSING, "snippet", 1), (PAGE_B, "page", 1)]
    assert rows(tmp_path, "SELECT COUNT(*) FROM turn_evidence te JOIN evidence_passages p ON p.id = te.passage_id "
                          f"JOIN evidence e ON e.id = p.evidence_id WHERE e.url = '{GARDEN}'") == [(0,)]

    changed = HTML_A.replace("added an erase action", "added an erase action and a reload action")
    async with serving(tmp_path, search=SEARCH, pages={**PAGES, PAGE_A: changed}, **servers()) as h:
        await h.send(await h.conversation(), QUESTION, "hosted")
    assert rows(tmp_path, f"SELECT COUNT(*) FROM evidence WHERE url = '{PAGE_A}'") == [(2,)]
    assert rows(tmp_path, "SELECT COUNT(DISTINCT turn_id) FROM turn_evidence") == [(3,)]


@pytest.mark.parametrize("sql", [
    "UPDATE evidence SET title = 'edited'",
    "DELETE FROM evidence_passages",
    "UPDATE turn_evidence SET alias = 'S9'",
    "DELETE FROM answer_checks",
    "UPDATE answer_flags SET detail = 'edited'",
])
async def test_evidence_and_checks_are_written_once(tmp_path, sql):
    async with serving(tmp_path, **servers()) as h:
        await h.send(await h.conversation(), QUESTION, "hosted")
    with contextlib.closing(sqlite3.connect(tmp_path / "chat.db")) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="written once|kept"):
            conn.execute(sql)


# --- labels kept, and turns stored before v7 ------------------------------------------------------


async def test_context_field_selection_persists_whole_source_and_replays_original_passage(tmp_path):
    binding = make_binding("local", execution=ALLOWANCES)
    passages = tuple(Passage(PAGE_A, "Observatory history", text, False, "2026-10-20T08:00:00+00:00",
                             "2026-10-01", None) for text in (
        "Observatory opening > Observatory opening\nContact the museum.",
        "History\nThe observatory opening took place in 1997, after construction ended.",
        "Garden\nFlowers bloom near the entrance.",
    ))
    source = Source(PAGE_A, passages)
    selected = tuple(select("observatory opening", [source], 2, context_fields=True))
    web = WebTurn(Route(WebMode.ON, True, "synthetic selection fixture", "observatory opening"),
                  dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC", candidates=selected,
                  sources=(source,), provider_host="search.invalid", search_status="ok", results=1)
    policy = binding.context_policy()
    # Only the first candidate fits this synthetic admission. No provider is called.
    pack = Pack((), TokenCount(1, "fixture", Exactness.ESTIMATE), policy, 0, 0,
                web=web, evidence=selected[:1])
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation = store.create_conversation(memory_enabled=False).id
        record = store.admit_turn(conversation, "observatory opening", binding, context=policy,
                                  web=WebRecord.of(pack), evidence=pack)

    with ConversationStore.open(tmp_path / "chat.db") as store:
        [sent] = store.turn_sources(record.id)
        assert sent.alias == "S1" and sent.passage == passages[1]
        restored = Controller(store, {"local": binding})._retried_web(store.get_turn(record.id))
        assert restored.restored and restored.candidates == (passages[1],)
        assert restored.block(restored.candidates) == web.block(selected[:1])
    assert rows(tmp_path, "SELECT text FROM evidence_passages ORDER BY ordinal") == [(p.text,) for p in passages]
    assert rows(tmp_path, "SELECT rank, alias FROM turn_evidence ORDER BY rank") == [(1, "S1"), (2, None)]


def admitted(store: ConversationStore, binding, passages: tuple[Passage, ...], *, stored: bool = True):
    """Admit a searched turn that sent `passages`, as the controller would (fixture values)."""
    sources = tuple(Source(p.url, (p,)) for p in passages)
    route = Route(WebMode.ON, True, "on for this conversation", "q")
    web = WebTurn(route, dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC", provider_host="search.invalid",
                  search_status="ok", results=len(passages), candidates=passages, sources=sources)
    policy = binding.context_policy()
    pack = Pack((), TokenCount(1, "fixture", Exactness.ESTIMATE), policy, 0, 0, web=web, evidence=passages)
    conversation = store.create_conversation().id
    return store.admit_turn(conversation, "q", binding, context=policy, web=WebRecord.of(pack),
                            evidence=pack if stored else None), pack


async def test_a_stale_copy_stays_labeled_in_storage(tmp_path):
    binding = make_binding("hosted", execution=ALLOWANCES)
    stale = Passage(PAGE_A, "Old copy", "b11669 text", False, "2026-10-20T08:00:00+00:00", None, None, stale=True)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        record, _ = admitted(store, binding, (stale,))
        [source] = store.turn_sources(record.id)
    assert (source.alias, source.passage) == ("S1", stale)
    assert source_dates(source.passage).startswith("Old copy fetched 2026-10-20 08:00 UTC; rechecking it failed")


async def test_a_turn_whose_sources_were_not_stored_says_so_and_cannot_be_retried(tmp_path):
    binding = make_binding("hosted", execution=ALLOWANCES)
    passage = Passage(PAGE_A, "Releases", "b11669 text", False, "2026-10-20T08:00:00+00:00", None, None)
    adapter = adapter_for(binding, transport(fake_chat_server(reply=lambda body: "Built in 1898 [S1].")))
    with ConversationStore.open(tmp_path / "chat.db") as store:
        record, pack = admitted(store, binding, (passage,), stored=False)  # as a turn from before v7
        turn = Turn(adapter, [Message(Role.USER, "q")], conversation_id=record.conversation_id, turn_id=record.id,
                    budget=record.budget, recorder=StoreRecorder(store))
        await drain(turn.dispatch())
        [(_, answer)] = store.exchanges(record.conversation_id, as_sent=True)
        controller = Controller(store, {"hosted": binding}, make=lambda b: adapter)
        with pytest.raises(RetryRefused, match="predates evidence storage"):
            await controller.retry_turn(record.conversation_id)
    assert answer.content.startswith("Built in 1898 [t1:S1].\n\n")
    assert "t1:S1 — not stored (that turn predates evidence storage)" in answer.content


def test_a_cited_range_goes_into_history_turn_scoped_with_a_stub_per_alias_it_names():
    """T19 (D8 rules 5): [S1–S3] names S1, S2 and S3; the history carries a stub for each, resolved or not."""
    from chat_harness.storage.evidence import Aliases, TurnSource, as_history

    def source(alias: str) -> TurnSource:
        passage = Passage(f"https://docs.fixture.example/{alias}", f"Page {alias}", "text", False,
                          "2026-10-20T08:00:00+00:00", None, None)
        return TurnSource(1, alias, f"p{alias}", f"e{alias}", passage)

    known = Aliases({(1, "S1"): source("S1"), (1, "S2"): source("S2")}, frozenset())
    text = as_history("Slot erase shipped [S1–S3]. Faster too [any of S2-S3].", 1, known)
    assert text.startswith("Slot erase shipped [t1:S1–t1:S3]. Faster too [any of t1:S2-t1:S3].\n\n")
    assert "t1:S1 Page S1 — https://docs.fixture.example/S1 · " in text
    assert "t1:S2 Page S2 — https://docs.fixture.example/S2 · " in text
    assert "t1:S3 — no such source was sent" in text
    assert text.count("t1:S2 Page") == 1  # named by both markers, listed once
