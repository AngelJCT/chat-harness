"""Turn flow additions of 2026-11-12, on fixture transports with synthetic content.

- T17c: a turn with web work reports its stages before `turn`; a refusal after the first stage is a
  `refused` event with the body an HTTP refusal has.
- T28 (`[web] release_model`): the local pool is lent during the search and the page reads.
- T29 (`[context]`): the stepped history window and the history digest.
- T30 (`[web] pronoun_subject`): a pronoun's subject from the previous searched turn.
- T31: switchable settings changed while the app runs.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from chat_harness.context import DIGEST_CHARS, DIGEST_MESSAGES, pack_context
from chat_harness.controller import Busy
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import Capability, CapabilityError, ContextPolicy, ContextRefused, Message, Role
from chat_harness.pool import LocalPool
from chat_harness.search.routing import WebMode, route, with_subject
from support import fake_llama_server
from test_web_api import QUESTION, events, serving
from web_support import fake_tavily, result

pytestmark = pytest.mark.anyio

INSTITUTE = "https://zorvale.fixture.example/about"
PAGES = {INSTITUTE: "<html><head><title>Zorvale Institute</title></head><body><h1>Zorvale Institute</h1>"
                    "<p>The Zorvale Institute was founded in 1987 and publishes a yearly tide atlas.</p>"
                    "<p>Marisol Quintero has led the Zorvale Institute since 2019.</p></body></html>"}
FOUND = [result(INSTITUTE, "Zorvale Institute", "The Zorvale Institute publishes a tide atlas")]
FIRST = "What does the Zorvale Institute publish?"


def queries(h) -> list[str]:
    return [json.loads(r.content)["query"] for r in h.searches.requests]


# --- T17c: stages ------------------------------------------------------------------------------------


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_a_turn_with_web_work_reports_its_stages_before_the_turn(tmp_path, binding):
    async with serving(tmp_path) as h:
        conversation = await h.conversation()
        stream = events(await h.send(conversation, QUESTION, binding))
        kinds = [k for k, _ in stream]
        stages = [d for k, d in stream if k == "stage"]
        assert kinds[: len(stages) + 1] == ["stage"] * len(stages) + ["turn"] and kinds[-1] == "completed"
        assert stages == [{"stage": "searching", "host": "search.fixture.invalid"}, {"stage": "reading", "pages": 3},
                          {"stage": "fitting"}]


async def test_a_turn_without_web_work_reports_no_stage(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation(web_mode="off")
        stream = events(await h.send(conversation, QUESTION, "hosted"))
        assert [k for k, _ in stream][0] == "turn" and "stage" not in [k for k, _ in stream]


async def test_a_refusal_after_the_first_stage_is_an_event_and_frees_the_conversation(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation()
        pack = h.controller._pack

        async def refuse(*args, **kwargs):
            raise ContextRefused("fixture refusal")

        h.controller._pack = refuse
        stream = events(await h.send(conversation, QUESTION, "local"))
        assert [k for k, _ in stream][-1] == "refused" and "turn" not in [k for k, _ in stream]
        refused = stream[-1][1]
        assert refused["status"] == 422 and refused["error"]["code"] == "context_refused"
        assert "already been sent to search.fixture.invalid" in refused["error"]["message"]
        assert h.store.last_turn(conversation) is None and h.controller.pool.answer is None
        h.controller._pack = pack
        assert [k for k, _ in events(await h.send(conversation, QUESTION, "local"))][-1] == "completed"


async def test_a_refusal_before_any_stage_is_still_an_http_error(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation()
        held = await h.controller.new_turn(await h.conversation(web_mode="off"), "hold the model", "local")
        response = await h.send(conversation, QUESTION, "local")
        assert response.status_code == 409 and response.json()["error"]["code"] == "busy"
        assert not h.searches.requests
        h.controller.release(held)


PINNED = "Always answer in short sentences."  # a synthetic pinned note


class Unpinning:
    """A fixture llama-server that unpins the note while the request carrying it is counted: after the pack has
    read its pins and before the attempt is dispatched, so recording the dispatch is refused by the store's
    `attempt_memory_pin_current` trigger. With `after_search`, only once the web search has been sent."""

    def __init__(self) -> None:
        self.inner = fake_llama_server()
        self.armed: tuple | None = None  # (memory store, note id, harness or None)

    def arm(self, memory, note_id: str, after_search=None) -> None:
        self.armed = (memory, note_id, after_search)

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.armed is not None and request.url.path == "/tokenize":
            memory, note_id, after_search = self.armed
            if PINNED in json.loads(request.content)["content"] and (
                    after_search is None or after_search.searches.requests):
                memory.unpin(note_id)
                self.armed = None
        return await self.inner(request)


async def pinned_note(h) -> str:
    note = await h.client.post("/api/memory", json={"text": PINNED})
    assert note.status_code == 201, note.text
    assert (await h.client.post(f"/api/memory/{note.json()['id']}/pin")).status_code == 200
    return note.json()["id"]


async def test_a_refusal_at_dispatch_after_the_stages_is_an_event_and_frees_the_conversation(tmp_path):
    server = Unpinning()
    async with serving(tmp_path, local=server) as h:
        note = await pinned_note(h)
        # The same refusal on a turn without web work is an HTTP error: the body the event must carry.
        server.arm(h.controller.memory, note)
        direct = await h.send(await h.conversation(web_mode="off"), QUESTION, "local")
        assert direct.status_code == 500 and "a pin was removed" in direct.json()["error"]["message"]
        h.controller.memory.pin(note)

        conversation = await h.conversation()
        server.arm(h.controller.memory, note, after_search=h)
        stream = events(await h.send(conversation, QUESTION, "local"))
        kinds = [k for k, _ in stream]
        assert server.armed is None and h.searches.requests  # the pin went during the count, after the search
        assert kinds == ["stage"] * (len(kinds) - 1) + ["refused"] and len(kinds) > 1
        assert stream[-1][1] == {"status": direct.status_code, "error": direct.json()["error"]}
        assert h.transports["local"].count == 0  # no attempt reached the model
        assert h.controller.pool.answer is None
        assert [k for k, _ in events(await h.send(conversation, QUESTION, "local"))][-1] == "completed"


async def test_a_refusal_at_dispatch_releases_the_conversation_exactly_once(tmp_path):
    server = Unpinning()
    async with serving(tmp_path, local=server) as h:
        note = await pinned_note(h)
        conversation = await h.conversation()
        released: list[str] = []
        release = h.controller._release

        def counting(conversation_id: str) -> None:
            released.append(conversation_id)
            release(conversation_id)

        h.controller._release = counting
        server.arm(h.controller.memory, note, after_search=h)
        stream = events(await h.send(conversation, QUESTION, "local"))
        assert stream[-1][0] == "refused"
        # A second release could free a claim another request made while the `refused` event was sent.
        assert released == [conversation]


async def test_a_capability_refusal_at_dispatch_after_the_stages_is_an_event(tmp_path):
    # A hosted binding counts by estimate, so nothing awaits between its pack and its dispatch and no store
    # change can fall in between; the adapter's refusal at dispatch is substituted here.
    async with serving(tmp_path) as h:
        conversation = await h.conversation()
        adapter = h.controller.adapter("hosted")

        def refuse(request):
            raise CapabilityError(Capability.STRUCTURED_OUTPUT, "fixture capability refusal")

        adapter.start, start = refuse, adapter.start
        stream = events(await h.send(conversation, QUESTION, "hosted"))
        assert [k for k, _ in stream][-1] == "refused" and "turn" not in [k for k, _ in stream]
        assert stream[-1][1] == {"status": 400, "error": {"code": "refused", "message": "fixture capability refusal"}}
        assert h.transports["hosted"].count == 0
        adapter.start = start
        assert [k for k, _ in events(await h.send(conversation, QUESTION, "hosted"))][-1] == "completed"


# --- T28: the pool is lent during web work -----------------------------------------------------------


def gated_search():
    entered, gate, inner = asyncio.Event(), asyncio.Event(), fake_tavily()

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        await gate.wait()
        return await inner(request)

    return handler, entered, gate


async def test_without_the_setting_a_turn_holds_the_model_through_its_search(tmp_path):
    search, entered, gate = gated_search()
    async with serving(tmp_path, search=search) as h:
        first, second = await h.conversation(), await h.conversation(web_mode="off")
        searching = asyncio.create_task(h.controller.new_turn(first, QUESTION, "local"))
        await entered.wait()
        assert not h.controller.pool.lent
        with pytest.raises(Busy):
            await h.controller.new_turn(second, "hello", "local")
        gate.set()
        h.controller.release(await searching)


async def test_with_the_setting_another_answer_runs_during_the_search_and_the_turn_waits_for_it(tmp_path):
    search, entered, gate = gated_search()
    async with serving(tmp_path, search=search, web_settings={"release_model": True}) as h:
        first, second = await h.conversation(), await h.conversation(web_mode="off")
        stages: list[str] = []
        searching = asyncio.create_task(h.controller.new_turn(
            first, QUESTION, "local", on_stage=lambda name, detail: stages.append(name)))
        await entered.wait()
        pool = h.controller.pool
        assert pool.lent and pool.answer is None
        assert not pool.try_maintenance()  # nothing starts that the turn would then wait for
        with pytest.raises(Busy, match="searching the web"):
            pool.claim_verification("local")
        with pytest.raises(Busy, match="searching the web"):
            pool.claim_load("loading B.gguf")
        other = await h.controller.new_turn(second, "hello", "local")  # admitted while the first searches
        assert pool.answer == second
        with pytest.raises(Busy):  # the first conversation itself stays claimed
            await h.controller.new_turn(first, "again", "local")
        gate.set()
        while "waiting" not in stages:
            await asyncio.sleep(0)
        assert not searching.done() and h.store.last_turn(first) is None  # not admitted before it has the model
        third = await h.conversation(web_mode="off")
        h.controller.release(other)
        with pytest.raises(Busy, match="is next"):  # a third answer does not get ahead of it
            await h.controller.new_turn(third, "third", "local")
        turn = await searching
        assert pool.answer == first and not pool.lent
        assert stages == ["searching", "reading", "waiting", "fitting"]
        assert turn.context.evidence  # the passages it read while the model was free
        h.controller.release(turn)
        assert pool.answer is None and pool.try_maintenance()


async def test_a_turn_cancelled_during_its_search_returns_the_pool(tmp_path):
    search, entered, gate = gated_search()
    async with serving(tmp_path, search=search, web_settings={"release_model": True}) as h:
        conversation = await h.conversation()
        searching = asyncio.create_task(h.controller.new_turn(conversation, QUESTION, "local"))
        await entered.wait()
        searching.cancel()
        with pytest.raises(asyncio.CancelledError):
            await searching
        pool = h.controller.pool
        assert not pool.lent and pool.answer is None and pool.try_maintenance()
        pool.release_maintenance()
        gate.set()
        h.controller.release(await h.controller.new_turn(conversation, "hello again", "local"))


async def test_a_hosted_turn_lends_nothing(tmp_path):
    search, entered, gate = gated_search()
    async with serving(tmp_path, search=search, web_settings={"release_model": True}) as h:
        searching = asyncio.create_task(h.controller.new_turn(await h.conversation(), QUESTION, "hosted"))
        await entered.wait()
        assert not h.controller.pool.lent
        gate.set()
        h.controller.release(await searching)


async def test_taking_the_pool_back_without_anything_in_between_does_not_wait():
    pool = LocalPool()
    await pool.claim_answer("a")
    pool.lend("a")
    assert await pool.take_back("a") is False and pool.answer == "a"
    pool.lend("b")  # not the holder: nothing is lent
    assert not pool.lent


# --- T29: the history window --------------------------------------------------------------------------


async def estimate(messages):
    return utf8_bytes_estimate(messages)


def exchanges(n: int) -> list[tuple[Message, Message]]:
    return [(Message(Role.USER, f"question {i} about the tide tables of harbor {i}"),
             Message(Role.ASSISTANT, f"answer number {i}, with a sentence of its own")) for i in range(n)]


LIMITS = ContextPolicy(900, None, 32, 64)


async def packs(window: str, turns: range, **more):
    out, floor = [], 0
    for n in turns:
        pack = await pack_context(estimate, LIMITS, system="be brief", history=exchanges(n), current="and now?",
                                  history_window=window, history_step=4, history_floor=floor, **more)
        floor = pack.left_out
        out.append(pack)
    return out


async def test_the_default_window_is_unchanged_and_moves_on_every_turn():
    fit = await packs("fit", range(20, 32))
    plain = [await pack_context(estimate, LIMITS, system="be brief", history=exchanges(n), current="and now?")
             for n in range(20, 32)]
    assert [p.messages for p in fit] == [p.messages for p in plain]
    assert len({p.left_out for p in fit}) == 12 and all(p.stepped == 0 and p.digest == 0 for p in fit)


async def test_the_stepped_window_keeps_its_start_for_several_turns():
    fit, stepped = await packs("fit", range(20, 32)), await packs("stepped", range(20, 32))
    starts = [p.left_out for p in stepped]
    assert all(s % 4 == 0 for s in starts) and starts == sorted(starts)
    assert len(set(starts)) <= 4  # twelve turns, a step of four
    for before, after in zip(stepped, stepped[1:]):
        if before.left_out == after.left_out:  # everything before the new exchange is the same text
            assert after.messages[: len(before.messages) - 1] == before.messages[:-1]
    for narrow, wide in zip(stepped, fit):
        assert 0 <= narrow.left_out - wide.left_out < 4 and narrow.stepped == narrow.left_out - wide.left_out
        assert narrow.input_count == utf8_bytes_estimate(narrow.messages)  # its own full count
        assert narrow.input_count.value <= LIMITS.soft_input_allowance
        assert "to keep the start of the request unchanged" in narrow.label() or not narrow.stepped


async def test_the_stepped_window_never_starts_earlier_than_the_turn_before():
    pack = await pack_context(estimate, LIMITS, system=None, history=exchanges(6), current="short",
                              history_window="stepped", history_step=4, history_floor=5)
    assert (pack.left_out, pack.exchanges) == (5, 1)  # all six fit; the turn before started at the sixth
    everything = await pack_context(estimate, LIMITS, system=None, history=exchanges(6), current="short",
                                    history_window="stepped", history_step=4)
    assert everything.left_out == 0


async def test_the_digest_is_fitted_with_the_history_and_only_when_something_is_left_out():
    history = exchanges(30)
    plain = await pack_context(estimate, LIMITS, system=None, history=history, current="and now?")
    whole = await pack_context(estimate, LIMITS, system=None, history=history[-plain.exchanges:], current="and now?",
                               history_digest=True)
    assert whole.left_out == 0 and whole.digest == 0 and whole.messages == plain.messages  # nothing left out

    pack = await pack_context(estimate, LIMITS, system=None, history=history, current="and now?", history_digest=True)
    assert pack.digest and pack.left_out >= plain.left_out  # the digest took the room of the oldest exchanges
    text = pack.messages[-1].content
    assert text.startswith("and now?\n\n[Earlier in this conversation: ") and text.endswith("[End of earlier messages]")
    listed = [line[2:] for line in text.splitlines() if line.startswith("- ")]
    assert len(listed) == pack.digest == min(DIGEST_MESSAGES, pack.left_out)
    assert "answer number" not in text  # the user's words only
    assert pack.input_count == utf8_bytes_estimate(pack.messages)  # counted in full, with the digest
    assert pack.input_count.value <= LIMITS.soft_input_allowance
    kept = [m for exchange in history[pack.left_out:] for m in exchange]
    assert list(pack.messages[:-1]) == kept

    none = ContextPolicy(len("and now?") + 96 + 40, None, 32, 64)  # the message fits; a digest beside it does not
    bare = await pack_context(estimate, none, system=None, history=history, current="and now?", history_digest=True)
    assert bare.digest == 0 and bare.exchanges == 0 and bare.messages == (Message(Role.USER, "and now?"),)


async def test_a_digest_that_fits_names_the_most_recent_left_out_messages_cut_at_a_word():
    history = exchanges(40)
    history[20] = (Message(Role.USER, "tide " * 80), history[20][1])
    roomy = ContextPolicy(2600, None, 32, 64)
    pack = await pack_context(estimate, roomy, system=None, history=history, current="and now?", history_digest=True)
    assert pack.left_out > 21 + DIGEST_MESSAGES or pack.left_out - DIGEST_MESSAGES <= 20 < pack.left_out
    assert pack.digest == DIGEST_MESSAGES
    listed = [line[2:] for line in pack.messages[-1].content.splitlines() if line.startswith("- ")]
    first = pack.left_out - DIGEST_MESSAGES
    assert listed[0].startswith(f"question {first} ") and listed[-1].startswith(f"question {pack.left_out - 1} ")
    long = listed[20 - first]
    assert long.endswith("tide…") and len(long) <= DIGEST_CHARS + 1
    assert f"{pack.left_out} exchanges not shown above" in pack.messages[-1].content
    assert f"the opening words of {DIGEST_MESSAGES} earlier messages listed" in pack.label()


# --- T30: a pronoun's subject --------------------------------------------------------------------------


def test_the_query_names_the_subject_in_the_pronouns_place():
    assert with_subject("When was it released?", "Zelda Echoes") == "When was Zelda Echoes released?"
    assert with_subject("What is its price?", "Zelda Echoes") == "What is Zelda Echoes's price?"
    assert with_subject("¿Cuándo salió eso?", "Zelda Echoes") == "¿Cuándo salió Zelda Echoes?"
    assert with_subject("no pronoun here", "Zelda Echoes") is None

    plain = route("When was it released?", WebMode.AUTO, max_query_chars=400)
    assert not plain.search and "only a pronoun" in plain.reason and plain.subject is None
    named = route("When was it released?", WebMode.AUTO, max_query_chars=400, subject="Zelda Echoes")
    assert named.search and named.query == "When was Zelda Echoes released?" and named.subject == "Zelda Echoes"
    assert "the query names 'Zelda Echoes', from the previous message" in named.reason
    # A message that names its own subject is routed as before, whatever the caller passes.
    own = route("When was Hollow Knight released?", WebMode.AUTO, max_query_chars=400, subject="Zelda Echoes")
    assert own.query == "When was Hollow Knight released?" and own.subject is None
    # A name the length bound would cut is not put in.
    assert not route("When was it released?", WebMode.AUTO, max_query_chars=16, subject="Zelda Echoes of Wisdom").search


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_a_pronoun_follow_up_is_searched_with_the_previous_turns_name(tmp_path, binding):
    async with serving(tmp_path, search=fake_tavily(FOUND), pages=PAGES,
                       web_settings={"pronoun_subject": True}) as h:
        conversation = await h.conversation()
        await h.send(conversation, FIRST, binding)
        second = events(await h.send(conversation, "When was it founded?", binding))
        third = events(await h.send(conversation, "Who leads it now?", binding))
        assert queries(h) == [FIRST, "When was Zorvale Institute founded?", "Who leads Zorvale Institute now?"]
        web = next(d for k, d in second if k == "turn")["web"]
        assert web["searched"] and "the query names 'Zorvale Institute', from the previous message" in web["reason"]
        assert web["coverage"]["subject"] == "Zorvale Institute"
        assert next(d for k, d in third if k == "turn")["web"]["sources"]
        # The message the model is sent is the user's own; only the query changed.
        assert h.last_user(binding).startswith("Who leads it now?\n\n[Web sources for the message above.")
        stored = h.store.turns(conversation)
        assert [t.user_text for t in stored] == [FIRST, "When was it founded?", "Who leads it now?"]
        assert stored[1].web.query == "When was Zorvale Institute founded?"


async def test_without_the_setting_or_a_searched_turn_before_a_pronoun_is_not_searched(tmp_path):
    async with serving(tmp_path, search=fake_tavily(FOUND), pages=PAGES) as h:  # the setting is off
        conversation = await h.conversation()
        await h.send(conversation, FIRST, "hosted")
        await h.send(conversation, "When was it founded?", "hosted")
        assert queries(h) == [FIRST]
        assert "only a pronoun" in h.store.last_turn(conversation).web.reason
    async with serving(tmp_path / "first", search=fake_tavily(FOUND), pages=PAGES,
                       web_settings={"pronoun_subject": True}) as h:
        conversation = await h.conversation()
        await h.send(conversation, "When was it founded?", "hosted")  # no turn before it
        await h.send(conversation, "write me a poem", "hosted")  # not searched: names nothing
        await h.send(conversation, "When was it founded?", "hosted")
        assert queries(h) == []


async def test_a_retry_of_a_pronoun_turn_keeps_its_terms(tmp_path):
    async with serving(tmp_path, search=fake_tavily(FOUND), pages=PAGES,
                       web_settings={"pronoun_subject": True}) as h:
        conversation = await h.conversation()
        await h.send(conversation, FIRST, "hosted")
        await h.send(conversation, "When was it founded?", "hosted")
        record = h.store.last_turn(conversation)
        restored = h.controller._retried_web(record)
        assert restored.route.subject == "Zorvale Institute" and len(h.searches.requests) == 2


# --- T31: settings changed while the app runs ---------------------------------------------------------


async def test_a_switch_changes_this_process_and_says_what_changed(tmp_path):
    async with serving(tmp_path) as h:
        before = (await h.client.get("/api/settings")).json()
        assert before["changed"] == [] and before["context"] == {
            "history_window": "fit", "history_step": 4, "history_digest": False,
            "evidence_fit": "stop"}
        assert before["web"]["pronoun_subject"] is False and before["web"]["release_model"] is False
        got = await h.client.patch("/api/settings", json={
            "web": {"corroboration": "check", "pronoun_subject": True}, "computed": ["arithmetic"],
            "context": {"history_window": "stepped"}})
        assert got.status_code == 200, got.text
        after = got.json()
        assert after["web"]["corroboration"] == "check" and after["web"]["pronoun_subject"] is True
        assert after["computed"] == ["arithmetic"] and after["context"]["history_window"] == "stepped"
        assert after["changed"] == ["web.corroboration", "web.pronoun_subject", "context.history_window", "computed"]
        assert after["started"]["web"]["corroboration"] == "off" and after["started"]["computed"] == []
        assert h.controller.web.settings.corroboration == "check" and h.controller.computed == ("arithmetic",)
        back = (await h.client.patch("/api/settings", json={
            "web": {"corroboration": "off", "pronoun_subject": False}, "computed": [],
            "context": {"history_window": "fit"}})).json()
        assert back["changed"] == []


async def test_switching_offline_stops_the_search_where_it_would_be_sent(tmp_path):
    async with serving(tmp_path) as h:
        assert (await h.client.patch("/api/settings", json={"web": {"enabled": False}})).status_code == 200
        conversation = await h.conversation()
        stream = events(await h.send(conversation, QUESTION, "hosted"))
        assert "offline" in next(d for k, d in stream if k == "turn")["web"]["reason"]
        assert not h.searches.requests and not h.fetches.requests
        assert h.controller.web.client.settings.enabled is False and h.controller.web.fetcher.settings.enabled is False
        await h.client.patch("/api/settings", json={"web": {"enabled": True}})
        events(await h.send(await h.conversation(), QUESTION, "hosted"))
        assert len(h.searches.requests) == 1


@pytest.mark.parametrize("body, code", [
    ({"web": {"max_pages": 50}}, "setting_refused"),  # a bound, not a switch
    ({"web": {"api_key_env": "OTHER"}}, "setting_refused"),
    ({"web": {"corroboration": "always"}}, "setting_refused"),
    ({"context": {"history_step": 1}}, "setting_refused"),
    ({"context": {"unknown": True}}, "setting_refused"),
    ({"computed": ["poetry"]}, "setting_refused"),
])
async def test_a_value_that_is_not_a_switch_or_not_valid_changes_nothing(tmp_path, body, code):
    async with serving(tmp_path) as h:
        before = (await h.client.get("/api/settings")).json()
        got = await h.client.patch("/api/settings", json={**body, "web": {"entity_check": True, **body.get("web", {})}})
        assert got.status_code == 400 and got.json()["error"]["code"] == code
        assert (await h.client.get("/api/settings")).json() == before  # the valid part was not applied either


async def test_settings_do_not_change_under_an_answer_in_progress(tmp_path):
    async with serving(tmp_path) as h:
        held = await h.controller.new_turn(await h.conversation(web_mode="off"), "hello", "hosted")
        got = await h.client.patch("/api/settings", json={"web": {"entity_check": True}})
        assert got.status_code == 409 and got.json()["error"]["code"] == "busy"
        h.controller.release(held)
        assert (await h.client.patch("/api/settings", json={"web": {"entity_check": True}})).status_code == 200


async def test_without_a_web_section_only_the_other_switches_change(tmp_path):
    async with serving(tmp_path, configured=False) as h:
        refused = await h.client.patch("/api/settings", json={"web": {"enabled": False}})
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "setting_refused"
        got = (await h.client.patch("/api/settings", json={"context": {"history_digest": True}})).json()
        assert got["web"] is None and got["context"]["history_digest"] is True and got["changed"] == ["context.history_digest"]


async def test_t62_subject_requires_query_containment_and_pages_read_excludes_no_text(tmp_path):
    # D33: if a long name was truncated past max_query_chars, _subject must not return it for Turn 2.
    long_q = "Tell me about the history of Ardent Kestrel Observatory please"
    async with serving(tmp_path, web_settings={"max_query_chars": 22, "pronoun_subject": True},
                       search=fake_tavily([result(INSTITUTE, "Obs", "Ardent Kestrel Observatory.")])) as h:
        cid = await h.conversation(web_mode="on")
        assert events(await h.send(cid, long_q, "hosted"))[-1][0] == "completed"
        last = h.store.last_turn(cid)
        assert "Observatory" not in (last.web.query or "")
        assert h.controller._subject(cid) is None

    # pages_read excludes no_text fetches in both stored WebRecord and web label.
    empty_url = "https://zorvale.fixture.example/empty"
    two_results = [result(INSTITUTE, "Zorvale Institute", "Tide atlas"),
                   result(empty_url, "Empty", "No body text")]
    pages = {**PAGES, empty_url: "<html><head><title>Empty</title></head><body></body></html>"}
    async with serving(tmp_path / "pages", search=fake_tavily(two_results), pages=pages) as h2:
        cid = await h2.conversation(web_mode="on")
        stream = events(await h2.send(cid, FIRST, "hosted"))
        assert stream[-1][0] == "completed"
        turn_web = next(d for k, d in stream if k == "turn")["web"]
        assert h2.store.last_turn(cid).web.pages_read == 1
        assert "1/2 pages read" in turn_web["label"]
