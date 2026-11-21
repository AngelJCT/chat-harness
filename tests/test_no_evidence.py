"""T41: no-evidence instructions through synthetic stores and fixture transports.

`--binding=<name>` opts into the loaded model for the same lifecycle cases;
searches/pages stay synthetic. Use `-s` to review the live answers. Assertions
check the harness and request, not the semantic quality of generated prose.
"""

from __future__ import annotations

import datetime as dt
from contextlib import asynccontextmanager

import httpx
import pytest

from chat_harness.config import ContextSettings, load_config
from chat_harness.controller import Controller
from chat_harness.domain import AttemptCeilingReached, ContextRefused, Message, Role
from chat_harness.labels import sources_note
from chat_harness.providers import make_adapter
from chat_harness.search.pipeline import NO_PASSAGE_FIT, WebTurn
from chat_harness.search.routing import Route, WebMode
from chat_harness.storage.store import ConversationStore
from support import CountingTransport, drain, fake_chat_server, fake_llama_server, make_binding
from web_support import fake_tavily, result, web

pytestmark = pytest.mark.anyio
PAGE = "https://manual.fixture.example/zorblat"
LATER = "https://notes.fixture.example/zorblat"
QUESTION = "What is the zorblat gasket torque?"
MARKER = "UNSENT_FIXTURE_MATERIAL"
LARGE = f"<p>{MARKER} " + "zorblat gasket torque measurement " * 400 + "</p>"
OTHER_LARGE = f"<p>{MARKER} " + "zorblat torque inspection appendix calibration " * 400 + "</p>"
SMALL = f"<p>{MARKER} The zorblat gasket torque is 40 Nm.</p>"
BUDGET = "Source material was retrieved but excluded by the evidence budget"
OUTCOME = "Recorded retrieval outcome:"
NOT_RETRIEVAL_FAILURE = "Budget exclusion does not mean retrieval failed or no material was found"
GUIDANCE = "Do not claim sources or information do not exist. If answering from general knowledge, say so."
ZERO_TEXT = "No source text from this lookup was provided to you."
RECORDED_ONLY = ("Explain this lookup's limitation in at most two short sentences, using only the recorded "
                 "outcome and whether source text was provided to you.")
COUNT_PRESERVED = ("Preserve any recorded passage count and missing terms; these describe the retrieval "
                   "system's checks, not the text in your input.")
UNSEEN = "Do not describe or quote unseen text or invent search/filtering details."
MISSING_ONLY = ("If the reason names missing terms, report only that the checked passages did not mention "
                "those terms and that no source text was provided. Do not add conclusions about relevance "
                "or infer a missing topic, answer or specification.")
NO_GUESSES = "Do not guess specific values or add unrelated factual claims."


@pytest.fixture(params=["openai", "llama"])
async def model(request):
    """Fixture adapter compatibility; one selected binding in opt-in live mode."""
    name = request.config.getoption("--binding")
    if name:
        if request.param == "openai":
            pytest.skip("the selected live binding runs once, with its configured adapter")
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        inner = httpx.AsyncHTTPTransport(retries=0)
    else:
        local = request.param == "llama"
        sections = ({"connection": {"base_url": "http://127.0.0.1:8080/v1"},
                     "llama_server": {"base_url": "http://127.0.0.1:8080"}} if local else {})
        binding = make_binding(request.param, **sections)
        inner = httpx.MockTransport(fake_llama_server() if local else fake_chat_server())
    recorded = CountingTransport(inner)
    try:
        yield binding, recorded, bool(name)
    finally:
        await inner.aclose()


def scenario(case):
    """Controlled pages, with real extraction/selection. No fixture answer drives the checks."""
    question = QUESTION
    if case.startswith("budget"):
        # The supplied oversized page ranks first. Stop never tries the later,
        # short answer; pass-over's second source is oversized as well.
        question += f" Read {PAGE}"
        pages = {PAGE: LARGE, LATER: OTHER_LARGE if case == "budget-pass-over" else SMALL}
        search = fake_tavily([result(LATER, "Zorblat notes", "zorblat gasket torque")])
    elif case == "empty":
        search, pages = fake_tavily([]), {}
    elif case == "failed":
        search, pages = fake_tavily(status=503), {}
    elif case == "no-match":
        search = fake_tavily([result(PAGE, "Garden", None)])
        pages = {PAGE: f"<p>{MARKER} Rosemary and basil grow in sandy soil.</p>"}
    else:
        assert case in ("coverage", "coverage-number")
        question = ('What is the zorblat gasket torque for "Verlanda Mkzero"?' if case == "coverage" else
                    'What is the zorblat gasket torque for version 9.4?')
        search, pages = fake_tavily([result(PAGE, "Zorblat manual", None)]), {PAGE: SMALL}
    pipeline, searches, fetches = web(search, pages, passage_words=2500, coverage_trigger="no_passages")
    return question, pipeline, searches, fetches


@asynccontextmanager
async def session(path, binding, recorded, pipeline, *, fit="stop"):
    with ConversationStore.open(path, synthetic=True) as store:
        controller = Controller(store, {binding.name: binding}, web=pipeline, source_guards=True,
                                context=ContextSettings(evidence_fit=fit),
                                make=lambda b: make_adapter(b, transport=recorded))
        try:
            yield controller, store
        finally:
            await controller.shutdown()


async def complete(controller, turn, *, live, case):
    try:
        stream = turn.dispatch()
        await drain(stream)
        assert stream.result.has_answer, stream.result
        if live:
            print(f"\n{case}: {stream.result.text}\n[Answer quality requires human review.]")
    finally:
        controller.release(turn)


@pytest.mark.parametrize("case", ["budget-stop", "budget-pass-over", "empty", "failed", "no-match", "coverage",
                                  "coverage-number"])
async def test_no_evidence_reason_survives_dispatch_reopen_and_retry(tmp_path, model, case):
    binding, recorded, live = model
    # Per-test policy values, not model measurements; never write the config.
    execution = binding.execution.model_copy(update={
        "evidence_limit_tokens": 64 if case.startswith("budget") else 2048,
        "max_attempts_per_turn": 2,
    })
    binding = binding.model_copy(update={"execution": execution})
    question, pipeline, searches, fetches = scenario(case)
    path = tmp_path / "synthetic.db"
    fit = "pass_over" if case == "budget-pass-over" else "stop"
    async with session(path, binding, recorded, pipeline, fit=fit) as (controller, store):
        cid = store.create_conversation(web_mode="on", memory_enabled=False).id
        turn = await controller.new_turn(cid, question, binding.name)
        pack = turn.context
        text = pack.messages[-1].content
        reason = pack.none_reason
        assert pack.from_sources is False and pack.evidence == ()
        assert GUIDANCE in text and "found nothing usable" not in text
        for instruction in (ZERO_TEXT, RECORDED_ONLY, COUNT_PRESERVED, UNSEEN, MISSING_ONLY, NO_GUESSES):
            assert instruction in text
        assert text.index(OUTCOME) < text.index(ZERO_TEXT)
        assert MARKER not in text and "40 Nm" not in text and "[S1]" not in text
        assert reason in text
        assert pack.input_count == await controller.adapter(binding.name).count_input(pack.messages)
        assert pack.input_count.value <= pack.policy.hard_input_allowance
        assert "no source passages sent" in pack.web_label() or case.startswith("coverage")

        if case.startswith("budget"):
            assert reason == NO_PASSAGE_FIT and BUDGET in text and NOT_RETRIEVAL_FAILURE in text
            assert "excluded by the evidence budget" in sources_note(pack)
            assert len(pack.web.candidates) >= 2 and pack.trigger is None
            assert len(fetches.requests) == 2
            if fit == "pass_over":
                assert pack.passed_over == len(pack.web.candidates)
        else:
            assert f"{OUTCOME} {reason}." in text and BUDGET not in text and NO_PASSAGE_FIT not in text
            assert NOT_RETRIEVAL_FAILURE not in text
            assert "evidence budget" not in sources_note(pack)
            if case == "empty":
                assert reason == "the search returned no results" and not fetches.requests
            elif case == "failed":
                assert reason.startswith("the search failed:") and "HTTP 503" in reason
                assert not fetches.requests
            elif case == "no-match":
                assert reason == "no fetched page or snippet contained the message's words"
                assert len(fetches.requests) == 1 and not pack.web.candidates
            else:
                missing = "Verlanda Mkzero" if case == "coverage" else "9.4"
                assert pack.trigger.form == "no_passages"
                assert reason == f"none of the 1 passage read mentions '{missing}'"
                assert "withheld" in sources_note(pack)
                # The actual fixture contains the answer topic/value; only the named anchor is absent.
                # The instruction must not broaden that outcome or leak the withheld answer on retry.
                assert len(pack.web.candidates) == 1
                assert "The zorblat gasket torque is 40 Nm." in pack.web.candidates[0].text
                assert missing not in pack.web.candidates[0].text

        await complete(controller, turn, live=live, case=case)
        sent = recorded.bodies[-1]["messages"]
        assert sent == [{"role": m.role.value, "content": m.content} for m in pack.messages]
        stored = store.last_turn(cid)
        assert store.synthetic and stored.attempts == recorded.count == 1
        assert stored.web.no_source_reason == reason and stored.web.from_sources is False
        assert store.turn_sources(stored.id) == []
        if case.startswith(("budget", "coverage")):
            rows = store._conn.execute("SELECT alias FROM turn_evidence WHERE turn_id = ?", (stored.id,)).fetchall()
            assert rows and all(row["alias"] is None for row in rows)
        assert searches.requests and pipeline.settings.provider == "tavily"
        assert pipeline.settings.fresh_pages == "cached" and pipeline.settings.result_dates == "off"

    # A fresh pipeline and the opposite fit setting cannot turn a saved budget
    # outcome into an empty search (restored turns have no candidate passages).
    _, fresh, retry_searches, retry_fetches = scenario("empty")
    async with session(path, binding, recorded, fresh, fit="stop" if fit == "pass_over" else "pass_over") as (controller, store):
        retried = await controller.retry_turn(cid)
        assert retried.context.web.restored and retried.context.web.candidates == ()
        assert retried.messages == pack.messages and retried.context.none_reason == reason
        if case.startswith("coverage"):
            # The existing retry retains the recorded coverage reason, while
            # its fresh coverage object has no sent passages to check again.
            assert reason in sources_note(retried.context) and "evidence budget" not in sources_note(retried.context)
            assert retried.context.coverage.passages == 0  # no sent text to recheck, not zero originally read
            assert f"{OUTCOME} {reason}." in retried.messages[-1].content
        else:
            assert sources_note(retried.context) == sources_note(pack)
        await complete(controller, retried, live=live, case=f"{case} retry")
        assert recorded.bodies[-1]["messages"] == sent and recorded.count == 2
        assert store.last_turn(cid).attempts == 2
        before = list(recorded.requests)
        with pytest.raises(AttemptCeilingReached):
            await controller.retry_turn(cid)
        assert recorded.requests == before and not retry_searches.requests and not retry_fetches.requests


async def test_pre_search_bound_covers_budget_and_lookup_outcomes(model):
    binding, recorded, _ = model
    adapter = make_adapter(binding, transport=recorded)
    await adapter.prepare()
    turn = WebTurn(Route(WebMode.ON, True, "fixture", QUESTION),
                   dt.datetime(2026, 11, 15, tzinfo=dt.timezone.utc), "UTC")

    async def counted(block):
        return await adapter.count_input((Message(Role.USER, QUESTION + "\n\n" + block),))

    bound = await counted(turn.longest_none_block())
    assert BUDGET in turn.longest_none_block() and ZERO_TEXT in turn.longest_none_block()
    assert MISSING_ONLY in turn.longest_none_block() and COUNT_PRESERVED in turn.longest_none_block()
    assert NOT_RETRIEVAL_FAILURE in turn.longest_none_block()
    for reason in (NO_PASSAGE_FIT, "the search returned no results", "the search failed: HTTP 503",
                   "no fetched page or snippet contained the message's words",
                   "none of the 1 passage read mentions 'Verlanda Mkzero'",
                   "none of the 1 passage read mentions '9.4'"):
        actual = await counted(turn.block((), why_none=reason))
        assert actual.value <= bound.value
    assert not recorded.bodies


async def test_no_evidence_instruction_is_required_before_search_or_fetch(tmp_path, model):
    """A bare question that fits cannot send a query without room for the required no-text guidance."""
    binding, recorded, _ = model
    question, pipeline, searches, fetches = scenario("budget-stop")
    adapter = make_adapter(binding, transport=recorded)
    await adapter.prepare()
    bare = await adapter.count_input((Message(Role.USER, question),))
    # Derive the isolated refusal boundary from this binding's counter, never a guessed native size.
    execution = binding.execution.model_copy(update={
        "working_limit_tokens": bare.value + 1 + binding.execution.max_output_tokens
                                + binding.execution.safety_margin_tokens,
        "soft_limit_tokens": None,
        "evidence_limit_tokens": 64,
    })
    binding = binding.model_copy(update={"execution": execution})
    async with session(tmp_path / "synthetic.db", binding, recorded, pipeline) as (controller, store):
        cid = store.create_conversation(web_mode="on", memory_enabled=False).id
        with pytest.raises(ContextRefused):
            await controller.new_turn(cid, question, binding.name)
        assert store.synthetic and store.last_turn(cid) is None
        assert not searches.requests and not fetches.requests and not recorded.bodies
