"""T56: Nari routing uses synthetic GGUF headers and the normal Models/chat API.

The roundtrip alone can opt in to a live binding. All refusal/race cases use fixtures.
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import pytest
from support import events
from test_gguf_compatibility import gguf
from test_mlx_models import client
from test_mlx_models import managed as _managed_fixture

from chat_harness import gguf_compatibility as compat
from chat_harness import local_models
from chat_harness.config import load_config
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio
managed = _managed_fixture


@pytest.fixture
def nari(managed, monkeypatch):
    ctrl, original, mlx, _, _ = managed
    launcher = ctrl.local_models
    gguf(Path(original), "llama")
    selected = gguf(Path(original).with_name("Neutral-name.gguf"), "qwen35", trellis=True)
    executable = Path(launcher.settings.executable).with_name("nari-server")
    executable.write_text("#!/bin/sh\nexit 1\n")  # FakeLauncher replaces execution.
    executable.chmod(0o755)
    launcher.settings = launcher.settings.model_copy(update={"nari_executable": str(executable)})
    monkeypatch.setattr(local_models, "runtime", lambda exe: compat.Runtime(
        architectures=frozenset({"llama", "qwen35"}), trellis=exe == str(executable)))
    spawn = launcher._spawn

    async def start(argv, fd):
        process = await spawn(argv, fd)
        spawn.served.build = "b-fixture-nari" if argv[0] == str(executable) else "b-fixture-standard"
        return process

    monkeypatch.setattr(launcher, "_spawn", start)
    return ctrl, original, str(selected), mlx, str(executable)


async def test_mixed_list_routes_by_contents_and_preflights_each_executable(nari):
    ctrl, original, selected, _, executable = nari
    launcher = ctrl.local_models
    # A misleading name cannot send ordinary weights to Nari.
    renamed = gguf(Path(original).with_name("NariQ-in-name-only.gguf"), "llama")
    rows = {m["path"]: m for m in (await launcher.status())["models"]}
    for path in (original, selected, str(renamed)):
        assert rows[path]["compatibility"]["status"] == "recognized"
    assert rows[selected]["backend"] == "nari"
    assert "backend" not in rows[str(renamed)] and "backend" not in rows[original]
    assert launcher._argv(launcher.find(selected)) == [executable, "-m", selected, *launcher.launch_args()]
    assert launcher._argv(launcher.find(str(renamed)))[0] == launcher.settings.executable


async def test_nari_is_opt_in_and_does_not_change_ordinary_launch(nari):
    ctrl, original, selected, _, _ = nari
    launcher = ctrl.local_models
    before = launcher._argv(launcher.find(original))
    launcher.settings = launcher.settings.model_copy(update={"nari_executable": None})
    rows = {m["path"]: m for m in (await launcher.status())["models"]}
    assert launcher._argv(launcher.find(original)) == before
    assert rows[selected]["compatibility"]["status"] == "blocked" and "backend" not in rows[selected]


@pytest.mark.parametrize("current", ["gguf", "mlx"])
@pytest.mark.parametrize("failure", ["missing", "incompatible"])
async def test_bad_nari_runtime_never_displaces_current_model(nari, current, failure):
    ctrl, original, selected, mlx, executable = nari
    await ctrl.load_model(original if current == "gguf" else mlx)
    owner = ctrl.local_models if current == "gguf" else ctrl.mlx_models
    child = owner.process
    if failure == "missing":
        Path(executable).unlink()
    else:
        ctrl.local_models.settings = ctrl.local_models.settings.model_copy(
            update={"nari_executable": ctrl.local_models.settings.executable})
    async with client(ctrl) as api:
        rows = (await api.get("/api/local-models")).json()["models"]
        assert next(m for m in rows if m["path"] == selected)["compatibility"]["status"] == "blocked"
        result = await api.post("/api/local-models/load", json={"path": selected})
        assert result.status_code == 409, result.text
        assert "nari_executable" in result.text if failure == "missing" else "NariQ" in result.text
    assert owner.process is child and child.returncode is None
    assert ctrl.pool.loading is None


@pytest.mark.parametrize("initial_trellis", [False, True])
async def test_routing_change_during_inspection_cannot_stop_current_model(nari, monkeypatch, initial_trellis):
    ctrl, original, selected, _, _ = nari
    await ctrl.load_model(original)
    launcher, child = ctrl.local_models, ctrl.local_models.process
    gguf(Path(selected), "qwen35", trellis=initial_trellis)
    inspect = launcher._compatibilities

    def changed(models):
        result = inspect(models)
        gguf(Path(selected), "qwen35", trellis=not initial_trellis)
        return result

    monkeypatch.setattr(launcher, "_compatibilities", changed)
    with pytest.raises(local_models.LoadRefused, match="changed during inspection"):
        await ctrl.load_model(selected)
    assert launcher.process is child and child.returncode is None and ctrl.pool.loading is None


async def test_nari_start_failure_cleans_up_and_can_return_to_standard(nari, monkeypatch):
    ctrl, original, selected, _, _ = nari
    spawn = ctrl.local_models._spawn

    async def fail(argv, fd):
        child = await spawn(argv, fd)
        child._end(1)
        return child

    monkeypatch.setattr(ctrl.local_models, "_spawn", fail)
    async with client(ctrl) as api:
        result = await api.post("/api/local-models/load", json={"path": selected})
        assert result.status_code == 502 and result.json()["error"]["exit_status"] == 1
    assert not ctrl.local_models.running() and not ctrl.local_models.record_path.exists()
    assert ctrl.pool.loading is None
    monkeypatch.setattr(ctrl.local_models, "_spawn", spawn)
    await ctrl.load_model(original)
    assert ctrl.local_models.started.argv[0] == ctrl.local_models.settings.executable


async def roundtrip(ctrl, original, selected):
    """Same API as Models, two short chats, then reopen the synthetic store."""
    launcher = ctrl.local_models
    rows = []
    async with client(ctrl) as api:
        first = await api.post("/api/local-models/load", json={"path": original})
        assert first.status_code == 200, first.text
        for path, backend in ((selected, "nari"), (original, None)):
            previous = launcher.process
            loaded = await api.post("/api/local-models/load", json={"path": path})
            assert loaded.status_code == 200, loaded.text
            body = loaded.json()
            assert previous.returncode is not None
            assert body["binding"]["ready"] and body["binding"]["model"]["path"] == path
            state = body["local_models"]
            assert state["server"].get("backend") == backend
            assert [m["path"] for m in state["models"] if m["loaded"]] == [path]
            expected = launcher.settings.nari_executable if backend else launcher.settings.executable
            assert Path(launcher.started.argv[0]).resolve() == Path(local_models.shutil.which(
                os.path.expanduser(expected)) or os.path.expanduser(expected)).resolve()
            cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
            stream = events(await api.post(f"/api/conversations/{cid}/messages", json={
                "text": "Say hello in one short sentence.", "binding": launcher.binding_name}))
            assert stream[-1][0] == "completed", stream
            turn = ctrl.store.last_turn(cid)
            [attempt] = ctrl.store.attempts(turn.id)
            assert turn.answer_text.strip() and attempt.model.file == Path(path).name
            assert attempt.runtime == "llama-server" and attempt.model.build and attempt.model.template_sha256
            assert attempt.admitted_input.exactness == "estimate"  # A load does not qualify counting.
            assert attempt.server_prompt_tokens is not None and attempt.server_generated_tokens is not None
            assert attempt.seq == 1
            rows.append({"model": path, "backend": backend, "conversation_id": cid, "turn_id": turn.id,
                         "answer": turn.answer_text, "attempt": dataclasses.asdict(attempt),
                         "argv": launcher.started.argv})
    assert rows[0]["attempt"]["model"]["build"] != rows[1]["attempt"]["model"]["build"]
    db = ctrl.store._conn.execute("pragma database_list").fetchone()[2]
    with ConversationStore.open(db, synthetic=True) as reopened:
        for row in rows:
            assert reopened.last_turn(row["conversation_id"]).answer_text == row["answer"]
            [attempt] = reopened.attempts(row["turn_id"])
            assert dataclasses.asdict(attempt) == row["attempt"]
    return {"store": db, "rows": rows}


async def test_nari_load_chat_and_return(nari, tmp_path, request, monkeypatch):
    """Live: --binding=local, T56_GGUF and T56_NARI_GGUF; optional T56_REPORT JSON path."""
    ctrl, original, selected, _, _ = nari
    name = request.config.getoption("--binding")
    if name:
        monkeypatch.setattr(local_models, "runtime", compat.runtime)
        config = load_config(request.config.getoption("--harness-config"))
        if (not config.local_models or config.local_models.binding != name
                or not config.local_models.nari_executable
                or not all(os.getenv(k) for k in ("T56_GGUF", "T56_NARI_GGUF"))):
            pytest.skip("live Nari switch needs configured nari_executable, T56_GGUF and T56_NARI_GGUF")
        launcher = local_models.LocalModels(config.local_models, config.binding(name), data_dir=tmp_path / "live")
        with ConversationStore.open(tmp_path / "nari-synthetic.db", synthetic=True) as store:
            live = Controller.from_config(config, store, local_models=launcher)
            try:
                report = await roundtrip(live, os.environ["T56_GGUF"], os.environ["T56_NARI_GGUF"])
            finally:
                await live.shutdown()
            assert not launcher.running() and not launcher.record_path.exists()
        report["test_owned_runtime_stopped"] = True
        if os.getenv("T56_REPORT"):
            Path(os.environ["T56_REPORT"]).write_text(json.dumps(report, indent=2) + "\n")
        return
    report = await roundtrip(ctrl, original, selected)
    assert len(report["rows"]) == 2 and ctrl.local_models.started.backend is None
