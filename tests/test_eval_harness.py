"""The D12 harness arms (E2): runner, records, flag labels, report, and comparison, on fixtures.

The exit condition, through a hosted and a llama-server fixture binding: each
question runs in its own conversation in the arm's web mode with one dispatch;
records carry the web outcome, sources, D8 check, and citations and no
passage text, which stays in the run's database; failures are recorded, not
retried; the report computes the D8 totals and the false-flag rate from a
labels file and refuses one that does not match; review files with page text
are gitignored; `compare` refuses different question sets.

T8b: the store's check reads the turn's message and time line; `recheck` reruns
D8 on stored answers with no HTTP request, never edits the run, and carries
the verdicts of identical flags; `compare` names a D8 rules difference.

`test_a_live_binding_answers_through_the_harness_arm` also runs live with
--binding=<name> (the search provider and pages stay fixtures).
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import re
import sqlite3
import tomllib
from pathlib import Path

import httpx
import pytest

from chat_harness.controller import Controller
from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.run import ARM_WEB_AUTO, ARM_WEB_ON, run_harness
from chat_harness.grounding import RULES
from chat_harness.storage.store import ConversationStore
from support import adapter_for, fake_chat_server, fake_llama_server, make_binding, respond, transport
from test_web_api import ALLOWANCES, LOCAL
from web_support import web

pytestmark = pytest.mark.anyio

REPO = Path(__file__).resolve().parents[1]
SET = """
[[question]]
id = "en-stable-01"
language = "en"
category = "stable"
question = "What did the b11669 release add?"
gold = ["an erase action for server slots"]
status = "confirmed"

[[question]]
id = "en-stable-02"
language = "en"
category = "stable"
question = "What is 17 * 23?"
gold = ["391"]
status = "confirmed"

[[question]]
id = "en-stable-03"
language = "en"
category = "stable"
question = "Not confirmed, never sent."
status = "candidate"
"""
CITED = ("The b11669 release added slot erase [S1]. It shipped in 2031 [S1]. It has 42 slots. "
         "Another build is b11670 [S9].")
PAGE_TEXT = "added an erase action for server slots"  # in the fixture page; must never reach a record


def scripted(body: dict) -> str:
    question = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
    return "391." if "17 * 23" in question and "[S1]" not in question else CITED


def servers(**handlers):
    return handlers or {"hosted": fake_chat_server(reply=scripted), "local": fake_llama_server(reply=scripted)}


@contextlib.asynccontextmanager
async def harness(tmp_path, *, search=None, pages=None, web_settings=None, **handlers):
    handlers = servers(**handlers)
    bindings = {}
    if "local" in handlers:
        bindings["local"] = make_binding("local", execution=ALLOWANCES, **LOCAL)
    if "hosted" in handlers:
        bindings["hosted"] = make_binding("hosted", execution=ALLOWANCES)
    transports = {name: transport(handler) for name, handler in handlers.items()}
    pipeline, searches, fetches = web(search, pages, **(web_settings or {}))
    with ConversationStore.open(tmp_path / "run.db") as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name]), web=pipeline)
        yield controller, transports, searches
        await controller.shutdown()


async def run(controller, binding: str, arm: str) -> list[dict]:
    questions = parse_question_set(SET).confirmed()
    return [r async for r in run_harness(controller, binding, arm, questions)]


def without_answer(record: dict) -> str:
    """The record as JSON, minus the model's own text (which may quote a page) and the flagged spans of it."""
    rest = {k: v for k, v in record.items() if k != "text"}
    return json.dumps(rest, ensure_ascii=False)


# --- exit condition -----------------------------------------------------------------------------


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_each_question_is_its_own_conversation_with_one_dispatch_and_no_page_text(tmp_path, binding):
    async with harness(tmp_path) as (controller, transports, searches):
        records = await run(controller, binding, ARM_WEB_ON)
        conversations = [controller.store.get_conversation(r["harness"]["conversation_id"]) for r in records]

    assert [r["question"]["id"] for r in records] == ["en-stable-01", "en-stable-02"]
    assert transports[binding].count == 2  # one generative dispatch per question
    assert len(searches.requests) == 2  # Web On searches every question
    assert len({c.id for c in conversations}) == 2
    assert all((str(c.web_mode), c.memory_enabled) == ("on", False) for c in conversations)

    first = records[0]
    assert first["status"] == "completed" and first["text"] == CITED
    h = first["harness"]
    assert h["web"]["mode"] == "on" and h["web"]["searched"] and h["web"]["from_sources"] is True
    assert h["context"]["input"]["exactness"] in ("exact", "estimate")
    assert h["sources"] and all("text" not in s for s in h["sources"])
    check = h["check"]
    assert (check["checked"], check["unsupported"], check["uncited"], check["unknown_citations"]) == (3, 2, 1, 1)
    assert [c["status"] for c in h["citations"]] == ["current", "current", "unknown"]
    assert all(PAGE_TEXT not in without_answer(r) for r in records)
    with contextlib.closing(sqlite3.connect(tmp_path / "run.db")) as conn:  # the passages stay in the database
        assert any(PAGE_TEXT in t for (t,) in conn.execute("SELECT text FROM evidence_passages"))


async def test_web_auto_records_a_turn_it_did_not_search_with_its_reason(tmp_path):
    async with harness(tmp_path) as (controller, transports, searches):
        records = await run(controller, "hosted", ARM_WEB_AUTO)

    searched, arithmetic = (r["harness"] for r in records)
    assert searched["web"]["searched"] is True
    assert arithmetic["web"]["searched"] is False and arithmetic["web"]["reason"]
    assert arithmetic["check"] is None and arithmetic["sources"] == []  # nothing sent, nothing cited
    assert len(searches.requests) == 1 and transports["hosted"].count == 2


async def test_a_failed_generation_is_recorded_once_and_a_failed_search_is_not_from_sources(tmp_path):
    busy = lambda request: respond(b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})
    async with harness(tmp_path, hosted=busy) as (controller, transports, _):
        failed = await run(controller, "hosted", ARM_WEB_ON)
    assert [r["status"] for r in failed] == ["failed", "failed"]
    assert transports["hosted"].count == 2  # not retried, though the binding allows 2 attempts
    assert all(r["harness"]["check"] is None and r["harness"]["citations"] == [] for r in failed)

    from web_support import fake_tavily
    async with harness(tmp_path / "b", search=fake_tavily(status=500), hosted=fake_chat_server()) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    web_record = records[0]["harness"]["web"]
    assert (web_record["search_status"], web_record["from_sources"]) == ("failed", False)
    assert records[0]["status"] == "completed"


async def test_a_turn_refused_before_dispatch_is_recorded_as_refused_and_never_judged(tmp_path):
    tiny = make_binding("hosted", execution={**ALLOWANCES, "working_limit_tokens": 100})  # fixture limit
    chat = transport(fake_chat_server())
    pipeline, _, _ = web()
    with ConversationStore.open(tmp_path / "run.db") as store:
        controller = Controller(store, {"hosted": tiny}, make=lambda b: adapter_for(b, chat), web=pipeline)
        records = await run(controller, "hosted", ARM_WEB_ON)
        await controller.shutdown()
    assert [r["status"] for r in records] == ["refused", "refused"]
    assert "input allowance" in records[0]["error"]["message"] and records[0]["harness"]["turn_id"] is None
    assert chat.count == 0  # nothing reached the model

    from chat_harness.evaluation.judge import judge_items
    from chat_harness.evaluation.report import outcome
    judge = adapter_for(make_binding("judge"), transport(fake_chat_server()))
    verdicts = [r async for r in judge_items(judge, records, run_id="evalrun_test")]
    assert [outcome(v) for v in verdicts] == ["refused_by_harness"] * 2


@pytest.mark.anyio
async def test_a_live_binding_answers_through_the_harness_arm(provider, tmp_path):
    """Live with --binding (a binding with evidence_limit_tokens); fixture search and pages either way."""
    binding = provider.adapter.binding if provider.live else make_binding("fixture", execution=ALLOWANCES)
    if binding.execution.evidence_limit_tokens is None:
        pytest.skip(f"binding {binding.name!r} has no evidence_limit_tokens, so it is never searched")
    adapter = provider.adapter if provider.live else adapter_for(binding, transport(fake_chat_server(reply=scripted)))
    pipeline, searches, _ = web()
    with ConversationStore.open(tmp_path / "run.db") as store:
        controller = Controller(store, {binding.name: binding}, make=lambda b: adapter, web=pipeline)
        records = await run(controller, binding.name, ARM_WEB_ON)
        await controller.shutdown()
    assert [r["status"] for r in records] == ["completed", "completed"], [r["error"] for r in records]
    assert len(searches.requests) == 2
    assert all(r["harness"]["web"]["searched"] for r in records)
    assert all(PAGE_TEXT not in without_answer(r) for r in records)


# --- the run command ----------------------------------------------------------------------------


def config(tmp_path, *, web_section: bool = True, evidence: bool = True) -> Path:
    path = tmp_path / "config.toml"
    execution = ("[bindings.b.execution]\nmax_attempts_per_turn = 2\nmax_output_tokens = 64\nattempt_deadline_s = 30\n"
                 "working_limit_tokens = 4096\nsafety_margin_tokens = 32\n"
                 + ("evidence_limit_tokens = 2048\n" if evidence else ""))
    web = ('[web]\nbase_url = "https://search.fixture.invalid"\nmax_results = 5\nmax_pages = 4\nconcurrent_fetches = 3\n'
           "search_timeout_s = 5\nfetch_timeout_s = 5\nmax_page_bytes = 200000\nmax_redirects = 3\n"
           "max_query_chars = 400\npassage_words = 60\nmax_passages = 12\nsearch_cache_ttl_s = 60\npage_cache_ttl_s = 60\n")
    path.write_text(
        '[bindings.b.connection]\nbase_url = "http://127.0.0.1:9/v1"\nconnect_timeout_s = 5\nread_timeout_s = 5\n'
        '[bindings.b.model]\nmodel_id = "m"\ncontext_limit_tokens = 8192\ncontext_limit_source = "fixture"\n'
        + execution + (web if web_section else "")
    )
    (tmp_path / "questions.toml").write_text(SET)
    return path


@pytest.mark.parametrize("web_section,evidence,message", [
    (False, True, "need a [web] section"),
    (True, False, "never searched"),
])
def test_the_run_command_refuses_a_harness_arm_without_web(tmp_path, capsys, web_section, evidence, message):
    path = config(tmp_path, web_section=web_section, evidence=evidence)
    args = ["run", "--arm", ARM_WEB_ON, "--binding", "b", "--config", str(path), "--set", str(tmp_path / "questions.toml"),
            "--out-dir", str(tmp_path / "runs")]
    assert main(args) == 2
    assert message in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()  # nothing created


# --- flags, report, compare -----------------------------------------------------------------------


def write_run(tmp_path, records: list[dict], *, arm: str = ARM_WEB_ON, run_id: str = "evalrun_0000000000aaaaaaaa",
              sha: str = "0" * 64) -> Path:
    header = {"record": "run", "arm": arm, "run_id": run_id, "binding": "hosted", "model_id": "fixture-model",
              "endpoint": "e", "sampling": {"temperature": None, "top_p": None}, "max_output_tokens": 64,
              "started_at": "t", "harness": {"commit": None, "dirty": None}, "question_set": "s",
              "question_set_sha256": sha, "questions": len(records), "database": str(tmp_path / "run.db")}
    path = tmp_path / f"{run_id}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [header, *records]) + "\n")
    return path


def judged(run_path: Path, label: str = "correct") -> Path:
    lines = run_path.read_text().splitlines()
    judge = {"record": "judge", "judge_binding": "strong_hosted", "judge_model_id": "j", "judged_at": "t"}
    items = [{**json.loads(line), "judge": {"status": "judged", "label": label, "hedged": False, "rationale": "r"}}
             for line in lines[1:]]
    path = run_path.with_name(run_path.stem + ".judged.jsonl")
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [json.loads(lines[0]), judge, *items]) + "\n")
    return path


def ignored(path: Path) -> bool:
    patterns = [p.strip() for p in (REPO / ".gitignore").read_text().splitlines() if p.strip() and not p.startswith("#")]
    relative = f"evals/runs/{path.name}"
    return any(fnmatch.fnmatch(relative, p) or fnmatch.fnmatch(path.name, p) for p in patterns)


async def test_flag_labels_drive_the_false_flag_rate_and_page_text_stays_in_ignored_files(tmp_path):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    run_path = write_run(tmp_path, records)

    assert main(["flags", str(run_path)]) == 0
    labels = run_path.with_name(run_path.stem + ".flags.toml")
    review = run_path.with_name(run_path.stem + ".flags-review.md")
    assert PAGE_TEXT not in labels.read_text() and not ignored(labels)  # committed: no page text
    assert PAGE_TEXT in review.read_text() and ignored(review)  # page text: gitignored
    assert ignored(tmp_path / "run.db")
    assert main(["flags", str(run_path)]) == 2  # never overwrites

    text = labels.read_text()
    # The arithmetic question found no usable passage, so its answer has no check and no flags.
    # Of the first answer's four flags, the unknown citation states a fact and is not labeled.
    assert text.count("[[flag]]") == 3 and "unknown_citation" not in text
    path = judged(run_path)
    assert main(["report", str(path)]) == 0
    unlabeled = run_path.with_name(run_path.stem + ".report.md")
    assert "| unsupported | n/a (0 scored) | 2 |" in unlabeled.read_text()
    unlabeled.unlink()

    labels.write_text(text.replace('verdict = "unlabeled"', 'verdict = "false_flag"', 1)
                      .replace('verdict = "unlabeled"', 'verdict = "correct_flag"', 1))
    assert main(["report", str(path)]) == 0
    report = unlabeled.read_text()
    assert "- Searched: 2 of 2 admitted turns" in report
    assert "answers marked not from sources: 1" in report
    assert "- Sentences: 3 cited and checked, 2 unsupported, 1 uncited; 1 unknown citations" in report
    assert "- Answers with at least one unsupported sentence: 1/1 (100%)" in report
    assert "| unsupported | 1/1 (100%) | 1 |" in report  # en-stable-01#3 unlabeled
    assert "| uncited | 0/1 (0%) | 0 |" in report
    assert "| en-stable-01#1 | unsupported | It shipped in 2031 [S1]. | not in S1: 2031 | S1 | false_flag |" in report


@pytest.mark.parametrize("edit,message", [
    (lambda t: t.replace("It shipped in 2031", "It shipped in 2032", 1), "does not match a flag"),
    (lambda t: t.replace('verdict = "unlabeled"', 'verdict = "maybe"', 1), "has verdict 'maybe'"),
    (lambda t: t.replace('run_id = "evalrun_0000000000aaaaaaaa"', 'run_id = "evalrun_other"'), "labels run 'evalrun_other'"),
    (lambda t: t[:t.index("[[flag]]")], "has no entry for en-stable-01#1, en-stable-01#2, en-stable-01#3"),
])
async def test_the_report_refuses_a_labels_file_that_does_not_match_its_run(tmp_path, capsys, edit, message):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    run_path = write_run(tmp_path, records)
    assert main(["flags", str(run_path)]) == 0
    labels = run_path.with_name(run_path.stem + ".flags.toml")
    labels.write_text(edit(labels.read_text()))
    assert main(["report", str(judged(run_path))]) == 2
    assert message in capsys.readouterr().err


async def test_compare_lines_up_items_and_refuses_different_question_sets(tmp_path, capsys):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    bare = [{k: v for k, v in r.items() if k != "harness"} for r in records]
    harness_run = judged(write_run(tmp_path, records))
    bare_run = judged(write_run(tmp_path, bare, arm="bare", run_id="evalrun_0000000000bbbbbbbb"), label="incorrect")
    out = tmp_path / "compare.md"

    assert main(["compare", str(bare_run), str(harness_run), "--out", str(out)]) == 0
    text = out.read_text()
    assert "| Rate | bare bbbbbbbb | web_on aaaaaaaa |" in text
    assert "| Accuracy (answerable) | 0/2 (0%) | 2/2 (100%) |" in text
    assert "| Answers with a D8 unsupported sentence | — | 1/1 (100%) |" in text
    assert "| en-stable-01 | incorrect | correct |" in text

    other = judged(write_run(tmp_path, bare, arm="bare", run_id="evalrun_0000000000cccccccc", sha="1" * 64))
    assert main(["compare", str(bare_run), str(other), "--out", str(tmp_path / "x.md")]) == 2
    assert "different question sets" in capsys.readouterr().err


# --- T8b: the store's check reads the message and time line; recheck ------------------------------

ECHO_SET = """
[[question]]
id = "en-stable-09"
language = "en"
category = "stable"
question = "What did the b11669 release add on May 9, 1871?"
gold = ["an erase action for server slots"]
status = "confirmed"
"""
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def dated(body: dict) -> str:
    """An answer that writes the prompt's own date, another day's date, a negated echo, and a positive one."""
    prompt = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
    found = re.search(r"Current time: (\d{4})-(\d\d)-(\d\d) .*?, (\d{4})-(\d\d)-(\d\d)T", prompt)
    year, month, day, _, _, utc_day = map(int, found.groups())
    other = next(d for d in (26, 27, 28) if d not in (day, utc_day))
    return (f"As of {day} {MONTHS[month - 1]} {year}, the b11669 release added slot erase [S1]. "
            f"S1 does not cover May 9, 1871 [S1]. It shipped on May 9, 1871 [S1]. "
            f"On {other} {MONTHS[month - 1]} {year} it was current [S1].")


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_stored_check_reads_the_turns_message_and_time_line(tmp_path, binding):
    handler = {"hosted": fake_chat_server, "local": fake_llama_server}[binding](reply=dated)
    async with harness(tmp_path, **{binding: handler}) as (controller, _, _):
        records = [r async for r in run_harness(controller, binding, ARM_WEB_ON,
                                                parse_question_set(ECHO_SET).confirmed())]
    text, check = records[0]["text"], records[0]["harness"]["check"]
    flagged = [(text[f["start"]:f["end"]], f["detail"]) for f in check["flags"]]
    assert flagged[0] == ("It shipped on May 9, 1871 [S1].", "not in S1: 1871")  # positive: still flagged
    assert flagged[1][0].startswith("On ") and len(flagged) == 2  # another day's date is checked
    assert (check["checked"], check["unsupported"]) == (4, 2)  # today's date and the negated echo pass


def lines_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_recheck_reruns_d8_on_the_stored_answers_and_never_edits_the_run(tmp_path, capsys):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    live = records[0]["harness"]["check"]
    stale = json.loads(json.dumps(records))
    stale[0]["harness"]["check"] = {**live, "unsupported": 9, "flags": []}  # as an older rule set recorded it
    run_path = write_run(tmp_path, stale)
    judged_path = judged(run_path)
    before = {p: p.read_bytes() for p in (run_path, judged_path)}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("HTTP request"))
        patch.setattr(httpx.AsyncClient, "send", lambda *a, **k: pytest.fail("HTTP request"))
        assert main(["recheck", str(run_path)]) == 0
    out, out_judged = (run_path.with_name(f"{run_path.stem}.d8r{RULES}{s}") for s in (".jsonl", ".judged.jsonl"))
    header, *items = lines_of(out)
    assert (header["d8_rules"], header["rechecked_from"], header["rechecked_file"]) == (
        RULES, "evalrun_0000000000aaaaaaaa", run_path.name)
    assert header["run_id"] != "evalrun_0000000000aaaaaaaa"
    assert items[0]["harness"]["check"] == live  # recomputed: the same as the live path's
    assert {**items[0], "harness": None} == {**stale[0], "harness": None}  # only the check changed
    assert items[1] == stale[1]  # no usable passage, no check
    judged_header, judge, *judged_items = lines_of(out_judged)
    assert judged_header == header and judge["record"] == "judge"
    assert judged_items[0]["judge"] == lines_of(judged_path)[2]["judge"]
    assert judged_items[0]["harness"]["check"] == live
    assert all(p.read_bytes() == b for p, b in before.items())  # the source files are untouched

    assert main(["recheck", str(run_path)]) == 2
    assert "refusing to overwrite" in capsys.readouterr().err


async def test_recheck_refuses_a_bare_run_and_a_missing_database(tmp_path, capsys):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    bare = write_run(tmp_path, [{k: v for k, v in r.items() if k != "harness"} for r in records], arm="bare",
                     run_id="evalrun_0000000000bbbbbbbb")
    assert main(["recheck", str(bare)]) == 2
    assert "not a harness-arm run" in capsys.readouterr().err
    (tmp_path / "run.db").unlink()
    assert main(["recheck", str(write_run(tmp_path, records))]) == 2
    assert "database" in (err := capsys.readouterr().err) and "is missing" in err


async def test_a_rechecked_run_keeps_the_verdicts_of_identical_flags_and_compare_names_the_rules(tmp_path):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    run_path = write_run(tmp_path, records)
    assert main(["flags", str(run_path)]) == 0
    labels = run_path.with_name(run_path.stem + ".flags.toml")
    labels.write_text(labels.read_text().replace('verdict = "unlabeled"\nnote = ""',
                                                 'verdict = "false_flag"\nnote = "checked by hand"', 1))
    source_judged = judged(run_path)
    assert main(["recheck", str(run_path)]) == 0
    rechecked = run_path.with_name(run_path.stem + f".d8r{RULES}.jsonl")
    assert main(["flags", str(rechecked)]) == 0

    carried = tomllib.loads(rechecked.with_name(run_path.stem + f".d8r{RULES}.flags.toml").read_text())
    assert carried["run_id"] == lines_of(rechecked)[0]["run_id"]
    verdicts = [(f["id"], f["verdict"], f["note"]) for f in carried["flag"]]
    assert verdicts == [
        ("en-stable-01#1", "false_flag", "carried over from run evalrun_0000000000aaaaaaaa: checked by hand"),
        ("en-stable-01#2", "unlabeled", ""), ("en-stable-01#3", "unlabeled", "")]

    rechecked_judged = run_path.with_name(run_path.stem + f".d8r{RULES}.judged.jsonl")
    assert main(["report", str(rechecked_judged)]) == 0
    report = rechecked_judged.with_name(run_path.stem + f".d8r{RULES}.report.md").read_text()
    assert f"- D8 rules: {RULES}" in report and "- Rechecked from run evalrun_0000000000aaaaaaaa" in report
    out = tmp_path / "compare.md"
    assert main(["compare", str(source_judged), str(rechecked_judged), "--out", str(out)]) == 0
    assert "- **Differs — d8_rules:** web_on aaaaaaaa: not recorded; web_on " in out.read_text()


async def test_a_harness_items_web_record_carries_key_term_coverage(tmp_path):
    async with harness(tmp_path) as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    web = records[0]["harness"]["web"]
    coverage = web["coverage"]
    assert coverage["passages"] == web["passages_sent"] and coverage["passages"] > 0
    assert all(set(t) == {"text", "kind", "hits", "in"} for t in coverage["terms"])
    by_text = {t["text"]: t for t in coverage["terms"]}
    assert by_text["b11669"]["kind"] == "word" and by_text["b11669"]["hits"] >= 1
    assert by_text["11669"]["kind"] == "number" and by_text["11669"]["hits"] >= 1
    second = records[1]["harness"]["web"]["coverage"]
    assert {t["text"] for t in second["terms"] if t["kind"] == "number"} == {"17", "23"}
