"""Plan 2026-11-08 step 2: `evaluation row`, one model's whole row in one command.

Fixtures only: the in-process llama-server of tests/support.py (a model already loaded), and once the fake
`llama-server` executable that the launcher starts and stops (tests/fake_llama_server.py). Search, pages and
the judge are fixtures. Nothing here measures a model; the row file's numbers are the fixture records'.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chat_harness.config import HarnessConfig, LocalModelsSettings
from chat_harness.domain import ConfigError
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.row import Deps, RowOptions, RowStopped, find_model, run_row
from chat_harness.local_models import LoadRefused, LocalModels
from support import Served, adapter_for, fake_chat_server, fake_llama_server, make_binding, transport
from test_eval_harness import SET, scripted
from test_local_models import binding_for, executable, folder, gguf, port, settings_for  # noqa: F401 (fixtures)
from test_web_api import ALLOWANCES
from web_support import settings, web

pytestmark = pytest.mark.anyio

QUESTIONS = parse_question_set(SET).confirmed()
SHA = "0" * 64
VERDICT = '{"label": "correct", "hedged": false, "rationale": "fixture"}'
SIZES = (0, 1)
SEARCH_KEY = {"TAVILY_API_KEY": "fixture-key"}  # the fixture pipeline's own; the row only checks it is set


def judge_binding(key_env: str | None = None):
    connection = {"base_url": "http://judge.fixture.invalid/v1"}
    if key_env:
        connection["api_key_env"] = key_env
    return make_binding("judge", connection=connection)


def config_for(binding, local_models: LocalModelsSettings, judge=None) -> HarnessConfig:
    judge = judge or judge_binding()
    return HarnessConfig.model_validate({
        "bindings": {binding.name: binding.model_dump(), judge.name: judge.model_dump()},
        "web": settings().model_dump(), "local_models": local_models.model_dump()})


def options(tmp_path, judge: str | None = "judge") -> RowOptions:
    return RowOptions(set_path=Path("evals/factual/questions.toml"), set_sha256=SHA, out_dir=tmp_path / "runs",
                      measurements_dir=tmp_path / "measurements", repo_root=tmp_path, judge_binding=judge, sizes=SIZES)


def deps(make, *, environ=None, lines=None, judged=None) -> Deps:
    judge_t = transport(fake_chat_server(reply=lambda body: VERDICT))
    if judged is not None:
        judged.append(judge_t)
    out = [] if lines is None else lines
    return Deps(make=make, web=lambda s: web(coverage_trigger=s.coverage_trigger)[0],
                judge=lambda b: adapter_for(b, judge_t), environ={**SEARCH_KEY, **(environ or {})},
                echo=out.append, warn=out.append, today=lambda: "2026-11-09")


class InProcess:
    """A model already loaded on the in-process fixture server: the row neither starts nor stops it."""

    def __init__(self, tmp_path, reply=scripted) -> None:
        self.folder = tmp_path / "models"
        self.file = gguf(self.folder / "Garden-7B-Q4_K_M.gguf", 1000)
        gguf(self.folder / "Orchard-3B-Q8_0.gguf", 700)
        self.served = Served(str(self.file))
        self.t = transport(fake_llama_server(reply=reply, served=self.served))
        self.binding = make_binding("local", model={"model_id": None, "context_limit_tokens": None,
                                                    "context_limit_source": None, "detect": True},
                                    execution=ALLOWANCES, connection={"base_url": "http://127.0.0.1:8080/v1"},
                                    llama_server={"base_url": "http://127.0.0.1:8080"})
        self.settings = LocalModelsSettings(binding="local", folders=[str(self.folder)], executable="llama-server",
                                            args=["--host", "127.0.0.1", "--port", "8080"], startup_deadline_s=5, stop_deadline_s=1)
        self.models = LocalModels(self.settings, self.binding, data_dir=tmp_path / "data", transport=self.t)
        self.make = lambda b: adapter_for(b, self.t)

    def chats(self) -> int:
        return sum(path.endswith("/chat/completions") for _, path in self.t.requests)


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_a_row_writes_every_file_from_its_records(tmp_path):
    s = InProcess(tmp_path)
    lines: list[str] = []
    row = await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                        QUESTIONS, options(tmp_path), deps(s.make, lines=lines))
    runs = tmp_path / "runs"
    [probe] = runs.glob("*-probe-*[0-9a-f].jsonl")
    harness = sorted(p for p in runs.glob("*-web_auto-*.jsonl") if not p.name.endswith(".judged.jsonl"))
    [bare] = [p for p in runs.glob("*-bare-*.jsonl") if not p.name.endswith(".judged.jsonl")]
    assert len(harness) == 2
    triggers = {read(p)[0]["web"]["coverage_trigger"]: p for p in harness}
    assert set(triggers) == {"off", "no_passages"}
    for p in harness:
        header = read(p)[0]
        assert header["source_guards"] is True and header["model"]["launch"]["total_slots"] == 1
        assert p.with_name(p.stem + ".coverage.md").exists() and p.with_suffix(".db").exists()
    for p in (bare, *harness):
        assert len([r for r in read(p.with_name(p.stem + ".judged.jsonl")) if r.get("record") == "item"]) == len(QUESTIONS)
    assert probe.with_name(probe.stem + ".report.md").exists()
    [compare] = runs.glob("*-compare-*.md")
    assert row == tmp_path / "measurements" / "2026-11-09-row-Garden-7B-Q4_K_M.md"
    text = row.read_text()
    for heading in ("# Row: Garden-7B-Q4_K_M.gguf", "## Model", "## Harness", "## Runs", "## Comparison",
                    "## Packing probe", "## Key-term coverage", "### Web Auto, trigger off (baseline)",
                    "## Spot checks (Angel)"):
        assert f"\n{heading}\n" in f"\n{text}", heading
    for p in (probe, bare, *harness):
        assert read(p)[0]["run_id"] in text
    assert "| llama-server build | b0000-fixture |" in text and "| Size (bytes) | 1000 |" in text
    assert compare.read_text().split("\n", 1)[1] in text.replace("\n### ", "\n# ")  # the comparison, as written
    off, on = (read(triggers[t])[0]["run_id"][-8:] for t in ("off", "no_passages"))
    assert f"| web_auto off {off} |" in text and f"| web_auto no_passages {on} |" in text
    assert s.served.up and "already loaded" in lines[0]  # not started here, so not stopped


async def test_a_second_row_reuses_the_complete_runs_and_sends_nothing(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, str(tmp_path / "models/Garden-7B-Q4_K_M.gguf"))
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), deps(s.make))
    files = sorted(p.name for p in (tmp_path / "runs").iterdir())
    chats = s.chats()
    lines: list[str] = []
    again = await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), deps(s.make, lines=lines))
    assert s.chats() == chats  # no generation, no judge call
    assert sorted(p.name for p in (tmp_path / "runs").iterdir()) == files
    assert sum("reusing" in line for line in lines) == 4
    assert again.name == "2026-11-09-row-Garden-7B-Q4_K_M-2.md" and "(reused)" in again.read_text()


async def test_without_the_judge_key_the_runs_and_reports_are_written_and_say_not_judged(tmp_path):
    s = InProcess(tmp_path)
    judge = judge_binding("FIXTURE_JUDGE_KEY")
    judged: list = []
    row = await run_row(config_for(s.binding, s.settings, judge), s.binding, s.models,
                        find_model(s.models, "Garden-7B-Q4_K_M.gguf"), QUESTIONS, options(tmp_path),
                        deps(s.make, judged=judged))
    runs = tmp_path / "runs"
    assert not list(runs.glob("*.judged.jsonl")) and not list(runs.glob("*-compare-*.md"))
    assert len(list(runs.glob("*.coverage.md"))) == 2 and judged[0].count == 0
    text = row.read_text()
    assert "not judged: FIXTURE_JUDGE_KEY is not set" in text
    assert "No comparison: not judged: FIXTURE_JUDGE_KEY is not set" in text


async def test_no_judge_says_so(tmp_path):
    s = InProcess(tmp_path)
    row = await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                        QUESTIONS, options(tmp_path, judge=None), deps(s.make))
    assert "not judged: the row ran with --no-judge" in row.read_text()


async def test_a_model_change_mid_row_stops_it_and_keeps_what_was_written(tmp_path):
    holder: dict = {}

    def reply(body):
        holder["s"].served.swap(str(holder["s"].folder / "Orchard-3B-Q8_0.gguf"))  # as a restart with another file
        return scripted(body)

    s = holder["s"] = InProcess(tmp_path, reply=reply)
    with pytest.raises(RowStopped, match="model changed|now serves Orchard-3B-Q8_0.gguf"):
        await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                      QUESTIONS, options(tmp_path), deps(s.make))
    [bare] = (tmp_path / "runs").glob("*-bare-*.jsonl")
    assert read(bare)[-1]["record"] == "stopped" and s.chats() == 1
    assert not (tmp_path / "measurements").exists()


async def test_another_loaded_model_is_refused_and_nothing_is_written(tmp_path):
    s = InProcess(tmp_path)
    s.served.swap(str(s.folder / "Orchard-3B-Q8_0.gguf"))
    with pytest.raises(LoadRefused, match="serving Orchard-3B-Q8_0.gguf; stop it first, or pass --replace"):
        await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                      QUESTIONS, options(tmp_path), deps(s.make))
    assert not (tmp_path / "runs").exists() and s.chats() == 0


def test_a_model_is_found_by_path_file_name_or_stem_and_never_guessed(tmp_path):
    s = InProcess(tmp_path)
    gguf(s.folder / "copy" / "Garden-7B-Q4_K_M.gguf", 900)
    assert find_model(s.models, "Orchard-3B-Q8_0").path == str(s.folder / "Orchard-3B-Q8_0.gguf")
    assert find_model(s.models, str(s.file)).path == str(s.file)
    with pytest.raises(ConfigError, match="names 2 files"):
        find_model(s.models, "Garden-7B-Q4_K_M")
    with pytest.raises(ConfigError, match="is not a GGUF file"):
        find_model(s.models, "Garden")


async def test_the_row_starts_the_model_it_needs_and_stops_it(tmp_path, port, folder, executable):
    binding = binding_for(port, **ALLOWANCES)
    local_models = settings_for(port, folder, executable, ctx=8192)
    models = LocalModels(local_models, binding, data_dir=tmp_path / "data")
    from chat_harness.providers import make_adapter
    lines: list[str] = []
    row = await run_row(config_for(binding, local_models), binding, models, find_model(models, "Garden-7B-Q4_K_M"),
                        QUESTIONS, options(tmp_path), deps(make_adapter, lines=lines))
    assert any(line.startswith("started llama-server") for line in lines)
    assert lines[-1] == "stopped the llama-server this row started (Garden-7B-Q4_K_M.gguf)"
    assert not models.running() and (await models.probe())[0] is False
    text = row.read_text()
    assert "| llama-server build | b0000-fake |" in text and "| Slot context | 8192 |" in text
    assert '"default_generation_settings": {"n_ctx": 8192}' in text


async def test_all_rows_is_one_table_across_the_latest_row_of_each_model(tmp_path, capsys):
    from chat_harness.evaluation.__main__ import main

    s = InProcess(tmp_path)
    config = config_for(s.binding, s.settings)
    for name in ("Garden-7B-Q4_K_M", "Garden-7B-Q4_K_M", "Orchard-3B-Q8_0"):  # Garden twice: the later row counts
        model = find_model(s.models, name)
        s.served.swap(model.path)
        await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), deps(s.make))
    out = tmp_path / "all.md"
    assert main(["compare", "--all-rows", "--measurements-dir", str(tmp_path / "measurements"), "--out", str(out)]) == 0
    text = out.read_text()
    assert "- 2026-11-09-row-Garden-7B-Q4_K_M-2.md\n- 2026-11-09-row-Orchard-3B-Q8_0.md\n" in text
    assert "- 2026-11-09-row-Garden-7B-Q4_K_M.md\n" not in text
    assert "Runs on different model files are side by side; no rate here combines two models." in text
    header = next(line for line in text.splitlines() if line.startswith("| Rate |"))
    assert header.count("Garden-7B-Q4_K_M.gguf") == 3 and header.count("Orchard-3B-Q8_0.gguf") == 3
    assert main(["compare", "--all-rows", "--measurements-dir", str(tmp_path / "nothing")]) == 2
    assert "no row files" in capsys.readouterr().err


async def test_without_the_search_key_the_row_refuses_before_starting_anything(tmp_path):
    s = InProcess(tmp_path)
    d = deps(s.make)
    d.environ = {}
    with pytest.raises(ConfigError, match="TAVILY_API_KEY is not set"):
        await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                      QUESTIONS, options(tmp_path), d)
    assert not (tmp_path / "runs").exists() and s.t.count == 0


def test_the_row_command_needs_local_models_in_the_config(tmp_path, capsys):
    from chat_harness.evaluation.__main__ import main
    from test_eval_launch import config as launch_config

    path = launch_config(tmp_path, detect=True)
    assert main(["row", "--models", "Garden-7B-Q4_K_M", "--config", str(path), "--set",
                 str(tmp_path / "questions.toml"), "--out-dir", str(tmp_path / "runs")]) == 2
    assert "needs [local_models]" in capsys.readouterr().err
