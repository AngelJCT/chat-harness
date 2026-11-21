"""T26 Stage A (DECISIONS D45): `row --extra-args`, `row --arms baseline`, what a row records of its launch, and
the server's own timings per item.

Fixtures only, as tests/test_row.py: the in-process llama-server of tests/support.py (a model already loaded),
the fake `llama-server` executable the launcher starts and stops (tests/fake_llama_server.py), fixture search,
pages and judge. The fake executable ignores launch flags it does not know, so `--reasoning off` changes nothing
it serves: what is tested is the bookkeeping (what reaches the command, what is recorded, what is reused or
refused), not what the flag does to a model. Timing values are synthetic.
"""

from __future__ import annotations

import dataclasses
import json
import os
import socket
from pathlib import Path

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.report import render_comparison, render_repeats, timing_summary
from chat_harness.evaluation.row import (
    Step, ensure_loaded, extra_launch_args, find_model, model_key, reusable, row_steps, run_row,
)
from chat_harness.evaluation.run import ARM_WEB_AUTO, run_bare
from chat_harness.local_models import LoadRefused, LocalModels, ServerRecord
from chat_harness.providers import make_adapter
from support import adapter_for, fake_llama_server, make_binding, transport
from test_eval_harness import SET
from test_local_models import binding_for, executable, folder, port, settings_for  # noqa: F401 (fixtures)
from test_replay import asked, compared, recorded_row, redated, row_deps
from test_row import QUESTIONS, InProcess, config_for, deps, options, read
from test_row_repeat import judged_run
from test_web_api import ALLOWANCES

pytestmark = pytest.mark.anyio

OFF = ("--reasoning", "off")


def run_files(tmp_path, arm: str = "*") -> list[Path]:
    return sorted(p for p in (tmp_path / "runs").glob(f"*-{arm}-*.jsonl") if not p.name.endswith(".judged.jsonl"))


def baseline_options(tmp_path, **changes):
    return dataclasses.replace(options(tmp_path, judge=None), arms="baseline", **changes)


class Launched:
    """The launcher with the fake executable on a free port, and the row's config. `extra`: what the command
    gives `--extra-args`; the launcher gets the copy of the settings, the config keeps its own."""

    def __init__(self, tmp_path, port, folder, executable) -> None:
        self.binding = binding_for(port, **ALLOWANCES)
        self.config = config_for(self.binding, settings_for(port, folder, executable, ctx=8192))
        self.data = tmp_path / "data"

    def models(self, extra: str | None = None) -> tuple[tuple[str, ...], LocalModels]:
        added, settings = extra_launch_args(self.config.local_models, extra)
        return added, LocalModels(settings, self.binding, data_dir=self.data)

    async def row(self, tmp_path, extra: str | None = None, lines: list | None = None, **changes) -> Path:
        added, models = self.models(extra)
        return await run_row(self.config, self.binding, models, find_model(models, "Garden-7B-Q4_K_M"), QUESTIONS,
                             baseline_options(tmp_path, extra_args=added, **changes),
                             deps(make_adapter, lines=lines))


# --- --extra-args ---------------------------------------------------------------------------------------------


async def test_extra_args_reach_the_launch_and_its_record_and_not_the_config(tmp_path, port, folder, executable):
    s = Launched(tmp_path, port, folder, executable)
    configured = list(s.config.local_models.args)
    added, models = s.models('--reasoning off --chat-template-kwargs \'{"enable_thinking": false}\'')
    assert added == (*OFF, "--chat-template-kwargs", '{"enable_thinking": false}')  # split as a shell would
    assert models.settings.args == [*configured, *added] and s.config.local_models.args == configured

    lines: list[str] = []
    row = await s.row(tmp_path, "--reasoning off", lines)
    assert s.config.local_models.args == configured  # the config the rest of the code sees is unchanged
    assert any(line.startswith("started llama-server") for line in lines)
    assert "counting under the extra launch arguments: match (2 dispatches)" in lines
    for path in run_files(tmp_path):
        model = read(path)[0]["model"]
        assert model["launch_args"] == [*configured, *OFF] and model["launch_extra"] == list(OFF)
    [baseline] = run_files(tmp_path, ARM_WEB_AUTO)
    header = read(baseline)[0]
    check = header["counting_check"]
    assert (check["outcome"], check["dispatches"]) == ("match", 2)
    assert all(p["native"] == p["prompt_n"] + p["cache_n"] and p["matches"] for p in check["probes"])
    # The check is stored nowhere: the run's counts are still estimates, as every row's counts are.
    assert {r["harness"]["context"]["input"]["exactness"] for r in read(baseline)[1:]} == {"estimate"}
    assert "| Extra launch arguments | --reasoning off |" in row.read_text()


async def test_a_run_made_under_other_extra_args_is_never_reused_either_way(tmp_path, port, folder, executable):
    s = Launched(tmp_path, port, folder, executable)
    await s.row(tmp_path)
    plain = run_files(tmp_path)
    assert all(read(p)[0]["model"]["launch_extra"] == [] for p in plain) and len(plain) == 2

    lines: list[str] = []
    await s.row(tmp_path, "--reasoning off", lines)
    assert not any("reusing" in line for line in lines) and len(run_files(tmp_path)) == 4
    assert lines.count("Web Auto, trigger off (baseline): running") == 1

    lines = []
    await s.row(tmp_path, None, lines)  # no extra arguments: the first row's runs, not the second's
    reused = [line for line in lines if "reusing" in line]
    assert len(reused) == 2 and all(any(str(p) in line for p in plain) for line in reused)
    assert "counting under" not in " ".join(lines)
    lines = []
    await s.row(tmp_path, "--reasoning off", lines)
    assert sum("reusing" in line for line in lines) == 2 and len(run_files(tmp_path)) == 4


async def test_a_header_without_the_launch_fields_is_reused_only_without_extra_args(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path, judge=None), deps(s.make))
    for path in run_files(tmp_path):  # as every run file written before T26
        records = read(path)
        header = records[0]
        assert header["model"]["launch_args"] is None and header["model"]["launch_extra"] == []
        assert "counting_check" not in header
        for name in ("launch_args", "launch_extra"):
            del header["model"][name]
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
    chats, lines = s.chats(), []
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path, judge=None),
                  deps(s.make, lines=lines))
    assert sum("reusing" in line for line in lines) == 4 and s.chats() == chats

    [baseline] = [p for p in run_files(tmp_path, ARM_WEB_AUTO) if read(p)[0]["web"]["coverage_trigger"] == "off"]
    header = read(baseline)[0]
    step = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")
    key = model_key(header["model"])
    assert key == model_key({**header["model"], "launch_extra": []})
    assert reusable(tmp_path / "runs", step, key, "local", options(tmp_path)) == baseline
    under_off = model_key({**header["model"], "launch_extra": list(OFF)})
    assert reusable(tmp_path / "runs", step, under_off, "local", options(tmp_path)) is None


async def test_with_extra_args_a_loaded_server_the_row_did_not_start_is_refused_before_any_question(tmp_path):
    s = InProcess(tmp_path)  # already serves the model, so without extra args the row would use it
    with pytest.raises(LoadRefused, match="has --extra-args: it cannot tell with which arguments that server was "
                                          "started. Stop it first, or pass --replace"):
        await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                      QUESTIONS, baseline_options(tmp_path, extra_args=OFF), deps(s.make))
    assert not (tmp_path / "runs").exists() and s.chats() == 0 and s.served.up


def earlier(s: InProcess, *extra: str) -> ServerRecord:
    """A record as an earlier chat-harness run leaves it in llama-server.json, for the server the fixture serves."""
    return ServerRecord(pid=1, argv=["/bin/llama-server", "-m", str(s.file), *s.settings.args, *extra],
                        model=str(s.file), started_at="t", owner_host=socket.gethostname(), owner_pid=os.getpid())


async def test_without_extra_args_a_server_an_earlier_run_started_with_extra_args_is_refused(tmp_path):
    s = InProcess(tmp_path)
    model = find_model(s.models, "Garden-7B-Q4_K_M")
    s.models.earlier = earlier(s, *OFF)
    with pytest.raises(LoadRefused, match="started by an earlier chat-harness run with the extra arguments "
                                          "--reasoning off; this row has none"):
        await ensure_loaded(s.models, model, replace=False, echo=print)
    s.models.earlier = earlier(s)  # started with the configured arguments only: used, as before
    lines: list[str] = []
    assert await ensure_loaded(s.models, model, replace=False, echo=lines.append) is False
    assert "already loaded" in lines[0]


def test_extra_args_that_choose_the_model_or_move_the_server_are_refused(tmp_path, port, folder, executable):
    local_models = settings_for(port, folder, executable)
    assert extra_launch_args(local_models, None) == ((), local_models)
    assert extra_launch_args(local_models, "  ") == ((), local_models)
    with pytest.raises(ConfigError, match="must not choose the model"):
        extra_launch_args(local_models, "-m /models/other.gguf")
    with pytest.raises(ConfigError, match="may not set --port"):
        extra_launch_args(local_models, "--port=9999")


async def test_extra_args_with_replay_ask_the_web_nothing(tmp_path, port, folder, executable):
    made: list = []
    folder_web = await recorded_row(tmp_path / "recorded", InProcess(tmp_path / "recorded"), made)
    recording = redated(folder_web)
    s = Launched(tmp_path, port, folder, executable)
    added, models = s.models("--reasoning off")
    again: list = []
    await run_row(s.config, s.binding, models, find_model(models, "Garden-7B-Q4_K_M"), QUESTIONS,
                  baseline_options(tmp_path, extra_args=added, replay=recording, repeat=2),
                  row_deps(make_adapter, again, environ={}))  # no search key: nothing is searched
    assert asked(again) == 0 and not recording.misses
    runs = run_files(tmp_path, ARM_WEB_AUTO)
    assert len(runs) == 2
    for path in runs:
        header = read(path)[0]
        assert header["web_source"] == "recording" and header["model"]["launch_extra"] == list(OFF)
        assert header["counting_check"]["outcome"] == "match"
        assert [r["status"] for r in read(path)[1:]] == ["completed", "completed"]


# --- --arms baseline --------------------------------------------------------------------------------------------


def test_arms_baseline_is_the_probe_the_baseline_and_its_repeats():
    steps = row_steps(arms="baseline", repeat=3)
    assert [s.arm for s in steps] == [None, ARM_WEB_AUTO, ARM_WEB_AUTO, ARM_WEB_AUTO]
    assert [s.repeat for s in steps] == [1, 1, 2, 3] and {s.trigger for s in steps[1:]} == {"off"}
    full = row_steps(repeat=3)
    assert [s for s in full if s.arm is None or (s.trigger == "off" and s.arm == ARM_WEB_AUTO)] == steps


async def test_arms_baseline_runs_and_reuses_nothing_else_and_says_what_it_left_out(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    lines: list[str] = []
    row = await run_row(config, s.binding, s.models, model, QUESTIONS,
                        dataclasses.replace(options(tmp_path), arms="baseline", repeat=2), deps(s.make, lines=lines))
    assert not run_files(tmp_path, "bare") and len(run_files(tmp_path, ARM_WEB_AUTO)) == 2
    assert {read(p)[0]["web"]["coverage_trigger"] for p in run_files(tmp_path, ARM_WEB_AUTO)} == {"off"}
    assert len(run_files(tmp_path, "probe")) == 1 and s.chats() == 2 * len(QUESTIONS)
    text = row.read_text()
    assert "Left out by `--arms baseline` (not run, not looked for): bare, Web Auto, trigger no_passages." in text
    assert "\n## Repeats of the baseline\n" in text and len(list((tmp_path / "runs").glob("*-compare-*.md"))) == 1
    record = json.loads(text.split("<!-- row-record ", 1)[1].split(" -->", 1)[0])
    assert [r["step"] for r in record["runs"]] == ["Web Auto, trigger off (baseline)",
                                                   "Web Auto, trigger off (baseline), repeat 2"]

    # A full row beside it: its bare and trigger arms are run, and a later --arms baseline row does not read them.
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path, judge=None), deps(s.make))
    assert len(run_files(tmp_path, "bare")) == 1 and len(run_files(tmp_path, ARM_WEB_AUTO)) == 3
    lines = []
    one = await run_row(config, s.binding, s.models, model, QUESTIONS, baseline_options(tmp_path),
                        deps(s.make, lines=lines))
    assert [line.split(":")[0] for line in lines if "reusing" in line] == ["packing probe",
                                                                           "Web Auto, trigger off (baseline)"]
    assert "No comparison: the row has 1 run to compare (--arms baseline without --repeat)." in one.read_text()


async def test_arms_baseline_is_refused_with_an_arm_it_would_drop(tmp_path, capsys):
    from chat_harness.evaluation.__main__ import main
    from test_eval_launch import config as launch_config

    s = InProcess(tmp_path)
    with pytest.raises(ConfigError, match="--also-boundary would not run"):
        await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                      QUESTIONS, baseline_options(tmp_path, also_boundary=True), deps(s.make))
    assert s.t.count == 0
    path = launch_config(tmp_path, detect=True)
    for flags in (["--also-web-on"], ["--also-web", "selection=anchors"], ["--also-context", "evidence_fit=pass_over"]):
        assert main(["row", "--models", "Garden-7B-Q4_K_M", "--config", str(path), "--set",
                     str(tmp_path / "questions.toml"), "--out-dir", str(tmp_path / "out"), "--arms", "baseline",
                     *flags]) == 2
        assert f"{flags[0]} would not run" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


# --- the comparison ----------------------------------------------------------------------------------------------


def with_launch(run, extra: list[str] | None, reasoning: list | None = None):
    header, judge, items = run
    model = {"file": "A-Q4_K_M.gguf"} if extra is None else {"file": "A-Q4_K_M.gguf", "launch_extra": extra}
    if reasoning is not None:
        items = [{**i, "reasoning_chars": r} for i, r in zip(items, reasoning)]
    return {**header, "model": model}, judge, items


def test_the_comparison_shows_reasoning_and_launch_only_when_runs_recorded_them():
    labels = {"a1": "correct", "a2": "incorrect", "a3": "correct"}
    a, b = compared("0000000000aaaaaaaa", labels), compared("0000000000bbbbbbbb", labels)
    plain = render_comparison([a, b])
    assert "reasoning" not in plain and "launch arguments" not in plain
    assert "launch arguments" not in render_comparison([with_launch(a, None), with_launch(b, [])])  # missing is none

    text = render_comparison([with_launch(a, None, [5000, 7001, 6000]), with_launch(b, list(OFF), [0, 12, None])])
    assert "| Median reasoning characters | 6000 | 6 |" in text  # None (a refused item) is left out
    assert "- **Differs — launch arguments:** web_auto aaaaaaaa: none added; web_auto bbbbbbbb: --reasoning off" in text
    text = render_comparison([with_launch(a, list(OFF), [10, 20, 30]), with_launch(b, list(OFF))])
    assert "| Median reasoning characters | 20 | — |" in text and "launch arguments" not in text

    repeats = [judged_run("0000000000aaaaaaaa", labels), judged_run("0000000000bbbbbbbb", labels)]
    assert "reasoning" not in render_repeats(repeats)
    repeats[1] = (repeats[1][0], repeats[1][1], [{**i, "reasoning_chars": 3} for i in repeats[1][2]])
    assert "| Median reasoning characters | — | 3 | — |" in render_repeats(repeats)


# --- the server's timings ----------------------------------------------------------------------------------------


async def bare_items(handler) -> tuple[list[dict], list[dict]]:
    t = transport(handler)
    adapter = adapter_for(make_binding("fixture_llama", llama_server={"base_url": "http://fixture.invalid"}), t)
    items = [r async for r in run_bare(adapter, parse_question_set(SET).confirmed(), run_id="evalrun_t")]
    return items, t.bodies


async def test_an_item_keeps_the_servers_timings_when_the_stream_carries_them_and_asks_nothing_more():
    ms = {"prompt_ms": 1500.0, "predicted_ms": 250.0}  # synthetic
    timed, sent_timed = await bare_items(fake_llama_server(timings_more=ms))
    untimed, sent_untimed = await bare_items(fake_llama_server(timings=False))
    assert sent_timed == sent_untimed  # the same requests either way: nothing is asked for
    assert [i["server_timings"] for i in untimed] == [None, None]
    for item in timed:
        t = item["server_timings"]
        assert (t["prompt_ms"], t["predicted_ms"], t["predicted_n"]) == (1500.0, 250.0, 3)
        assert t["prompt_n"] + t["cache_n"] > 0
    summary = timing_summary(timed)
    assert summary["server_prompt_s"]["median"] == 1.5 and summary["server_generated_s"]["median"] == 0.25
    assert summary["server_generated_tokens"]["median"] == 3
    assert not any(k.startswith("server_") for k in timing_summary(untimed))
    # Without milliseconds (the default fixture), the token counts are kept and the seconds are not made up.
    default, _ = await bare_items(fake_llama_server())
    assert default[0]["server_timings"]["prompt_ms"] is None and "server_prompt_s" not in timing_summary(default)

    header, judge, items = compared("0000000000aaaaaaaa", {"a1": "correct", "a2": "correct"})
    text = render_comparison([(header, judge, [{**i, "server_timings": t["server_timings"]} for i, t in zip(items, timed)]), (header | {
        "run_id": "evalrun_0000000000bbbbbbbb"}, judge, items)])
    assert "| Server: median prompt seconds | 1.5 (max 1.5, n=2) | — |" in text
    assert "| Server: median generated tokens | 3.0 (max 3, n=2) | — |" in text


async def test_a_live_llama_server_item_records_its_timings_or_none(llama_provider):
    """Live with --binding (a llama-server binding): one bare item. UNVERIFIED on the installed build: whether
    the streamed chat completion carries `timings`, and in which chunk; the item keeps whatever it carried."""
    adapter = llama_provider.adapter
    [item] = [r async for r in run_bare(adapter, parse_question_set(SET).confirmed()[:1], run_id="evalrun_live")]
    assert item["status"] == "completed", item["error"]
    timings = item["server_timings"]
    if llama_provider.live:
        assert timings is None or set(timings) == {"prompt_n", "prompt_ms", "cache_n", "predicted_n", "predicted_ms"}
    else:
        assert timings["predicted_n"] == 3 and timings["prompt_ms"] is None


def test_the_command_gives_the_launcher_a_copy_with_the_extra_args(tmp_path, monkeypatch, port, folder, executable):
    from chat_harness.evaluation import __main__ as evaluation

    s = Launched(tmp_path, port, folder, executable)
    path = tmp_path / "config.json"
    path.write_text("unused")
    monkeypatch.setattr(evaluation, "load_config", lambda _: s.config)
    (tmp_path / "questions.toml").write_text(SET)
    seen: list = []

    async def capture(config, binding, models, model, questions, options):
        seen.append((config, models, options))
        return tmp_path / "row.md"

    monkeypatch.setattr(evaluation, "run_row", capture)
    assert evaluation.main(["row", "--models", "Garden-7B-Q4_K_M", "--config", str(path), "--set",
                            str(tmp_path / "questions.toml"), "--data-dir", str(tmp_path / "data"),
                            "--extra-args", "--reasoning off", "--arms", "baseline"]) == 0
    [(config, models, opts)] = seen
    assert opts.extra_args == OFF and opts.arms == "baseline"
    assert models.settings.args == [*config.local_models.args, *OFF] and "--reasoning" not in config.local_models.args
