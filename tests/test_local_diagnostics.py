"""T40: fixture model by default; --binding=<name> opts into a loaded local model.

The acceptance test keeps Tavily/pages synthetic even in live mode. Failure
injection and CLI/launcher tests use fixtures only. No personal store is read.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from chat_harness.config import ContextSettings, load_config
from chat_harness.domain import ConfigError, ContextRefused, Message, Role
from chat_harness.evaluation.diagnostic_sources import PAGE, Sources, settings
from chat_harness.evaluation.diagnostics import run_diagnostics
from chat_harness.providers import make_adapter
from support import adapter_for, fake_llama_server, transport
from test_row import InProcess, config_for
from test_local_models import binding_for, executable, folder, port, settings_for  # noqa: F401 (fixtures)
from test_web_api import ALLOWANCES

pytestmark = pytest.mark.anyio


def read(report):
    return [json.loads(line) for line in report.with_name("records.jsonl").read_text().splitlines()]


def scripted(body):
    current = body["messages"][-1]["content"]
    if "40 Nm" in current:
        return "The zorblat gasket torque is 40 Nm. [S1]"
    if "4.2" in current:
        return "The zorblat release is 4.2. [S1]"
    if "4.1" in current:
        return "The zorblat release is 4.1. [S1]"
    return "The lookup found no usable source."


async def test_diagnostics_on_fixture_or_opt_in_local_binding(tmp_path, request):
    name = request.config.getoption("--binding")
    fixture = None
    if name:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        make = make_adapter
    else:
        fixture = InProcess(tmp_path, reply=scripted)
        binding, make = fixture.binding, fixture.make
    before = binding.model_dump()
    report, passed = await run_diagnostics(binding, tmp_path / "runs", repo_root=tmp_path, make=make, echo=lambda _: None)
    records = read(report)
    assert passed, [(r.get("case"), r.get("checks"), r.get("error")) for r in records if
                    r.get("error") or ("checks" in r and not all(r["checks"].values()))]
    assert binding.model_dump() == before
    assert settings().provider == "tavily" and settings().fresh_pages == "cached"
    assert settings().result_dates == "off" and ContextSettings().evidence_fit == "stop"
    assert records[-1]["totals"]["dispatches"] == 14
    assert records[-1]["totals"]["generative_attempts"] == 14
    assert records[-1]["answer_review"] == "pending human review"
    for language in ("en", "es"):
        turns = {r["case"]: r for r in records if r["record"] == "turn"}
        old, new = (turns[f"r1-T37-{language}-changed-{v}-check"] for v in ("cached", "recheck"))
        assert "4.1" in old["messages"][-1]["content"] and "4.2" not in old["messages"][-1]["content"]
        assert "4.2" in new["messages"][-1]["content"] and "4.1" not in new["messages"][-1]["content"]
        stop, over = (turns[f"r1-T39-{language}-{v}"] for v in ("stop", "pass_over"))
        assert not stop["sources"] and over["sources"][0]["url"] == PAGE and over["sources"][0]["alias"] == "S1"
        assert stop["policy"] == over["policy"] and over["input"]["exactness"] == "estimate"
        with closing(sqlite3.connect(report.parent / f"r1-T39-{language}-pass_over.db")) as conn:
            assert conn.execute("SELECT rank, alias FROM turn_evidence ORDER BY rank").fetchall() == [(1, None), (2, "S1")]
            assert conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 2
            assert conn.execute("SELECT name FROM store_marks").fetchone()[0] == "synthetic"
        for r in (old, new, stop, over):
            assert r["first_visible_text_s"] is None or r["first_visible_text_s"] >= 0
            assert "first_token_s" not in r
    if fixture:
        totals = records[-1]["totals"]
        assert totals["model_http_requests"] == len(fixture.t.requests)
        assert totals["dispatches"] == fixture.chats()
        assert totals["count_http_requests"] > totals["count_calls"]
        assert totals["tokenizer_cache_hits"] > 0
        assert all("fixture" in r["model"]["build"] for r in records if r["record"] == "preparation")
    assert "Answer correctness" in report.read_text()
    assert "not live traffic" in report.read_text()


async def test_repeats_both_arms_preserves_prior_runs_and_does_not_grade_literals(tmp_path):
    s = InProcess(tmp_path, reply=lambda _: "A deliberately wrong fixture answer.")
    original = tmp_path / "runs" / "keep.txt"
    original.parent.mkdir()
    original.write_text("keep")
    report, passed = await run_diagnostics(s.binding, original.parent, repo_root=tmp_path, repeat=2,
                                          make=s.make, echo=lambda _: None)
    records = read(report)
    assert passed and records[-1]["totals"]["dispatches"] == 28
    assert original.read_text() == "keep"
    generated = [r for r in records if "answer_observations" in r]
    assert len(generated) == 28 and all(not r["answer_observations"]["contains_expected_literal"] for r in generated)
    assert {r["case"].split("-", 1)[0] for r in generated} == {"r1", "r2"}


@pytest.mark.parametrize("destination", ["hosted", "native_external", "named", "different_local_server"])
async def test_external_or_unidentified_model_is_refused_before_any_io(tmp_path, destination):
    s = InProcess(tmp_path)
    binding = s.binding
    if destination == "hosted":
        binding = binding.model_copy(update={"connection": binding.connection.model_copy(update={"base_url": "https://remote.example/v1"}),
                                             "llama_server": binding.llama_server.model_copy(update={"base_url": "https://remote.example"})})
    elif destination == "native_external":
        binding = binding.model_copy(update={"llama_server": binding.llama_server.model_copy(update={"base_url": "https://remote.example"})})
    elif destination == "different_local_server":
        binding = binding.model_copy(update={"llama_server": binding.llama_server.model_copy(update={"base_url": "http://127.0.0.1:8099"})})
    else:
        binding = binding.model_copy(update={"model": binding.model.model_copy(update={"detect": False})})
    with pytest.raises(ConfigError):
        await run_diagnostics(binding, tmp_path / "runs", repo_root=tmp_path, make=s.make)
    assert s.t.count == 0 and not s.t.requests and not (tmp_path / "runs").exists()


async def test_model_switch_stops_after_one_dispatch_and_keeps_records(tmp_path):
    s = InProcess(tmp_path)

    def change(body):
        s.served.swap(str(s.folder / "Orchard-3B-Q8_0.gguf"))
        return scripted(body)

    s.t = transport(fake_llama_server(reply=change, served=s.served))
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=lambda b: adapter_for(b, s.t), echo=lambda _: None)
    assert not passed and s.chats() == 1
    records = read(report)
    assert records[-1]["status"] == "stopped" and "changed" in records[-1]["error"]
    assert records[-1]["totals"]["model_http_requests"] == len(s.t.requests)
    assert list(report.parent.glob("*.db"))


async def test_generation_failure_is_recorded_without_automatic_retry(tmp_path):
    s = InProcess(tmp_path)
    native = fake_llama_server(served=s.served)

    async def failed(request):
        return httpx.Response(503) if request.url.path.endswith("/chat/completions") else await native(request)

    t = transport(failed)
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=lambda b: adapter_for(b, t), echo=lambda _: None)
    records = read(report)
    assert not passed and records[-1]["status"] == "failed"
    assert t.count == records[-1]["totals"]["dispatches"] == 14
    assert all(r["first_visible_text_s"] is None for r in records if r.get("dispatches"))
    assert all(not r["checks"]["generation_completed"] for r in records if r.get("dispatches"))


async def test_native_counter_failure_never_becomes_a_guessed_calibration(tmp_path):
    s = InProcess(tmp_path)
    t = transport(fake_llama_server(served=s.served, template=False))
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=lambda b: adapter_for(b, t), echo=lambda _: None)
    records = read(report)
    assert not passed and not t.count
    assert records[-1]["status"] == "stopped" and "native counting unavailable" in records[-1]["error"]
    assert records[-1]["totals"]["model_http_requests"] == len(t.requests)


async def test_unfit_runtime_writes_partial_report_without_masking_the_refusal(tmp_path):
    s = InProcess(tmp_path)
    s.served.n_ctx = s.binding.execution.max_output_tokens
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=s.make, echo=lambda _: None)
    records = read(report)
    assert not passed and not s.chats()
    assert "leaves no input room" in records[-1]["error"]
    assert records[-1]["totals"]["model_http_requests"] == len(s.t.requests)


async def test_requested_file_is_checked_before_generation(tmp_path):
    s = InProcess(tmp_path)
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          expected_model="/wrong/model.gguf", make=s.make, echo=lambda _: None)
    assert not passed and s.chats() == 0
    assert "requested model" in read(report)[-1]["error"]


async def test_a_counter_without_a_usable_gap_stops_before_t39_generation(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    native = fake_llama_server(served=s.served, reply=scripted)

    async def flat_count(request):
        return httpx.Response(200, json={"tokens": [1] * 5}) if request.url.path == "/tokenize" else await native(request)

    t = transport(flat_count)
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=lambda b: adapter_for(b, t), echo=lambda _: None)
    records = read(report)
    assert not passed and t.count == 4
    assert "gap" in records[-1]["error"] and records[-1]["status"] == "stopped"
    [calibration] = [r for r in records if r["record"] == "calibration"]
    assert not calibration["checks"]["native_gap_found"]
    assert all(c["method"] == "llama_server_tokenize" and c["exactness"] == "estimate" for c in calibration["counts"].values())


async def test_a_failed_packing_control_keeps_its_counting_work(tmp_path, monkeypatch):
    from chat_harness.evaluation import diagnostics
    s = InProcess(tmp_path, reply=scripted)

    async def refused(count, policy, **kwargs):
        await count((Message(Role.USER, "synthetic control failure"),))
        raise ContextRefused("fixture: control cannot fit")

    monkeypatch.setattr(diagnostics, "pack_context", refused)
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=s.make, echo=lambda _: None)
    records = read(report)
    assert not passed and "control cannot fit" in records[-1]["error"]
    assert records[-1]["totals"]["model_http_requests"] == len(s.t.requests)
    [failed] = [r for r in records if r["record"] == "packing_control"]
    assert failed["count_calls"] == 1 and failed["model_http_requests"] > 0


async def test_missing_conditional_request_is_a_failed_check_not_a_report_crash(tmp_path, monkeypatch):
    s = InProcess(tmp_path, reply=scripted)
    original = Sources.pipeline

    def lost_setting(self, **overrides):
        if self.case == "etag":
            overrides["fresh_pages"] = "cached"  # simulate revalidation being ignored
        return original(self, **overrides)

    monkeypatch.setattr(Sources, "pipeline", lost_setting)
    report, passed = await run_diagnostics(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                          make=s.make, echo=lambda _: None)
    records = read(report)
    assert not passed and records[-1]["status"] == "failed" and records[-1]["error"] is None
    [comparison] = [r for r in records if r["record"] == "comparison" and r["case"].endswith("etag-recheck")]
    assert not comparison["checks"]["conditional_request"] and not comparison["checks"]["revalidated"]
    assert "FAIL: page_requests, conditional_request, revalidated" in report.read_text()


def test_cli_uses_the_requested_model_and_keeps_an_existing_server(tmp_path, monkeypatch):
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path, reply=scripted)
    config = config_for(s.binding, s.settings)
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    monkeypatch.setattr(cli, "LocalModels", lambda *args, **kwargs: s.models)

    async def run(*args, **kwargs):
        return await run_diagnostics(*args, **kwargs, make=s.make, echo=lambda _: None)

    monkeypatch.setattr(cli, "run_diagnostics", run)
    assert cli.main(["diagnose", "--model", s.file.name, "--out-dir", str(tmp_path / "runs")]) == 0
    assert s.served.up and s.chats() == 14
    [report] = (tmp_path / "runs").glob("*/report.md")
    assert read(report)[0]["expected_model"] == str(s.file)


@pytest.mark.parametrize("flag", ["--repeat", "--model"])
def test_cli_rejects_invalid_arguments_without_generation(tmp_path, monkeypatch, flag):
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda _: config_for(s.binding, s.settings))
    monkeypatch.setattr(cli, "LocalModels", lambda *args, **kwargs: s.models)
    args = ["--binding", "local", "--repeat", "0"] if flag == "--repeat" else ["--model", "missing.gguf"]
    assert cli.main(["diagnose", *args, "--out-dir", str(tmp_path / "runs")]) == 2
    assert not s.t.requests and not (tmp_path / "runs").exists()


def test_cli_stops_its_fixture_server_when_the_diagnostic_refuses(tmp_path, monkeypatch, port, folder, executable):
    from chat_harness.evaluation import __main__ as cli
    binding = binding_for(port, **ALLOWANCES)
    config = config_for(binding, settings_for(port, folder, executable, ctx=8192))
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    models = cli.LocalModels(config.local_models, binding, data_dir=tmp_path / "launcher")
    monkeypatch.setattr(cli, "LocalModels", lambda *args, **kwargs: models)

    async def refuse(*args, **kwargs):
        assert models.running()
        raise ConfigError("fixture: diagnostic refused after launch")

    monkeypatch.setattr(cli, "run_diagnostics", refuse)
    assert cli.main(["diagnose", "--model", "Garden-7B-Q4_K_M", "--out-dir", str(tmp_path / "runs")]) == 2
    assert not models.running() and models.process is None
