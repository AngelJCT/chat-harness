"""An MLX model folder on mlx_lm.server (T47a, DECISIONS D53): attach and identify.

Covered on fixtures shaped by Step 0's record (measurements/2026-11-22-mlx-probe-*.json, mlx-lm 0.32.2): the
configuration rules; the request sent; an answer with keepalive comments, a role on every delta and reasoning
deltas; `prepare` refusing a folder, a server that is down, and a server started with another folder; `refresh`
refusing a stopped server before admission and noticing a folder changed on disk; the identity on turns and
attempts; a changed fingerprint and a `model` echo that is not the path sent; maintenance, Verify counting and
/reset-cache treating the binding as a plain one; the API's view and its 503.

The provider-facing tests at the end also run live with `pytest --binding=<name>` (opt-in) against an [mlx]
binding in --harness-config. Folders, sizes and fingerprints here are synthetic.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from chat_harness import cli
from chat_harness.api import create_app
from chat_harness.config import Binding, load_config, parse_config
from chat_harness.controller import Controller
from chat_harness.domain import AttemptStatus, ConfigError, Exactness, FinishReason, Message, Role
from chat_harness.providers import make_adapter
from chat_harness.providers.mlx_server import MlxServerAdapter, MlxServerError
from chat_harness.storage.store import ConversationStore, ModelOnRecord
from chat_harness.turn import Turn
from support import CountingTransport, adapter_for, drain, events, make_binding, sse, transport

pytestmark = pytest.mark.anyio

PORT = 8765
ROOT = "http://127.0.0.1:8081"
FP = "0.0.0-fixture-macOS-arm64"  # synthetic system_fingerprint
FP2 = "0.0.1-fixture-macOS-arm64"
TEMPLATE = b"{% for m in messages %}<{{ m.role }}>{{ m.content }}{% endfor %}<assistant>"  # synthetic
CACHE_IDS = ["fixture-org/Some-Repo-In-The-Cache", "fixture-org/Another-Repo"]


def make_folder(parent: Path, name: str = "Fixture-9B-MLX-8bit", *, template: bytes | None = TEMPLATE,
                tokenizer_config: dict | None = None) -> Path:
    folder = parent / name
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}")
    (folder / "tokenizer.json").write_text("{}")
    if template is not None:
        (folder / "chat_template.jinja").write_bytes(template)
    if tokenizer_config is not None:
        (folder / "tokenizer_config.json").write_text(json.dumps(tokenizer_config))
    (folder / "model.safetensors").write_bytes(b"synthetic weights")
    for i, path in enumerate(sorted(folder.iterdir())):
        os.utime(path, (1_700_000_000 + i, 1_700_000_000 + i))
    return folder


def mlx_binding(folder: Path | str, name: str = "mlx", **mlx) -> Binding:
    # Fixture limits: synthetic configuration, not measurements of any model.
    return make_binding(name, connection={"base_url": f"{ROOT}/v1"}, capabilities={"stream_usage": "supported"},
                        mlx={"model_folder": str(folder), **mlx})


class FakeMlx:
    """mlx_lm.server as Step 0 recorded it: /health, /v1/models with the cache's repositories and the folder it
    was started with (resolved), and a stream with keepalive comments, `role` on every delta, reasoning in
    `reasoning`, `model` echoing the path sent, one `system_fingerprint`, usage last, then [DONE]."""

    def __init__(self, started_with: Path | None) -> None:
        self.started_with = started_with
        self.up = True
        self.health_status = 200
        self.fingerprint = FP
        self.echo: str | None = None  # the `model` answers name; None: the path sent
        self.usage = {"prompt_tokens": 26, "completion_tokens": 9, "total_tokens": 35,
                      "prompt_tokens_details": {"cached_tokens": 4}}

    def chunk(self, model: str, delta: dict | None, finish: str | None = None, usage: dict | None = None) -> dict:
        body = {"id": "chatcmpl-fixture", "system_fingerprint": self.fingerprint, "object": "chat.completion.chunk",
                "model": self.echo or model, "created": 1_700_000_000,
                "choices": [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if usage is not None:
            body["usage"] = usage
        return body

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if not self.up:
            raise httpx.ConnectError("fixture: nothing listening", request=request)
        path = request.url.path
        if path == "/health":
            return httpx.Response(self.health_status, json={"status": "ok"})
        if path == "/v1/models":
            ids = CACHE_IDS + ([] if self.started_with is None else [str(self.started_with.resolve())])
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": i, "object": "model", "created": 1_700_000_000} for i in ids]})
        if path == "/v1/chat/completions":
            body = json.loads(request.content)
            model = body["model"]
            usage = self.usage if (body.get("stream_options") or {}).get("include_usage") else None
            role = {"role": "assistant"}
            parts = [": keepalive 1/2\n\n", ": keepalive 2/2\n\n",
                     self.chunk(model, {**role, "reasoning": "The user wants a color. "}),
                     self.chunk(model, {**role, "reasoning": "Pick one.\n"}),
                     self.chunk(model, {**role, "content": "\n\nBlue"}),
                     self.chunk(model, {**role, "content": "."}),
                     # UNVERIFIED: whether usage shares the finishing chunk; the record says only that it came in
                     # the last chunk. The parser reads it either way.
                     self.chunk(model, {**role, "content": ""}, finish="stop", usage=usage),
                     "[DONE]"]
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse(*parts))
        return httpx.Response(404, json={"error": "fixture: not found"})


@pytest.fixture
def store(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as s:
        yield s


def setup(tmp_path, **mlx):
    folder = make_folder(tmp_path / "models")
    fake = FakeMlx(folder)
    return folder, fake, transport(fake), mlx_binding(folder, **mlx)


async def answer(controller: Controller, conversation_id: str, text: str = "Name a color."):
    turn = await controller.new_turn(conversation_id, text, "mlx")
    try:
        await drain(turn.dispatch())
    finally:
        controller.release(turn)
    return turn


def mlx_warnings(turn: Turn) -> list[str]:
    [result] = turn.results()
    return [w for w in result.diagnostics.warnings if w.startswith("MLX answer identity:")]


# --- configuration -------------------------------------------------------------------------------


@pytest.mark.parametrize("sections, error", [
    ({"connection": {"base_url": "http://192.168.1.20:8081/v1"}}, "is not a loopback address"),
    ({"connection": {"base_url": "https://mlx.example.com/v1"}}, "is not a loopback address"),
    ({"llama_server": {"base_url": "http://127.0.0.1:8081"}}, "not both: remove one of the two sections"),
    ({"model": {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}},
     "remove model.detect = true"),
    ({"model": {"context_limit_tokens": None, "context_limit_source": None}}, "needs model.context_limit_tokens"),
    ({"capabilities": {"stream_usage": "unverified"}}, 'needs capabilities.stream_usage = "supported"'),
    ({"capabilities": {"stream_usage": "unsupported"}}, 'needs capabilities.stream_usage = "supported"'),
    ({"mlx": {"model_folder": "models/Fixture-MLX"}}, "is not an absolute path"),
    ({"mlx": {"model_folder": "/m/F", "chat_template_args": {"nested": {"x": 1}}}}, "chat_template_args"),
])
def test_an_mlx_binding_is_refused_with_what_to_change(sections, error):
    base = {"connection": {"base_url": f"{ROOT}/v1"}, "capabilities": {"stream_usage": "supported"},
            "mlx": {"model_folder": "/fixture/mlx/F"}}
    for section, values in sections.items():
        base[section] = {**base.get(section, {}), **values}
    with pytest.raises(Exception, match=error):
        make_binding("mlx", **base)


def test_an_accepted_binding_keeps_the_folder_as_written_and_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    config = parse_config({"bindings": {"mlx": {
        "connection": {"base_url": "http://localhost:8081/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
        "model": {"model_id": "fixture-mlx", "context_limit_tokens": 8192, "context_limit_source": "fixture"},
        "capabilities": {"stream_usage": "supported"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 64, "attempt_deadline_s": 5,
                      "working_limit_tokens": 4096, "safety_margin_tokens": 32},
        "mlx": {"model_folder": "~/models/link/../Fixture-MLX/", "chat_template_args": {"enable_thinking": False}},
    }}})
    binding = config.binding("mlx")
    assert binding.mlx.model_folder == str(tmp_path / "home" / "models" / "Fixture-MLX")  # normalised, no slash
    assert binding.mlx.chat_template_args == {"enable_thinking": False}
    assert isinstance(make_adapter(binding, environ={}), MlxServerAdapter)
    binding.check_limits()  # an ordinary pinned binding: its limits are checked from config
    # the IPv6 loopback is local too
    make_binding("v6", connection={"base_url": "http://[::1]:8081/v1"}, capabilities={"stream_usage": "supported"},
                 mlx={"model_folder": "/fixture/F"})


def test_a_linked_folder_is_not_resolved_in_config(tmp_path):
    real = make_folder(tmp_path / "real")
    link = tmp_path / "link"
    link.symlink_to(real)
    assert mlx_binding(link).mlx.model_folder == str(link)


# --- the request and the answer -----------------------------------------------------------------------


async def test_the_request_names_the_folder_and_sends_template_arguments_only_when_set(tmp_path):
    folder, fake, t, binding = setup(tmp_path)
    for b in (binding, mlx_binding(folder, name="args", chat_template_args={"enable_thinking": False})):
        adapter = adapter_for(b, t)
        await adapter.prepare()
        await drain(Turn(adapter, [Message(Role.USER, "Name a color.")], conversation_id="c").dispatch())
    plain, with_args = t.bodies
    assert plain["model"] == with_args["model"] == str(folder)
    assert "chat_template_kwargs" not in plain
    assert with_args["chat_template_kwargs"] == {"enable_thinking": False}
    assert plain["stream_options"] == {"include_usage": True}
    assert set(plain) == {"model", "messages", "stream", "max_tokens", "stream_options"}  # as the plain adapter's


async def test_an_answer_with_keepalives_roles_and_reasoning_is_read(tmp_path):
    _, _, t, binding = setup(tmp_path)
    adapter = adapter_for(binding, t)
    await adapter.prepare()
    stream = Turn(adapter, [Message(Role.USER, "Name a color.")], conversation_id="c").dispatch()
    await drain(stream)
    result = stream.result

    assert result.status is AttemptStatus.COMPLETED and result.finish_reason is FinishReason.STOP
    assert result.text == "\n\nBlue."
    assert result.diagnostics.reasoning_chars == len("The user wants a color. Pick one.\n")
    usage = result.usage
    assert (usage.input_tokens.value, usage.output_tokens.value, usage.cached_input_tokens.value) == (26, 9, 4)
    assert usage.input_tokens.method == "provider_reported"
    assert not result.diagnostics.warnings  # nothing differed from the identity
    assert adapter.capabilities().input_counting is Exactness.ESTIMATE


# --- prepare ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("remove, missing", [
    ("config.json", "config.json"),
    ("tokenizer.json", "tokenizer.json"),
    ("chat_template.jinja", "a chat template (chat_template.jinja, or a chat_template string in "
                            "tokenizer_config.json)"),
])
async def test_prepare_refuses_a_folder_without_what_the_server_needs(tmp_path, remove, missing):
    folder, fake, t, binding = setup(tmp_path)
    (folder / remove).unlink()
    with pytest.raises(MlxServerError, match=re.escape(f"{folder} cannot be used: it lacks {missing}")):
        await adapter_for(binding, t).prepare()
    assert t.requests == []  # the folder is read before the server is asked


async def test_prepare_refuses_a_missing_folder_and_takes_a_template_from_tokenizer_config(tmp_path):
    t = transport(FakeMlx(None))
    with pytest.raises(MlxServerError, match="does not exist or is not a folder"):
        await adapter_for(mlx_binding(tmp_path / "nowhere"), t).prepare()

    folder = make_folder(tmp_path / "m", template=None, tokenizer_config={"chat_template": "{{ messages }}"})
    adapter = adapter_for(mlx_binding(folder), transport(FakeMlx(folder)))
    await adapter.prepare()
    assert adapter.identity.template_sha256 == hashlib.sha256(b"{{ messages }}").hexdigest()

    bare = make_folder(tmp_path / "n", template=None, tokenizer_config={"model_max_length": 1})
    with pytest.raises(MlxServerError, match="it lacks a chat template"):
        await adapter_for(mlx_binding(bare), transport(FakeMlx(bare))).prepare()


@pytest.mark.parametrize("down", ["unreachable", "status"])
async def test_prepare_refuses_a_server_that_is_down_and_says_how_to_start_it(tmp_path, down):
    folder, fake, t, binding = setup(tmp_path)
    if down == "unreachable":
        fake.up = False
    else:
        fake.health_status = 500  # any status but 200 and 503
    with pytest.raises(MlxServerError) as caught:
        await adapter_for(binding, t).prepare()
    message = str(caught.value)
    assert message.startswith(f"cannot use the MLX server at {ROOT}: /health")
    assert ("could not connect" if down == "unreachable" else "HTTP 500") in message
    assert f"Start it first: mlx_lm.server --model {folder} --host 127.0.0.1 --port 8081 (DECISIONS D53)" in message


async def test_prepare_refuses_a_server_started_with_another_folder_naming_that_folder_only(tmp_path):
    folder = make_folder(tmp_path / "models")
    other = make_folder(tmp_path / "models", "Other-27B-MLX")
    t = transport(FakeMlx(other))
    with pytest.raises(MlxServerError) as caught:
        await adapter_for(mlx_binding(folder), t).prepare()
    message = str(caught.value)
    assert f"was not started with the model folder {folder}" in message
    assert f"it lists {other.resolve()}" in message and f"--model {folder}" in message
    assert not any(repo in message for repo in CACHE_IDS)

    with pytest.raises(MlxServerError, match="it lists no model folder"):
        await adapter_for(mlx_binding(folder), transport(FakeMlx(None))).prepare()
    assert [b for b in t.bodies] == []  # nothing was generated


async def test_prepare_refuses_an_unreadable_model_listing(tmp_path):
    folder = make_folder(tmp_path / "models")

    def broken(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=b"not json")

    with pytest.raises(MlxServerError, match="/v1/models did not return a list of models"):
        await adapter_for(mlx_binding(folder), transport(broken)).prepare()


async def test_prepare_notes_the_server_the_folder_the_capacity_source_and_estimates(tmp_path):
    folder, fake, t, _ = setup(tmp_path)
    adapter = adapter_for(mlx_binding(folder, chat_template_args={"enable_thinking": False}), t)
    notes = await adapter.prepare()
    assert notes[:2] == [
        f"MLX server: {ROOT} · model folder {folder.name}",
        "capacity 8192 tokens, from config: fixture; the server reports none",
    ]
    assert notes[2].startswith("warning: own counting unavailable (tokenizer.json cannot be loaded")
    assert notes[3] == "template arguments sent with every request: enable_thinking=false"
    identity = adapter.identity
    files = [p for p in folder.iterdir()]
    assert (identity.model_path, identity.request_model, identity.capacity) == (str(folder), str(folder), 8192)
    assert identity.file_size == sum(p.stat().st_size for p in files)
    assert identity.file_mtime == "2023-11-14T22:13:23+00:00"  # the latest of the fixture's set times
    assert identity.template_sha256 == hashlib.sha256(TEMPLATE).hexdigest()
    assert (identity.build, identity.slots, identity.file_name) == (None, None, folder.name)
    assert t.requests == [("GET", "/health"), ("GET", "/v1/models")]


async def test_the_identity_counts_regular_files_only_and_follows_a_linked_file(tmp_path):
    folder, fake, t, binding = setup(tmp_path)
    before = adapter_for(binding, t)
    await before.prepare()
    outside = tmp_path / "blobs"
    outside.mkdir()
    (outside / "weights").write_bytes(b"x" * 1000)
    (folder / "linked.safetensors").symlink_to(outside / "weights")  # as in a Hugging Face snapshot
    (folder / "linked-dir").symlink_to(outside, target_is_directory=True)  # not walked: no double count
    os.mkfifo(folder / "pipe")  # not a regular file: neither its size nor its time counts
    os.utime(folder / "pipe", (1_900_000_000, 1_900_000_000))
    os.utime(outside / "weights", (1_700_000_100, 1_700_000_100))
    os.utime(folder / "linked.safetensors", (1_700_000_100, 1_700_000_100), follow_symlinks=False)
    after = adapter_for(binding, t)
    await after.prepare()
    assert after.identity.file_size == before.identity.file_size + 1000
    assert after.identity.file_mtime == "2023-11-14T22:15:00+00:00"


# --- through the controller and a real store -----------------------------------------------------------


async def test_turns_and_attempts_record_the_folder_and_the_fingerprint_once_reported(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id

    first = await answer(controller, conversation)
    second = await answer(controller, conversation, "Name another one.")

    sha = hashlib.sha256(TEMPLATE).hexdigest()
    records = [store.get_turn(x.turn_id) for x in (first, second)]
    assert [r.model for r in records] == [ModelOnRecord(folder.name, None, sha), ModelOnRecord(folder.name, FP, sha)]
    attempts = [a for r in records for a in store.attempts(r.id)]
    assert [a.model for a in attempts] == [ModelOnRecord(folder.name, None, sha), ModelOnRecord(folder.name, FP, sha)]
    with contextlib.closing(store._conn.execute(
            "SELECT model_file, model_build, model_template_sha256 FROM attempts ORDER BY rowid")) as rows:
        assert [tuple(r) for r in rows] == [(folder.name, None, sha), (folder.name, FP, sha)]
    assert [(a.input_tokens.value, a.output_tokens.value) for a in attempts] == [(26, 9), (26, 9)]
    assert [r.notices for r in records] == [(), ()]
    # Before each turn, confirm that the healthy server still serves the configured folder.
    second_chat = [i for i, r in enumerate(t.requests) if r[1].endswith("/chat/completions")][1]
    assert t.requests[second_chat - 2:second_chat] == [("GET", "/health"), ("GET", "/v1/models")]
    assert t.requests.count(("GET", "/v1/models")) == 2
    # maintenance, Verify counting and the retry check see a plain binding
    assert controller.identity("mlx") is None


def server_columns(store) -> list[tuple]:
    with contextlib.closing(store._conn.execute(
            "SELECT server_prompt_tokens, server_cached_tokens, server_generated_tokens FROM attempts "
            "ORDER BY rowid")) as rows:
        return [tuple(r) for r in rows]


async def test_reused_tokens_the_server_reports_are_stored_and_nothing_is_derived(tmp_path, store):
    from chat_harness.labels import server_label

    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    fake.usage = {"prompt_tokens": 46, "completion_tokens": 9, "total_tokens": 55,
                  "prompt_tokens_details": {"cached_tokens": 25}}
    first = await answer(controller, conversation)
    fake.usage = {"prompt_tokens": 46, "completion_tokens": 9, "total_tokens": 55}  # no prompt_tokens_details
    second = await answer(controller, conversation, "Name another one.")
    fake.usage = {"prompt_tokens": 46, "completion_tokens": 9, "total_tokens": 55,
                  "prompt_tokens_details": {"cached_tokens": True}}  # not a count
    third = await answer(controller, conversation, "And one more.")

    assert server_columns(store) == [(None, 25, None), (None, None, None), (None, None, None)]
    assert [(a.server_prompt_tokens, a.server_cached_tokens) for x in (first, second)
            for a in store.attempts(x.turn_id)] == [(None, 25), (None, None)]
    [result] = first.results()
    assert server_label(result) == " · server: unknown new + 25 cached prompt tokens"
    assert [server_label(x.results()[0]) for x in (second, third)] == ["", ""]
    assert result.usage.input_tokens.value == 46  # the reported input total is still the whole input


async def test_a_plain_binding_with_the_same_usage_stores_no_reused_tokens(tmp_path, store):
    fake = FakeMlx(None)
    fake.usage = {"prompt_tokens": 46, "completion_tokens": 9, "total_tokens": 55,
                  "prompt_tokens_details": {"cached_tokens": 25}}
    t = transport(fake)
    hosted = make_binding("hosted", capabilities={"stream_usage": "supported"})
    controller = Controller(store, {"hosted": hosted}, make=lambda b: adapter_for(b, t))
    turn = await controller.new_turn(store.create_conversation().id, "Name a color.", "hosted")
    try:
        await drain(turn.dispatch())
    finally:
        controller.release(turn)
    [result] = turn.results()
    assert result.usage.cached_input_tokens.value == 25  # read into usage, as before
    assert server_columns(store) == [(None, None, None)]


async def test_a_stopped_server_is_refused_before_admission(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    await answer(controller, conversation)

    fake.up = False
    with pytest.raises(MlxServerError, match=f"Start it first: mlx_lm.server --model {folder}"):
        await controller.new_turn(conversation, "Name another one.", "mlx")
    assert [r.user_text for r in store.turns(conversation)] == ["Name a color."]
    assert [len(store.attempts(r.id)) for r in store.turns(conversation)] == [1]
    assert t.count == 1

    fake.up = True
    await answer(controller, conversation, "Name another one.")  # nothing left claimed
    assert t.count == 2


async def test_a_folder_changed_on_disk_is_noticed_with_the_next_answer(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    await answer(controller, conversation)

    (folder / "chat_template.jinja").write_bytes(TEMPLATE + b"\n")
    os.utime(folder / "chat_template.jinja", (1_800_000_000, 1_800_000_000))
    second = await answer(controller, conversation, "Name another one.")
    third = await answer(controller, conversation, "And one more.")

    [notice] = second.notices
    assert notice.startswith(f"the model folder {folder.name} changed on disk: size ")
    assert "latest modification 2023-11-14T22:13:23+00:00 -> 2027-01-15T08:00:00+00:00" in notice
    assert "chat template changed" in notice
    assert third.notices == []
    record = store.get_turn(second.turn_id)
    assert record.notices == (notice,)
    assert record.model.template_sha256 == hashlib.sha256(TEMPLATE + b"\n").hexdigest()
    assert record.model.build == FP  # kept across the folder change


async def test_a_changed_fingerprint_warns_once_and_is_noticed_with_the_next_answer(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    first = await answer(controller, conversation)
    fake.fingerprint = FP2
    second = await answer(controller, conversation, "Name another one.")
    third = await answer(controller, conversation, "And one more.")

    assert mlx_warnings(first) == [] and mlx_warnings(third) == []
    assert mlx_warnings(second) == [f"MLX answer identity: expected system_fingerprint {FP}, got {FP2}"]
    assert (second.notices, third.notices) == ([], [f"the MLX server now reports {FP2} (was {FP})"])
    builds = [a.model.build for x in (first, second, third) for a in store.attempts(x.turn_id)]
    assert builds == [None, FP, FP2]
    assert store.get_turn(third.turn_id).notices == (f"the MLX server now reports {FP2} (was {FP})",)
    stored = [a for a in store.attempts(second.turn_id)]
    assert stored[0].reported_model == str(folder)


async def test_a_model_echo_that_is_not_the_path_sent_warns_once_and_is_noticed(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    fake.echo = "/fixture/elsewhere/Other-MLX"
    first = await answer(controller, conversation)
    fake.echo = None
    second = await answer(controller, conversation, "Name another one.")

    assert mlx_warnings(first) == [f"MLX answer identity: expected model {folder}, got /fixture/elsewhere/Other-MLX"]
    assert mlx_warnings(second) == []
    assert second.notices == [
        f"the MLX server answered as /fixture/elsewhere/Other-MLX, not the folder sent ({folder})"]
    assert [a.model.build for x in (first, second) for a in store.attempts(x.turn_id)] == [None, FP]


async def test_verify_counting_reset_cache_and_maintenance_treat_it_as_a_plain_binding(tmp_path, store):
    from chat_harness.config import MaintenanceSettings

    folder, fake, t, binding = setup(tmp_path)
    maintenance = MaintenanceSettings(binding="mlx", max_input_tokens=1024, max_output_tokens=64,
                                      attempt_deadline_s=5, max_attempts_per_note=2, max_notes_per_job=10, poll_s=0.02)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t), maintenance=maintenance)
    await answer(controller, store.create_conversation().id)

    with pytest.raises(MlxServerError, match="own counting is unavailable for this folder .* nothing to verify"):
        await controller.verify_counting("mlx")  # T47b: allowed for MLX; this folder cannot count
    assert verifications(store) == []
    with pytest.raises(ConfigError, match="/reset-cache needs a llama-server binding"):
        await controller.reset_cache("mlx")
    assert controller.identity("mlx") is None and controller.detecting("mlx") is None
    assert controller.maintenance._identity() is None  # what maintenance compares between calls
    assert t.count == 1
    await controller.shutdown()


def test_the_cli_shows_the_prepare_notes_and_refuses_a_turn_while_the_server_is_down(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    adapter = adapter_for(binding, t)
    lines = iter(["first", "/down", "second", "/up", "third"])

    def read_line(prompt):
        line = next(lines, None)
        if line in ("/down", "/up"):
            fake.up = line == "/up"
            return ""
        return line

    out: list[str] = []
    conversation = store.create_conversation().id
    code = cli.run_chat(adapter, store, conversation, read_line=read_line, write=out.append, handle_sigint=False)
    text = "".join(out)

    assert code == 0
    assert f"MLX server: {ROOT} · model folder {folder.name}" in text
    assert "this session counts with utf8_bytes estimates" in text
    assert "read from llama-server" not in text
    assert f"[not sent: cannot use the MLX server at {ROOT}" in text
    assert [x.user_text for x in store.turns(conversation)] == ["first", "third"]


# --- the API ------------------------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def serving(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    llama = {"connection": {"base_url": "http://127.0.0.1:8080/v1"},
             "llama_server": {"base_url": "http://127.0.0.1:8080"}}
    bindings = {"mlx": binding, "local": make_binding("local", **llama), "hosted": make_binding("hosted")}
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        yield c, controller, fake, folder
    await controller.shutdown()


# The keys every binding entry had before T47a.
KEYS = {"name", "model_id", "ready", "problem", "destination", "input_counting", "context", "notes", "detects",
        "model", "counting_basis", "endpoint"}
CONTEXT_KEYS = {"capacity", "working", "soft", "margin", "output_reserve", "input_allowance"}


async def test_the_api_names_the_folder_runtime_capacity_source_and_counting_basis(tmp_path, store):
    async with serving(tmp_path, store) as (client, controller, fake, folder):
        listed = {b["name"]: b for b in (await client.get("/api/bindings")).json()["bindings"]}
        mlx = listed["mlx"]
        assert (mlx["ready"], mlx["runtime"], mlx["detects"], mlx["problem"]) == (True, "mlx", False, None)
        assert (mlx["model"]["file"], mlx["model"]["path"], mlx["model"]["build"]) == (folder.name, str(folder), None)
        assert mlx["input_counting"] == "estimate"
        assert mlx["counting_basis"].startswith("byte estimate (utf8_bytes): ")
        assert (mlx["context"]["capacity"], mlx["context"]["capacity_source"]) == (8192, "config: fixture")
        assert set(mlx) == KEYS | {"runtime"} and set(mlx["context"]) == CONTEXT_KEYS | {"capacity_source"}
        assert (listed["local"]["runtime"], listed["hosted"]["runtime"]) == ("llama-server", None)
        for name in ("local", "hosted"):
            assert set(listed[name]) == KEYS | {"runtime"} and set(listed[name]["context"]) == CONTEXT_KEYS

        conversation = (await client.post("/api/conversations", json={})).json()["id"]
        sent = events(await client.post(f"/api/conversations/{conversation}/messages",
                                        json={"text": "Name a color.", "binding": "mlx"}))
        assert sent[0][1]["model"]["file"] == folder.name
        diagnostics = (await client.get(f"/api/turns/{sent[0][1]['turn_id']}/diagnostics")).json()
        assert diagnostics["attempts"][0]["model"] == {"file": folder.name, "build": None,
                                                       "template_sha256": hashlib.sha256(TEMPLATE).hexdigest()}
        [mlx] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "mlx"]
        assert mlx["model"]["build"] == FP

        fake.up = False
        [mlx] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "mlx"]
        assert mlx["ready"] is False and mlx["problem"].startswith(f"cannot use the MLX server at {ROOT}")
        assert "Start it first" in mlx["problem"] and mlx["runtime"] == "mlx"
        refused = await client.post(f"/api/conversations/{conversation}/messages",
                                    json={"text": "Name another one.", "binding": "mlx"})
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "runtime_unavailable")
        assert "Start it first" in refused.json()["error"]["message"]
        assert len(store.turns(conversation)) == 1


async def test_the_api_labels_server_counters_by_the_runtime_that_reported_them(tmp_path, store):
    from support import fake_llama_server

    folder, fake, _, binding = setup(tmp_path)
    fake.usage = {"prompt_tokens": 46, "completion_tokens": 9, "total_tokens": 55,
                  "prompt_tokens_details": {"cached_tokens": 25}}
    llama = fake_llama_server()

    async def route(request):  # the MLX server on :8081, llama-server on :8080
        return await (fake(request) if request.url.port == 8081 else llama(request))

    t = transport(route)
    local = make_binding("local", connection={"base_url": "http://127.0.0.1:8080/v1"},
                         llama_server={"base_url": "http://127.0.0.1:8080"})
    controller = Controller(store, {"mlx": binding, "local": local}, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        conversation = (await c.post("/api/conversations", json={})).json()["id"]
        servers = {}
        for name in ("mlx", "local"):
            sent = events(await c.post(f"/api/conversations/{conversation}/messages",
                                       json={"text": "Name a color.", "binding": name}))
            diagnostics = (await c.get(f"/api/turns/{sent[0][1]['turn_id']}/diagnostics")).json()
            servers[name] = diagnostics["attempts"][0]["server"]
    await controller.shutdown()

    assert servers["mlx"] == {"prompt": None, "cached": 25, "generated": None,
                              "label": "as the MLX server reported them"}
    assert servers["local"] is not None and servers["local"]["label"] == "as llama-server reported them"

    [mlx_turn] = [x for x in store.turns(conversation) if x.binding_name == "mlx"]
    for bindings in ({"local": local}, {"mlx": local.model_copy(update={"name": "mlx"})}):
        later = Controller(store, bindings, make=lambda b: adapter_for(b, t))
        app = create_app(later, port=PORT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
            diagnostics = (await c.get(f"/api/turns/{mlx_turn.id}/diagnostics")).json()
        await later.shutdown()
        assert diagnostics["attempts"][0]["server"]["label"] == "as the MLX server reported them"


async def test_the_api_reports_an_mlx_binding_that_was_never_ready(tmp_path, store):
    async with serving(tmp_path, store) as (client, controller, fake, folder):
        fake.started_with = None
        [mlx] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "mlx"]
        assert (mlx["ready"], mlx["model"], mlx["runtime"]) == (False, None, "mlx")
        assert "was not started with the model folder" in mlx["problem"]


# --- provider-facing: fixture by default, live with --binding=<name> on an [mlx] binding ----------------


@pytest.fixture
async def mlx_provider(request: pytest.FixtureRequest, tmp_path):
    name = request.config.getoption("--binding")
    if name is None:
        folder, fake, t, binding = setup(tmp_path)
        yield make_adapter(binding, transport=t, environ={}), t, False
        return
    binding = load_config(request.config.getoption("--harness-config")).binding(name)
    if binding.mlx is None:
        pytest.skip(f"binding {name!r} has no [mlx] section")
    inner = httpx.AsyncHTTPTransport(retries=0)
    t = CountingTransport(inner)
    try:
        yield make_adapter(binding, transport=t), t, True
    finally:
        await inner.aclose()


async def test_the_server_answers_for_the_folder_with_usage_and_a_fingerprint(mlx_provider):
    adapter, t, live = mlx_provider
    notes = await adapter.prepare()
    assert notes[0].startswith("MLX server: ") and adapter.identity.template_sha256

    stream = Turn(adapter, [Message(Role.SYSTEM, "You answer in one short sentence."),
                            Message(Role.USER, "Name a color.")], conversation_id="conv_mlx_compat").dispatch()
    await drain(stream)
    result = stream.result
    assert result.status is AttemptStatus.COMPLETED, result.error
    assert t.count == 1 and t.bodies[0]["model"] == adapter.folder
    assert result.usage is not None and result.usage.input_tokens is not None, "the stream reported no usage"
    assert result.usage.cached_input_tokens is not None, "the stream reported no reused tokens"
    assert result.diagnostics.reported_model == adapter.folder
    assert adapter.identity.build is not None, "the answer reported no system_fingerprint"
    assert not [w for w in result.diagnostics.warnings if w.startswith("MLX answer identity:")]
    assert await adapter.refresh() is None  # nothing changed between two reads


# === T47b: counts from the folder's own tokenizer, and Verify counting ===================================

import sqlite3  # noqa: E402

import jinja2  # noqa: E402
import jinja2.ext  # noqa: E402
from jinja2.sandbox import ImmutableSandboxedEnvironment  # noqa: E402
from tokenizers import Tokenizer, models, pre_tokenizers  # noqa: E402

from chat_harness.context import ContextRefused  # noqa: E402
from chat_harness.providers.llama_server import VERIFY_PROBES, VerificationIncomplete  # noqa: E402
from chat_harness.providers.mlx_server import VERSION_UNKNOWN  # noqa: E402

# Synthetic: a ChatML-like template that reads the roles, a special token, add_generation_prompt and
# enable_thinking, and refuses a marker word with raise_exception.
COUNTING_TEMPLATE = (
    "{{ bos_token }}"
    "{% for m in messages %}"
    "{% if 'FORBIDDEN' in m.content %}{{ raise_exception('the fixture template refuses FORBIDDEN') }}{% endif %}"
    "<|im_start|>{{ m.role }}\n{{ m.content }}<|im_end|>\n"
    "{% endfor %}"
    "{% if add_generation_prompt %}<|im_start|>assistant\n"
    "{% if enable_thinking is defined and enable_thinking is false %}<think>\n\n</think>\n\n{% endif %}"
    "{% endif %}"
)
SPECIAL = ["<s>", "<|im_start|>", "<|im_end|>", "<think>", "</think>"]
WORDS = ["[UNK]", "system", "user", "assistant", "You", "answer", "in", "one", "short", "sentence", ".", "Name",
         "a", "color", "Blue", "another", "counting", "probe"]


def write_tokenizer(path: Path, special: list[str] = SPECIAL) -> None:
    """A small WordLevel tokenizer, made with the tokenizers library itself; unknown words count as [UNK]."""
    vocab = {w: i for i, w in enumerate(WORDS)}
    tokenizer = Tokenizer(models.WordLevel(vocab=vocab, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.add_special_tokens(special)
    tokenizer.save(str(path))


def make_counting_folder(parent: Path, name: str = "Fixture-Count-MLX", *, template: str = COUNTING_TEMPLATE,
                         tokenizer: bool = True) -> Path:
    folder = parent / name
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"model_type": "fixture"}))
    if tokenizer:
        write_tokenizer(folder / "tokenizer.json")
    else:
        (folder / "tokenizer.json").write_text("{\"not\": \"a tokenizer\"}")
    (folder / "tokenizer_config.json").write_text(json.dumps({"bos_token": "<s>",
                                                              "eos_token": {"content": "<|im_end|>"}}))
    (folder / "chat_template.jinja").write_text(template)
    (folder / "model.safetensors").write_bytes(b"synthetic weights")
    return folder


def server_count(folder: Path, body: dict) -> int:
    """How the fake server counts a request's input, independently of the adapter: plain jinja2 as in the
    Step 0 check, enable_thinking on unless the request's chat_template_kwargs say otherwise (the vocabulary
    has <think>), and the folder's tokenizer without added special tokens."""
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=[jinja2.ext.loopcontrols])

    def refuse(message):
        raise jinja2.exceptions.TemplateError(message)

    env.globals["raise_exception"] = refuse
    text = env.from_string((folder / "chat_template.jinja").read_text()).render(
        messages=body["messages"], tools=None, add_generation_prompt=True, bos_token="<s>", eos_token="<|im_end|>",
        **{"enable_thinking": True, **(body.get("chat_template_kwargs") or {})})
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    # Transformers disables serialized length policies for its default chat encode.
    tokenizer.no_padding()
    tokenizer.no_truncation()
    return len(tokenizer.encode(text, add_special_tokens=False).ids)


class CountingMlx(FakeMlx):
    """FakeMlx whose usage reports the input it counts from the folder's files, plus `offset`; the reused part
    is `cached(body)`. `fail` answers a chat request with HTTP 500; `no_usage` leaves usage out."""

    def __init__(self, folder: Path) -> None:
        super().__init__(folder)
        self.folder = folder
        self.offset = 0
        self.cached = lambda body: 0
        self.fail = False
        self.no_usage = False
        self.on_chat = lambda: None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/chat/completions" and self.up:
            self.on_chat()
            if self.fail:
                return httpx.Response(500, json={"error": {"message": "fixture: failed"}})
            body = json.loads(request.content)
            total = server_count(self.folder, body) + self.offset
            cached = self.cached(body)
            self.usage = None if self.no_usage else {
                "prompt_tokens": total, "completion_tokens": 2, "total_tokens": total + 2,
                "prompt_tokens_details": {"cached_tokens": cached}}
        return await super().__call__(request)


def counting_setup(tmp_path, **mlx):
    folder = make_counting_folder(tmp_path / "models")
    fake = CountingMlx(folder)
    return folder, fake, transport(fake), mlx_binding(folder, **mlx)


def verifications(store) -> list[tuple]:
    with contextlib.closing(store._conn.execute(
            "SELECT model_path, file_size, file_mtime, build, template_sha256, outcome, contradicted_turn_id, "
            "contradicted_attempt_id FROM count_verifications ORDER BY rowid")) as rows:
        return [tuple(r) for r in rows]


async def admitted(controller: Controller, conversation: str, text: str = "Name a color."):
    turn = await answer(controller, conversation, text)
    return turn, turn.context.input_count


def msgs(*pairs) -> list[Message]:
    return [Message(Role(role), text) for role, text in pairs]


async def test_own_counts_equal_the_servers_and_follow_the_template(tmp_path):
    folder, fake, t, binding = counting_setup(tmp_path)
    adapter = adapter_for(binding, t)
    notes = await adapter.prepare()
    assert notes[2] == f"input counting: mlx_folder_tokenizer (estimate, {VERSION_UNKNOWN})"
    for messages in (msgs(("user", "Name a color.")),
                     msgs(("system", "You answer in one short sentence."), ("user", "Name a color."),
                          ("assistant", "Blue."), ("user", "Name another one.")),
                     msgs(("user", "¿Qué color prefieres? 青 — café, naïve.")),
                     msgs(("user", "Words the vocabulary has never seen, many of them, all [UNK]"))):
        count = await adapter.count_input(messages)
        body = {"messages": [{"role": m.role.value, "content": m.content} for m in messages]}
        assert (count.value, count.method, count.exactness) == (
            server_count(folder, body), "mlx_folder_tokenizer", Exactness.ESTIMATE)

    off = adapter_for(mlx_binding(folder, name="off", chat_template_args={"enable_thinking": False}), t)
    await off.prepare()
    one = msgs(("user", "Name a color."))
    on_count, off_count = (await adapter.count_input(one)).value, (await off.count_input(one)).value
    assert off_count == on_count + 2  # <think> and </think>, as the template adds them with thinking off
    assert off_count == server_count(folder, {"messages": [{"role": "user", "content": "Name a color."}],
                                              "chat_template_kwargs": {"enable_thinking": False}})
    assert adapter.capabilities().input_counting is Exactness.ESTIMATE


async def test_a_message_the_template_refuses_is_unavailable_and_not_admitted(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    adapter = adapter_for(binding, t)
    await adapter.prepare()
    count = await adapter.count_input(msgs(("user", "a FORBIDDEN word")))
    assert count.exactness is Exactness.UNAVAILABLE and count.value is None
    assert count.method.startswith("mlx_folder_tokenizer: the chat template failed (TemplateError: the fixture")

    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    with pytest.raises(ContextRefused, match="input counting is unavailable"):
        await controller.new_turn(conversation, "a FORBIDDEN word", "mlx")
    assert store.turns(conversation) == [] and t.count == 0
    await answer(controller, conversation)  # nothing left claimed; other messages are counted
    assert t.count == 1


@pytest.mark.parametrize("broken", ["tokenizer", "template", "probe"])
async def test_a_folder_that_cannot_count_falls_back_to_byte_estimates_and_is_not_verified(tmp_path, store, broken):
    template = {"template": "{% for %}",
                "probe": "{% if messages[0].content == 'counting probe' %}{{ raise_exception('no') }}{% endif %}x"}
    folder = make_counting_folder(tmp_path / "models", tokenizer=broken != "tokenizer",
                                  template=template.get(broken, COUNTING_TEMPLATE))
    t = transport(CountingMlx(folder))
    controller = Controller(store, {"mlx": mlx_binding(folder)}, make=lambda b: adapter_for(b, t))
    notes = await controller.prepare("mlx")
    why = {"tokenizer": "tokenizer.json cannot be loaded", "template": "the chat template cannot be compiled",
           "probe": "the chat template failed"}[broken]
    assert notes[2].startswith(f"warning: own counting unavailable ({why}")
    assert notes[2].endswith("); this session counts with utf8_bytes estimates")
    adapter = controller.mlx("mlx")
    count = await adapter.count_input(msgs(("user", "Name a color.")))
    assert (count.method, count.exactness) == ("utf8_bytes", Exactness.ESTIMATE)
    assert adapter.counting_basis.startswith(f"byte estimate (utf8_bytes): {why}")
    with pytest.raises(MlxServerError, match="own counting is unavailable for this folder .* nothing to verify"):
        await controller.verify_counting("mlx")
    assert t.count == 0 and verifications(store) == [] and controller.pool.verifying is None


async def test_a_passing_check_is_stored_under_the_counting_identity_and_counts_become_exact(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    held = []
    fake.on_chat = lambda: held.append(controller.pool.verifying)
    fake.cached = lambda body: 9 if len(body["messages"]) > 2 else 0  # the second probe reuses a prefix

    record = await controller.verify_counting("mlx")
    assert held == ["mlx", "mlx"] and controller.pool.verifying is None
    assert (record.outcome, record.dispatches, record.build, record.model_file) == ("exact", 2, FP, folder.name)
    assert [(p.native == p.prompt_n + p.cache_n, p.cache_n) for p in record.probes] == [(True, 0), (True, 9)]
    bodies = [{"messages": [{"role": m.role.value, "content": m.content} for m in probe]} for probe in VERIFY_PROBES]
    assert [p.native for p in record.probes] == [server_count(folder, b) for b in bodies]
    identity = controller.mlx("mlx").identity
    assert verifications(store) == [(str(folder), identity.file_size, identity.file_mtime, FP,
                                     hashlib.sha256(COUNTING_TEMPLATE.encode()).hexdigest(), "exact", None, None)]
    assert controller.mlx("mlx").counting_basis == record.basis

    conversation = store.create_conversation().id
    _, first = await admitted(controller, conversation)
    _, second = await admitted(controller, conversation, "Name another one.")
    assert [(c.method, c.exactness) for c in (first, second)] == [("mlx_folder_tokenizer", Exactness.EXACT)] * 2


async def test_a_mismatch_is_recorded_with_both_numbers_and_counts_stay_estimates(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    fake.offset = 3
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    record = await controller.verify_counting("mlx")
    assert record.outcome == "mismatch"
    assert [p.prompt_n + p.cache_n - p.native for p in record.probes] == [3, 3]
    _, count = await admitted(controller, store.create_conversation().id)
    assert count.exactness is Exactness.ESTIMATE
    assert controller.mlx("mlx").counting_basis.startswith("not verified: the check on ")


@pytest.mark.parametrize("how", ["failed", "no_usage"])
async def test_an_incomplete_check_records_nothing(tmp_path, store, how):
    folder, fake, t, binding = counting_setup(tmp_path)
    setattr(fake, "fail" if how == "failed" else "no_usage", True)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    with pytest.raises(VerificationIncomplete, match="probe 1") as caught:
        await controller.verify_counting("mlx")
    assert caught.value.dispatches == 1
    assert verifications(store) == [] and controller.pool.verifying is None


async def test_more_reused_tokens_than_the_input_total_is_an_incomplete_check(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    fake.cached = lambda body: 10_000  # synthetic: more than any probe's total
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    with pytest.raises(VerificationIncomplete, match=r"probe 1: the server reported more reused tokens \(10000\) "
                                                     r"than its input total \(\d+\); 1 probe dispatch"):
        await controller.verify_counting("mlx")
    assert verifications(store) == [] and controller.pool.verifying is None


@pytest.mark.parametrize("args", [{}, {"enable_thinking": False}])
async def test_a_contradiction_demotes_the_record_until_verified_again(tmp_path, store, args):
    folder, fake, t, binding = counting_setup(tmp_path, chat_template_args=args)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await controller.verify_counting("mlx")
    conversation = store.create_conversation().id
    _, exact = await admitted(controller, conversation)
    assert exact.exactness is Exactness.EXACT

    fake.offset = 4
    contradicted, count = await admitted(controller, conversation, "Name another one.")
    assert count.exactness is Exactness.EXACT
    [result] = contradicted.results()
    assert any("later counts this session are labeled estimate" in w for w in result.diagnostics.warnings)
    [attempt] = store.attempts(contradicted.turn_id)
    assert verifications(store)[0][5:] == ("contradicted", contradicted.turn_id, attempt.id)
    fake.offset = 0
    _, after = await admitted(controller, conversation, "And one more.")
    assert after.exactness is Exactness.ESTIMATE
    assert controller.mlx("mlx").counting_basis.startswith("contradicted on ")

    again = await controller.verify_counting("mlx")
    assert again.outcome == "exact"
    _, restored = await admitted(controller, conversation, "Name a color.")
    assert restored.exactness is Exactness.EXACT


async def test_a_contradiction_demotes_this_session_even_when_the_record_cannot_be_marked(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await controller.verify_counting("mlx")
    controller.mlx("mlx").on_contradiction = None  # e.g. the store could not be written
    conversation = store.create_conversation().id
    fake.offset = 4
    await admitted(controller, conversation)
    fake.offset = 0
    _, after = await admitted(controller, conversation, "Name another one.")
    assert after.exactness is Exactness.ESTIMATE
    assert verifications(store)[0][5] == "exact"  # the record itself was not marked


async def test_a_check_is_incomplete_when_the_probes_report_two_versions_or_the_folder_changes(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    calls = []

    def second_version():
        calls.append(1)
        fake.fingerprint = FP if len(calls) == 1 else FP2

    fake.on_chat = second_version
    with pytest.raises(VerificationIncomplete, match="different server versions"):
        await controller.verify_counting("mlx")

    def edit_template():
        calls.append(1)
        if len(calls) == 4:
            (folder / "chat_template.jinja").write_text(COUNTING_TEMPLATE + "\n")

    fake.on_chat = edit_template
    with pytest.raises(VerificationIncomplete, match="the model folder changed on disk during the check"):
        await controller.verify_counting("mlx")
    assert verifications(store) == [] and controller.pool.verifying is None


async def test_without_think_tokens_the_template_is_told_thinking_is_off(tmp_path):
    # mlx-lm 0.32.2 sets enable_thinking to has_thinking when the arguments do not set it.
    folder = make_counting_folder(tmp_path / "models")
    write_tokenizer(folder / "tokenizer.json", special=["<s>", "<|im_start|>", "<|im_end|>"])
    t = transport(CountingMlx(folder))
    default = adapter_for(mlx_binding(folder), t)
    off = adapter_for(mlx_binding(folder, name="off", chat_template_args={"enable_thinking": False}), t)
    on = adapter_for(mlx_binding(folder, name="on", chat_template_args={"enable_thinking": True}), t)
    for adapter in (default, off, on):
        await adapter.prepare()
    one = msgs(("user", "Name a color."))
    counts = [(await a.count_input(one)).value for a in (default, off, on)]
    assert counts[0] == counts[1] != counts[2]


async def test_other_template_arguments_or_another_server_version_need_their_own_record(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await controller.verify_counting("mlx")

    other = Controller(store, {"mlx": mlx_binding(folder, chat_template_args={"enable_thinking": False})},
                       make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    await admitted(other, conversation)  # learns the version
    _, count = await admitted(other, conversation, "Name another one.")
    assert count.exactness is Exactness.ESTIMATE and other.mlx("mlx").counting_basis == "not verified"

    fake.fingerprint = FP2
    await admitted(controller, conversation)  # answered by the new version
    _, count = await admitted(controller, conversation, "Name another one.")
    assert count.exactness is Exactness.ESTIMATE and controller.mlx("mlx").counting_basis == "not verified"


async def test_a_new_process_counts_exact_from_its_second_turn(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    await Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t)).verify_counting("mlx")

    later = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conversation = store.create_conversation().id
    notes = await later.prepare("mlx")
    assert notes[2] == f"input counting: mlx_folder_tokenizer (estimate, {VERSION_UNKNOWN})"
    _, first = await admitted(later, conversation)
    _, second = await admitted(later, conversation, "Name another one.")
    assert (first.exactness, second.exactness) == (Exactness.ESTIMATE, Exactness.EXACT)
    assert later.mlx("mlx").counting_basis.startswith("verified ")


async def test_the_counting_identity_covers_the_template_arguments_only_when_set(tmp_path, store):
    folder, fake, t, plain = counting_setup(tmp_path)
    own = hashlib.sha256(COUNTING_TEMPLATE.encode()).hexdigest()
    adapter = adapter_for(plain, t)
    await adapter.prepare()
    assert adapter.counting_identity().template_sha256 == adapter.identity.template_sha256 == own

    args = {"enable_thinking": False, "a": "é"}
    controller = Controller(store, {"mlx": mlx_binding(folder, chat_template_args=args)},
                            make=lambda b: adapter_for(b, t))
    record = await controller.verify_counting("mlx")
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    expected = hashlib.sha256(COUNTING_TEMPLATE.encode() + b"\0" + canonical).hexdigest()
    assert record.template_sha256 == expected != own
    turn = await answer(controller, store.create_conversation().id)
    assert store.get_turn(turn.turn_id).model.template_sha256 == own
    assert [a.model.template_sha256 for a in store.attempts(turn.turn_id)] == [own]


async def test_the_api_verifies_an_mlx_binding_and_still_refuses_hosted_and_pinned_ones(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    llama = {"connection": {"base_url": "http://127.0.0.1:8080/v1"},
             "llama_server": {"base_url": "http://127.0.0.1:8080"}}
    bindings = {"mlx": binding, "local": make_binding("local", **llama), "hosted": make_binding("hosted")}
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        [mlx] = [b for b in (await c.get("/api/bindings")).json()["bindings"] if b["name"] == "mlx"]
        assert (mlx["input_counting"], mlx["counting_basis"]) == ("estimate", VERSION_UNKNOWN)
        verified = await c.post("/api/bindings/mlx/verify-counting")
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["verification"]["outcome"] == "exact" and body["verification"]["build"] == FP
        assert [p["matches"] for p in body["verification"]["probes"]] == [True, True]
        assert body["binding"]["counting_basis"] == body["verification"]["basis"]
        assert body["binding"]["input_counting"] == "exact"
        for name in ("local", "hosted"):
            refused = await c.post(f"/api/bindings/{name}/verify-counting")
            assert (refused.status_code, refused.json()["error"]["code"]) == (400, "binding_not_ready")
            assert refused.json()["error"]["message"] == (
                f"binding {name!r} names its model in config; Verify counting is for a binding with "
                "model.detect = true")
    await controller.shutdown()


def test_the_cli_verifies_an_mlx_binding(tmp_path, monkeypatch, capsys):
    folder, fake, t, binding = counting_setup(tmp_path)
    config = tmp_path / "config.toml"
    config.write_text(f"""
[bindings.mlx]
connection = {{ base_url = "{ROOT}/v1", connect_timeout_s = 5, read_timeout_s = 5 }}
model = {{ model_id = "fixture-mlx", context_limit_tokens = 8192, context_limit_source = "fixture" }}
capabilities = {{ stream_usage = "supported" }}
execution = {{ max_attempts_per_turn = 2, max_output_tokens = 64, attempt_deadline_s = 5, working_limit_tokens = 4096, safety_margin_tokens = 32 }}
mlx = {{ model_folder = "{folder}", chat_template_args = {{ enable_thinking = false }} }}
""")
    original = Controller.from_config.__func__
    monkeypatch.setattr(cli.Controller, "from_config", classmethod(
        lambda cls, cfg, store: original(cls, cfg, store, make=lambda b: adapter_for(b, t))))
    assert cli.main(["verify-counting", "--config", str(config), "--db", str(tmp_path / "cli.db")]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"verify counting on mlx: {folder.name} · build {FP} · chat template and arguments "
                             "sha256 ")
    assert re.fullmatch(r"  probe 1: own count (\d+) · server reported \1 input tokens \(0 reused\) · match", out[1])
    assert re.fullmatch(r"  probe 2: own count (\d+) · server reported \1 input tokens \(0 reused\) · match", out[2])
    assert out[-1].startswith("outcome: exact (2 dispatches)")
    with contextlib.closing(sqlite3.connect(tmp_path / "cli.db")) as conn:
        assert conn.execute("SELECT outcome FROM count_verifications").fetchall() == [("exact",)]


async def test_verify_counting_runs_on_the_folder(request, tmp_path):
    """Fixture by default. With --binding=<name> (opt-in) on an [mlx] binding: both probes on the real server,
    against a temporary store."""
    name = request.config.getoption("--binding")
    if name is None:
        folder, fake, t, binding = counting_setup(tmp_path)
        make = lambda b: adapter_for(b, t)  # noqa: E731
    else:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        if binding.mlx is None:
            pytest.skip(f"binding {name!r} has no [mlx] section")
        inner = httpx.AsyncHTTPTransport(retries=0)
        make = lambda b: make_adapter(b, transport=inner)  # noqa: E731
    with ConversationStore.open(tmp_path / "verify.db") as store:
        controller = Controller(store, {binding.name: binding}, make=make)
        record = await controller.verify_counting(binding.name)
        print("\n".join(cli.verification_lines(binding.name, record)))
        assert record.outcome in ("exact", "mismatch") and record.dispatches == 2 and len(record.probes) == 2
        assert record.build is not None
        assert controller.verifications.latest(controller.mlx(binding.name).counting_identity()).id == record.id
        await controller.shutdown()


@pytest.mark.parametrize("where", ["tokenizer_config", "model_type"])
async def test_a_checkpoint_the_server_renders_in_python_is_not_counted_with_its_template(tmp_path, store, where):
    folder = make_counting_folder(tmp_path / "models")
    if where == "tokenizer_config":
        config = json.loads((folder / "tokenizer_config.json").read_text())
        (folder / "tokenizer_config.json").write_text(json.dumps({**config, "chat_template_type": "fixture"}))
    else:
        (folder / "config.json").write_text(json.dumps({"model_type": "muse_spark"}))
    t = transport(CountingMlx(folder))
    controller = Controller(store, {"mlx": mlx_binding(folder)}, make=lambda b: adapter_for(b, t))
    notes = await controller.prepare("mlx")
    why = "mlx_lm.server renders this checkpoint's prompt with its own Python code (chat_template_type)"
    assert notes[2].startswith(f"warning: own counting unavailable ({why}")
    adapter = controller.mlx("mlx")
    assert adapter.counting_basis.startswith(f"byte estimate (utf8_bytes): {why}")
    count = await adapter.count_input(msgs(("user", "Name a color.")))
    assert (count.method, count.exactness) == ("utf8_bytes", Exactness.ESTIMATE)


async def test_a_template_changed_on_disk_is_counted_from_the_next_turn(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await controller.verify_counting("mlx")  # a passing record under template A
    conversation = store.create_conversation().id
    _, first = await admitted(controller, conversation)
    assert first.exactness is Exactness.EXACT

    # template B: the generation prompt gains words, so the same messages count more tokens
    (folder / "chat_template.jinja").write_text(COUNTING_TEMPLATE.replace(
        "<|im_start|>assistant\n", "<|im_start|>assistant\nName a color in one short sentence .\n"))
    second_turn, second = await admitted(controller, conversation, "Name another one.")
    messages = [{"role": m.role.value, "content": m.content} for m in second_turn.messages]
    expected = server_count(folder, {"messages": messages})
    assert second.value == expected
    [result] = second_turn.results()
    assert result.usage.input_tokens.value == expected  # the fake server counts with the new template too
    assert second.exactness is Exactness.ESTIMATE
    assert controller.mlx("mlx").counting_basis == "not verified"
    assert any("changed on disk" in n for n in second_turn.notices)


def test_the_cli_words_mlx_probes_as_reported_totals_and_keeps_llama_server_wording():
    from chat_harness.providers.llama_server import Probe
    from chat_harness.storage.verification import VerificationRecord

    record = VerificationRecord(
        id="verify_x", binding_name="b", model_path="/fixture/F", model_file="F", file_size=1, file_mtime=None,
        build="v", template_sha256="ab" * 32, outcome="mismatch", dispatches=2, verified_at="2026-11-22T00:00:00",
        contradicted_at=None, contradicted_turn_id=None, contradicted_attempt_id=None,
        probes=(Probe(29, 24, 5), Probe(30, 24, 5)))
    mlx = cli.verification_lines("b", dataclasses.replace(record, runtime="mlx"))
    assert mlx[1:3] == ["  probe 1: own count 29 · server reported 29 input tokens (5 reused) · match",
                        "  probe 2: own count 30 · server reported 29 input tokens (5 reused) · MISMATCH"]
    llama = cli.verification_lines("b", dataclasses.replace(record, runtime="llama-server"))
    assert llama[1:3] == ["  probe 1: native 29 · prompt_n 24 + cache_n 5 = 29 · match",
                          "  probe 2: native 30 · prompt_n 24 + cache_n 5 = 29 · MISMATCH"]
    assert "recorded input total 29 · runtime unrecorded" in cli.verification_lines("b", record)[1]


async def test_the_api_says_which_runtime_a_verification_record_came_from(tmp_path, store):
    from chat_harness.api import _verification
    from support import Served, fake_llama_server

    folder, fake, _, binding = counting_setup(tmp_path)
    llama = fake_llama_server(served=Served())

    async def route(request):  # the MLX server on :8081, llama-server on :8080
        return await (fake(request) if request.url.port == 8081 else llama(request))

    t = transport(route)
    detected = make_binding("detected", connection={"base_url": "http://127.0.0.1:8080/v1"},
                            llama_server={"base_url": "http://127.0.0.1:8080"},
                            model={"model_id": None, "context_limit_tokens": None, "context_limit_source": None,
                                   "detect": True})
    controller = Controller(store, {"mlx": binding, "detected": detected}, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        runtimes = {}
        for name in ("mlx", "detected"):
            response = await c.post(f"/api/bindings/{name}/verify-counting")
            assert response.status_code == 200, response.text
            runtimes[name] = response.json()["verification"]["runtime"]
    await controller.shutdown()
    assert runtimes == {"mlx": "mlx", "detected": "llama-server"}

    # A removed binding still has recorded verification provenance.
    [mlx_record] = [r for r in (controller.verifications.get(i) for (i,) in store._conn.execute(
        "SELECT id FROM count_verifications").fetchall()) if r.binding_name == "mlx"]
    assert _verification(mlx_record)["runtime"] == "mlx"


# --- the startup note follows the counting basis; a server that can no longer generate ------------------


def counting_note(notes: list[str]) -> str:
    [line] = [n for n in notes if n.startswith("input counting: ")]
    return line


async def test_after_a_passing_check_every_place_the_notes_show_says_exact(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        [listed] = (await c.get("/api/bindings")).json()["bindings"]
        assert counting_note(listed["notes"]) == f"input counting: mlx_folder_tokenizer (estimate, {VERSION_UNKNOWN})"
        verified = await c.post("/api/bindings/mlx/verify-counting")
        assert verified.status_code == 200, verified.text
        basis = verified.json()["verification"]["basis"]
        expected = f"input counting: mlx_folder_tokenizer (exact, {basis})"
        assert basis == controller.mlx("mlx").counting_basis and basis.startswith("verified ")

        [listed] = (await c.get("/api/bindings")).json()["bindings"]
        conversation = (await c.post("/api/conversations", json={})).json()["id"]
        sent = events(await c.post(f"/api/conversations/{conversation}/messages",
                                   json={"text": "Name a color.", "binding": "mlx"}))
        for notes in (controller.notes("mlx"), listed["notes"], sent[0][1]["notes"]):
            assert counting_note(notes) == expected
            assert not any("not verified" in n for n in notes)
    await controller.shutdown()


async def test_after_a_mismatch_the_note_says_estimate_with_the_mismatch(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    fake.offset = 3
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    assert (await controller.verify_counting("mlx")).outcome == "mismatch"
    basis = controller.mlx("mlx").counting_basis
    assert basis.startswith("not verified: the check on ")
    assert counting_note(controller.notes("mlx")) == f"input counting: mlx_folder_tokenizer (estimate, {basis})"


async def test_a_new_process_notes_exact_once_its_first_answer_names_the_version(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    await Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t)).verify_counting("mlx")

    later = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    notes = await later.prepare("mlx")
    assert counting_note(notes) == f"input counting: mlx_folder_tokenizer (estimate, {VERSION_UNKNOWN})"
    await answer(later, store.create_conversation().id)
    assert counting_note(later.notes("mlx")) == counting_note(notes)  # not before the next prepare
    notes = await later.prepare("mlx")
    basis = later.mlx("mlx").counting_basis
    assert basis.startswith("verified ")
    assert counting_note(notes) == f"input counting: mlx_folder_tokenizer (exact, {basis})"


async def test_after_a_contradiction_the_next_prepare_notes_estimate(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await controller.verify_counting("mlx")
    assert counting_note(controller.notes("mlx")).startswith("input counting: mlx_folder_tokenizer (exact, ")
    fake.offset = 4
    await admitted(controller, store.create_conversation().id)  # its report contradicts the exact count
    notes = await controller.prepare("mlx")
    basis = controller.mlx("mlx").counting_basis
    assert basis.startswith("contradicted on ")
    assert counting_note(notes) == f"input counting: mlx_folder_tokenizer (estimate, {basis})"


async def test_a_server_that_can_no_longer_generate_is_told_to_be_restarted(tmp_path, store):
    folder, fake, t, binding = setup(tmp_path)
    fake.health_status = 503  # mlx-lm 0.32.2: the generation thread is gone; the process still answers
    with pytest.raises(MlxServerError) as caught:
        await adapter_for(binding, t).prepare()
    start = f"mlx_lm.server --model {folder} --host 127.0.0.1 --port 8081 (DECISIONS D53)."
    assert str(caught.value) == (
        f"cannot use the MLX server at {ROOT}: /health returned HTTP 503, so it is running but can no longer "
        "generate (its own log says why; running out of memory does this). Stop it and start it again: " + start)

    fake.health_status = 200
    async with serving(tmp_path / "api", store) as (client, controller, fake, folder):
        conversation = (await client.post("/api/conversations", json={})).json()["id"]
        sent = events(await client.post(f"/api/conversations/{conversation}/messages",
                                        json={"text": "Name a color.", "binding": "mlx"}))
        assert sent[0][0] == "turn"
        fake.health_status = 503
        refused = await client.post(f"/api/conversations/{conversation}/messages",
                                    json={"text": "Name another one.", "binding": "mlx"})
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "runtime_unavailable")
        message = refused.json()["error"]["message"]
        assert "so it is running but can no longer generate" in message and "Start it first" not in message
        assert f"Stop it and start it again: mlx_lm.server --model {folder} " in message
        assert len(store.turns(conversation)) == 1
        assert [len(store.attempts(r.id)) for r in store.turns(conversation)] == [1]


async def test_saved_tokenizer_length_policies_cannot_cap_or_pad_admission(tmp_path, store):
    from chat_harness.domain import ContextRefused

    folder, fake, t, binding = counting_setup(tmp_path)
    path = folder / "tokenizer.json"
    tokenizer = Tokenizer.from_file(str(path))
    tokenizer.enable_padding(length=128)
    tokenizer.enable_truncation(max_length=128)
    tokenizer.save(str(path))
    controller = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    record = await controller.verify_counting("mlx")
    assert record.outcome == "exact" and all(p.native < 128 for p in record.probes)
    long = "Blue " * 5000
    count = await controller.mlx("mlx").count_input(msgs(("user", long)))
    assert count.exactness is Exactness.EXACT and count.value == 5006
    conv = store.create_conversation().id
    with pytest.raises(ContextRefused):
        await controller.new_turn(conv, long, "mlx")
    assert store.last_turn(conv) is None and len(t.bodies) == 2


@pytest.mark.parametrize("replacement", ["same_name_other_folder", "smaller_capacity"])
async def test_mlx_retry_checks_folder_and_capacity_on_reopen(tmp_path, store, replacement):
    from chat_harness.controller import RetryRefused

    folder, _, t, binding = counting_setup(tmp_path)
    first = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conv = store.create_conversation().id
    await answer(first, conv, "Blue " * 240)
    if replacement == "same_name_other_folder":
        folder = make_counting_folder(tmp_path / "other-root", folder.name)
    rebound = mlx_binding(folder).model_dump()
    if replacement == "smaller_capacity":
        rebound["model"]["context_limit_tokens"] = 160
        rebound["execution"].update(working_limit_tokens=160, soft_limit_tokens=128)
    new_transport = transport(CountingMlx(folder))
    later = Controller(store, {"mlx": Binding.model_validate(rebound)}, make=lambda b: adapter_for(b, new_transport))
    with pytest.raises(RetryRefused):
        await later.retry_turn(conv, "mlx")
    assert store.last_turn(conv).attempts == 1 and not new_transport.bodies


async def test_mlx_healthy_restart_with_another_folder_cannot_admit_a_turn(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await ctrl.prepare("mlx")
    fake.started_with = make_counting_folder(tmp_path / "other", folder.name)
    conv = store.create_conversation().id
    with pytest.raises(MlxServerError, match="was not started with"):
        await ctrl.new_turn(conv, "hello", "mlx")
    assert not t.bodies and store.last_turn(conv) is None


@pytest.mark.parametrize("issue", ["other_model", "missing_fingerprint", "missing_model", "changing_fingerprint",
                                   "missing_cache"])
async def test_verification_requires_each_probes_own_evidence(tmp_path, store, issue, monkeypatch):
    folder, fake, t, binding = counting_setup(tmp_path)
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await ctrl.verify_counting("mlx")
    original = fake.chunk

    def chunk(model, delta, finish=None, usage=None):
        event = original(model, delta, finish, usage)
        if issue == "other_model":
            event["model"] = "/synthetic/other"
        elif issue == "missing_fingerprint":
            event.pop("system_fingerprint")
        elif issue == "missing_model":
            event.pop("model")
        elif issue == "changing_fingerprint" and finish:
            event["system_fingerprint"] = FP2
        elif issue == "missing_cache" and usage:
            event["usage"] = {k: v for k, v in usage.items() if k != "prompt_tokens_details"}
        return event

    monkeypatch.setattr(fake, "chunk", chunk)
    with pytest.raises(VerificationIncomplete):
        await ctrl.verify_counting("mlx")
    assert len(verifications(store)) == 1 and store.synthetic
    if issue != "missing_cache":
        await ctrl.prepare("mlx")
        assert ctrl.mlx("mlx").capabilities().input_counting is Exactness.ESTIMATE


@pytest.mark.parametrize("reopened", [False, True])
async def test_a_wrong_model_echo_cannot_confirm_a_prior_count_record(tmp_path, store, reopened):
    _, fake, t, binding = counting_setup(tmp_path)
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    prior = await ctrl.verify_counting("mlx")
    if reopened:
        ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conv = store.create_conversation().id
    fake.echo = "/synthetic/other"
    await answer(ctrl, conv)
    fake.echo = None
    _, next_count = await admitted(ctrl, conv)
    assert next_count.exactness is Exactness.ESTIMATE
    if not reopened:
        assert ctrl.verifications.get(prior.id).outcome == "contradicted"
    assert (await ctrl.verify_counting("mlx")).outcome == "exact"


async def test_verification_tracks_replaced_tokenizer_even_when_folder_size_and_date_match(tmp_path, store):
    folder, fake, t, binding = counting_setup(tmp_path)
    weight = folder / "model.safetensors"
    os.utime(weight, (2_000_000_000, 2_000_000_000))
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    await ctrl.verify_counting("mlx")
    adapter = ctrl.mlx("mlx")
    before = adapter.identity
    message = msgs(("user", "a.b.c.d"))
    original = await adapter.count_input(message)
    tok = folder / "tokenizer.json"
    blob = tok.read_text()
    # Preserve byte length while changing punctuation boundaries.
    config = json.loads(blob)
    assert config["pre_tokenizer"]["type"] == "Whitespace"
    config["pre_tokenizer"]["type"] = "WhitespaceSplit"
    replacement = json.dumps(config, separators=(",", ":"))
    assert len(replacement) <= len(blob)
    tok.write_text(replacement.ljust(len(blob)))
    await ctrl.prepare("mlx")
    after = await adapter.count_input(message)
    assert (adapter.identity.file_size, adapter.identity.file_mtime) == (before.file_size, before.file_mtime)
    assert after.value < original.value and after.exactness is Exactness.ESTIMATE
    fresh = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conv = store.create_conversation().id
    await answer(fresh, conv)
    _, counted = await admitted(fresh, conv)
    assert counted.exactness is Exactness.ESTIMATE


@pytest.mark.parametrize("with_llama", [True, False])
async def test_delete_reports_mlx_cache_even_after_binding_removed(tmp_path, store, with_llama):
    from support import fake_llama_server
    from test_web_api import LOCAL

    folder, fake, t, binding = counting_setup(tmp_path)
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    conv = store.create_conversation().id
    await answer(ctrl, conv)
    local = make_binding("local", **LOCAL) if with_llama else make_binding("other")
    other = Controller(store, {local.name: local}, make=lambda b: adapter_for(b, transport(fake_llama_server())))
    deleted = await other.delete_conversation(conv)
    assert not deleted.server_cache_erased and any("MLX prompt cache not erased" in line for line in deleted.lines)
    if with_llama:
        assert any("slot 0 erased" in line for line in deleted.lines)


async def test_v23_records_survive_without_qualifying_unknown_folders_or_tokenizers(tmp_path, store):
    from chat_harness.api import _verification
    from chat_harness.controller import RetryRefused
    from chat_harness.storage import migrations
    from test_conversation_delete import at_version

    _, _, t, binding = counting_setup(tmp_path)
    original = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    verified = await original.verify_counting("mlx")
    cid = store.create_conversation().id
    await answer(original, cid)
    await original.shutdown()
    store.checkpoint()
    old_db = tmp_path / "previous.db"
    at_version(tmp_path / "chat.db", old_db, 23)
    with ConversationStore.open(old_db, synthetic=True) as upgraded:
        assert migrations.version(upgraded._conn) == migrations.LATEST
        later = Controller(upgraded, {"mlx": binding}, make=lambda b: adapter_for(b, t))
        assert _verification(later.verifications.get(verified.id))["runtime"] == "unknown"
        turn = upgraded.last_turn(cid)
        assert turn.user_text == "Name a color." and turn.mlx_folder is None
        assert upgraded.attempts(turn.id)[0].runtime == "mlx"  # identifiable from its native counting method
        before = len(t.bodies)
        with pytest.raises(RetryRefused, match="original MLX folder"):
            await later.retry_turn(cid)
        assert len(t.bodies) == before and upgraded.last_turn(cid).attempts == 1
        await answer(later, cid)  # learn the observed build
        _, count = await admitted(later, cid)
        assert count.exactness is Exactness.ESTIMATE
        assert upgraded._conn.execute("PRAGMA foreign_key_check").fetchall() == []
        await later.shutdown()


async def test_wrong_model_chunk_keeps_known_build_missing_fp_contradicts_and_probe_ignores_pending(tmp_path, store):
    from chat_harness.attempt import DiagnosticsBuilder
    from chat_harness.domain import CallRole, ChatRequest, ExecutionBudget, TokenCount

    folder, fake, t, binding = counting_setup(tmp_path)
    ctrl = Controller(store, {"mlx": binding}, make=lambda b: adapter_for(b, t))
    prior = await ctrl.verify_counting("mlx")
    adapter = ctrl.mlx("mlx")
    conv = store.create_conversation().id
    await answer(ctrl, conv)
    assert adapter._build == FP

    budget = ExecutionBudget(max_attempts=1, max_output_tokens=64, attempt_deadline_s=1.0)
    diag = DiagnosticsBuilder()
    adapter._on_chunk(
        ChatRequest(conv, "t1", "a1", CallRole.ANSWER, "mlx", str(folder), (), budget),
        {"model": "/other/model", "system_fingerprint": "evil-fp"},
        diag,
    )
    assert adapter._build == FP and adapter.identity.build == FP

    # Missing system_fingerprint on an exact-admitted turn contradicts via _before_completion.
    adapter._build = FP
    diag2 = DiagnosticsBuilder()
    diag2.reported_model = str(folder)
    req_exact = ChatRequest(
        conv, "t2", "a2", CallRole.ANSWER, "mlx", str(folder), (), budget,
        model_identity=adapter.identity,
        admitted_input=TokenCount(5, "mlx_chat_template", Exactness.EXACT),
    )
    adapter._before_completion(req_exact, type("S", (), {"usage": None, "finish": None, "raw_finish": None, "stop_text": None})(), diag2)
    assert adapter._contradicted is True and ctrl.verifications.get(prior.id).outcome == "contradicted"

    # Verification probe mismatch must not enqueue user-facing notices into _pending.
    adapter._pending.clear()
    adapter._on_chunk(
        ChatRequest(conv, "t3", "a3", CallRole.VERIFICATION, "mlx", str(folder), (), budget),
        {"model": "/probe/other", "system_fingerprint": FP},
        DiagnosticsBuilder(),
    )
    assert adapter._pending == []
