"""T49 managed packed Inkling, using a synthetic chat store and opt-in local servers."""
import json
import os
from pathlib import Path

import httpx
import pytest

from chat_harness.config import LamqModelsSettings, load_config
from chat_harness.controller import Controller
from chat_harness.domain import Exactness, Message, Role
from chat_harness.local_models import LocalModels, scan_mlx
from chat_harness.providers.lamq import METHOD, LamqServerError
from chat_harness.providers.llama_server import VERIFY_PROBES, VerificationIncomplete
from support import adapter_for, transport
from test_local_models import client
from test_mlx_models import managed, roundtrip
from test_mlx_server import FakeMlx, make_counting_folder, mlx_binding, verifications
from test_ui_fixtures import FakeProcess

pytestmark = pytest.mark.anyio


def make_pack(root, name):
    folder = make_counting_folder(root, name)
    (folder / "model.safetensors").rename(folder / "steering.safetensors")
    (folder / "manifest.json").write_text(json.dumps({"format": "inkling2-packed-v1-sqyfr"}))
    (folder / "config.json").write_text(json.dumps({"text_config": {"num_hidden_layers": 2}}))
    for stem in ("head", "embed", "layer_00", "layer_01"):
        (folder / f"{stem}_meta.json").write_text("{}")
        (folder / f"{stem}_packed.npz").write_bytes(b"fixture")
    (folder / "luts.npz").write_bytes(b"fixture")
    return folder


class FakeLamq(FakeMlx):
    def __init__(self, folder):
        super().__init__(folder)
        self.posts = []
        self.responses = {}
        self.offset = 0
        self.cached = 4

    @staticmethod
    def render(messages):
        return "".join(f"<{m['role']}>{m['content']}\n" for m in messages) + "<assistant>"

    def chunk(self, *args, **kwargs):
        chunk = super().chunk(*args, **kwargs)
        del chunk["system_fingerprint"]  # lamq has no build fingerprint
        return chunk

    async def __call__(self, request):
        if self.up and request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": str(self.started_with), "owned_by": "lamq",
                                                       "context_length": self.capacity}]})
        if self.up and request.method == "POST":
            path, body = request.url.path, json.loads(request.content)
            self.posts.append((path, body))
            if path in self.responses:
                return self.responses[path]
            if path == "/apply-template":
                assert set(body) == {"messages", "add_generation_prompt"} and body["add_generation_prompt"] is True
                return httpx.Response(200, json={"prompt": self.render(body["messages"])})
            if path == "/tokenize":
                assert set(body) == {"content", "add_special"} and body["add_special"] is False
                return httpx.Response(200, json={"tokens": list(body["content"].encode("utf-8"))})
            if path == "/v1/chat/completions":
                assert body["model"] == str(self.started_with)
                total = len(self.render(body["messages"]).encode("utf-8")) + self.offset
                self.usage = {"prompt_tokens": total, "completion_tokens": 2,
                              "prompt_tokens_details": {"cached_tokens": self.cached}}
        return await super().__call__(request)


@pytest.fixture
async def packed(managed):
    original, gguf, standard, _, _ = managed
    root = Path(standard).parent
    first = make_pack(root, "Original-pack")
    selected = make_pack(root, "Selected-pack")
    binding = mlx_binding(first, name="inkling", runtime="lamq")
    fake = FakeLamq(None)
    fake.up = False
    fake.capacity = binding.model.context_limit_tokens
    wire = transport(fake)
    settings = LamqModelsSettings(binding=binding.name, folders=[str(root)],
                                  executable=original.local_models.settings.executable,
                                  args=["--host", "127.0.0.1", "--port", str(httpx.URL(binding.connection.base_url).port)],
                                  startup_deadline_s=0.25, stop_deadline_s=1)

    async def spawn(argv, fd):
        assert argv[1:5] == ["serve", argv[2], "--model-id", argv[2]]
        assert argv[5:7] == ["--context", str(binding.model.context_limit_tokens)]
        assert not original.local_models.running() and not original.mlx_models.running()
        fake.started_with, fake.up = Path(argv[2]), True
        return FakeProcess(fake, 5700)

    launcher = LocalModels(settings, binding, data_dir=original.local_models.data_dir, spawn=spawn, transport=wire)
    ctrl = Controller(original.store, {**original.bindings, binding.name: binding}, local_models=original.local_models,
                      mlx_models=original.mlx_models, lamq_models=launcher,
                      make=lambda b: adapter_for(b, wire) if b.runtime == "lamq" else original.adapter(b.name))
    try:
        yield ctrl, gguf, selected, fake
    finally:
        await ctrl.shutdown()


async def test_gguf_to_inkling_and_back(packed, tmp_path, request):
    ctrl, gguf, folder, _ = packed
    name = request.config.getoption("--binding")
    if name:
        cfg = load_config(request.config.getoption("--harness-config"))
        if not cfg.lamq_models or cfg.lamq_models.binding != name or not cfg.local_models or not os.getenv("T49_GGUF"):
            pytest.skip("live check needs --binding=<managed lamq binding> and T49_GGUF")
        launchers = {key: LocalModels(s, cfg.binding(s.binding), data_dir=tmp_path / "live")
                     for key, s in (("local_models", cfg.local_models), ("mlx_models", cfg.mlx_models),
                                    ("lamq_models", cfg.lamq_models)) if s}
        ctrl = Controller(ctrl.store, {l.binding_name: l.binding for l in launchers.values()}, **launchers)
        gguf, folder = os.environ["T49_GGUF"], cfg.binding(name).mlx.model_folder
    try:
        async with client(ctrl) as api:
            listed = (await api.get("/api/local-models")).json()
            assert not any(str(folder) in p for p in listed["problems"])
        await roundtrip(ctrl, gguf, str(folder), "lamq")
    finally:
        await ctrl.shutdown()
    assert not ctrl.lamq_models.record_path.exists()


async def test_missing_layer_refuses_before_stopping_gguf_and_foreign_port_is_preserved(packed):
    ctrl, gguf, folder, server = packed
    await ctrl.load_model(gguf)
    live = ctrl.local_models.process
    server.up = True
    async with client(ctrl) as api:
        refused = await api.post("/api/local-models/load", json={"path": str(folder)})
        assert refused.status_code == 409 and server.up and live.returncode is None
        server.up = False
        (folder / "layer_01_packed.npz").unlink()
        refused = await api.post("/api/local-models/load", json={"path": str(folder)})
        assert refused.status_code == 409 and live.returncode is None and not server.up


async def test_changed_lamq_identity_or_context_refuses_before_admission(packed):
    ctrl, _, folder, server = packed
    await ctrl.load_model(str(folder))
    conv = ctrl.store.create_conversation().id
    server.started_with = folder.parent / "other" / folder.name
    with pytest.raises(LamqServerError):
        await ctrl.new_turn(conv, "synthetic", "inkling")
    server.started_with = folder
    server.capacity -= 1
    with pytest.raises(LamqServerError):
        await ctrl.new_turn(conv, "synthetic", "inkling")
    assert ctrl.store.last_turn(conv) is None


def test_scan_rejects_unrelated_manifest_and_external_links(tmp_path):
    root = tmp_path / "models"
    (make_pack(root, "other") / "manifest.json").write_text('{"format":"opgraph-packed-1"}')
    folder = make_pack(root, "linked")
    (folder / "luts.npz").unlink()
    target = tmp_path / "outside.npz"
    target.write_bytes(b"fixture")
    (folder / "luts.npz").symlink_to(target)
    (make_pack(root, "unfinished") / "head_packed.npz").write_bytes(b"")
    assert scan_mlx([str(root)], lamq=True)[0] == []


async def test_wrong_capacity_at_start_reaps_packed_child_and_allows_recovery(packed):
    ctrl, gguf, folder, server = packed
    server.capacity -= 1
    async with client(ctrl) as api:
        response = await api.post("/api/local-models/load", json={"path": str(folder)})
        assert response.status_code == 502 and "lamq serve" in response.json()["error"]["message"]
    assert not server.up and not ctrl.lamq_models.record_path.exists() and ctrl.pool.loading is None
    await ctrl.load_model(gguf)


async def test_retry_checks_saved_pack_path_and_deletion_reports_cache(packed):
    from chat_harness.controller import RetryRefused

    ctrl, _, folder, _ = packed
    await ctrl.load_model(str(folder))
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    async with client(ctrl) as api:
        response = await api.post(f"/api/conversations/{cid}/messages", json={"binding": "inkling", "text": "A color?"})
        assert "event: completed" in response.text
    other = make_pack(folder.parent / "other", folder.name)
    await ctrl.load_model(str(other))
    with pytest.raises(RetryRefused, match="original MLX folder"):
        await ctrl.retry_turn(cid, "inkling")
    assert ctrl.store.last_turn(cid).attempts == 1
    deletion = await ctrl.delete_conversation(cid)
    assert not deletion.server_cache_erased and any("lamq" in line for line in deletion.lines)


@pytest.mark.parametrize("extra", [["--model-id", "/other"], ["--context", "1"], ["--drafter", "repo/id"],
                                    ["--host", "0.0.0.0"], ["--prompt-cache", "4"]])
def test_launcher_owns_model_context_and_loopback_flags(extra):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        LamqModelsSettings(binding="inkling", folders=["/fixture"], executable="lamq",
                           args=["--host", "127.0.0.1", "--port", "28082", *extra],
                           startup_deadline_s=1, stop_deadline_s=1)


async def test_native_admission_uses_exact_render_and_no_extra_special_tokens(packed):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    messages = [Message(Role.SYSTEM, "Responde en español."), Message(Role.USER, "¿Azul? 青\n")]
    counted = await ctrl.adapter("inkling").count_input(messages)
    (render_path, render), (token_path, tokenize) = wire.posts
    assert [render_path, token_path] == ["/apply-template", "/tokenize"]
    assert render["messages"] == [{"role": m.role.value, "content": m.content} for m in messages]
    assert tokenize == {"content": wire.render(render["messages"]), "add_special": False}
    assert (counted.method, counted.exactness, counted.value) == (METHOD, Exactness.ESTIMATE,
                                                                 len(tokenize["content"].encode("utf-8")))


async def test_verify_inkling_counts(packed, request):
    """Use --binding=inkling to compare both probes on the already running loopback server."""
    ctrl, _, folder, wire = packed
    name = request.config.getoption("--binding")
    if name:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        if binding.runtime != "lamq":
            pytest.skip("select a running lamq binding")
        ctrl = Controller(ctrl.store, {name: binding})
    else:
        name = "inkling"
        await ctrl.load_model(str(folder))
    assert ctrl.store.synthetic
    async with client(ctrl) as api:
        response = await api.post(f"/api/bindings/{name}/verify-counting")
        assert response.status_code == 200, response.text
        body = response.json()
        result = body["verification"]
        assert result["outcome"] == "exact" and result["runtime"] == "lamq" and result["dispatches"] == 2
        assert len(result["probes"]) == 2
        assert all(p["native"] == p["prompt_n"] + p["cache_n"] > 0 for p in result["probes"])
        assert ctrl.verifications.get(result["id"]).outcome == "exact"
        live = bool(request.config.getoption("--binding"))
        expected = Exactness.ESTIMATE if live else Exactness.EXACT
        assert body["binding"]["input_counting"] == expected
        if not live:
            assert len(wire.posts) == 6
            for i, messages in enumerate(VERIFY_PROBES):
                render, tokenize, chat = wire.posts[3 * i:3 * i + 3]
                assert [render[0], tokenize[0], chat[0]] == ["/apply-template", "/tokenize", "/v1/chat/completions"]
                assert render[1]["messages"] == chat[1]["messages"] == [{"role": m.role.value, "content": m.content}
                                                                        for m in messages]
        cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
        answer = await api.post(f"/api/conversations/{cid}/messages", json={"text": "Reply with the word HARBOR.", "binding": name})
        assert "event: completed" in answer.text
        [attempt] = ctrl.store.attempts(ctrl.store.last_turn(cid).id)
        assert (attempt.admitted_input.method, attempt.admitted_input.exactness) == (METHOD, expected)
        assert attempt.admitted_input.value == attempt.input_tokens.value
        if live:
            print(json.dumps({"verification": result, "synthetic": ctrl.store.synthetic, "attempt": attempt.id,
                              "admitted": attempt.admitted_input.value, "reported": attempt.input_tokens.value,
                              "visible_text": ctrl.store.last_turn(cid).answer_text}, indent=2))
            return
        await ctrl.load_model(str(folder))
        fresh = await ctrl.adapter(name).count_input(VERIFY_PROBES[0])
        assert fresh.method == METHOD and fresh.exactness is Exactness.ESTIMATE


async def test_mismatch_and_later_contradiction_demote_inkling(packed):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    wire.offset = 1
    mismatch = await ctrl.verify_counting("inkling")
    assert mismatch.outcome == "mismatch" and all(p.native + 1 == p.prompt_n + p.cache_n for p in mismatch.probes)
    assert (await ctrl.adapter("inkling").count_input(VERIFY_PROBES[0])).exactness is Exactness.ESTIMATE
    wire.offset = 0
    verified = await ctrl.verify_counting("inkling")
    # Another controller can record a comparison on this same folder without owning its process.
    attached = Controller(ctrl.store, ctrl.bindings, make=lambda b: adapter_for(b, transport(wire)))
    other = await attached.verify_counting("inkling")
    assert other.outcome == "exact" and attached.adapter("inkling").capabilities().input_counting is Exactness.ESTIMATE
    wire.offset = 2
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    async with client(ctrl) as api:
        response = await api.post(f"/api/conversations/{cid}/messages", json={"text": "A color?", "binding": "inkling"})
        assert "event: completed" in response.text
    turn = ctrl.store.last_turn(cid)
    [attempt] = ctrl.store.attempts(turn.id)
    assert attempt.admitted_input.exactness is Exactness.EXACT
    record = ctrl.verifications.get(verified.id)
    assert ctrl.verifications.get(other.id).outcome == "exact"
    assert (record.outcome, record.contradicted_turn_id, record.contradicted_attempt_id) == ("contradicted", turn.id,
                                                                                           attempt.id)
    count = await ctrl.adapter("inkling").count_input(VERIFY_PROBES[0])
    assert count.exactness is Exactness.ESTIMATE and count.method == METHOD


@pytest.mark.parametrize("path,status,payload,method,exactness", [
    ("/apply-template", 404, {}, "utf8_bytes", Exactness.ESTIMATE),
    ("/tokenize", 501, {}, "utf8_bytes", Exactness.ESTIMATE),
    ("/apply-template", 200, {"prompt": None}, None, Exactness.UNAVAILABLE),
    ("/tokenize", 200, {"tokens": [True]}, None, Exactness.UNAVAILABLE),
    ("/tokenize", 200, {"tokens": []}, None, Exactness.UNAVAILABLE),
    ("/tokenize", 503, {}, None, Exactness.UNAVAILABLE),
])
async def test_unsupported_or_invalid_utilities_never_qualify(packed, path, status, payload, method, exactness):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    wire.responses[path] = httpx.Response(status, json=payload)
    adapter = ctrl.adapter("inkling")
    count = await adapter.count_input(VERIFY_PROBES[0])
    assert count.exactness is exactness
    if method:
        assert count.method == method
    with pytest.raises(VerificationIncomplete) as exc:
        await ctrl.verify_counting("inkling")
    assert exc.value.dispatches == 0 and not verifications(ctrl.store)
    assert all(path != "/v1/chat/completions" for path, _ in wire.posts)
    assert ctrl.pool.verifying is None


@pytest.mark.parametrize("cause", ["wrong_model", "invalid_cache", "no_cache"])
async def test_invalid_stream_cannot_qualify_lamq(packed, cause):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    if cause == "wrong_model":
        wire.echo = str(folder.parent / "other")
    else:
        wire.cached = -1 if cause == "no_cache" else 100_000
    with pytest.raises(VerificationIncomplete) as exc:
        await ctrl.verify_counting("inkling")
    assert exc.value.dispatches == 1 and not verifications(ctrl.store) and ctrl.pool.verifying is None


async def test_controller_answer_keeps_its_text_off_lamq_counting_endpoints(packed):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    ctrl.computed = ("arithmetic",)
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    async with client(ctrl) as api:
        answer = await api.post(f"/api/conversations/{cid}/messages",
                                json={"binding": "inkling", "text": "what is 15 + 27"})
        assert "event: completed" in answer.text and ctrl.store.last_turn(cid).answer_text == "15 + 27 = 42"
    assert not wire.posts


async def test_second_probe_tokenizer_failure_records_one_dispatch(packed, monkeypatch):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    adapter = ctrl.adapter("inkling")
    native = adapter._native_count

    async def count(messages):
        if messages == VERIFY_PROBES[1]:
            wire.responses["/tokenize"] = httpx.Response(503)
        return await native(messages)

    monkeypatch.setattr(adapter, "_native_count", count)
    with pytest.raises(VerificationIncomplete) as exc:
        await ctrl.verify_counting("inkling")
    assert exc.value.dispatches == 1 and not verifications(ctrl.store)
    assert sum(path == "/v1/chat/completions" for path, _ in wire.posts) == 1
    assert ctrl.pool.verifying is None


async def test_transient_native_counting_failure_does_not_discard_verification(packed):
    ctrl, _, folder, wire = packed
    await ctrl.load_model(str(folder))
    verified = await ctrl.verify_counting("inkling")
    assert verified.outcome == "exact"
    adapter = ctrl.adapter("inkling")
    assert (await adapter.count_input(VERIFY_PROBES[0])).exactness is Exactness.EXACT

    wire.responses["/tokenize"] = httpx.Response(503, json={})
    unavailable = await adapter.count_input(VERIFY_PROBES[0])
    assert unavailable.exactness is Exactness.UNAVAILABLE
    assert unavailable.value is None

    del wire.responses["/tokenize"]
    recovered = await adapter.count_input(VERIFY_PROBES[0])
    assert recovered.method == METHOD and recovered.exactness is Exactness.EXACT
    cid = ctrl.store.create_conversation(memory_enabled=False, web_mode="off").id
    async with client(ctrl) as api:
        answer = await api.post(f"/api/conversations/{cid}/messages",
                                json={"text": "Reply with one color.", "binding": "inkling"})
        assert "event: completed" in answer.text
    [attempt] = ctrl.store.attempts(ctrl.store.last_turn(cid).id)
    assert attempt.admitted_input.method == METHOD and attempt.admitted_input.exactness is Exactness.EXACT


async def test_lamq_null_model_ignored_and_missing_mlx_raises_config_error():
    from chat_harness.attempt import DiagnosticsBuilder
    from chat_harness.domain import CallRole, ChatRequest, ConfigError, ExecutionBudget
    from chat_harness.providers.lamq import LamqAdapter
    from support import make_binding

    with pytest.raises(ConfigError, match="no \\[mlx\\] section"):
        LamqAdapter(make_binding("no_mlx"))

    folder = Path("/fixture/folder")
    lamq_binding = make_binding(
        "inkling",
        connection={"base_url": "http://127.0.0.1:8082/v1", "connect_timeout_s": 5, "read_timeout_s": 10},
        model={"model_id": str(folder), "context_limit_tokens": 4096, "context_limit_source": "fixture"},
        capabilities={"stream_usage": "supported"},
        mlx={"model_folder": str(folder)},
    )
    adapter = LamqAdapter(lamq_binding, transport=transport(lambda _: httpx.Response(200)))
    diag = DiagnosticsBuilder()
    budget = ExecutionBudget(max_attempts=1, max_output_tokens=64, attempt_deadline_s=1.0)
    adapter._on_chunk(ChatRequest("c", "t", "a", CallRole.ANSWER, "inkling", str(folder), (), budget), {"model": None}, diag)
    assert not diag.extra.get("lamq_identity_conflict")
