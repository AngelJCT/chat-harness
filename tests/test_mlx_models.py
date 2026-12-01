"""T47c: select local model folders, switch runtimes and chat using the selected binding."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from chat_harness.config import HarnessConfig, MlxModelsSettings, load_config
from chat_harness.controller import Controller
from chat_harness.local_models import LoadRefused, LocalModels, scan_mlx
from chat_harness.storage.store import ConversationStore
from support import Served, adapter_for, events, fake_llama_server, transport
from test_local_models import binding_for, client
from test_mlx_server import CountingMlx, make_counting_folder, mlx_binding
from test_ui_fixtures import FakeProcess, local_models_for

pytestmark = pytest.mark.anyio


def test_mlx_discovery_checks_directory_contents_roots_shards_and_bytes(tmp_path):
    root = tmp_path / "managed"
    good = make_counting_folder(root / "publisher", "Same-name")
    other = make_counting_folder(root / "other", "Same-name")
    outside = make_counting_folder(tmp_path / "elsewhere")
    (root / "linked-outside").symlink_to(outside, target_is_directory=True)
    bad = make_counting_folder(root, "external-weight")
    (bad / "model.safetensors").unlink()
    (bad / "model.safetensors").symlink_to(outside / "model.safetensors")
    partial = make_counting_folder(root, "incomplete")
    (partial / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {"a": "missing.safetensors"}}))
    assets = make_counting_folder(root, "adapter-only")
    (assets / "model.safetensors").rename(assets / "adapter.safetensors")
    shards = make_counting_folder(root, "missing-unindexed-shard")
    (shards / "model.safetensors").rename(shards / "model-00001-of-00002.safetensors")
    empty = make_counting_folder(root, "empty-template")
    (empty / "chat_template.jinja").write_text("")
    models, issues = scan_mlx([str(root), str(root / "publisher"), str(root / "missing")])
    assert {m.path: m.size_bytes for m in models} == {
        str(p): sum(f.stat().st_size for f in p.iterdir()) for p in (good, other)}
    assert issues == [f"folder not found: {root / 'missing'}"]


@pytest.fixture
async def managed(tmp_path):
    original = make_counting_folder(tmp_path / "models", "Initial-9B")
    selected = make_counting_folder(tmp_path / "models", "Selected-9B")
    local, mlx = binding_for(8081), mlx_binding(original).model_copy(update={
        "connection": mlx_binding(original).connection.model_copy(update={"base_url": "http://127.0.0.1:8082/v1"})})
    gguf_server, mlx_server = Served(), CountingMlx(original)
    gguf_server.up = mlx_server.up = False
    gguf_transport = transport(fake_llama_server(served=gguf_server))
    gguf, _ = local_models_for(tmp_path, local, gguf_server, gguf_transport)
    mlx_transport = transport(mlx_server)
    settings = MlxModelsSettings(binding=mlx.name, executable=gguf.settings.executable,
                                 args=["--host", "127.0.0.1", "--port", "8082"], folders=[str(tmp_path / "models")],
                                 startup_deadline_s=0.25, stop_deadline_s=1)
    children = []

    async def spawn(argv, log_fd):
        assert argv[1] == "--model" and not gguf.running()
        mlx_server.up = True
        mlx_server.started_with = mlx_server.folder = Path(argv[2])
        child = FakeProcess(mlx_server, 5401 + len(children))
        children.append(child)
        return child

    ml = LocalModels(settings, mlx, data_dir=gguf.data_dir, transport=mlx_transport, spawn=spawn)
    config = HarnessConfig(bindings={"local": local, "mlx": mlx}, local_models=gguf.settings, mlx_models=settings)
    with ConversationStore.open(tmp_path / "synthetic.db", synthetic=True) as store:
        ctrl = Controller.from_config(config, store, local_models=gguf, mlx_models=ml,
                                      make=lambda b: adapter_for(b, mlx_transport if b.mlx else gguf_transport))
        try:
            yield ctrl, gguf.models()[0][0].path, str(selected), mlx_server, children
        finally:
            await ctrl.shutdown()


async def test_panel_explains_new_packed_download_and_refuses_to_switch_to_it(managed):
    ctrl, gguf, mlx, _, children = managed
    root = Path(mlx).parent
    async with client(ctrl) as api:
        await ctrl.load_model(gguf)
        initial = (await api.get("/api/local-models")).json()
        active = ctrl.local_models.process
        packed = make_counting_folder(root, "Fixture-Packed")
        (packed / "model.safetensors").rename(packed / "steering.safetensors")
        (packed / "layer_00_packed.npz").write_bytes(b"fixture")
        listed = (await api.get("/api/local-models")).json()
        assert listed["models"] == initial["models"]
        [problem] = listed["problems"]
        assert packed.name in problem and "packed NPZ" in problem and "model*.safetensors" in problem
        assert scan_mlx([str(root), str(packed)])[1] == [problem]
        refused = await api.post("/api/local-models/load", json={"path": str(packed)})
        assert refused.status_code == 409 and active.returncode is None and not children

        # Reopening the panel rescans. Packed auxiliary files do not hide standard model weights.
        (packed / "model.safetensors").write_bytes(b"fixture")
        updated = (await api.get("/api/local-models")).json()
        assert not updated["problems"] and str(packed) in {m["path"] for m in updated["models"]}


async def roundtrip(ctrl, gguf, folder, folder_runtime="mlx"):
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    async with client(ctrl) as api:
        listed = (await api.get("/api/local-models")).json()
        assert {"llama-server", folder_runtime} <= {m["runtime"] for m in listed["models"]}
        for path, runtime in ((gguf, "llama-server"), (folder, folder_runtime), (gguf, "llama-server")):
            response = await api.post("/api/local-models/load", json={"path": path})
            assert response.status_code == 200, response.text
            body = response.json()
            binding = body["binding"]
            assert binding["ready"] and binding["model"]["path"] == path and binding["runtime"] == runtime
            assert [m["path"] for m in body["local_models"]["models"] if m["loaded"]] == [path]
            assert sum(s["server"]["started_by"] == "app" for s in body["local_models"]["servers"]) == 1
            stream = events(await api.post(f"/api/conversations/{cid}/messages",
                                           json={"text": "Reply with one color.", "binding": binding["name"]}))
            assert stream[-1][0] == "completed"
            saved = ctrl.store.last_turn(cid)
            [attempt] = ctrl.store.attempts(saved.id)
            assert saved.answer_text.strip() and attempt.runtime == runtime and attempt.model.file == Path(path).name
            if runtime == folder_runtime:
                assert saved.mlx_folder == path
            if runtime == "lamq":
                assert attempt.admitted_input.exactness == "estimate" and attempt.reported_model == path
                assert attempt.input_tokens and attempt.output_tokens and attempt.server_cached_tokens is not None
    return cid


async def test_load_chat_and_switch_back(managed, tmp_path, request):
    """Opt in with --binding=<managed MLX binding> and T47C_GGUF=<listed absolute path>."""
    ctrl, gguf, mlx, _, children = managed
    name = request.config.getoption("--binding")
    if name:
        config = load_config(request.config.getoption("--harness-config"))
        if not config.mlx_models or config.mlx_models.binding != name or not config.local_models or not os.getenv("T47C_GGUF"):
            pytest.skip("live switch needs a managed MLX binding and T47C_GGUF")
        loaders = {key: LocalModels(settings, config.binding(settings.binding), data_dir=tmp_path / "live")
                   for key, settings in (("local_models", config.local_models), ("mlx_models", config.mlx_models))}
        bindings = {loader.binding_name: loader.binding for loader in loaders.values()}
        ctrl = Controller(ctrl.store, bindings, **loaders)
        try:
            await roundtrip(ctrl, os.environ["T47C_GGUF"], str(Path(config.binding(name).mlx.model_folder).resolve()))
        finally:
            await ctrl.shutdown()
        return
    await roundtrip(ctrl, gguf, mlx)
    assert len(children) == 1 and children[0].returncode is not None
    assert not ctrl.mlx_models.record_path.exists()


async def test_failed_switches_preserve_ownership_and_release_the_pool(managed):
    ctrl, gguf, mlx, server, children = managed
    await ctrl.load_model(gguf)
    old = ctrl.local_models.process
    server.up = True  # independent server, on the prospective target port
    with pytest.raises(LoadRefused, match="did not start"):
        await ctrl.load_model(mlx)
    assert old.returncode is None and not children
    server.up = False
    ctrl.pool.claim_verification("local")
    try:
        async with client(ctrl) as api:
            assert (await api.post("/api/local-models/load", json={"path": mlx})).status_code == 409
    finally:
        ctrl.pool.release_verification()
    assert old.returncode is None
    # A folder that disappeared since the panel listed it cannot displace the running model.
    weight = Path(mlx) / "model.safetensors"
    weight.rename(weight.with_suffix(".away"))
    with pytest.raises(LoadRefused, match="not in the model list"):
        await ctrl.load_model(mlx)
    assert old.returncode is None and not children
    weight.with_suffix(".away").rename(weight)
    server.health_status = 503
    async with client(ctrl) as api:
        response = await api.post("/api/local-models/load", json={"path": mlx})
    assert response.status_code == 502 and "mlx_lm.server" in response.json()["error"]["message"]
    assert ctrl.pool.loading is None and children[0].returncode is not None and not ctrl.mlx_models.record_path.exists()
    await ctrl.load_model(gguf)


async def test_mlx_only_launcher_refuses_healthy_server_reporting_a_different_folder(managed, monkeypatch):
    ctrl, _, mlx, server, children = managed
    launcher = ctrl.mlx_models
    only = Controller(ctrl.store, {launcher.binding_name: launcher.binding}, mlx_models=launcher)
    spawn = launcher._spawn

    async def wrong_folder(argv, fd):
        process = await spawn(argv, fd)
        server.started_with = Path(launcher.binding.mlx.model_folder)
        return process

    monkeypatch.setattr(launcher, "_spawn", wrong_folder)
    async with client(only) as api:
        status = (await api.get("/api/local-models")).json()
        assert [s["runtime"] for s in status["servers"]] == ["mlx"]
        assert all(row["runtime"] == "mlx" for row in status["models"])
        result = await api.post("/api/local-models/load", json={"path": mlx})
    assert result.status_code == 502 and "did not report Selected-9B" in result.json()["error"]["message"]
    assert children[0].returncode is not None and not launcher.record_path.exists()


@pytest.mark.parametrize("flags", [
    ["--model", "unlisted"], ["--draft-model=unlisted"], ["--mod", "unlisted"], ["--host=0.0.0.0"],
    ["--port", "9090"], ["--chat-template-args", "{}"],
])
def test_mlx_launch_configuration_refuses_overrides(flags):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        MlxModelsSettings(binding="mlx", executable="mlx_lm.server", folders=["/fixture"],
                          args=["--host", "127.0.0.1", "--port", "8082", *flags],
                          startup_deadline_s=2, stop_deadline_s=1)
