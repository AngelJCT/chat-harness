"""Guards against invented sources (T18, DECISIONS D28), on fixture transports and synthetic stores.

The no-lookup note: a turn with no web block, after an answer that cited a stored source, carries a fixed note
after its message and before any memory, counted and required, and each attempt records whether it sent it.
The unsent-link rule (D8 rules 4): a link in an answer that is in nothing the attempt sent is flagged.

Provider-facing tests take the `provider` fixture, so `pytest --binding=<name>` runs them live. Their first,
cited turn always comes from a fixture binding, so a live run only answers the turns under test. Every text
here is synthetic: made-up words, `fixture.example` hosts, no real person's name.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness.context import NO_LOOKUP_NOTE, pack_context
from chat_harness.controller import Controller
from chat_harness.domain import ContextPolicy, ContextRefused, Message, Role
from chat_harness.grounding import UNSENT_LINK, Check, Flag, links, unsent_links, with_links
from chat_harness.policy import destination_of
from chat_harness.providers import make_adapter
from chat_harness.storage import migrations
from chat_harness.storage.store import ConversationStore
from support import adapter_for, drain, fake_chat_server, make_binding, transport
from test_conversation_delete import at_version
from test_web_api import ALLOWANCES, events, serving
from web_support import fake_tavily, result, web

pytestmark = pytest.mark.anyio

PAGE = "https://pages.fixture.example/quillwort"
HTML = """<!doctype html><html><head><title>The quillwort notes</title></head>
<body><main><p>The quillwort release added soil probes to the fernspire greenhouse tools.</p>
<p>It shipped after a long round of fernspire testing.</p></main></body></html>"""
SEARCH = fake_tavily([result(PAGE, "The quillwort notes", "The quillwort release added soil probes.")])
PAGES = {PAGE: HTML}
CITED = "The quillwort release added soil probes [S1]."
INVENTED = "https://arxiv.fixture.example/abs/2506.21173"
SKIPPED = "Are you sure that it exists?"  # Auto does not search a message whose subject is only a pronoun
EXECUTION = {**ALLOWANCES, "max_attempts_per_turn": 2}
SYSTEM = "Answer about quillwort plainly."


def completed_check(response: httpx.Response) -> dict:
    return next(d for k, d in events(response) if k == "completed")["check"]


def seed_reply(body: dict) -> str:
    """Cites S1 when this turn sent sources, as a model reading them would; nothing to cite otherwise."""
    return CITED if "[S1]" in body["messages"][-1]["content"] else "Nothing to cite here."


class Setup:
    """A synthetic store and a controller with a fixture `seed` binding (for the cited first turn) and the binding
    under test (`answer`): a fixture one, or the live binding of `--binding`."""

    def __init__(self, tmp_path, provider, *, guards: bool = True, seed=seed_reply, answer_handler=None) -> None:
        self.provider = provider
        self.seed = make_binding("seed", execution=EXECUTION)
        if provider is not None and provider.live:
            self.answer = provider.adapter.binding
            self.transport = provider.transport
            answer_adapter = lambda b: make_adapter(b, transport=self.transport)  # noqa: E731 (its credentials)
        else:
            self.answer = make_binding("answer", execution=EXECUTION, capabilities={"stream_usage": "supported"})
            self.transport = (provider.transport if provider is not None and answer_handler is None
                              else transport(answer_handler or fake_chat_server()))
            answer_adapter = lambda b: adapter_for(b, self.transport)  # noqa: E731
        self.seed_transport = transport(fake_chat_server(reply=seed))
        self.pipeline, self.searches, _ = web(SEARCH, PAGES)
        self.store = ConversationStore.open(tmp_path / "chat.db", synthetic=True)
        self.controller = Controller(
            self.store, {"seed": self.seed, self.answer.name: self.answer}, web=self.pipeline, source_guards=guards,
            make=lambda b: adapter_for(b, self.seed_transport) if b.name == "seed" else answer_adapter(b))

    async def turn(self, cid: str, text: str, binding: str):
        turn = await self.controller.new_turn(cid, text, binding)
        try:
            await drain(turn.dispatch())
        finally:
            self.controller.release(turn)
        return self.store.last_turn(cid)

    async def cited_conversation(self, *, memory: bool = False) -> str:
        """A conversation whose first answer cites a stored source; the binding under test may send to it."""
        cid = self.store.create_conversation(SYSTEM, web_mode="on", memory_enabled=memory).id
        first = await self.turn(cid, "What did the quillwort release add?", "seed")
        assert self.store.answer_check(first.answer_attempt_id).checked == 1  # it cited S1, which was sent
        destination = destination_of(self.answer)
        if not destination.local and destination.host != destination_of(self.seed).host:
            self.store.grant(cid, destination.host)  # the live provider, for this synthetic conversation only
        return cid

    def last_request(self) -> list[dict]:
        return self.transport.bodies[-1]["messages"]

    async def close(self) -> None:
        await self.controller.shutdown()
        self.store.close()


@pytest.fixture
async def setup(tmp_path, provider):
    s = Setup(tmp_path, provider)
    yield s
    await s.close()


def note_attempts(store: ConversationStore, turn_id: str) -> list[bool | None]:
    return [a.no_lookup_note for a in store.attempts(turn_id)]


# --- when the note is sent ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["off", "auto"])
async def test_a_turn_with_no_web_block_after_a_cited_answer_carries_the_note(setup, mode):
    cid = await setup.cited_conversation()
    setup.store.set_web_mode(cid, mode)
    record = await setup.turn(cid, SKIPPED, setup.answer.name)
    assert not record.web.searched  # Off, or Auto's pronoun skip: no web block
    user = setup.last_request()[-1]
    assert user["role"] == "user" and user["content"] == f"{SKIPPED}\n\n{NO_LOOKUP_NOTE}"
    assert note_attempts(setup.store, record.id) == [True]


async def test_the_note_goes_after_the_message_and_before_memory_and_never_in_the_system_message(setup):
    cid = await setup.cited_conversation(memory=True)
    setup.controller.remember("The quillwort ledger is kept in the fernspire shed.", conversation_id=cid)
    setup.store.set_web_mode(cid, "off")
    await setup.turn(cid, "Where is the quillwort ledger kept?", setup.answer.name)
    request = setup.last_request()
    assert request[0] == {"role": "system", "content": SYSTEM}
    assert all(NO_LOOKUP_NOTE not in m["content"] for m in request[:-1])  # system prompt and history
    content = request[-1]["content"]
    assert content.startswith("Where is the quillwort ledger kept?\n\n" + NO_LOOKUP_NOTE)
    if setup.answer.execution.memory_limit_tokens is not None:  # a live binding may have no memory allowance
        assert content.index(NO_LOOKUP_NOTE) < content.index("[Saved notes")


async def test_the_note_is_counted_in_the_admitted_input(setup):
    cid = await setup.cited_conversation()
    setup.store.set_web_mode(cid, "off")
    record = await setup.turn(cid, SKIPPED, setup.answer.name)
    sent = [Message(Role(m["role"]), m["content"]) for m in setup.last_request()]
    [attempt] = setup.store.attempts(record.id)
    adapter = setup.controller.adapter(setup.answer.name)
    assert attempt.admitted_input.value == (await adapter.count_input(sent)).value  # the full request, note included
    without = [*sent[:-1], Message(Role.USER, SKIPPED)]
    assert attempt.admitted_input.value > (await adapter.count_input(without)).value


# --- when it is not sent --------------------------------------------------------------------------


async def test_a_searched_turn_carries_its_web_block_and_no_note(setup):
    cid = await setup.cited_conversation()
    record = await setup.turn(cid, "What did the quillwort release add?", setup.answer.name)  # Web is On
    assert record.web.searched
    content = setup.last_request()[-1]["content"]
    assert NO_LOOKUP_NOTE not in content and "[Web sources for the message above." in content
    assert note_attempts(setup.store, record.id) == [False]


@pytest.mark.parametrize("first", ["Nothing to cite here.", "It has soil probes [S9]."])  # no source, unknown source
async def test_no_note_when_no_earlier_answer_cites_a_stored_source(tmp_path, provider, first):
    s = Setup(tmp_path, provider, seed=lambda body: first)
    try:
        cid = s.store.create_conversation(web_mode="off").id
        await s.turn(cid, "Tell me about the quillwort release.", "seed")
        if not destination_of(s.answer).local and destination_of(s.answer).host != destination_of(s.seed).host:
            s.store.grant(cid, destination_of(s.answer).host)
        record = await s.turn(cid, SKIPPED, s.answer.name)
        assert all(NO_LOOKUP_NOTE not in m["content"] for m in s.last_request())
        assert note_attempts(s.store, record.id) == [False]
    finally:
        await s.close()


async def test_a_controller_without_source_guards_packs_and_checks_as_before(tmp_path):
    """Evaluation runs build their own controller: by default it sends no note and runs no link rule."""
    s = Setup(tmp_path, None, guards=False, answer_handler=fake_chat_server(reply=lambda b: f"See {INVENTED} [t1:S1]."))
    try:
        cid = await s.cited_conversation()
        s.store.set_web_mode(cid, "off")
        record = await s.turn(cid, SKIPPED, s.answer.name)
        assert s.last_request()[-1]["content"] == SKIPPED
        assert note_attempts(s.store, record.id) == [False]
        check = s.store.answer_check(record.answer_attempt_id)
        assert check.unsent is None and "unsent" not in check.label()
    finally:
        await s.close()


# --- counting, refusal and retries ---------------------------------------------------------------------


async def test_a_request_that_cannot_fit_the_note_is_refused():
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    alone = (await adapter.count_input([Message(Role.USER, SKIPPED)])).value
    noted = (await adapter.count_input([Message(Role.USER, f"{SKIPPED}\n\n{NO_LOOKUP_NOTE}")])).value
    assert alone < noted
    policy = ContextPolicy(working_limit_tokens=alone + 64 + 32, soft_limit_tokens=None, safety_margin_tokens=32,
                           reserve_tokens=64)  # the message alone fits exactly
    pack = await pack_context(adapter.count_input, policy, system=None, history=(), current=SKIPPED)
    assert pack.input_count.value == alone and not pack.no_lookup_note
    with pytest.raises(ContextRefused, match="over the input allowance"):
        await pack_context(adapter.count_input, policy, system=None, history=(), current=SKIPPED, no_lookup_note=True)


async def test_a_retry_carries_the_note_again_and_each_attempt_records_it(tmp_path):
    ok = fake_chat_server()
    calls = []

    async def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(500, json={"error": {"message": "fixture: try again"}})
        return await ok(request)

    s = Setup(tmp_path, None, answer_handler=flaky)
    try:
        cid = await s.cited_conversation()
        s.store.set_web_mode(cid, "off")
        record = await s.turn(cid, SKIPPED, s.answer.name)
        assert record.answer_message_id is None
        retry = await s.controller.retry_turn(cid)
        try:
            await drain(retry.dispatch())
        finally:
            s.controller.release(retry)
        assert [b["messages"][-1]["content"] for b in s.transport.bodies] == [f"{SKIPPED}\n\n{NO_LOOKUP_NOTE}"] * 2
        assert note_attempts(s.store, record.id) == [True, True]
    finally:
        await s.close()


# --- the unsent-link rule ---------------------------------------------------------------------------


@pytest.mark.parametrize("sent_in_prompt", [False, True], ids=["invented", "sent"])
async def test_bare_link_is_checked_without_passages_or_citations(tmp_path, sent_in_prompt):
    answer = f"See {INVENTED}."
    system = f"The project reference is {INVENTED}." if sent_in_prompt else SYSTEM
    async with serving(tmp_path, synthetic=True, hosted=fake_chat_server(reply=lambda _: answer)) as h:
        cid = await h.conversation(system_prompt=system, web_mode="off", memory_enabled=False)
        check = completed_check(await h.send(cid, "Where can I read the paper?", "hosted"))
        [turn] = (await h.client.get(f"/api/conversations/{cid}")).json()["turns"]
        assert turn["sources"] == turn["citations"] == []
        assert turn["check"] == check
        expected = [] if sent_in_prompt else [{
            "kind": "unsent_link", "start": answer.index(INVENTED), "end": len(answer) - 1, "detail": UNSENT_LINK,
        }]
        assert check is not None
        assert check["flags"] == expected
        assert check["unsent_links"] == len(expected)
        assert check["checked"] == check["unsupported"] == check["uncited"] == check["unknown_citations"] == 0


async def test_an_invented_link_is_flagged_and_links_that_were_sent_are_not(tmp_path):
    note_link = "https://notes.fixture.example/ledger"
    user_link = "https://user.fixture.example/q?id=7"

    def reply(body: dict) -> str:
        return (f"The earlier source is [the notes]({PAGE}) [t1:S1]. You linked {user_link}. "
                f"The ledger note is at {note_link}. The paper is at {INVENTED}.")

    s = Setup(tmp_path, None, answer_handler=fake_chat_server(reply=reply))
    try:
        cid = await s.cited_conversation(memory=True)
        s.controller.remember(f"The quillwort ledger is at {note_link}", conversation_id=cid)
        s.store.set_web_mode(cid, "off")
        record = await s.turn(cid, f"Is the quillwort ledger at {user_link}?", s.answer.name)
        sent = "\n".join(m["content"] for m in s.last_request())
        assert PAGE in sent and note_link in sent and user_link in sent and INVENTED not in sent
        answer = s.store.exchanges(cid)[-1][1].content
        check = s.store.answer_check(record.answer_attempt_id)
        assert check.unsent == 1
        assert [(f.kind, answer[f.start:f.end], f.detail) for f in check.flags if f.kind == "unsent_link"] == [
            ("unsent_link", INVENTED, UNSENT_LINK)]
        assert check.label().endswith(", 1 unsent link (digits and links only; passing is not verification)")
        # The request is not stored, so a recheck carries the stored link result over unchanged.
        rechecked = s.store.recheck_answer(record.id, answer)
        assert rechecked.unsent == 1
        assert [f for f in rechecked.flags if f.kind == "unsent_link"] == [
            f for f in check.flags if f.kind == "unsent_link"]
        assert rechecked == check  # same rules, same answer: the same check
    finally:
        await s.close()


def test_links_trim_punctuation_keep_balanced_brackets_and_cover_a_whole_markdown_link():
    text = ("See (https://a.fixture.example/p.html), https://b.fixture.example/Foo_(bar). "
            "and **https://c.fixture.example/x**; [docs](https://D.Fixture.Example/Path) <https://e.fixture.example>")
    assert [(text[a:b], url) for a, b, url in links(text)] == [
        ("https://a.fixture.example/p.html", "https://a.fixture.example/p.html"),
        ("https://b.fixture.example/Foo_(bar)", "https://b.fixture.example/Foo_(bar)"),
        ("https://c.fixture.example/x", "https://c.fixture.example/x"),
        ("[docs](https://D.Fixture.Example/Path)", "https://D.Fixture.Example/Path"),
        ("https://e.fixture.example", "https://e.fixture.example"),
    ]


def test_scheme_and_host_match_in_any_case_and_the_rest_must_match_exactly():
    sent = ["Source: HTTPS://d.fixture.example/Path and https://a.fixture.example/p.html."]
    assert unsent_links("[docs](https://D.Fixture.Example/Path)", sent) == ()
    assert unsent_links("https://a.fixture.example/p.html", sent) == ()
    assert [f.kind for f in unsent_links("https://d.fixture.example/path", sent)] == ["unsent_link"]  # path case
    assert [f.kind for f in unsent_links("https://a.fixture.example/p.html#top", sent)] == ["unsent_link"]
    assert unsent_links("no links here", sent) == ()


def test_a_rules_4_check_counts_and_labels_its_links_and_a_rules_3_check_keeps_its_label():
    numbers = Check(2, 1, 0, 0, (Flag(0, 5, "unsupported", "not in S1: 3"),))
    assert numbers.label() == ("number check: 2 cited sentences checked, 1 unsupported, 0 uncited, 0 unknown "
                               "citations (digits only; passing is not verification)")
    both = with_links(numbers, unsent_links("x https://z.fixture.example/a", []))
    assert both.unsent == 1 and [f.kind for f in both.flags] == ["unsupported", "unsent_link"]
    assert both.label() == ("number check: 2 cited sentences checked, 1 unsupported, 0 uncited, 0 unknown "
                            "citations, 1 unsent link (digits and links only; passing is not verification)")
    assert with_links(numbers, ()).label().endswith(", 0 unsent links (digits and links only; passing is not verification)")
    assert both.flagged() == 2 and numbers.flagged() == 1


# --- the turn-4 shape through the API, and the store -------------------------------------------------------


def turn_four(body: dict) -> str:
    """The reviewed conversation's shape: the first turn cites its source; the turn after an Auto skip copies
    the stub's form with a source that was never sent."""
    if "[S1]" in body["messages"][-1]["content"]:
        return CITED
    return f"Yes. t2:S10 The quillwort paper — {INVENTED} · Fetched 2026-11-07 17:13 UTC [t1:S1]."


async def test_the_turn_4_shape_shows_the_note_the_flag_and_the_counts_and_delete_clears_the_flag(tmp_path):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES,
                       hosted=fake_chat_server(reply=turn_four)) as h:
        cid = await h.conversation(web_mode="auto", memory_enabled=False)
        await h.send(cid, "What did the quillwort release add?", "hosted")  # Auto searches: a version word
        check = completed_check(await h.send(cid, SKIPPED, "hosted"))
        assert h.last_user("hosted").endswith(NO_LOOKUP_NOTE)
        assert (check["unsent_links"], [f["kind"] for f in check["flags"] if f["kind"] == "unsent_link"]) == (
            1, ["unsent_link"])
        turns = (await h.client.get(f"/api/conversations/{cid}")).json()["turns"]
        assert turns[1]["check"]["unsent_links"] == 1 and turns[0]["check"]["unsent_links"] == 0
        diagnostics = (await h.client.get(f"/api/turns/{turns[1]['id']}/diagnostics")).json()
        assert [a["no_lookup_note"] for a in diagnostics["attempts"]] == [True]
        assert (await h.client.delete(f"/api/conversations/{cid}")).status_code == 200
        details = h.store._conn.execute(
            "SELECT detail FROM answer_flags WHERE kind = 'unsent_link'").fetchall()
        assert details and all(d[0] is None for d in details)


async def test_an_older_store_reads_not_recorded_and_its_flags_table_takes_the_new_kind(tmp_path):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES,
                       hosted=fake_chat_server(reply=lambda b: CITED)) as h:
        cid = await h.conversation(web_mode="on", memory_enabled=False)
        await h.send(cid, "What did the quillwort release add?", "hosted")
        h.store.checkpoint()
    at_version(tmp_path / "chat.db", tmp_path / "v14.db", 14)
    with closing(sqlite3.connect(tmp_path / "v14.db")) as db:
        kind = db.execute("SELECT sql FROM sqlite_master WHERE name = 'answer_flags'").fetchone()[0]
        assert "'unsent_link'" not in kind
    with ConversationStore.open(tmp_path / "v14.db") as store:
        [turn] = store.turns(cid)
        assert note_attempts(store, turn.id) == [None]
        check = store.answer_check(turn.answer_attempt_id)
        assert check.unsent is None and check.label().endswith("(digits only; passing is not verification)")
        kind = store._conn.execute("SELECT sql FROM sqlite_master WHERE name = 'answer_flags'").fetchone()[0]
        assert "CHECK (kind != '')" in kind  # since v18 the kinds are listed in code (grounding.FLAG_KINDS)
        assert store._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == migrations.LATEST
