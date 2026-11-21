"""A passage that does not fit is passed over (T39, DECISIONS D41), on fixtures.

`[context] evidence_fit = "stop"` (the default) is T7's rule: the first passage that does not fit the evidence
allowance ends the selection. `"pass_over"` tries every candidate. The rule under "stop" keeps its own test,
`test_passages_are_packed_in_rank_order_until_the_first_that_does_not_fit` in tests/test_web_api.py.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from chat_harness.attachment import read_attachment
from chat_harness.config import ContextSettings
from chat_harness.context import pack_context
from chat_harness.domain import ConfigError
from chat_harness.evaluation.report import _harness_lines, harness_summary
from chat_harness.evaluation.row import Deps, also_context, find_model, row_steps, run_row
from chat_harness.evaluation.run import ARM_WEB_ON, run_harness
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.steps import harness_step
from chat_harness.search.pipeline import WebTurn
from chat_harness.search.routing import WebMode, skipped
from chat_harness.storage.store import ConversationStore
from support import adapter_for, fake_chat_server, fake_llama_server, make_binding, transport
from test_eval_harness import SET, harness
from test_row import QUESTIONS, SEARCH_KEY, VERDICT, InProcess, config_for, options, read
from test_web_api import LOCAL, candidates, events, policy, serving, words
from web_support import fake_tavily, result, web

pytestmark = pytest.mark.anyio
LONG = "a much longer passage " * 100  # exceeds the allowance even after replacing T41's required block


async def packed(*texts: str, fit: str, evidence: int = 60, **more):
    return await pack_context(words, policy(evidence=evidence), system=None, history=(), current="q",
                              web=candidates(*texts), evidence_fit=fit, **more)


# --- the packer ------------------------------------------------------------------------------------


@pytest.mark.parametrize("order", [("short one", LONG, "tiny"), (LONG, "short one", "tiny"),
                                   ("short one", "tiny", LONG)])
async def test_pass_over_sends_every_passage_that_fits_wherever_the_large_one_ranks(order):
    pack = await packed(*order, fit="pass_over")
    assert [p.text for p in pack.evidence] == ["short one", "tiny"] and pack.passed_over == 1
    assert pack.from_sources is True
    assert "2 passages from 2 sources sent (1 passed over: too large for the room left)" in pack.web_label()
    sent = pack.messages[-1].content
    assert "much longer passage" not in sent
    assert sent.index("[S1]") < sent.index("short one") < sent.index("[S2]") < sent.index("tiny")
    assert "[S3]" not in sent


async def test_stop_is_what_it_was_when_the_large_passage_ranks_first():
    pack = await packed(LONG, "short one", "tiny", fit="stop")
    assert (pack.evidence, pack.from_sources, pack.passed_over) == ((), False, 0)
    assert "no passage fit the evidence allowance" in pack.messages[-1].content
    same = await pack_context(words, policy(evidence=60), system=None, history=(), current="q",
                              web=candidates(LONG, "short one", "tiny"))  # the default
    assert same.messages == pack.messages


async def test_passing_over_costs_no_more_counts_than_when_every_candidate_fits():
    def counter(calls: list[int]):
        async def count(messages):
            calls.append(1)
            return await words(messages)
        return count

    tried, fits = [], []
    order = (LONG, "one", LONG, "two", LONG, "three")
    await pack_context(counter(tried), policy(evidence=60), system=None, history=(), current="q",
                       web=candidates(*order), evidence_fit="pass_over")
    await pack_context(counter(fits), policy(evidence=6000, working=9000), system=None, history=(), current="q",
                       web=candidates(*order), evidence_fit="pass_over")
    assert len(tried) == len(fits)  # one count per candidate either way, besides the fixed ones


async def test_when_nothing_fits_the_turn_says_so_as_before():
    stop = await packed(LONG, LONG + "again", fit="stop")
    over = await packed(LONG, LONG + "again", fit="pass_over")
    assert over.messages == stop.messages and (over.evidence, over.from_sources) == ((), False)
    assert "no source passages sent (no passage fit the evidence allowance) · answer not from sources" in over.web_label()


async def test_the_coverage_trigger_reads_the_passages_sent_not_the_one_passed_over():
    texts = (LONG + " zanzibarite", "short one about nothing", "tiny")
    asked = "What is Zanzibarite?"  # a key term only the passed-over passage holds
    pack = await pack_context(words, policy(evidence=60), system=None, history=(), current=asked,
                              web=candidates(*texts), evidence_fit="pass_over", coverage_trigger="boundary")
    assert [p.text for p in pack.evidence] == ["short one about nothing", "tiny"] and pack.passed_over == 1
    assert pack.coverage.passages == 2 and pack.trigger is not None  # the term is in nothing that was sent
    assert "boundary stated" in pack.web_label()


def attached_turn() -> WebTurn:
    data = ("# Large\n\n" + "zorblat " * 2000 + "\n\n# Small\n\nThe zorblat gasket torque is 40 Nm.\n").encode()
    attached = read_attachment("synthetic.md", data, passage_words=2500, max_bytes=100000)
    assert len(attached.source.passages) == 2
    return WebTurn(skipped(WebMode.OFF, "a synthetic file is attached"),
                   dt.datetime(2026, 11, 15, tzinfo=dt.timezone.utc), "UTC",
                   candidates=attached.source.passages, sources=(attached.source,),
                   attached=attached.source.passages, attachment=attached.info)


async def test_pass_over_keeps_a_whole_attached_file_in_file_order():
    turn = attached_turn()
    # A whole file must include even sections outside the ranked candidate pool.
    turn = dataclasses.replace(turn, candidates=(turn.attached[1],))
    args = dict(system=None, history=(), current="Summarize this for Zanzibarite", web=turn,
                coverage_trigger="no_passages")
    roomy = policy(evidence=6000, working=9000)  # fixture-word allowances, not model measurements
    before = await pack_context(words, roomy, **args)
    after = await pack_context(words, roomy, evidence_fit="pass_over", **args)

    assert before.whole_file and after.whole_file
    assert after.evidence == turn.attached and after.web.candidates == turn.attached
    assert after.messages == before.messages and after.passed_over == 0
    assert after.from_sources and after.trigger is None  # T27 exempts the attachment from D29
    sent = after.messages[-1].content
    assert sent.index("[S1]") < sent.index("Large") < sent.index("[S2]") < sent.index("Small")
    assert after.input_count == await words(after.messages)
    assert after.input_count.value <= roomy.soft_input_allowance


async def test_pass_over_keeps_a_later_attached_section_when_the_file_cannot_go_whole():
    turn = attached_turn()
    args = dict(system=None, history=(), current="Summarize this for Zanzibarite", web=turn,
                coverage_trigger="no_passages")
    tight = policy(evidence=60, working=9000)  # enough for the small section, not the first or the whole file
    before = await pack_context(words, tight, **args)
    after = await pack_context(words, tight, evidence_fit="pass_over", **args)

    assert before.evidence == () and not before.from_sources
    assert after.evidence == (turn.attached[1],) and after.passed_over == 1
    assert after.attached_sent == 1 and not after.whole_file
    assert after.from_sources and after.trigger is None
    assert "file synthetic.md: 1 of its 2 passages sent" in after.web_label()
    sent = after.messages[-1].content
    assert "40 Nm" in sent and turn.attached[0].text not in sent  # the document's title may still be "Large"
    assert "[S1]" in sent and "[S2]" not in sent
    assert after.input_count == await words(after.messages)
    assert after.input_count.value <= tight.soft_input_allowance


# --- through the API: the request, the stored turn, a retry, the switch -----------------------------------

BIG, SMALL = "https://charts.fixture.example/zorblat", "https://manual.fixture.example/zorblat"
BIG_HTML = ("<html><head><title>Zorblat gasket torque chart</title></head><body><p>Zorblat gasket torque readings: "
            + " ".join(f"reading{i}" for i in range(400)) + ".</p></body></html>")
SMALL_HTML = ("<html><head><title>Zorblat manual</title></head><body><p>The zorblat gasket torque is 40 Nm."
              "</p></body></html>")
ASKED = f"Search for the zorblat gasket torque and read {BIG}"  # a supplied page ranks first
TIGHT = {"evidence_limit_tokens": 100, "memory_limit_tokens": 64}  # fixture policy: the chart's passage is larger


def tight(tmp_path, **handlers):
    return serving(tmp_path, search=fake_tavily([result(SMALL, "Zorblat manual", "zorblat gasket torque")]),
                   pages={BIG: BIG_HTML, SMALL: SMALL_HTML}, execution=TIGHT, web_settings={"passage_words": 500},
                   **handlers)


async def test_by_default_a_large_supplied_page_leaves_the_turn_with_no_source(tmp_path):
    async with tight(tmp_path, local=fake_llama_server()) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        turn = next(d for k, d in events(response) if k == "turn")
        assert "40 Nm" not in h.last_user("local")
        assert turn["web"]["from_sources"] is False
        assert turn["web"]["no_source_reason"] == "no passage fit the evidence allowance"


async def test_the_switch_passes_it_over_and_the_stored_turn_and_a_retry_keep_the_gap(tmp_path):
    plan, chat = iter(["fail"]), fake_llama_server()

    async def flaky(request):
        if request.url.path.endswith("/chat/completions") and next(plan, "ok") == "fail":
            return httpx.Response(503, headers={"content-type": "text/plain"}, content=b"")
        return await chat(request)

    async with tight(tmp_path, local=flaky) as h:
        assert (await h.client.get("/api/settings")).json()["context"]["evidence_fit"] == "stop"
        assert (await h.client.patch("/api/settings", json={"context": {"evidence_fit": "skip"}})).status_code == 400
        changed = await h.client.patch("/api/settings", json={"context": {"evidence_fit": "pass_over"}})
        assert changed.status_code == 200 and "context.evidence_fit" in changed.json()["changed"]
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        turn = next(d for k, d in events(response) if k == "turn")
        sent = h.last_user("local")
        assert "40 Nm" in sent and "reading199" not in sent and "[S1] Zorblat manual" in sent
        assert "1 passage from 1 source sent (1 passed over: too large for the room left)" in turn["context"]
        assert [s["url"] for s in turn["web"]["sources"]] == [SMALL] and turn["web"]["from_sources"] is True
        record = h.store.last_turn(conversation)
        rows = h.store._conn.execute("SELECT rank, alias FROM turn_evidence WHERE turn_id = ? ORDER BY rank",
                                     (record.id,)).fetchall()
        assert [(r["rank"], r["alias"]) for r in rows] == [(1, None), (2, "S1")]  # the gap, as stored
        requests = (len(h.searches.requests), len(h.fetches.requests))
    async with tight(tmp_path, local=flaky) as h:  # a restart, under the default: the stored passages go again
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user("local") == sent and (h.searches.requests, h.fetches.requests) == ([], [])
        assert requests == (1, 2)


# --- the run record and the report ------------------------------------------------------------------


async def test_a_run_record_carries_the_count_and_the_report_names_it_only_when_there_is_one(tmp_path):
    async with harness(tmp_path) as (controller, _, _):
        questions = parse_question_set(SET).confirmed()
        records = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, questions)]
    assert [r["harness"]["evidence_passed_over"] for r in records] == [0, 0]
    assert harness_summary(records)["passed_over"] == (0, 0)
    judged = [{**r, "judge": {"status": "judged", "label": "correct", "hedged": False}} for r in records]
    assert not any("passed over" in line for line in _harness_lines(judged, None))
    some = [{**r, "harness": {**r["harness"], "evidence_passed_over": n}} for r, n in zip(judged, (2, 0))]
    assert "- Passages passed over (too large for the room left): 2, in 1 turn" in _harness_lines(some, None)
    before = [{**r, "harness": {k: v for k, v in r["harness"].items() if k != "evidence_passed_over"}} for r in judged]
    assert harness_summary(before)["passed_over"] == (0, 0)  # a record from before T39 reads


# --- a row arm under the setting (`row --also-context`) ---------------------------------------------------

QUESTION = f'''
[[question]]
id = "en-stable-01"
language = "en"
category = "stable"
question = "{ASKED}"
gold = ["40 Nm"]
status = "confirmed"
'''


def test_also_context_takes_the_evidence_setting_and_refuses_the_rest_before_anything_runs():
    assert also_context(["evidence_fit=pass_over"]) == (("evidence_fit", "pass_over"),)
    assert also_context([]) == ()
    for raw, message in (("evidence_fit", "expected KEY=VALUE"), ("history_digest=true", "change nothing on"),
                         ("evidence_fit=skip", "Input should be"), ("evidence_fit=stop", "already runs under")):
        with pytest.raises(ConfigError, match=message):
            also_context([raw])
    [step] = row_steps(also_context=(("evidence_fit", "pass_over"),))[4:]
    assert (step.name, step.trigger, step.changed, step.context) == (
        "Web Auto, trigger off, [context] evidence_fit = pass_over", "off", (), (("evidence_fit", "pass_over"),))


class Lines:
    def __init__(self) -> None:
        self.records: list[dict] = []

    def write(self, record: dict) -> None:
        self.records.append(record)


@pytest.mark.parametrize("context, passed, from_sources", [(None, 0, False),
                                                           (ContextSettings(evidence_fit="pass_over"), 1, True)])
async def test_a_harness_arm_runs_under_the_context_it_is_given_and_its_header_says_so(tmp_path, context, passed,
                                                                                    from_sources):
    pipeline = web(fake_tavily([result(SMALL, "Zorblat manual", "zorblat gasket torque")]),
                   {BIG: BIG_HTML, SMALL: SMALL_HTML}, passage_words=500)[0]
    t = transport(fake_llama_server())
    out = Lines()
    header = dict(run_id="evalrun_x", set_path=Path("s"), set_sha256="0" * 64, questions=1, repo_root=tmp_path)
    with ConversationStore.open(tmp_path / "run.db") as store:
        await harness_step(out, store, make_binding("local", execution=TIGHT, **LOCAL), pipeline, ARM_WEB_ON,
                           parse_question_set(QUESTION).confirmed(), header, lambda done, record: None,
                           database=tmp_path / "run.db", make=lambda b: adapter_for(b, t), context=context)
    run, item = out.records
    assert run["context"]["evidence_fit"] == ("stop" if context is None else "pass_over")
    assert item["harness"]["evidence_passed_over"] == passed
    assert item["harness"]["web"]["from_sources"] is from_sources


async def test_a_row_runs_one_more_arm_under_the_changed_context_and_older_runs_are_still_reused(tmp_path):
    s = InProcess(tmp_path)
    judge_t = transport(fake_chat_server(reply=lambda body: VERDICT))
    lines: list[str] = []
    deps = Deps(make=s.make, web=lambda w: web(coverage_trigger=w.coverage_trigger)[0],
                judge=lambda b: adapter_for(b, judge_t), environ=SEARCH_KEY, echo=lines.append, warn=lines.append,
                today=lambda: "2026-11-14")
    opts = dataclasses.replace(options(tmp_path), also_context=(("evidence_fit", "pass_over"),))
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    row = await run_row(config, s.binding, s.models, model, QUESTIONS, opts, deps)
    runs = sorted(p for p in (tmp_path / "runs").glob("*-web_auto-*.jsonl") if not p.name.endswith(".judged.jsonl"))
    headers = {p: read(p)[0] for p in runs}
    assert sorted((h["web"]["coverage_trigger"], h["context"]["evidence_fit"]) for h in headers.values()) == [
        ("no_passages", "stop"), ("off", "pass_over"), ("off", "stop")]
    text = row.read_text()
    assert "| Web Auto, trigger off, [context] evidence_fit = pass_over |" in text
    assert "- **Differs — [context] evidence_fit:**" in text and '"context": {"evidence_fit": "pass_over"}' in text
    chats = s.chats()

    # A run made before headers recorded `[context]` ran under the defaults: it is still the baseline.
    baseline = next(p for p, h in headers.items() if (h["web"]["coverage_trigger"], h["context"]["evidence_fit"])
                    == ("off", "stop"))
    records = read(baseline)
    records[0].pop("context")
    baseline.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")
    again: list[str] = []
    await run_row(config, s.binding, s.models, model, QUESTIONS, opts, dataclasses.replace(deps, echo=again.append))
    assert s.chats() == chats and sum("reusing" in line for line in again) == 5
    plain: list[str] = []
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path),
                  dataclasses.replace(deps, echo=plain.append))
    assert s.chats() == chats and sum("reusing" in line for line in plain) == 4  # the changed arm is not the baseline
