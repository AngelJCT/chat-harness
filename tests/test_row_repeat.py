"""`evaluation row --repeat N`: the baseline arm again, under the same settings, until it has N runs.

Fixtures only, as tests/test_row.py: the in-process llama-server, fixture search and pages, a fixture judge.
Nothing here measures a model. What is tested is the row's bookkeeping: that a repeat is another run and never
the baseline's own file, that complete runs are reused, and that the table shows what its records hold.
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from chat_harness.evaluation.report import render_repeats
from chat_harness.evaluation.row import find_model, row_steps, run_row
from test_row import QUESTIONS, InProcess, config_for, deps, options, read

pytestmark = pytest.mark.anyio


def baselines(tmp_path) -> list:
    runs = sorted(p for p in (tmp_path / "runs").glob("*-web_auto-*.jsonl") if not p.name.endswith(".judged.jsonl"))
    return [p for p in runs if read(p)[0]["web"]["coverage_trigger"] == "off"]


def test_repeats_are_the_last_steps_and_one_is_the_row_as_it_was():
    assert row_steps(repeat=1) == row_steps()
    steps = row_steps(also_boundary=True, repeat=3)
    assert [s.name for s in steps[-2:]] == ["Web Auto, trigger off (baseline), repeat 2",
                                            "Web Auto, trigger off (baseline), repeat 3"]
    baseline = steps[2]
    for n, step in zip((2, 3), steps[-2:]):  # the same arm and settings as the baseline; only the count differs
        assert dataclasses.replace(step, name=baseline.name, repeat=1) == baseline and step.repeat == n


async def test_a_row_with_repeats_runs_the_baseline_again_and_says_how_the_runs_differ(tmp_path):
    s = InProcess(tmp_path)
    opts = dataclasses.replace(options(tmp_path), repeat=3)
    row = await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                        QUESTIONS, opts, deps(s.make))
    runs = baselines(tmp_path)
    assert len(runs) == 3 and len({read(p)[0]["run_id"] for p in runs}) == 3  # three runs, not one file three times
    headers = [{k: v for k, v in read(p)[0].items() if k not in ("run_id", "started_at", "database", "model")}
               for p in runs]
    assert headers[0] == headers[1] == headers[2]  # nothing a run records of its settings differs
    for p in runs:
        assert p.with_suffix(".db").exists() and p.with_name(p.stem + ".judged.jsonl").exists()
    [table] = (tmp_path / "runs").glob("*-repeats-*.md")
    text = row.read_text()
    assert "\n## Repeats of the baseline\n" in text and "3 runs under the same settings" in text
    assert table.read_text().split("\n", 1)[1] in text.replace("\n### ", "\n# ")  # the table, as written beside the runs
    assert f"- Same label in every run: {len(QUESTIONS)} of {len(QUESTIONS)} questions." in text  # the fixture judge
    record = json.loads(text.split("<!-- row-record ", 1)[1].split(" -->", 1)[0])
    assert [r.get("repeat") for r in record["runs"]] == [None, None, None, 2, 3]
    assert len({r["run"] for r in record["runs"]}) == 5


async def test_repeats_reuse_complete_baseline_runs_and_run_only_what_is_missing(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    first = await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), deps(s.make))
    assert "Repeats of the baseline" not in first.read_text() and not list((tmp_path / "runs").glob("*-repeats-*"))
    [original] = baselines(tmp_path)
    chats = s.chats()
    lines: list[str] = []
    opts = dataclasses.replace(options(tmp_path), repeat=2)
    await run_row(config, s.binding, s.models, model, QUESTIONS, opts, deps(s.make, lines=lines))
    assert sum("reusing" in line for line in lines) == 4  # the probe, bare, the baseline, the trigger arm
    assert "Web Auto, trigger off (baseline), repeat 2: running" in lines
    assert s.chats() - chats == len(QUESTIONS)  # one more run of the questions, and no other generation
    assert len(baselines(tmp_path)) == 2 and original in baselines(tmp_path)
    chats, lines = s.chats(), []
    again = await run_row(config, s.binding, s.models, model, QUESTIONS, opts, deps(s.make, lines=lines))
    assert s.chats() == chats and sum("reusing" in line for line in lines) == 5
    assert len(baselines(tmp_path)) == 2 and len(list((tmp_path / "runs").glob("*-repeats-*.md"))) == 1
    assert "(baseline), repeat 2 (reused)" in again.read_text()


async def test_unjudged_repeats_are_listed_and_the_row_says_why_there_is_no_table(tmp_path):
    s = InProcess(tmp_path)
    opts = dataclasses.replace(options(tmp_path, judge=None), repeat=2)
    row = await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                        QUESTIONS, opts, deps(s.make))
    text = row.read_text()
    assert len(baselines(tmp_path)) == 2 and not list((tmp_path / "runs").glob("*-repeats-*"))
    assert "## Repeats of the baseline\n\nNo table: not judged: the row ran with --no-judge." in text


def judged_run(run_id: str, labels: dict[str, str | None]):
    """A judged run as the report reads it: `labels` maps a question id to its label (None: the judge's reply
    could not be read)."""
    expected = {"a": "answer", "u": "abstain", "f": "reject_premise"}
    items = [{"question": {"id": qid, "language": "en", "category": "stable", "expected": expected[qid[0]],
                           "kind": "recent_event" if qid[0] == "a" else "not_yet"},
              "status": "completed",
              "judge": {"status": "unparseable"} if label is None else
                       {"status": "judged", "label": label, "hedged": False}}
             for qid, label in labels.items()]
    run = {"run_id": f"evalrun_{run_id}", "arm": "web_auto", "started_at": "2026-11-09T00:00:00+00:00",
           "question_set": "fixture.toml", "question_set_sha256": "0" * 64, "web": {"coverage_trigger": "off"}}
    return run, {"judge_binding": "judge", "judge_model_id": "fixture"}, items


def test_the_table_gives_each_runs_counts_their_range_and_the_questions_that_differ():
    text = render_repeats([
        judged_run("aaaaaaaa", {"a1": "correct", "a2": "correct", "a3": "incorrect", "u1": "abstained", "f1": "premise_rejected"}),
        judged_run("bbbbbbbb", {"a1": "correct", "a2": "incorrect", "a3": "correct", "u1": "abstained", "f1": "premise_rejected"}),
        judged_run("cccccccc", {"a1": "correct", "a2": "incorrect", "a3": None, "u1": "fabricated", "f1": "premise_rejected"}),
    ])
    assert "# Repeats — web_auto, trigger off: 3 runs under the same settings" in text
    assert "| As a good answer would be: all questions | 4/5 (80%) | 4/5 (80%) | 2/5 (40%) | 2 to 4 |" in text
    # The same count in two runs is not the same questions: a2 and a3 swap, and the table below says so.
    assert "| Accuracy (answerable) | 2/3 (67%) | 2/3 (67%) | 1/2 (50%) | 1 to 2 |" in text
    assert "| Premise rejection (false premise) | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) | 1 |" in text
    assert "- Same label in every run: 2 of 5 questions." in text
    assert ("- Questions labelled differently, run against run: aaaaaaaa and bbbbbbbb: 2; "
            "aaaaaaaa and cccccccc: 3; bbbbbbbb and cccccccc: 2.") in text
    assert "| a2 | correct | incorrect | incorrect |" in text
    assert "| a3 | incorrect | correct | judge_unparseable |" in text  # an unscored item is shown, never guessed
    assert "| u1 | abstained | abstained | fabricated |" in text
    assert "| a1 |" not in text and "| f1 |" not in text  # only the questions that differ are listed


def test_two_runs_that_agree_have_no_table_of_differences_and_other_sets_are_refused():
    same = {"a1": "correct", "u1": "abstained"}
    text = render_repeats([judged_run("aaaaaaaa", same), judged_run("bbbbbbbb", same)])
    assert "- Same label in every run: 2 of 2 questions." in text
    assert "| ID |" not in text and "run against run" not in text
    other = judged_run("cccccccc", same)
    other[0]["question_set_sha256"] = "1" * 64
    from chat_harness.domain import ConfigError
    with pytest.raises(ConfigError, match="different question sets"):
        render_repeats([judged_run("aaaaaaaa", same), other])


def test_the_command_refuses_a_repeat_count_below_one(tmp_path, capsys):
    from chat_harness.evaluation.__main__ import main
    from test_eval_launch import config as launch_config

    path = launch_config(tmp_path, detect=True)
    assert main(["row", "--models", "Garden-7B-Q4_K_M", "--config", str(path), "--set",
                 str(tmp_path / "questions.toml"), "--out-dir", str(tmp_path / "runs"), "--repeat", "0"]) == 2
    assert "--repeat counts the baseline's runs in all" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()
