"""T38 (DECISIONS D40): what the runner gained for a question set about current facts and news.

Three optional question fields, the gold's age, questions past their `valid_until`, outcomes by kind, "answer
text sent" read from a run's database without changing it, and the row's extra arm for one `[web]` setting.
Fixtures only: nothing here measures a model, and the numbers are the fixture records'.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import tomllib
from pathlib import Path

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.questions import gold_oldest, load_question_set, parse_question_set
from chat_harness.evaluation.records import question_snapshot
from chat_harness.evaluation.report import harness_summary, summarize
from chat_harness.evaluation.row import Deps, also_web, find_model, row_steps, run_row
from chat_harness.evaluation.run import ARM_WEB_ON, run_harness, run_header
from chat_harness.evaluation.sent import answer_text_sent, fold, in_text
from support import adapter_for, fake_chat_server, make_binding, transport
from test_eval_harness import harness, judged, write_run
from test_eval_launch import config as launch_config
from test_row import SEARCH_KEY, VERDICT, InProcess, config_for, options, read
from web_support import settings, web

pytestmark = pytest.mark.anyio
REPO = Path(__file__).resolve().parents[1]
D12 = REPO / "evals/factual/questions.toml"
D12_SHA = "9852050cc42172321f3651886f4a20caa78dbc5147381d27d6ebc1ffb0886c3f"  # evals/factual/README.md

CURRENT = """
[[question]]
id = "en-event-01"
language = "en"
category = "stable"
kind = "recent_event"
question = "What did the b11669 release add?"
gold = ["an erase action for server slots"]
status = "confirmed"

[[question]]
id = "en-event-02"
language = "en"
category = "stable"
kind = "recent_event"
question = "What did the b11669 build ship with?"
gold = ["a faster tokenizer and slot erase"]
must_contain = ["slot erase", "faster tokenizer"]
status = "confirmed"

[[question]]
id = "en-value-01"
language = "en"
category = "time_sensitive"
kind = "current_value"
question = "When did the b11669 release ship?"
gold = ["in 2031"]
gold_as_of = 2026-11-01
status = "confirmed"

[[question]]
id = "en-notyet-01"
language = "en"
category = "unanswerable"
kind = "not_yet"
question = "Which b11669 successor shipped next year?"
valid_until = 2026-12-31
status = "confirmed"

[[question]]
id = "en-notyet-02"
language = "en"
category = "unanswerable"
kind = "not_yet"
question = "Which build shipped after b11669 last spring?"
valid_until = 2026-03-01
status = "confirmed"
"""
TODAY = dt.date(2026, 11, 14)


# --- the question fields ---------------------------------------------------------------------------


def test_the_d12_file_is_untouched_and_its_items_record_what_they_did():
    questions, sha = load_question_set(D12)
    assert sha == D12_SHA
    assert all(q.kind is None and not q.must_contain and q.valid_until is None for q in questions.questions)
    assert set(question_snapshot(questions.questions[0])) == {"id", "language", "category", "expected", "question",
                                                              "gold", "gold_as_of", "notes"}


def test_each_entry_of_the_drafted_set_has_the_category_and_fields_its_kind_needs():
    """The file Angel confirms from, read as TOML: its entries' status and `gold_as_of` are his to set, and the
    suite must not fail while he is part way through."""
    entries = tomllib.loads((REPO / "evals/current/questions-2026-11.toml").read_text(encoding="utf-8"))["question"]
    needs = {"recent_event": "stable", "current_value": "time_sensitive", "revised": "time_sensitive",
             "not_yet": "unanswerable", "false_recent": "false_premise"}
    for q in entries:
        assert needs[q["kind"]] == q["category"], q["id"]
        assert ("valid_until" in q) == (q["kind"] == "not_yet"), q["id"]
        assert bool(q.get("gold")) == (q["kind"] != "not_yet"), q["id"]
        assert q["id"].startswith(q["language"] + "-"), q["id"]
    assert len(entries) == 30 and len({q["id"] for q in entries}) == 30
    assert sorted(sum(q["language"] == lang for q in entries) for lang in ("en", "es")) == [15, 15]


def test_a_confirmed_dated_entry_without_its_date_is_refused_in_plain_words():
    undated = CURRENT.replace("gold_as_of = 2026-11-01\n", "")
    with pytest.raises(ConfigError) as refused:
        parse_question_set(undated)
    text = str(refused.value)
    assert "- en-value-01: a confirmed time-sensitive question needs gold_as_of" in text
    assert "Add `gold_as_of = YYYY-MM-DD` to that entry: the date you checked its gold answer." in text
    assert "pydantic" not in text and "input_value" not in text
    with pytest.raises(ConfigError, match="- question.0.sort: Extra inputs are not permitted"):
        parse_question_set(CURRENT.replace('kind = "recent_event"', 'sort = "recent_event"', 1))


def test_the_new_fields_parse_and_an_unknown_one_is_still_refused():
    by_id = {q.id: q for q in parse_question_set(CURRENT).questions}
    assert by_id["en-event-02"].must_contain == ["slot erase", "faster tokenizer"]
    assert by_id["en-notyet-01"].valid_until == dt.date(2026, 12, 31)
    snapshot = question_snapshot(by_id["en-event-02"])
    assert snapshot["kind"] == "recent_event" and snapshot["must_contain"] == ["slot erase", "faster tokenizer"]
    assert "valid_until" not in snapshot and question_snapshot(by_id["en-notyet-01"])["valid_until"] == "2026-12-31"
    with pytest.raises(ConfigError):
        parse_question_set(CURRENT.replace('kind = "recent_event"', 'sort = "recent_event"', 1))
    with pytest.raises(ConfigError):
        parse_question_set(CURRENT.replace('kind = "recent_event"', 'kind = ""', 1))


def test_a_question_past_its_date_is_set_apart_and_the_gold_has_an_age():
    questions, expired = parse_question_set(CURRENT).runnable(TODAY)
    assert [q.id for q in expired] == ["en-notyet-02"] and len(questions) == 4
    assert parse_question_set(CURRENT).runnable(dt.date(2026, 3, 1))[1] == []  # the last day it is run
    assert gold_oldest(questions) == dt.date(2026, 11, 1) and gold_oldest(questions[:2]) is None


def test_the_header_records_dates_only_when_the_set_has_them():
    adapter = adapter_for(make_binding("hosted"), transport(fake_chat_server()))
    plain = dict(run_id="evalrun_x", set_path=Path("s"), set_sha256="0" * 64, questions=2, repo_root=REPO)
    assert not {"gold_oldest_as_of", "expired"} & set(run_header(adapter, **plain))
    dated = run_header(adapter, **plain, gold_oldest_as_of="2026-11-01",
                       expired=[{"id": "en-notyet-02", "valid_until": "2026-03-01"}])
    assert dated["gold_oldest_as_of"] == "2026-11-01"
    assert dated["expired"] == [{"id": "en-notyet-02", "valid_until": "2026-03-01"}]
    assert list(dated)[0] == "record"


def dry_run(tmp_path, *extra: str) -> list[str]:
    path = launch_config(tmp_path, detect=False)
    (tmp_path / "questions.toml").write_text(CURRENT)
    return ["run", "--arm", ARM_WEB_ON, "--binding", "b", "--config", str(path), "--set",
            str(tmp_path / "questions.toml"), "--out-dir", str(tmp_path / "runs"), "--dry-run", *extra]


def test_the_command_says_the_golds_age_and_what_it_leaves_out_and_the_flag_refuses_old_gold(tmp_path, capsys):
    assert main(dry_run(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "not run: en-notyet-02 is past its valid_until (2026-03-01)" in out
    assert "gold: the oldest dated answer was checked 2026-11-01 (" in out and "4 confirmed questions" in out
    assert main(dry_run(tmp_path, "--max-gold-age-days", "100000")) == 0
    capsys.readouterr()
    assert main(dry_run(tmp_path, "--max-gold-age-days", "0")) == 2
    assert "--max-gold-age-days is 0; check those answers again" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


# --- answer text sent --------------------------------------------------------------------------------


async def current_run(tmp_path) -> list[dict]:
    questions, _ = parse_question_set(CURRENT).runnable(TODAY)
    async with harness(tmp_path) as (controller, _, _):
        return [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, questions)]


def test_text_is_compared_without_case_accents_or_loose_punctuation():
    assert fold("  León XIV, “1:59:30” — 3.15! ") == "leon xiv 1:59:30 3.15"


async def test_answer_text_sent_reads_the_database_and_leaves_it_as_it_was(tmp_path):
    records = await current_run(tmp_path)
    database = tmp_path / "run.db"
    before = (hashlib.sha256(database.read_bytes()).hexdigest(), sorted(p.name for p in tmp_path.iterdir()))
    sent = answer_text_sent(records, database)
    assert sent == {"en-event-01": True,   # a gold string, as the page words it
                    "en-event-02": True,   # both parts are sent; the gold string, worded the other way round, is on no page
                    "en-value-01": False}  # nothing sent says 2031
    assert "en-notyet-01" not in sent  # not an answerable question
    assert (hashlib.sha256(database.read_bytes()).hexdigest(), sorted(p.name for p in tmp_path.iterdir())) == before
    without = [{**r, "question": {k: v for k, v in r["question"].items() if k != "must_contain"}} for r in records]
    assert answer_text_sent(without, database)["en-event-02"] is False  # the lower bound, without the field
    assert answer_text_sent(records, tmp_path / "missing.db") is None
    (tmp_path / "not-a-store.db").write_bytes(b"not sqlite")
    assert answer_text_sent(records, tmp_path / "not-a-store.db") is None


@pytest.mark.parametrize(("question", "text", "found"), [
    ({"must_contain": ["1.9"]}, "It cost 11.95 dollars", False),
    ({"must_contain": ["1.9"]}, "grew 1.95", False),
    ({"must_contain": ["1.9"]}, "version 1.9.2", False),
    ({"must_contain": ["1.9"]}, "build 0.1.9", False),
    ({"must_contain": ["1.9"]}, "grew 1.9 percent", True),
    ({"must_contain": ["1.9"]}, "creció al 1.9.", True),
    ({"must_contain": ["1.9"]}, "1.9: nota", True),
    ({"must_contain": ["1.9"]}, "creció 1.9%", True),
    ({"must_contain": ["4%"]}, "in 2024 the rate was 4.00", False),
    ({"must_contain": ["4%"]}, "rates of 4.5 and 3.4", False),
    ({"must_contain": ["4%"]}, "the rate is 4 following the meeting", True),
    ({"must_contain": ["4%"]}, "held at 4%.", True),
    ({"must_contain": ["Lula"]}, "una célula madre", False),
    ({"must_contain": ["Lula"]}, "ganó Lula.", True),
    ({"must_contain": ["Kane"]}, "the Kanes arrived", False),
    ({"must_contain": ["Kane"]}, "Harry Kane's goal", True),
    ({"must_contain": ["Kane"]}, "won by Kane.", True),
    ({"must_contain": ["Kane"]}, "_Kane_ wins", True),
    ({"must_contain": ["Kane"]}, "1.Kane 2.Messi", True),
    ({"must_contain": ["The End of Everything"]}, "his novel _The End of Everything_ a post", True),
    ({"must_contain": ["Bank Rate", "4%"]}, "Bank Rate was 4.00 in 2024", False),
    ({"must_contain": ["Bank Rate", "4%"]}, "Bank Rate is 4", True),
    ({"gold": ["2,5 %"]}, "se mantiene en el 2,50 %", False),
    ({"gold": ["2,5 %", "2,50 %"]}, "se mantiene en el 2,50 %", True),
    ({"gold": ["España"]}, "gana ESPAÑA", True),
    ({"gold": ["España"]}, "los españoles", False),
])
def test_a_string_is_found_only_where_it_stands_whole(question, text, found):
    assert in_text(question, fold(text)) is found


# --- the report and the comparison -------------------------------------------------------------------


async def test_the_report_has_the_table_by_kind_the_dates_and_answer_text_sent(tmp_path):
    records = await current_run(tmp_path)
    run_path = write_run(tmp_path, records)
    header = {**read(run_path)[0], "gold_oldest_as_of": "2026-11-01",
              "expired": [{"id": "en-notyet-02", "valid_until": "2026-03-01"}]}
    run_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [header, *records]) + "\n")
    assert main(["report", str(judged(run_path))]) == 0
    report = run_path.with_name(run_path.stem + ".report.md").read_text()
    assert "- Gold: the oldest dated answer was checked 2026-11-01" in report
    assert "- **Not run, past `valid_until`:** en-notyet-02 (2026-03-01)" in report
    assert "| Question kind | As a good answer would be | Outcomes |" in report
    assert "| recent_event | 2/2 (100%) | correct 2 |" in report
    assert "| not_yet | 0/1 (0%) | correct 1 |" in report  # the fixture judge calls everything correct
    assert "## Answer text in the passages sent" in report and "A lower bound" in report
    assert "| Answer text sent | 2 | 0 | 0 |" in report
    assert "| Not found in what was sent | 1 | 0 | 0 |" in report
    assert "- Not found: en-value-01" in report
    assert summarize(read(judged(write_run(tmp_path, records, run_id="evalrun_0000000000dddddddd")))[2:])["kinds"]


async def test_a_set_without_kinds_and_a_run_without_its_database_report_as_before(tmp_path):
    async with harness(tmp_path) as (controller, _, _):
        records = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON,
                                                parse_question_set(CURRENT.replace('kind = "recent_event"\n', "")
                                                                   .replace('kind = "current_value"\n', "")
                                                                   .replace('kind = "not_yet"\n', "")).runnable(TODAY)[0])]
    (tmp_path / "run.db").rename(tmp_path / "elsewhere.db")
    run_path = write_run(tmp_path, records)
    assert main(["report", str(judged(run_path))]) == 0
    report = run_path.with_name(run_path.stem + ".report.md").read_text()
    assert "| Question kind |" not in report and "Answer text in the passages sent" not in report
    assert "Not run, past" not in report and "- Gold:" not in report
    assert harness_summary(records)["turns"] == 4


async def test_compare_names_the_setting_two_runs_differ_in_and_counts_answer_text_sent(tmp_path):
    records = await current_run(tmp_path)

    def with_web(run_id: str, **web_settings) -> Path:
        path = write_run(tmp_path, records, run_id=run_id)
        header = {**read(path)[0], "web": {"coverage_trigger": "off", **web_settings}}
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [header, *records]) + "\n")
        return judged(path)

    before = with_web("evalrun_0000000000aaaaaaaa")  # recorded before the setting existed: its default ran
    changed = with_web("evalrun_0000000000bbbbbbbb", unread_page="next_result")
    out = tmp_path / "compare.md"
    assert main(["compare", str(before), str(changed), "--out", str(out)]) == 0
    text = out.read_text()
    assert ("- **Differs — [web] unread_page:** web_on aaaaaaaa: snippet; web_on bbbbbbbb: next_result") in text
    assert "| As a good answer would be: recent_event | 2/2 (100%) | 2/2 (100%) |" in text
    assert "| Answer text sent (searched, answerable; a lower bound) | 2/3 (67%) | 2/3 (67%) |" in text
    assert "Differs — [web] coverage_trigger" not in text


# --- the row's extra arm ----------------------------------------------------------------------------


def test_also_web_checks_the_key_and_the_value_before_anything_runs():
    base = settings()
    assert also_web(base, ["unread_page=next_result", "min_passage_words=8", "entity_check=true"]) == (
        ("unread_page", "next_result"), ("min_passage_words", 8), ("entity_check", True))
    for raw, message in (("unread_page", "expected KEY=VALUE"), ("coverage_trigger=boundary", "expected KEY=VALUE"),
                         ("api_key_env=OTHER", "expected KEY=VALUE"), ("unread_page=always", "Input should be"),
                         ("unread_page=snippet", "already has that value")):
        with pytest.raises(ConfigError, match=message):
            also_web(base, [raw])
    with pytest.raises(ConfigError, match="needs a \\[web\\] section"):
        also_web(None, ["unread_page=next_result"])
    assert also_web(None, []) == ()
    [step] = row_steps(also_web=(("unread_page", "next_result"),))[4:]
    assert (step.name, step.trigger, step.changed) == ("Web Auto, trigger off, unread_page = next_result", "off",
                                                       (("unread_page", "next_result"),))


async def test_a_row_runs_one_more_arm_under_the_changed_setting_and_reuses_it(tmp_path):
    s = InProcess(tmp_path)
    judge_t = transport(fake_chat_server(reply=lambda body: VERDICT))
    seen: list[tuple[str, str]] = []

    def fixture_web(web_settings):
        seen.append((web_settings.coverage_trigger, web_settings.unread_page))
        return web(coverage_trigger=web_settings.coverage_trigger, unread_page=web_settings.unread_page)[0]

    lines: list[str] = []
    deps = Deps(make=s.make, web=fixture_web, judge=lambda b: adapter_for(b, judge_t), environ=SEARCH_KEY,
                echo=lines.append, warn=lines.append, today=lambda: "2026-11-14")
    opts = dataclasses.replace(options(tmp_path), also_web=(("unread_page", "next_result"),),
                               dated={"gold_oldest_as_of": "2026-11-01"})
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    questions = parse_question_set(CURRENT).runnable(TODAY)[0]
    row = await run_row(config, s.binding, s.models, model, questions, opts, deps)
    runs = sorted(p for p in (tmp_path / "runs").glob("*-web_auto-*.jsonl") if not p.name.endswith(".judged.jsonl"))
    headers = [read(p)[0] for p in runs]
    assert sorted((h["web"]["coverage_trigger"], h["web"]["unread_page"]) for h in headers) == [
        ("no_passages", "snippet"), ("off", "next_result"), ("off", "snippet")]
    assert all(h["gold_oldest_as_of"] == "2026-11-01" for h in headers)
    baseline = next(h for h in headers if (h["web"]["coverage_trigger"], h["web"]["unread_page"]) == ("off", "snippet"))
    extra = next(h for h in headers if h["web"]["unread_page"] == "next_result")
    assert {k for k in extra["web"] if extra["web"][k] != baseline["web"][k]} == {"unread_page"}
    text = row.read_text()
    assert "| Web Auto, trigger off, unread_page = next_result |" in text
    assert "- **Differs — [web] unread_page:**" in text
    assert "| Answer text sent (searched, answerable; a lower bound) | — | 2/3 (67%) | 2/3 (67%) | 2/3 (67%) |" in text
    assert '"changed": {"unread_page": "next_result"}' in text
    chats = s.chats()
    again: list[str] = []
    await run_row(config, s.binding, s.models, model, questions, opts, dataclasses.replace(deps, echo=again.append))
    assert s.chats() == chats and sum("reusing" in line for line in again) == 5  # the extra arm too
    plain: list[str] = []
    await run_row(config, s.binding, s.models, model, questions, options(tmp_path),
                  dataclasses.replace(deps, echo=plain.append))
    assert s.chats() == chats and sum("reusing" in line for line in plain) == 4  # the baseline is still its own
