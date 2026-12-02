"""T57: load-time controls on synthetic stores; protocol roundtrip opts in with --binding.

Live requires T57_MODEL pointing at a managed model and idle ports. It owns/stops only
children it starts. These checks qualify rendering/counting, not reasoning quality.
"""
from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from chat_harness import gguf_compatibility, thinking
from chat_harness.config import ContinueQualification, load_config
from chat_harness.controller import Controller
from chat_harness.domain import Exactness
from chat_harness.local_models import LocalModels
from chat_harness.thinking import ThinkingChoice
from support import events
from test_detect import answer
from test_lamq import packed as _packed
from test_local_models import client
from test_mlx_models import managed as _managed
from test_nari_models import nari as _nari

pytestmark = pytest.mark.anyio
managed, packed, nari = _managed, _packed, _nari
LLAMA_HELP = """-rea,  --reasoning [on|off|auto] use reasoning
--reasoning-budget N token budget
--reasoning-effort LEVEL template hint: 'default', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'
"""
LAMQ_HELP = "--reasoning-effort {none,minimal,low,medium,high,xhigh,max}"


@pytest.fixture
def controls(monkeypatch):
    calls = []

    def help_text(argv):
        calls.append(argv)
        return LAMQ_HELP if "serve" in argv else LLAMA_HELP

    monkeypatch.setattr(thinking, "_command", help_text)
    thinking._modes.cache_clear()
    return calls


def test_capabilities_are_cached_by_executable_and_fail_closed(tmp_path, monkeypatch):
    exe = tmp_path / "server"
    exe.write_text("fixture")
    calls = []
    monkeypatch.setattr(thinking, "_command", lambda argv: calls.append(argv) or LLAMA_HELP)
    assert thinking.modes("llama-server", str(exe)) == ("default", "off", "on", "budget", *thinking.EFFORTS)
    assert thinking.modes("llama-server", str(exe))[-1] == "max" and len(calls) == 1
    exe.write_text("different executable")
    assert thinking.modes("llama-server", str(exe))[-1] == "max" and len(calls) == 2
    for bad in ("--reasoning-budget N only", "--reasoning-effort unknown"):
        thinking._modes.cache_clear()
        monkeypatch.setattr(thinking, "_command", lambda argv: bad)
        assert thinking.modes("llama-server", str(exe)) == ("default",)
    thinking._modes.cache_clear()

    def timeout(argv):
        raise subprocess.TimeoutExpired(argv, 5)

    monkeypatch.setattr(thinking, "_command", timeout)
    assert thinking.modes("llama-server", str(exe)) == ("default",)
    assert thinking.modes("lamq", str(exe)) == ("default",)
    assert thinking.modes("llama-server", str(exe.with_name("missing"))) == ("default",)


@pytest.mark.parametrize("choice", [{"mode": "off"}, {"mode": "on"}, {"mode": "budget", "tokens": 512}, {"mode": "high"}])
async def test_gguf_override_reload_reset_and_process_record(managed, controls, choice):
    ctrl, path, _, _, _ = managed
    launcher = ctrl.local_models
    args = [*launcher.settings.args, "--reasoning-budget=4096", "--reasoning", "auto", "--reasoning-effort", "low",
            "--reasoning-budget-message", "finish thinking", "--ctx-size", "8192"]
    launcher.settings = launcher.settings.model_copy(update={"args": args})
    await ctrl.load_model(path)
    initial = launcher.process
    before = ctrl.adapter("local")
    default_argv = launcher.started.argv.copy()
    assert default_argv[3:] == args
    async with client(ctrl) as api:
        loaded = await api.post("/api/local-models/load", json={"path": path, "thinking": choice})
        assert loaded.status_code == 200, loaded.text
        assert initial.returncode is not None and launcher.process is not initial
        assert ctrl.adapter("local") is not before
        assert loaded.json()["local_models"]["server"]["thinking"] == choice
        assert json.loads(launcher.record_path.read_text())["thinking"] == choice
        actual = launcher.started.argv
        assert actual[:3] == default_argv[:3] and "--reasoning-budget=4096" not in actual
        assert actual[actual.index("--reasoning-budget-message") + 1] == "finish thinking"
        assert actual[actual.index("--reasoning-budget") + 1] == str(choice.get("tokens", 0 if choice["mode"] == "off" else -1))
        assert actual[actual.index("--reasoning") + 1] == ("off" if choice["mode"] == "off" else "on")
        assert actual[actual.index("--reasoning-effort") + 1] == ("high" if choice["mode"] == "high" else "default")
        assert (await api.post("/api/local-models/load", json={"path": path})).status_code == 200
        assert launcher.started.argv == default_argv and launcher.started.thinking is None
        assert launcher.settings.args == args


@pytest.mark.parametrize("choice", [
    {"mode": "budget"}, {"mode": "budget", "tokens": 0}, {"mode": "budget", "tokens": -1},
    {"mode": "budget", "tokens": 1.5}, {"mode": "budget", "tokens": True},
    {"mode": "budget", "tokens": "512"}, {"mode": "budget", "tokens": 2**31},
    {"mode": "off", "tokens": 512}, {"mode": "default", "extra": True}, {"mode": "invented"},
])
async def test_bad_choice_cannot_stop_an_active_peer(managed, controls, choice):
    ctrl, path, mlx, _, _ = managed
    await ctrl.load_model(mlx)
    child = ctrl.mlx_models.process
    async with client(ctrl) as api:
        response = await api.post("/api/local-models/load", json={"path": path, "thinking": choice})
        assert response.status_code == 422, response.text
    assert child.returncode is None and ctrl.pool.loading is None


@pytest.mark.parametrize("cause", ["unsupported", "changed", "disappeared", "environment", "preset"])
async def test_unknown_or_changed_control_refuses_before_unloading_peer(managed, controls, monkeypatch, cause):
    ctrl, path, mlx, _, _ = managed
    await ctrl.load_model(mlx)
    child = ctrl.mlx_models.process
    launcher = ctrl.local_models
    inspect = launcher._thinking_modes

    def probe(models):
        result = inspect(models)
        if cause == "unsupported":
            return {path: ("default",)}
        if cause == "changed":
            Path(launcher.settings.executable).write_text("changed executable")
        if cause == "disappeared":
            Path(launcher.settings.executable).unlink(missing_ok=True)
        return result

    monkeypatch.setattr(launcher, "_thinking_modes", probe)
    if cause == "environment":
        launcher._environ = {"LLAMA_ARG_REASONING": "off"}
    if cause == "preset":
        launcher.settings = launcher.settings.model_copy(update={"args": [*launcher.settings.args, "--models-preset=fixture"]})
    async with client(ctrl) as api:
        response = await api.post("/api/local-models/load", json={"path": path, "thinking": {"mode": "on"}})
        assert response.status_code == 409, response.text
    assert child.returncode is None and not launcher.running() and ctrl.pool.loading is None


async def test_busy_and_failed_reload_do_not_claim_a_success(managed, controls):
    ctrl, path, _, _, _ = managed
    await ctrl.load_model(path)
    first = ctrl.local_models.process
    async with client(ctrl) as api:
        ctrl.pool.claim_verification("local")
        try:
            busy = await api.post("/api/local-models/load", json={"path": path, "thinking": {"mode": "off"}})
            assert busy.status_code == 409 and first.returncode is None
        finally:
            ctrl.pool.release_verification()
        ctrl.local_models._spawn.crash_next = True
        failed = await api.post("/api/local-models/load", json={"path": path, "thinking": {"mode": "off"}})
        assert failed.status_code == 502
        assert not ctrl.local_models.running() and not ctrl.local_models.record_path.exists()
        assert ctrl.pool.loading is None
        assert (await api.post("/api/local-models/load", json={"path": path})).status_code == 200
        assert ctrl.local_models.started.thinking is None


async def test_nari_inspects_and_controls_the_selected_executable(nari, controls):
    ctrl, original, path, _, exe = nari
    await ctrl.load_model(original)
    await ctrl.load_model(path, thinking=ThinkingChoice(mode="low"))
    record = ctrl.local_models.started
    assert record.argv[0] == exe and record.backend == "nari"
    assert record.argv[-2:] == ["--reasoning-effort", "low"]
    assert [exe, "--help"] in controls
    await ctrl.load_model(original)
    assert ctrl.local_models.started.thinking is None


async def test_reload_retains_a_changed_capacity_notice_once(managed, controls):
    ctrl, path, _, _, _ = managed
    await ctrl.load_model(path)
    served = ctrl.local_models._spawn.served
    served.n_ctx *= 2  # fixture: the same model reports a changed slot capacity after restart
    await ctrl.load_model(path, thinking=ThinkingChoice(mode="off"))
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    first = await answer(ctrl, cid)
    assert len(first.notices) == 1 and "slot context" in first.notices[0]
    assert (await answer(ctrl, cid, "Another color.")).notices == []


async def test_counting_qualification_contradiction_and_continue_are_policy_scoped(managed, controls):
    ctrl, path, _, _, _ = managed
    await ctrl.load_model(path)
    original = ctrl.identity("local")
    baseline = await ctrl.verify_counting("local")
    assert baseline.outcome == "exact"
    launcher = ctrl.local_models
    launch = launcher.managed_launch(ctrl.binding("local"), original)
    qualification = ContinueQualification(form="A", adapter="llama-server", measurement="fixture",
        **dict(zip(("model_path", "file_size", "file_mtime", "build", "template_sha256", "launch_args_sha256"), launch)))
    binding = ctrl.binding("local")
    binding = binding.model_copy(update={"llama_server": binding.llama_server.model_copy(update={"continuations": (qualification,)})})
    assert launcher.qualified_for_continue(binding, original)
    await ctrl.load_model(path, thinking=ThinkingChoice(mode="off"))
    assert ctrl.identity("local") == original
    assert not launcher.qualified_for_continue(binding, original)
    assert ctrl.adapter("local")._exactness() is Exactness.ESTIMATE
    scoped = await ctrl.verify_counting("local")
    assert scoped.outcome == "exact" and scoped.template_sha256 != baseline.template_sha256
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    turn = await answer(ctrl, cid)
    assert turn.context.input_count.exactness is Exactness.EXACT
    launcher._spawn.served.offset = 3
    turn = await answer(ctrl, cid, "Another color.")
    assert ctrl.verifications.get(scoped.id).outcome == "contradicted"
    assert ctrl.verifications.get(baseline.id).outcome == "exact"
    assert ctrl.adapter("local")._exactness() is Exactness.ESTIMATE
    launcher._spawn.served.offset = 0
    await ctrl.load_model(path)
    assert ctrl.adapter("local")._exactness() is Exactness.EXACT
    assert launcher.qualified_for_continue(binding, ctrl.identity("local"))
    await ctrl.load_model(path, thinking=ThinkingChoice(mode="on"))
    assert ctrl.adapter("local")._exactness() is Exactness.ESTIMATE


async def test_mlx_count_and_generation_share_choice_and_reset(managed):
    ctrl, _, path, fake, _ = managed
    launcher = ctrl.mlx_models
    base = launcher.binding.model_copy(update={"mlx": launcher.binding.mlx.model_copy(update={
        "chat_template_args": {"enable_thinking": False, "fixture_arg": "preserved"}})})
    launcher.binding = ctrl.bindings[base.name] = base
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    keys = []
    for mode, enabled in (("default", False), ("on", True), ("off", False), ("default", False)):
        await ctrl.load_model(path, thinking=ThinkingChoice(mode=mode))
        adapter = ctrl.adapter(base.name)
        assert adapter.binding.mlx.chat_template_args == {"enable_thinking": enabled, "fixture_arg": "preserved"}
        assert (await ctrl.verify_counting(base.name)).outcome == "exact"
        keys.append(adapter.counting_identity().key)
        sent = events(await _message(ctrl, cid, base.name))
        assert sent[-1][0] == "completed"
        [attempt] = ctrl.store.attempts(ctrl.store.last_turn(cid).id)
        assert attempt.admitted_input.exactness is Exactness.EXACT
    assert keys[0] == keys[2] == keys[3] and keys[1] != keys[0]
    assert launcher.binding.mlx.chat_template_args == {"enable_thinking": False, "fixture_arg": "preserved"}


async def _message(ctrl, cid, binding):
    async with client(ctrl) as api:
        return await api.post(f"/api/conversations/{cid}/messages", json={"text": "Name one color.", "binding": binding})


async def test_lamq_native_efforts_and_runtime_default(packed, controls):
    ctrl, _, folder, _ = packed
    launcher = ctrl.lamq_models
    args = [*launcher.settings.args, "--reasoning-effort=high", "--no-thinking"]
    launcher.settings = launcher.settings.model_copy(update={"args": args})
    for choice, expected in (("off", "none"), ("minimal", "minimal"), ("max", "max"), ("default", None)):
        await ctrl.load_model(str(folder), thinking=ThinkingChoice(mode=choice))
        argv = launcher.started.argv
        if expected:
            assert argv[-2:] == ["--reasoning-effort", expected] and "--no-thinking" not in argv
        else:
            assert argv[7:] == args and launcher.started.thinking is None
        assert (await ctrl.verify_counting(launcher.binding_name)).outcome == "exact"
    assert [launcher.settings.executable, "serve", "--help"] in controls


async def test_controlled_load_count_and_chat_roundtrip(managed, controls, request, monkeypatch, tmp_path):
    """Fixture by default. Live: T57_MODEL=/path --binding=name; no model downloaded or external store read."""
    ctrl, path, _, _, _ = managed
    name = request.config.getoption("--binding")
    if name:
        cfg = load_config(request.config.getoption("--harness-config"))
        binding = cfg.binding(name)
        settings = {"llama-server": cfg.local_models, "mlx": cfg.mlx_models, "lamq": cfg.lamq_models}.get(binding.runtime)
        if not settings or settings.binding != name or not os.getenv("T57_MODEL"):
            pytest.skip("live check needs a managed --binding and T57_MODEL with idle runtime ports")
        monkeypatch.setattr(thinking, "_command", gguf_compatibility._command)  # actual bounded help
        thinking._modes.cache_clear()
        launchers = {key: LocalModels(s, cfg.binding(s.binding), data_dir=tmp_path / "live")
                     for key, s in (("local_models", cfg.local_models), ("mlx_models", cfg.mlx_models),
                                    ("lamq_models", cfg.lamq_models)) if s}
        ctrl = Controller(ctrl.store, {l.binding_name: l.binding for l in launchers.values()}, **launchers)
        launcher = ctrl.launchers[binding.runtime]
        path = os.environ["T57_MODEL"]
    else:
        name = "local"
        launcher = ctrl.local_models
    try:
        cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
        for mode in ("off", "low" if launcher.runtime == "lamq" else "on", "default"):
            await ctrl.load_model(path, thinking=ThinkingChoice(mode=mode))
            assert (await ctrl.verify_counting(name)).outcome == "exact"
            stream = events(await _message(ctrl, cid, name))
            assert stream[-1][0] == "completed"
            row = ctrl.store.last_turn(cid)
            assert row.answer_text
            assert len(ctrl.store.attempts(row.id)) == 1
    finally:
        await ctrl.shutdown()


async def test_stopping_a_thinking_load_clears_launch_state_and_counting_scope(managed, controls):
    ctrl, path, mlx, _, _ = managed
    launcher = ctrl.local_models
    await ctrl.load_model(path, thinking=ThinkingChoice(mode="off"))
    identity = ctrl.identity("local")
    scoped = launcher.counting_identity(identity)
    assert scoped.template_sha256 != identity.template_sha256
    other_path = next(m.path for m in launcher.models()[0] if m.path != path)
    other_identity = dataclasses.replace(identity, model_path=other_path)
    assert launcher.counting_identity(other_identity) == other_identity

    await ctrl.load_model(mlx)

    assert not launcher.running()
    assert launcher.started is None and launcher.loaded_gguf is None and not launcher.launch_options_known
    assert launcher.counting_identity(identity) == identity
    assert launcher.counting_identity(other_identity) == other_identity


def test_bounded_help_output_accepts_over_64_kib_and_refuses_over_512_kib(tmp_path):
    exe = tmp_path / "fixture-runtime"
    tail = "\n-rea,  --reasoning [on|off|auto] use reasoning\n--reasoning-budget N token budget\n"
    filler = "x" * (70 * 1024)
    exe.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdout.write({filler!r} + {tail!r})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    thinking._modes.cache_clear()
    modes = thinking.modes("llama-server", str(exe))
    assert modes[:4] == ("default", "off", "on", "budget")

    exe.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdout.write({'x' * (513 * 1024)!r})\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="runtime inspection output limit"):
        gguf_compatibility._command([str(exe)])


def test_modes_does_not_cache_transient_timeout_and_effort_regex_stays_on_flag(monkeypatch):
    calls = 0

    def fake_cmd(_argv):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise subprocess.TimeoutExpired("runtime", 5)
        return "--reasoning [on|off|auto]\n--reasoning-budget N\n--reasoning-effort LEVEL\n--other-high-option\n"

    thinking._modes.cache_clear()
    monkeypatch.setattr(thinking, "_command", fake_cmd)
    monkeypatch.setattr(thinking, "signature", lambda exe: (exe, 1, 1))
    assert thinking.modes("llama-server", "/fixture/llama-server") == ("default",)
    modes = thinking.modes("llama-server", "/fixture/llama-server")
    assert modes == ("default", "off", "on", "budget")


def test_gguf_earlier_thinking_record_derives_counting_identity(tmp_path):
    from chat_harness.config import LocalModelsSettings
    from chat_harness.domain import ModelIdentity
    from chat_harness.local_models import ServerRecord
    from test_local_models import binding_for

    model = tmp_path / "m.gguf"
    model.write_bytes(b"gguf")
    cfg = LocalModelsSettings(
        binding="local", executable=sys.executable, folders=[str(tmp_path)],
        args=["--host", "127.0.0.1", "--port", "8080"], startup_deadline_s=5, stop_deadline_s=5,
    )
    lm = LocalModels(cfg, binding_for(8080), data_dir=tmp_path)
    lm.earlier = ServerRecord(
        pid=999999, argv=["llama-server", "-m", str(model)], model=str(model),
        owner_host="fixture", owner_pid=1, started_at="2026-11-30T00:00:00Z", thinking="off",
    )
    identity = ModelIdentity(
        model_path=str(model), request_model="m.gguf", capacity=4096,
        read_at="now", file_size=4, file_mtime="1", build="b1", template_sha256="a" * 64,
    )
    derived = lm.counting_identity(identity)
    assert derived.template_sha256 != identity.template_sha256
