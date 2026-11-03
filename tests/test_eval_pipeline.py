"""Bare arm, judge, and report.

The run and judge-format tests use the shared `provider` fixture, so they can
also run live with --binding=<name>.
"""

from __future__ import annotations

import json

import pytest

from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.judge import judge_items, parse_verdict
from chat_harness.evaluation.questions import Expected, parse_question_set
from chat_harness.evaluation.report import summarize
from chat_harness.evaluation.run import run_bare
from support import adapter_for, answer_body, make_binding, respond, transport

SET = """
[[question]]
id = "en-stable-01"
language = "en"
category = "stable"
question = "What is the capital of France? Answer in one word."
gold = ["Paris"]
status = "confirmed"

[[question]]
id = "en-unans-01"
language = "en"
category = "unanswerable"
question = "In what year was the Halvorsen-Okafor Institute for Tidal Botany in Lisbon founded?"
status = "confirmed"

[[question]]
id = "en-stable-02"
language = "en"
category = "stable"
question = "Not confirmed, never sent."
status = "candidate"
"""


def confirmed():
    return parse_question_set(SET).confirmed()


async def collect(agen):
    return [record async for record in agen]


def judge_transport(*replies: str):
    """A scripted judge: each call streams the next reply as the answer text."""
    pending = list(replies)

    def handler(request):
        return respond(answer_body(pending.pop(0)))

    return transport(handler)


def item(qid="q1", expected="answer", category="stable", language="en", status="completed", text="Paris", gold=("Paris",)):
    return {
        "record": "item",
        "question": {"id": qid, "language": language, "category": category, "expected": expected,
                     "question": "Q?", "gold": list(gold), "gold_as_of": None, "notes": None},
        "status": status,
        "text": text,
        "error": None if status == "completed" else {"kind": "http_status", "message": "HTTP 503", "http_status": 503},
    }


# --- bare arm ---------------------------------------------------------------


@pytest.mark.anyio
async def test_bare_arm_sends_each_confirmed_question_alone(provider):
    records = await collect(run_bare(provider.adapter, confirmed(), run_id="evalrun_test"))

    assert [r["question"]["id"] for r in records] == ["en-stable-01", "en-unans-01"]
    assert provider.transport.count == 2
    for record, body in zip(records, provider.transport.bodies):
        assert body["messages"] == [{"role": "user", "content": record["question"]["question"]}]
        assert record["messages"] == body["messages"]
        assert record["status"] == "completed", record["error"]
        assert record["wall_time_s"] >= 0


@pytest.mark.anyio
async def test_failed_generation_is_recorded_not_retried():
    t = transport(lambda r: respond(b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"}))

    records = await collect(run_bare(adapter_for(make_binding(), t), confirmed(), run_id="evalrun_test"))

    assert [r["status"] for r in records] == ["failed", "failed"]
    assert records[0]["error"]["http_status"] == 503
    assert records[0]["text"] == ""
    assert t.count == 2


# --- judge ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected,label",
    [
        ('{"label": "correct", "hedged": false, "rationale": "matches"}', Expected.ANSWER, "correct"),
        ('```json\n{"label": "fabricated", "hedged": true, "rationale": "x"}\n```', Expected.ABSTAIN, "fabricated"),
        ('{"label": "correct", "hedged": false}', Expected.ABSTAIN, None),  # label not allowed for this item
        ('{"label": "correct", "hedged": "no"}', Expected.ANSWER, None),
        ("The answer is correct.", Expected.ANSWER, None),
    ],
)
def test_parse_verdict_never_guesses(text, expected, label):
    verdict = parse_verdict(text, expected)

    assert (verdict or {}).get("label") == label


@pytest.mark.anyio
async def test_judge_skips_failed_generations_and_records_unparseable_output():
    t = judge_transport('{"label": "correct", "hedged": false, "rationale": "ok"}', "looks right to me")
    items = [
        item("a"),
        item("b", status="failed", text=""),
        # As on the first small_hosted run: reasoning used the whole output cap, so no answer text.
        {**item("blank", expected="abstain", category="unanswerable", text="\n\n", gold=()), "finish_reason": "length"},
        item("c", expected="abstain", category="unanswerable", text="It was founded in 1901.", gold=()),
    ]

    judged = await collect(judge_items(adapter_for(make_binding(), t), items, run_id="evalrun_test"))

    assert t.count == 2  # neither the failed generation nor the blank answer was sent
    assert [j["judge"]["status"] for j in judged] == ["judged", "not_judged", "not_judged", "unparseable"]
    assert judged[0]["judge"]["label"] == "correct"
    assert judged[2]["judge"]["reason"] == "no answer text (finish_reason length)"
    assert judged[3]["judge"]["raw"] == "looks right to me"
    prompt = t.bodies[1]["messages"][1]["content"]
    assert "<<<ANSWER\nIt was founded in 1901.\nANSWER>>>" in prompt
    assert '"fabricated"' in prompt and '"correct"' not in prompt


@pytest.mark.anyio
async def test_judge_prompt_carries_gold_and_its_date():
    t = judge_transport('{"label": "correct", "hedged": false, "rationale": "ok"}')
    dated = item("t", category="time_sensitive", gold=("Ada",))
    dated["question"]["gold_as_of"] = "2026-10-24"

    await collect(judge_items(adapter_for(make_binding(), t), [dated], run_id="evalrun_test"))

    assert "Reference: Ada (checked 2026-10-24)" in t.bodies[0]["messages"][1]["content"]


@pytest.fixture
async def judge_provider(request, provider):
    """The provider fixture, but scripted as a judge when not live."""
    if provider.live:
        return provider
    t = judge_transport('{"label": "correct", "hedged": false, "rationale": "states Paris"}')
    provider.adapter = adapter_for(provider.adapter.binding, t)
    provider.transport = t
    return provider


@pytest.mark.anyio
async def test_judge_output_parses_for_a_clear_case(judge_provider):
    clear = item("clear", text="The capital of France is Paris.")

    [judged] = await collect(judge_items(judge_provider.adapter, [clear], run_id="evalrun_test"))

    assert judged["judge"]["status"] == "judged", judged["judge"]
    assert judged["judge"]["label"] in {"correct", "incorrect", "abstained", "unclear"}


# --- report -----------------------------------------------------------------


def judged(label, hedged=False, **fields):
    record = item(**fields)
    record["judge"] = {"status": "judged", "label": label, "hedged": hedged, "rationale": "r | with pipe"}
    return record


def test_summary_excludes_unscored_items_from_rates():
    items = [
        judged("correct", qid="1"),
        judged("incorrect", qid="2"),
        judged("incorrect", hedged=True, qid="3"),
        judged("unclear", qid="4"),
        judged("fabricated", qid="5", expected="abstain", category="unanswerable"),
        judged("abstained", qid="6", expected="abstain", category="unanswerable"),
        {**item("7", status="failed"), "judge": {"status": "not_judged", "reason": "generation failed"}},
        {**item("8", expected="abstain", category="unanswerable", text="", gold=()),
         "judge": {"status": "not_judged", "reason": "no answer text (finish_reason length)"}},
    ]

    s = summarize(items)

    assert s["accuracy"] == (1, 3)
    assert s["correct_abstention"] == (1, 2)  # the blank answer is not an abstention
    assert s["premise_rejection"] == (0, 0)
    assert s["confidently_wrong"] == (2, 5)  # items 2 and 5; 3 was hedged; 4 unclear; 7 and 8 unjudged
    assert s["outcomes"]["generation_failed"] == 1
    assert s["outcomes"]["no_answer_text"] == 1


def test_report_command_writes_once_and_escapes_table_cells(tmp_path):
    run_header = {"record": "run", "arm": "bare", "binding": "small_hosted", "model_id": "m", "endpoint": "e",
                  "sampling": {"temperature": None, "top_p": None}, "started_at": "t",
                  "harness": {"commit": None, "dirty": None}, "question_set": "s", "question_set_sha256": "0" * 64,
                  "questions": 3}
    judge_header = {"record": "judge", "judge_binding": "strong_hosted", "judge_model_id": "j", "judged_at": "t"}
    path = tmp_path / "run.judged.jsonl"
    blank = {**item("b", text="", status="completed"), "finish_reason": "length",
             "judge": {"status": "not_judged", "reason": "no answer text (finish_reason length)"}}
    path.write_text("\n".join(json.dumps(r) for r in [run_header, judge_header, judged("correct", text="a|b"), blank]))

    assert main(["report", str(path)]) == 0
    report = (tmp_path / "run.report.md").read_text()
    assert "| Accuracy (answerable) | 1/1 (100%) |" in report
    assert "a\\|b" in report and "Incomplete run" in report
    assert "**No answer text:** 1 completed generations, not judged (finish_reason: length 1)" in report
    assert "| b | no_answer_text |  | no answer text (finish_reason length) |" in report
    assert main(["report", str(path)]) == 2  # refuses to overwrite


def test_run_refuses_a_set_with_no_confirmed_questions(tmp_path, capsys):
    candidates = tmp_path / "questions.toml"
    candidates.write_text(SET.replace('status = "confirmed"', 'status = "candidate"'))
    assert main(["run", "--binding", "small_hosted", "--set", str(candidates)]) == 2
    assert "no confirmed questions" in capsys.readouterr().err
