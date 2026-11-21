"""`evaluation row`: judgments that never reached the judge are judged again on the next pass.

Fixtures only, as tests/test_row.py: the in-process llama-server, fixture search and pages, fixture judges. A
judge that cannot be reached raises `httpx.ConnectError`, which the adapter records as `connect`, as it did
live when the connection dropped. Nothing here measures a model. What is tested is the file lifecycle: which
judgments are sent again, that nothing is overwritten, and which reports are rebuilt.
"""

from __future__ import annotations

import dataclasses
import shutil

import httpx
import pytest

from chat_harness.evaluation.row import Deps, Step, find_model, model_key, reusable, run_row
from chat_harness.evaluation.rule_table import harness_run_files
from chat_harness.evaluation.run import ARM_WEB_AUTO
from support import adapter_for, fake_chat_server, make_binding, transport
from test_row import QUESTIONS, SEARCH_KEY, VERDICT, InProcess, config_for, judge_binding, options, read
from web_support import web

pytestmark = pytest.mark.anyio


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("fixture: no route to the judge", request=request)


def working():
    return transport(fake_chat_server(reply=lambda body: VERDICT))


def judge_deps(s: InProcess, judge_t, lines: list[str] | None = None, environ=None) -> Deps:
    out = [] if lines is None else lines
    return Deps(make=s.make, web=lambda st: web(coverage_trigger=st.coverage_trigger)[0],
                judge=lambda b: adapter_for(b, judge_t, environ), environ={**SEARCH_KEY, **(environ or {})},
                echo=out.append, warn=out.append, today=lambda: "2026-11-09")


def judged_files(tmp_path) -> list:
    return sorted(p for p in (tmp_path / "runs").glob("*.judged.jsonl") if ".unreached-" not in p.name)


def items(path) -> list[dict]:
    return [r for r in read(path) if r.get("record") == "item"]


def snapshot(tmp_path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (tmp_path / "runs").iterdir() if p.is_file()}


async def row(s: InProcess, tmp_path, judge_t, *, lines=None, config=None, opts=None, environ=None):
    config = config or config_for(s.binding, s.settings)
    opts = opts or dataclasses.replace(options(tmp_path), repeat=2)
    return await run_row(config, s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"), QUESTIONS, opts,
                         judge_deps(s, judge_t, lines, environ))


async def test_judgments_that_did_not_reach_the_judge_are_judged_again_and_the_reports_rebuilt(tmp_path):
    s = InProcess(tmp_path)
    await row(s, tmp_path, transport(unreachable))
    runs = tmp_path / "runs"
    first = judged_files(tmp_path)
    assert len(first) == 4  # bare, two trigger arms, one repeat
    for path in first:
        assert all(r["judge"]["status"] == "failed" and r["judge"]["error"]["kind"] == "connect" for r in items(path))
    before = snapshot(tmp_path)
    stale = [p for p in runs.glob("*.md")]
    assert any("-compare-" in p.name for p in stale) and any("-repeats-" in p.name for p in stale)
    # Every report built from judgments says so; the repeats table only lists what differs, so it has no label.
    assert all("judge_failed" in p.read_text() for p in stale if p.name.endswith((".coverage.md",))
               or "-compare-" in p.name)

    chats, judge_t, lines = s.chats(), working(), []
    text = (await row(s, tmp_path, judge_t, lines=lines)).read_text()
    assert s.chats() == chats  # no generation
    assert judge_t.count == 4 * len(QUESTIONS)  # every unreached judgment, one dispatch each
    for path in first:
        aside = path.with_name(path.name.removesuffix(".judged.jsonl") + ".unreached-1.judged.jsonl")
        assert aside.read_bytes() == before[path.name]  # the earlier judgments, byte for byte, under their new name
        records = read(path)
        assert records[1]["carried_from"] == {"file": aside.name, "judged_at": read(aside)[1]["judged_at"],
                                              "carried": 0, "judged_again": len(QUESTIONS)}
        assert all(r["judge"]["status"] == "judged" for r in items(path))
        assert f"of {len(QUESTIONS)} judgments judged again because they had not reached the judge; the earlier " \
               f"judgments are in {aside.name}" in text
    for old in stale:
        if old.name.endswith(".report.md"):  # the probe's report is not built from judgments
            assert old.read_bytes() == before[old.name]
            continue
        aside = old.with_name(old.name.removesuffix(".coverage.md").removesuffix(".md")
                              + (".unreached-1.coverage.md" if old.name.endswith(".coverage.md") else ".unreached-1.md"))
        assert aside.read_bytes() == before[old.name]
        assert old.read_bytes() != before[old.name]  # rebuilt, under the same name, the same day
        assert "judge_failed" not in old.read_text()
    assert "judge_failed" not in text
    assert sum(line.startswith("judging again ") for line in lines) == 4


async def test_only_the_unreached_judgments_are_sent_and_the_rest_carried_in_the_runs_order(tmp_path):
    s = InProcess(tmp_path)
    calls = {"n": 0}
    good = fake_chat_server(reply=lambda body: VERDICT)

    async def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] % 2 == 0:  # every second request: the judge cannot be reached (each retry counted too)
            raise httpx.ConnectError("fixture: dropped", request=request)
        return await good(request)

    opts = options(tmp_path)
    await row(s, tmp_path, transport(flaky), opts=opts)
    first = {p: items(p) for p in judged_files(tmp_path)}
    lost = sum(r["judge"]["status"] == "failed" for its in first.values() for r in its)
    assert 0 < lost < sum(len(its) for its in first.values())

    judge_t = working()
    await row(s, tmp_path, judge_t, opts=opts)
    assert judge_t.count == lost
    for path, old in first.items():
        run = path.with_name(path.name.removesuffix(".judged.jsonl") + ".jsonl")
        new = items(path)
        assert [r["question"]["id"] for r in new] == [r["question"]["id"] for r in items(run)]
        for was, now in zip(old, new):
            if was["judge"]["status"] == "failed":
                assert now["judge"]["status"] == "judged"
            else:
                assert now == was
        header = read(path)[1]
        if any(r["judge"]["status"] == "failed" for r in old):
            assert header["carried_from"]["judged_again"] == sum(r["judge"]["status"] == "failed" for r in old)
        else:
            assert "carried_from" not in header  # nothing to judge again: the file is reused as it was


@pytest.mark.parametrize("reply", ["unparseable", "http_status"])
async def test_failures_that_reached_the_judge_are_reused_as_they_are(tmp_path, reply):
    s = InProcess(tmp_path)
    if reply == "unparseable":
        first_t = transport(fake_chat_server(reply=lambda body: "no verdict here"))
    else:
        first_t = transport(lambda request: httpx.Response(400, json={"error": {"message": "fixture: refused"}}))
    await row(s, tmp_path, first_t)
    statuses = {r["judge"]["status"] for p in judged_files(tmp_path) for r in items(p)}
    assert statuses == {"unparseable" if reply == "unparseable" else "failed"}
    before = snapshot(tmp_path)
    judge_t, lines = working(), []
    await row(s, tmp_path, judge_t, lines=lines)
    assert judge_t.count == 0
    assert {n: b for n, b in snapshot(tmp_path).items() if n in before} == before
    assert not [n for n in snapshot(tmp_path) if ".unreached-" in n]
    assert not [line for line in lines if "reach the judge" in line]


async def test_another_judge_does_not_judge_again_and_says_why(tmp_path):
    s = InProcess(tmp_path)
    await row(s, tmp_path, transport(unreachable))
    before = snapshot(tmp_path)
    other = make_binding("judge", connection={"base_url": "http://judge.fixture.invalid/v1"},
                         model={"model_id": "other-judge-model"})
    judge_t, lines = working(), []
    await row(s, tmp_path, judge_t, lines=lines, config=config_for(s.binding, s.settings, other))
    assert judge_t.count == 0 and not [n for n in snapshot(tmp_path) if ".unreached-" in n]
    assert {n: b for n, b in snapshot(tmp_path).items() if n in before} == before
    said = [line for line in lines if "did not reach the judge" in line]
    assert len(said) == 4
    assert all("judged by judge `fixture-model`" in line and "the judge is now judge `other-judge-model`" in line
               and "move it away to judge the run again" in line for line in said)


@pytest.mark.parametrize("why", ["no-judge", "no-key"])
async def test_a_judge_that_cannot_run_reuses_the_file_and_says_why(tmp_path, why):
    s = InProcess(tmp_path)
    await row(s, tmp_path, transport(unreachable))
    before = snapshot(tmp_path)
    opts = dataclasses.replace(options(tmp_path, judge=None if why == "no-judge" else "judge"), repeat=2)
    config = config_for(s.binding, s.settings, judge_binding("FIXTURE_JUDGE_KEY")) if why == "no-key" else None
    judge_t, lines = working(), []
    text = (await row(s, tmp_path, judge_t, lines=lines, opts=opts, config=config)).read_text()
    assert judge_t.count == 0 and not [n for n in snapshot(tmp_path) if ".unreached-" in n]
    assert {n: b for n, b in snapshot(tmp_path).items() if n in before} == before
    reason = "the row ran with --no-judge" if why == "no-judge" else "FIXTURE_JUDGE_KEY is not set"
    said = [line for line in lines if "did not reach the judge" in line]
    assert len(said) == 4 and all(f"not judging them again ({reason}" in line for line in said)
    assert "judged again" not in text


async def test_a_set_aside_judged_file_is_never_taken_for_a_run(tmp_path):
    s = InProcess(tmp_path)
    await row(s, tmp_path, transport(unreachable))
    await row(s, tmp_path, working())
    asides = sorted((tmp_path / "runs").glob("*.unreached-1.judged.jsonl"))
    assert len(asides) == 4
    baseline = next(p for p in asides if read(p)[0].get("web", {}).get("coverage_trigger") == "off")
    alone = tmp_path / "alone"
    alone.mkdir()
    shutil.copy(baseline, alone / baseline.name)
    header = read(baseline)[0]
    step = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")
    opts = dataclasses.replace(options(tmp_path), out_dir=alone)
    key = model_key(header["model"])
    assert reusable(alone, step, key, header["binding"], opts) is None
    assert harness_run_files(alone) == []
    # Under any other name the same bytes would be taken for the run: the name is what keeps them out.
    shutil.copy(baseline, alone / "renamed.jsonl")
    assert reusable(alone, step, key, header["binding"], opts) == alone / "renamed.jsonl"
    assert harness_run_files(alone) == [alone / "renamed.jsonl"]
    assert not [p for p in harness_run_files(tmp_path / "runs") if ".unreached-" in p.name]


async def test_a_second_redo_uses_the_next_free_name_and_a_finished_one_is_left_alone(tmp_path):
    s = InProcess(tmp_path)
    await row(s, tmp_path, transport(unreachable))
    first = snapshot(tmp_path)
    await row(s, tmp_path, transport(unreachable))  # judged again, still unreachable
    second = snapshot(tmp_path)
    for name, data in first.items():
        if name.endswith(".judged.jsonl"):
            assert second[name.removesuffix(".judged.jsonl") + ".unreached-1.judged.jsonl"] == data
    judge_t = working()
    await row(s, tmp_path, judge_t)
    third = snapshot(tmp_path)
    assert judge_t.count == 4 * len(QUESTIONS)
    for name, data in second.items():
        if ".unreached-" in name:
            assert third[name] == data  # never overwritten
        elif name.endswith(".judged.jsonl"):
            assert third[name.removesuffix(".judged.jsonl") + ".unreached-2.judged.jsonl"] == data
    assert len([n for n in third if n.endswith(".unreached-2.judged.jsonl")]) == 4
    judge_t = working()
    await row(s, tmp_path, judge_t)
    fourth = snapshot(tmp_path)
    assert judge_t.count == 0
    assert {n for n in fourth if ".unreached-" in n} == {n for n in third if ".unreached-" in n}
    assert {n: b for n, b in fourth.items() if n in third} == third
