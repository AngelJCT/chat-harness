"""T52: stale-web guidance, admission, persistence and opt-in local generation."""

import json
from dataclasses import replace

import pytest
from support import adapter_for, fake_llama_server, make_binding, transport
from test_row import QUESTIONS as ROW_QUESTIONS
from test_row import InProcess, config_for, deps, options
from test_web_api import ALLOWANCES, LOCAL

from chat_harness.config import load_config
from chat_harness.controller import Controller
from chat_harness.evaluation.diagnostic_sources import AS_OF, QUESTIONS, Sources
from chat_harness.evaluation.row import find_model, run_row
from chat_harness.evaluation.run import _generate
from chat_harness.providers import make_adapter
from chat_harness.search.pipeline import STALE_GUIDANCE
from chat_harness.search.routing import WebMode, route
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("old_version", [None, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
async def test_rows_rerun_answers_made_before_stale_web_guidance(tmp_path, old_version):
    fixture = InProcess(tmp_path)
    cfg = config_for(fixture.binding, fixture.settings)
    model = find_model(fixture.models, "Garden-7B-Q4_K_M")
    opts = options(tmp_path, judge=None)
    await run_row(cfg, fixture.binding, fixture.models, model, ROW_QUESTIONS, opts, deps(fixture.make))
    for path in (tmp_path / "runs").glob("*-web_auto-*.jsonl"):
        rows = [json.loads(s) for s in path.read_text().splitlines()]
        if old_version is None:
            rows[0].pop("stale_web_guidance")
        else:
            rows[0]["stale_web_guidance"] = old_version
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    before = fixture.chats()
    await run_row(cfg, fixture.binding, fixture.models, model, ROW_QUESTIONS, opts, deps(fixture.make))
    # Both harness arms rerun; the unaffected bare arm and packing probe are reused.
    assert fixture.chats() - before == 2 * len(ROW_QUESTIONS)


async def stale_source(language="en"):
    sources = Sources("failed", language)
    pipeline = sources.pipeline(fresh_pages="recheck")
    question = QUESTIONS[language]["fresh"]
    routed = route(question, WebMode.ON, max_query_chars=400)
    await pipeline.run(routed, question, as_of=AS_OF)
    sources.advance()
    return sources, pipeline, question, routed


async def test_only_fitted_stale_web_text_adds_the_freshness_instruction():
    _, pipeline, question, routed = await stale_source()
    web = await pipeline.run(routed, question, as_of=AS_OF)
    (stale,) = web.candidates
    assert stale.stale
    assert STALE_GUIDANCE in web.block([stale])
    fresh = replace(stale, stale=False, url="https://fresh.example/status")
    assert STALE_GUIDANCE not in web.block([fresh])  # stale candidate was not fitted
    assert STALE_GUIDANCE not in web.block([])  # no source text: use the no-evidence instruction
    assert STALE_GUIDANCE not in web.block([replace(stale, url="library:manual/status.md")])
    mixed = web.block([fresh, stale])
    assert STALE_GUIDANCE not in mixed and "[S1]" in mixed and "[S2]" in mixed
    assert "Lead with the relevant report from [S1]" in mixed
    assert "limitation of [S2] alone" in mixed


@pytest.mark.parametrize("language", ["en", "es"])
async def test_stale_guidance_is_counted_and_survives_reopen_retry(tmp_path, request, language):
    name = request.config.getoption("--binding")
    if name:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        make = make_adapter
    else:
        binding = make_binding("local", execution=ALLOWANCES, **LOCAL)
        wire = transport(fake_llama_server(reply=lambda _: "The cached release is 4.1 [S1]; refresh failed."))
        make = lambda b: adapter_for(b, wire)
    sources, pipeline, question, _ = await stale_source(language)
    database = tmp_path / "synthetic.db"
    original = None
    for retry in (False, True):
        if retry:
            # The fresh process has default settings and no warm cache. Retry must not search again.
            sources = Sources("changed", language)
            sources.advance()
            pipeline = sources.pipeline()
        with ConversationStore.open(database, synthetic=True) as store:
            controller = Controller(
                store,
                {binding.name: binding},
                default_binding=binding.name,
                make=make,
                web=pipeline,
                source_guards=True,
            )
            try:
                if not retry:
                    cid = store.create_conversation(memory_enabled=False, web_mode="on").id
                turn = (
                    await controller.retry_turn(cid)
                    if retry
                    else await controller.new_turn(cid, question, binding.name)
                )
                try:
                    messages = turn.context.messages
                    assert STALE_GUIDANCE in messages[-1].content
                    assert turn.context.input_count == await controller.adapter(binding.name).count_input(messages)
                    assert turn.context.input_count.value <= turn.context.policy.hard_input_allowance
                    if retry:
                        assert messages == original
                        assert not sources.searches and not sources.fetches
                    else:
                        original = messages
                    result, _ = await _generate(turn.dispatch())
                    assert result.status == "completed" and result.has_answer
                    assert store.get_turn(turn.turn_id).attempts == (2 if retry else 1)
                    assert all(s.passage.stale for s in store.turn_sources(turn.turn_id))
                    if name:
                        print(f"\n{language}, retry={retry}: {result.text}")
                finally:
                    controller.release(turn)
            finally:
                await controller.shutdown()
