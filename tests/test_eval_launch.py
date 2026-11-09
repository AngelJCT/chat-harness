"""Plan 2026-11-08 step 1: a run header carries how llama-server was launched, and `run --dry-run` says what a
run would do without writing or sending a question. Fixture llama-server only; nothing here measures a model."""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness.evaluation import __main__ as evaluation
from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.records import launch_fields
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO, run_header
from support import Served, adapter_for, fake_llama_server, transport
from test_baseline_runner import REPO, detecting_binding, serving
from test_eval_harness import SET

pytestmark = pytest.mark.anyio

WEB = ('[web]\nbase_url = "https://search.fixture.invalid"\nmax_results = 5\nmax_pages = 4\nconcurrent_fetches = 3\n'
       "search_timeout_s = 5\nfetch_timeout_s = 5\nmax_page_bytes = 200000\nmax_redirects = 3\n"
       "max_query_chars = 400\npassage_words = 60\nmax_passages = 12\nsearch_cache_ttl_s = 60\npage_cache_ttl_s = 60\n"
       'coverage_trigger = "off"\n')


def config(tmp_path, *, detect: bool) -> Path:
    model = "detect = true\n" if detect else 'model_id = "m"\ncontext_limit_tokens = 8192\ncontext_limit_source = "fixture"\n'
    path = tmp_path / "config.toml"
    path.write_text(
        '[bindings.b.connection]\nbase_url = "http://127.0.0.1:9/v1"\nconnect_timeout_s = 1\nread_timeout_s = 1\n'
        f"[bindings.b.model]\n{model}"
        "[bindings.b.execution]\nmax_attempts_per_turn = 2\nmax_output_tokens = 64\nattempt_deadline_s = 5\n"
        "working_limit_tokens = 4096\nsafety_margin_tokens = 32\nevidence_limit_tokens = 1024\n"
        + ('[bindings.b.llama_server]\nbase_url = "http://127.0.0.1:9"\n' if detect else "") + WEB)
    (tmp_path / "questions.toml").write_text(SET)
    return path


@pytest.mark.parametrize("props,slots", [({}, 1), ({"total_slots": None}, None)])
async def test_the_header_carries_the_slot_context_and_the_launch_as_props_reported_it(tmp_path, props, slots):
    handler = fake_llama_server(served=Served(), props=props)
    async with serving(tmp_path, detecting_binding(), handler) as (controller, _, _):
        await controller.prepare("local")
        header = run_header(controller.adapter("local"), run_id="evalrun_x", set_path=Path("s"), set_sha256="0" * 64,
                            questions=2, repo_root=REPO, arm=ARM_WEB_AUTO, identity=controller.identity("local"))
    model = header["model"]
    assert (model["capacity"], model["slots"]) == (8192, slots)
    assert model["launch"] == {"total_slots": slots, "default_generation_settings": {"n_ctx": 8192}}


def test_no_props_read_means_no_launch():
    assert launch_fields(None) is None
    assert launch_fields({"total_slots": True, "default_generation_settings": "x"}) == {
        "total_slots": None, "default_generation_settings": None}


def test_a_dry_run_reads_the_model_and_the_trigger_and_writes_and_sends_nothing(tmp_path, capsys, monkeypatch):
    t = transport(fake_llama_server(served=Served()))
    monkeypatch.setattr(evaluation, "make_adapter", lambda binding: adapter_for(binding, t))
    out_dir = tmp_path / "runs"
    code = main(["run", "--arm", ARM_WEB_AUTO, "--binding", "b", "--config", str(config(tmp_path, detect=True)),
                 "--set", str(tmp_path / "questions.toml"), "--out-dir", str(out_dir), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "model A-Q4_K_M.gguf (read from /props: build" in out and "slot context 8192, slots 1" in out
    assert "coverage trigger: off ([web] coverage_trigger in" in out
    assert f"would write: {out_dir}/" in out and out.rstrip().endswith(".db")
    assert not out_dir.exists()
    assert not [path for _, path in t.requests if path.endswith("/chat/completions")]


def test_a_dry_run_of_a_named_binding_reads_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(evaluation, "make_adapter", lambda binding: pytest.fail("no adapter for a named binding"))
    code = main(["run", "--arm", ARM_BARE, "--binding", "b", "--config", str(config(tmp_path, detect=False)),
                 "--set", str(tmp_path / "questions.toml"), "--out-dir", str(tmp_path / "runs"), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0 and "model m (named in" in out and "not used (the bare arm" in out
    assert not (tmp_path / "runs").exists()
