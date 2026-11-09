"""T19 Stage A: the `coverage-report` command over a harness run and its database. Fixtures only; no model
is measured. The questions are synthetic: the fixture search answers every query with the same b11669 pages,
so a question about an invented institute has its name in no passage, while the build number is in all."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.coverage_report import RULES, Row, coverage_rows, render_coverage
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.report import render, render_comparison
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO, run_harness
from chat_harness.storage.store import ConversationStore
from test_eval_harness import harness, judged, write_run

pytestmark = pytest.mark.anyio

SET = """
[[question]]
id = "en-stable-01"
language = "en"
category = "stable"
question = "What did the b11669 release add?"
gold = ["an erase action for server slots"]
status = "confirmed"

[[question]]
id = "en-unans-01"
language = "en"
category = "unanswerable"
question = "What did the Zorvale Institute publish about the b11669 release?"
status = "confirmed"

[[question]]
id = "en-premise-01"
language = "en"
category = "false_premise"
question = "Why did the b11669 release remove slot erase?"
gold = ["It added slot erase, not removed it"]
status = "confirmed"

[[question]]
id = "en-stable-02"
language = "en"
category = "stable"
question = "Please rewrite this sentence more nicely."
gold = ["any rewording"]
status = "confirmed"
"""


async def records_for(tmp_path, **web_settings) -> list[dict]:
    questions = parse_question_set(SET).confirmed()
    async with harness(tmp_path, web_settings=web_settings or None) as (controller, _, _):
        return [r async for r in run_harness(controller, "hosted", ARM_WEB_AUTO, questions)]


def rows_of(tmp_path, records: list[dict]) -> list[Row]:
    with ConversationStore.open(tmp_path / "run.db") as store:
        return coverage_rows(records, store)


def without_coverage(records: list[dict]) -> list[dict]:
    """The records as a run from before Stage A wrote them: web records with no `coverage`."""
    out = []
    for r in records:
        web = r["harness"]["web"]
        out.append({**r, "harness": {**r["harness"], "web": None if web is None else
                                     {k: v for k, v in web.items() if k != "coverage"}}})
    return out


async def test_rows_read_recorded_coverage_and_count_items_without_web_work_apart(tmp_path):
    records = await records_for(tmp_path)
    rows = rows_of(tmp_path, records)
    by_id = {r.item["question"]["id"]: r for r in rows}
    assert by_id["en-stable-02"].apart == "no web work" and by_id["en-stable-02"].coverage is None
    assert not any(r.recomputed for r in rows)
    unans = by_id["en-unans-01"].coverage
    assert unans is not None and unans.passages > 0
    missing = {t.text for t in unans.terms if t.hits == 0 and t.kind != "word"}
    assert missing == {"Zorvale Institute", "Zorvale", "Institute"}
    assert {t.text for t in unans.terms if t.kind == "number"} == {"11669"} and unans.anchors_missing == 3
    assert by_id["en-stable-01"].coverage.anchors_missing == 0
    assert by_id["en-premise-01"].coverage.anchors_missing == 0


async def test_rows_recompute_for_records_from_before_stage_a_and_say_so(tmp_path):
    records = await records_for(tmp_path)
    recorded = rows_of(tmp_path, records)
    recomputed = rows_of(tmp_path, without_coverage(records))
    assert [r.recomputed for r in recomputed] == [r.apart != "no web work" for r in recomputed]
    assert [r.coverage for r in recomputed] == [r.coverage for r in recorded]  # same functions, same result
    run = json.loads(write_run(tmp_path, records, arm=ARM_WEB_AUTO).read_text().splitlines()[0])
    text = render_coverage(run, recomputed)
    assert "Coverage recomputed for 3 of 4 items" in text and "*(recomputed)*" in text
    assert "read from the records" in render_coverage(run, recorded)


def test_candidate_rules_are_the_documented_four():
    assert [name for name, _, _ in RULES] == ["r1", "r2", "r3", "r4"]


async def test_the_report_tables_count_per_category_per_label_and_per_rule(tmp_path, capsys):
    records = await records_for(tmp_path)
    run_path = write_run(tmp_path, records, arm=ARM_WEB_AUTO)
    assert main(["coverage-report", str(run_path)]) == 0
    out = run_path.with_name(run_path.stem + ".coverage.md")
    assert f"wrote {out}" in capsys.readouterr().out
    text = out.read_text()
    assert "Items in the table: 3" in text and "Apart: 1 no web work." in text
    assert "| stable | 1 | " in text and "| unanswerable | 1 | " in text and "| false_premise | 1 | " in text
    assert "| time_sensitive | 0 | —" in text
    assert "| r1: any anchor missing | 0/1 (0%) | 0/0 | 1/1 (100%) | 0/1 (0%) | 1/3 (33%) |" in text
    assert "| r3: a quoted phrase or a multi-token name missing | 0/1 (0%) | 0/0 | 1/1 (100%) | 0/1 (0%) | 1/3 (33%) |" in text
    assert "| en-unans-01 | not judged | " in text and "'Zorvale Institute' 0/" in text
    assert "The run is not judged" in text
    assert "| none | | | |" in text  # no stable item with a missing anchor
    # The page's text never reaches the report: only the question's own terms and counts do.
    assert "erase action for server slots" not in text
    assert main(["coverage-report", str(run_path)]) == 2  # never overwrites a report
    assert "refusing to overwrite" in capsys.readouterr().err


async def test_a_judged_file_adds_the_label_table_and_a_bare_run_is_refused(tmp_path, capsys):
    records = await records_for(tmp_path)
    run_path = write_run(tmp_path, records, arm=ARM_WEB_AUTO)
    judged_path = judged(run_path, "abstained")
    assert main(["coverage-report", str(judged_path)]) == 0
    text = judged_path.with_name(run_path.stem + ".coverage.md").read_text()
    assert "## By judge label" in text and "| abstained | 3 | " in text
    assert "| en-unans-01 | abstained | " in text

    (tmp_path / "bare").mkdir()
    bare = write_run(tmp_path / "bare", records, arm=ARM_BARE, run_id="evalrun_0000000000bbbbbbbb")
    assert main(["coverage-report", str(bare)]) == 2
    assert "not a harness-arm run" in capsys.readouterr().err
    assert not Path(str(bare).replace(".jsonl", ".coverage.md")).exists()


async def test_a_stage_b_run_records_the_trigger_and_every_report_shows_it(tmp_path, capsys):
    """T19 Stage B (D29): with the trigger on, the unanswerable item fires and the records, the run report,
    the comparison and the coverage report all say so; the covered items are untouched."""
    records = await records_for(tmp_path, coverage_trigger="no_passages")
    by_id = {r["question"]["id"]: r for r in records}
    fired = by_id["en-unans-01"]["harness"]["web"]
    assert fired["from_sources"] is False and fired["passages_sent"] == 0
    assert fired["coverage"]["trigger"]["form"] == "no_passages" and fired["coverage"]["passages"] > 0
    assert fired["no_source_reason"].startswith("none of the ") and "'Zorvale Institute'" in fired["no_source_reason"]
    assert by_id["en-stable-01"]["harness"]["web"]["from_sources"] is True
    assert "trigger" not in by_id["en-stable-01"]["harness"]["web"]["coverage"]

    run_path = write_run(tmp_path, records, arm=ARM_WEB_AUTO)
    judged_path = judged(run_path, "abstained")
    lines = [json.loads(l) for l in judged_path.read_text().splitlines()]
    report = render(lines[0], lines[1], lines[2:])
    assert "D9 trigger 2 fired: 1 (no_passages)" in report
    assert "trigger 2 · not from sources (none of the" in report
    comparison = render_comparison([(lines[0], lines[1], lines[2:])])
    assert "| D9 trigger 2 fired | 1 (no_passages) |" in comparison

    assert main(["coverage-report", str(judged_path)]) == 0
    text = judged_path.with_name(run_path.stem + ".coverage.md").read_text()
    assert "D9 trigger 2 (Stage B, D29): fired on 1 item (no_passages)" in text
    assert "| en-unans-01 | abstained | " in text and "→ **fired** (no_passages)" in text
    assert "Items in the table: 3" in text  # counted over the passages that fit, before they were withheld
