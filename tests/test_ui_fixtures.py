"""The interface's fixtures (T11): real API responses, recorded from a scripted synthetic session.

The app runs on a synthetic store with a hosted and a llama-server fixture
binding, a fixture search provider, and maintenance with extraction. Each
response the interface reads is recorded under frontend/src/fixtures, where
the Vitest suite uses it. By default this test only compares each response's
shape (keys and value types, recursively) with the committed fixture, so an API
change the interface has not caught up with fails here, in the Python suite.
`--update-ui-fixtures` rewrites the fixtures instead.

All content is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
from pathlib import Path
from typing import Any

import httpx
import pytest

from chat_harness import extraction
from chat_harness.api import create_app
from chat_harness.config import ExtractionSettings, LocalModelsSettings, MaintenanceSettings
from chat_harness.controller import Controller
from chat_harness.local_models import LocalModels
from chat_harness.maintenance import SYSTEM as DERIVE_SYSTEM
from chat_harness.storage.store import ConversationStore
from support import Served, _pieces, adapter_for, chunk, fake_llama_server, make_binding, respond, sse, transport
from web_support import web

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
FIXTURES = Path(__file__).resolve().parents[1] / "frontend" / "src" / "fixtures"
# Fixture policy, not measurements. The hosted binding estimates in UTF-8 bytes, so an exemplar needs room.
ALLOWANCES = {"evidence_limit_tokens": 2048, "memory_limit_tokens": 1024, "exemplar_limit_tokens": 512}
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"},
         "execution": ALLOWANCES}
# T13a: a second llama-server fixture whose binding detects its model; synthetic paths and contexts.
DETECTED = {"connection": {"base_url": "http://127.0.0.1:8081/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8081"},
            "model": {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}}
BUSY = (b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})
CITED = "The b11669 release added slot erase [S1]. It shipped in 2031 [S1]. Another build is b11670 [S9]."


class Hosted:
    """A synthetic hosted server: a cited answer for the b11669 question, a fixed answer otherwise.
    `fail_next` makes the next call fail as a busy provider would; "slowly" slows the reply."""

    def __init__(self) -> None:
        self.fail_next = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fail_next:
            self.fail_next = False
            return respond(*BUSY)
        body = json.loads(request.content)
        users = [m["content"] for m in body["messages"] if m["role"] == "user"]
        text = CITED if "b11669 release" in users[-1] else "A fixture answer."
        slow = "slowly" in users[-1]

        async def gen():
            for piece in _pieces(text):
                yield sse(chunk(piece))
                if slow:
                    await asyncio.sleep(5)  # held after its first piece until Stop
            yield sse(chunk(finish="stop"))
            yield sse(chunk(usage={"prompt_tokens": 120, "completion_tokens": 24}, choices=[]))
            yield sse("[DONE]")

        return respond(gen())


def local_reply(body: dict) -> str:
    """The llama-server fixture's replies: maintenance's two tasks, and answers."""
    system = body["messages"][0]["content"]
    if system.startswith(extraction.SYSTEM[:40]):
        return f"Note: {body['messages'][-1]['content'].split(chr(10), 1)[1]}\nKind: preference"
    if system == DERIVE_SYSTEM:
        return "Language: en\nEnglish: fixture English text\nAliases: fixture alias"
    return "Una respuesta de prueba."


def maintenance_settings(binding: str) -> MaintenanceSettings:
    # Fixture policy values, not measurements.
    return MaintenanceSettings(binding=binding, max_input_tokens=1024, max_output_tokens=64, attempt_deadline_s=5,
                               max_attempts_per_note=2, max_notes_per_job=10, poll_s=0.02,
                               extraction=ExtractionSettings(max_candidates_per_message=3))


class FakeProcess:
    """Stands in for a llama-server process the app starts (T13b): while it runs, `served` answers with its file."""

    def __init__(self, served: Served, pid: int, returncode: int | None = None) -> None:
        self.served, self.pid, self.returncode = served, pid, returncode
        self._done = asyncio.Event()
        if returncode is not None:
            self._done.set()

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode

    def _end(self, status: int) -> None:
        if self.returncode is None:
            self.served.up, self.returncode = False, status
            self._done.set()

    def terminate(self) -> None:
        self._end(-15)

    def kill(self) -> None:
        self._end(-9)


class FakeLauncher:
    """Starts FakeProcess instead of a process; `crash_next` makes the next start exit at once, with log lines."""

    def __init__(self, served: Served) -> None:
        self.served, self.crash_next, self.pids = served, False, iter(range(4201, 4300))

    async def __call__(self, argv: list[str], log_fd: int) -> FakeProcess:
        os.write(log_fd, f"fixture llama-server: loading model {argv[2]}\n".encode())
        if self.crash_next:
            self.crash_next = False
            os.write(log_fd, b"fixture llama-server: failed to load model\n")
            return FakeProcess(self.served, next(self.pids), returncode=1)
        self.served.swap(argv[2])
        self.served.up = True
        return FakeProcess(self.served, next(self.pids))


def local_models_for(tmp_path: Path, binding, served: Served, transport) -> tuple[LocalModels, FakeLauncher]:
    """The detecting fixture binding's [local_models]: a folder with two synthetic GGUF files (T13b)."""
    for name, size in (("Garden-7B-Q4_K_M.gguf", 1000), ("Orchard-3B-Q8_0.gguf", 700)):
        model = tmp_path / "models" / "fixture-pub" / name.split("-Q")[0] / name
        model.parent.mkdir(parents=True)
        model.write_bytes(b"GGUF" + bytes(size - 4))
    executable = tmp_path / "bin" / "llama-server"
    executable.parent.mkdir()
    executable.write_text("#!/bin/sh\nexit 1\n")  # never run: FakeLauncher starts FakeProcess instead
    executable.chmod(0o755)
    # Fixture launch flags and policy values, not measurements.
    settings = LocalModelsSettings(binding=binding.name, folders=[str(tmp_path / "models")], executable=str(executable),
                                   args=["--host", "127.0.0.1", "--port", "8081", "--parallel", "1"],
                                   startup_deadline_s=5, stop_deadline_s=1)
    launcher = FakeLauncher(served)
    return LocalModels(settings, binding, data_dir=tmp_path / "data", spawn=launcher, transport=transport), launcher


# --- shapes ------------------------------------------------------------------------------------


def shape(value: Any) -> dict[str, Any]:
    """A value's structure: scalar type names, dict keys, and the merged shape of list items."""
    if isinstance(value, dict):
        return {"dict": {k: shape(v) for k, v in value.items()}}
    if isinstance(value, list):
        merged: dict[str, Any] = {}
        for item in value:
            merged = merge(merged, shape(item))
        return {"list": merged}
    name = ("null" if value is None else "bool" if isinstance(value, bool)
            else "number" if isinstance(value, (int, float)) else "string")
    return {"types": [name]}


def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    if not a:
        return b
    if not b:
        return a
    out: dict[str, Any] = {}
    types = sorted(set(a.get("types", [])) | set(b.get("types", [])))
    if types:
        out["types"] = types
    if "dict" in a or "dict" in b:
        da, db = a.get("dict"), b.get("dict")
        if da is None or db is None:
            out["dict"] = da if db is None else db
            out["types"] = sorted(set(out.get("types", [])) | {"missing-dict"})
        else:
            missing = {"types": ["missing"]}
            out["dict"] = {k: merge(da.get(k, missing), db.get(k, missing)) for k in sorted(set(da) | set(db))}
    if "list" in a or "list" in b:
        out["list"] = merge(a.get("list", {}), b.get("list", {}))
    return out


def differences(old: Any, new: Any, path: str = "$") -> list[str]:
    if old == new:
        return []
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for key in sorted(set(old) | set(new)):
            if key not in old:
                out.append(f"{path}.{key}: new")
            elif key not in new:
                out.append(f"{path}.{key}: gone")
            else:
                out.extend(differences(old[key], new[key], f"{path}.{key}"))
        return out
    return [f"{path}: {old} -> {new}"]


MACHINE = {"owner_host": "fixture-host", "owner_pid": 1, "timezone": "Etc/UTC"}


def scrubbed(value: Any) -> Any:
    """The session's responses with this machine's host name, process ids, and time zone replaced."""
    if isinstance(value, dict):
        return {k: MACHINE[k] if k in MACHINE else scrubbed(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrubbed(v) for v in value]
    if isinstance(value, str) and value.startswith(("event: ", "data: ")):
        return "\n\n".join(_scrub_event(block) for block in value.strip().split("\n\n")) + "\n\n"
    return value


def _scrub_event(block: str) -> str:
    kind, data = (line.split(": ", 1)[1] for line in block.splitlines())
    return f"event: {kind}\ndata: {json.dumps(scrubbed(json.loads(data)), ensure_ascii=False)}"


def sse_events(text: str) -> list[dict[str, Any]]:
    out = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        out.append({"event": fields["event"], "data": json.loads(fields["data"])})
    return out


def comparable(name: str, value: Any) -> Any:
    """What the shape check compares: an event stream as its sequence of events, a run of text deltas as one."""
    if isinstance(value, dict) and set(value) == {"sse"}:
        out: list[dict[str, Any]] = []
        for e in sse_events(value["sse"]):
            if out and out[-1]["event"] == e["event"] == "text_delta":
                continue
            out.append({"event": e["event"], "shape": shape(e["data"])})
        return out
    return shape(value)


# --- the session ---------------------------------------------------------------------------------


async def wait_for_running(controller: Controller) -> str:
    for _ in range(500):
        if controller._running:
            return next(iter(controller._running))
        await asyncio.sleep(0.01)
    raise AssertionError("no attempt started")


async def wait_for_idle(controller: Controller) -> None:
    """Until no answer or job runs (a delete is refused while one does)."""
    for _ in range(500):
        if not controller._delete_refusals():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"still busy: {controller._delete_refusals()}")


async def record_session(tmp_path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    hosted = Hosted()
    bindings = {
        "local": make_binding("local", **LOCAL),
        "hosted": make_binding("hosted", execution=ALLOWANCES),
        "keyless": make_binding("keyless", connection={"api_key_env": "FIXTURE_UNSET_KEY"}),
        "detected": make_binding("detected", **DETECTED),
    }
    served = Served("/models/fixture/Garden-7B-Q4_K_M.gguf", n_ctx=2048)
    transports = {"local": transport(fake_llama_server(reply=local_reply)), "hosted": transport(hosted),
                  "keyless": transport(hosted), "detected": transport(fake_llama_server(served=served))}
    pipeline, _, _ = web()
    local_models, launcher = local_models_for(tmp_path, bindings["detected"], served, transports["detected"])
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name], environ={}),
                                web=pipeline, maintenance=maintenance_settings("local"), local_models=local_models,
                                source_guards=True)  # as `serve` runs
        app = create_app(controller, port=PORT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:

            async def call(method: str, path: str, body: Any = None, *, status: int = 200) -> Any:
                response = await client.request(method, path, json=body)
                assert response.status_code == status, (path, response.text)
                streamed = response.headers["content-type"].startswith("text/event-stream")
                return {"sse": response.text} if streamed else response.json()

            async def create(**body: Any) -> str:
                return (await call("POST", "/api/conversations", body, status=201))["id"]

            garden = await create(project="garden", web_mode="on")
            quiet = await create(memory_enabled=False, web_mode="off")
            spare = await create(web_mode="off")

            out["remember"] = await call("POST", "/api/memory", {
                "text": "The b11669 build runs on the greenhouse Mac", "project": "garden",
                "conversation_id": garden}, status=201)
            spanish = await call("POST", "/api/memory", {"text": "Prefiero el té oolong", "language": "es"},
                                 status=201)
            key = await call("POST", "/api/memory", {"text": "The spare key is under the blue pot"}, status=201)

            def send(conversation: str, text: str, binding: str) -> Any:
                return call("POST", f"/api/conversations/{conversation}/messages", {"text": text, "binding": binding})

            out["stream_completed"] = await send(garden, "What did the b11669 release add?", "hosted")
            hosted.fail_next = True
            out["stream_failed"] = await send(garden, "From now on, I prefer short answers.", "hosted")
            out["stream_retry"] = await call("POST", f"/api/conversations/{garden}/retry")
            await send(garden, "I live in Ponce.", "hosted")
            await send(garden, "Remember that the greenhouse faces east.", "hosted")
            await send(quiet, "hola", "local")
            out["not_granted"] = await call("POST", f"/api/conversations/{quiet}/messages",
                                            {"text": "again", "binding": "hosted"}, status=403)

            sending = asyncio.create_task(send(spare, "Answer slowly please", "hosted"))
            attempt = await wait_for_running(controller)
            await asyncio.sleep(0.1)  # the first piece arrives; the server then holds the rest
            await call("POST", f"/api/attempts/{attempt}/cancel")
            out["stream_cancelled"] = await sending

            await controller.maintenance.run_pass()

            pending = (await call("GET", "/api/candidates"))["candidates"]
            assert len(pending) == 3, pending
            out["accept"] = await call("POST", f"/api/candidates/{pending[0]['id']}/accept",
                                       {"text": "Prefers short answers", "kind": "preference"})
            out["reject"] = await call("POST", f"/api/candidates/{pending[1]['id']}/reject")
            out["candidates"] = await call("GET", "/api/candidates")
            out["candidates_rejected"] = await call("GET", "/api/candidates?status=rejected")
            out["erase"] = await call("POST", f"/api/candidates/{pending[1]['id']}/erase")

            # Feedback (T12a) on the garden answers: turn 0 carries D8 flags, so Mark good is refused there.
            answers = [t["answer_message_id"] for t in (await call("GET", f"/api/conversations/{garden}"))["turns"]]
            out["feedback_refused"] = await call("POST", "/api/feedback", {
                "message_id": answers[0], "type": "approval"}, status=409)
            out["feedback_example"] = await call("POST", "/api/feedback", {
                "message_id": answers[2], "type": "correction", "save_as": "exemplar",
                "text": "You live in Ponce, on the south coast.", "applicability": "Ponce"}, status=201)
            out["feedback_note"] = await call("POST", "/api/feedback", {
                "message_id": answers[3], "type": "correction", "save_as": "note",
                "text": "The greenhouse faces east", "kind": "environment_fact"}, status=201)
            out["feedback_good"] = await call("POST", "/api/feedback", {
                "message_id": answers[1], "type": "approval", "applicability": "short answers"}, status=201)
            later = await create(project="garden", web_mode="off")
            out["stream_with_example"] = await send(later, "Is Ponce warm in winter?", "hosted")
            out["conversation_with_example"] = await call("GET", f"/api/conversations/{later}")
            out["memory_exemplars"] = await call("GET", "/api/memory?kind=exemplar")

            current = await call("GET", f"/api/memory/{out['remember']['id']}")
            out["edit"] = await call("PATCH", f"/api/memory/{current['id']}", {
                "revision": current["revision"], "text": "The b11669 build runs on the potting-shed Mac"})
            out["conflict"] = await call("PATCH", f"/api/memory/{current['id']}", {
                "revision": current["revision"], "text": "stale"}, status=409)
            out["forget"] = await call("DELETE", f"/api/memory/{key['id']}")
            out["memory_item"] = await call("GET", f"/api/memory/{spanish['id']}")
            out["memory"] = await call("GET", "/api/memory")
            out["memory_all"] = await call("GET", "/api/memory?include_forgotten=true")

            # Any local model (T13a): verify the loaded model, answer on it, then on another file loaded behind it.
            models = await create(web_mode="off", memory_enabled=False)
            out["verify_counting"] = await call("POST", "/api/bindings/detected/verify-counting")
            out["stream_detected"] = await send(models, "Which model answers?", "detected")
            served.swap("/models/fixture/Orchard-3B-Q8_0.gguf", n_ctx=8192)
            out["stream_detected_swap"] = await send(models, "And now?", "detected")
            out["conversation_detected"] = await call("GET", f"/api/conversations/{models}")
            swapped = out["conversation_detected"]["turns"][-1]["id"]
            out["diagnostics_detected"] = await call("GET", f"/api/turns/{swapped}/diagnostics")

            # Load a model you pick (T13b): llama-server stopped, a failed start, then a load the server confirms.
            served.up = False
            out["local_models"] = await call("GET", "/api/local-models")
            garden_file, orchard_file = (m["path"] for m in out["local_models"]["models"])
            launcher.crash_next = True
            out["local_models_failed"] = await call("POST", "/api/local-models/load", {"path": garden_file},
                                                    status=502)
            out["local_models_refused"] = await call("POST", "/api/local-models/load", {"path": "/elsewhere/x.gguf"},
                                                     status=409)
            out["local_models_load"] = await call("POST", "/api/local-models/load", {"path": orchard_file})

            out["suggest"] = await call("POST", f"/api/conversations/{spare}/suggest", status=202)
            out["memory_off"] = await call("PATCH", f"/api/conversations/{spare}", {"memory_enabled": False})
            out["reset_cache"] = await call("POST", "/api/bindings/local/reset-cache")
            out["maintenance"] = await call("GET", "/api/maintenance")
            out["bindings"] = await call("GET", "/api/bindings")
            out["conversations"] = await call("GET", "/api/conversations")
            out["conversation"] = await call("GET", f"/api/conversations/{garden}")
            out["conversation_memory_off"] = await call("GET", f"/api/conversations/{quiet}")
            turns = out["conversation"]["turns"]
            out["sources"] = await call("GET", f"/api/turns/{turns[0]['id']}/sources")
            out["diagnostics"] = await call("GET", f"/api/turns/{turns[1]['id']}/diagnostics")
            local_turn = out["conversation_memory_off"]["turns"][0]["id"]
            out["diagnostics_local"] = await call("GET", f"/api/turns/{local_turn}/diagnostics")
            # T16: archive and delete, last, so every recording above sees these conversations as they were.
            out["deletion_preview"] = await call("GET", f"/api/conversations/{garden}/deletion")
            out["archive"] = await call("PATCH", f"/api/conversations/{spare}", {"archived": True})
            out["conversations_archived"] = await call("GET", "/api/conversations?archived=true")
            await call("POST", "/api/maintenance/pause")
            await wait_for_idle(controller)
            claimed = await controller.new_turn(quiet, "Hold this answer", "local")  # an answer in progress
            out["delete_refused"] = await call("DELETE", f"/api/conversations/{garden}", status=409)
            controller.release(claimed)
            out["delete"] = await call("DELETE", f"/api/conversations/{garden}")
            out["deleted_conversation"] = await call("GET", f"/api/conversations/{garden}", status=410)
            out["memory_after_delete"] = await call("GET", "/api/memory")
        await controller.shutdown()
    # The synthetic folder lives under tmp_path; fixtures name it /fixture, not this machine's temporary folder.
    text = json.dumps(out, ensure_ascii=False)
    for base in {str(tmp_path), os.path.realpath(tmp_path)}:
        text = text.replace(base, "/fixture")
    out = json.loads(text)

    # A store that is not synthetic, with a hosted maintenance binding: the data policy blocks the worker.
    with ConversationStore.open(tmp_path / "plain.db") as store:
        controller = Controller(store, {"hosted": make_binding("hosted")},
                                make=lambda b: adapter_for(b, transport(hosted), environ={}),
                                maintenance=maintenance_settings("hosted"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=PORT)),
                                     base_url=ORIGIN) as client:
            out["maintenance_problem"] = (await client.get("/api/maintenance")).json()
        await controller.shutdown()
    out.update(await record_pins(tmp_path))
    return out


# T44: pinned notes, in a store of their own, so the session above records what it did before pins existed.
PINNED = "Responde siempre en español."
# 995 characters: within the project's limit of 1,000, with no room for another pin there.
GARDEN_RULE = ("Garden rule: water the raised beds before eight in the morning, never at noon. " * 13)[:995]


async def record_pins(tmp_path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    bindings = {"local": make_binding("local", **LOCAL)}
    transports = {"local": transport(fake_llama_server(reply=local_reply))}
    with ConversationStore.open(tmp_path / "pins.db", synthetic=True) as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name], environ={}),
                                source_guards=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=PORT)),
                                     base_url=ORIGIN) as client:

            async def call(method: str, path: str, body: Any = None, *, status: int = 200) -> Any:
                response = await client.request(method, path, json=body)
                assert response.status_code == status, (path, response.text)
                streamed = response.headers["content-type"].startswith("text/event-stream")
                return {"sse": response.text} if streamed else response.json()

            general = await call("POST", "/api/memory", {"text": PINNED, "language": "es"}, status=201)
            await call("POST", "/api/memory", {"text": "The spare key is under the blue pot"}, status=201)
            rule = await call("POST", "/api/memory", {"text": GARDEN_RULE, "project": "garden"}, status=201)
            east = await call("POST", "/api/memory", {"text": "The greenhouse faces east", "project": "garden"},
                              status=201)
            out["pin"] = await call("POST", f"/api/memory/{general['id']}/pin")
            await call("POST", f"/api/memory/{rule['id']}/pin")
            out["pin_refused"] = await call("POST", f"/api/memory/{east['id']}/pin", status=400)
            out["unpin"] = await call("POST", f"/api/memory/{rule['id']}/unpin")
            await call("POST", f"/api/memory/{rule['id']}/pin")
            out["pins"] = await call("GET", "/api/memory/pins")
            out["memory_pinned"] = await call("GET", "/api/memory")

            plain = (await call("POST", "/api/conversations", {"web_mode": "off"}, status=201))["id"]
            out["stream_pinned"] = await call("POST", f"/api/conversations/{plain}/messages",
                                              {"text": "How do I configure a reverse proxy?", "binding": "local"})
            out["conversation_pinned"] = await call("GET", f"/api/conversations/{plain}")
            turn = out["conversation_pinned"]["turns"][0]["id"]
            out["diagnostics_pinned"] = await call("GET", f"/api/turns/{turn}/diagnostics")
            off = (await call("POST", "/api/conversations", {"web_mode": "off", "memory_enabled": False},
                              status=201))["id"]
            out["stream_pinned_off"] = await call("POST", f"/api/conversations/{off}/messages",
                                                  {"text": "How do I configure a reverse proxy?", "binding": "local"})
        await controller.shutdown()
    return out


async def test_the_interface_fixtures_match_the_api(tmp_path, request):
    recorded = scrubbed(await record_session(tmp_path))

    # The session itself: what the interface's tests rely on.
    assert [e["event"] for e in sse_events(recorded["stream_failed"]["sse"])][-1] == "failed"
    assert [e["event"] for e in sse_events(recorded["stream_cancelled"]["sse"])][-1] == "cancelled"
    first = recorded["conversation"]["turns"][0]
    assert {c["status"] for c in first["citations"]} >= {"current", "unknown"}
    assert first["check"]["unsupported"] >= 1 and first["memory_used"]
    assert [a["status"] for a in recorded["diagnostics"]["attempts"]] == ["failed", "completed"]
    assert recorded["diagnostics_local"]["attempts"][0]["server"] is not None
    assert recorded["maintenance"]["pending_events"] >= 1 and recorded["maintenance_problem"]["problem"]
    assert any(m["canonical_derived"] for m in recorded["memory"]["memory"])
    assert any(b["ready"] is False for b in recorded["bindings"]["bindings"])
    assert recorded["feedback_refused"]["error"]["code"] == "feedback_refused"
    sent = next(e["data"] for e in sse_events(recorded["stream_with_example"]["sse"]) if e["event"] == "turn")
    assert [r["id"] for r in sent["memory"]["exemplars"]] == [recorded["feedback_example"]["memory"]["id"]]
    assert [r["kind"] for r in recorded["conversation_with_example"]["turns"][0]["memory_used"]] == ["exemplar"]
    assert first["feedback"]["mark_good_refused"] and first["feedback"]["correct_refused"] is None
    assert [t["feedback"]["given"] != [] for t in recorded["conversation"]["turns"]] == [False, True, True, True]
    off = recorded["conversation_memory_off"]["turns"][0]["feedback"]
    assert off["correct_refused"] and off["mark_good_refused"]
    assert {m["outcome"] for m in recorded["memory_exemplars"]["memory"]} == {"corrected", "approved"}
    assert recorded["verify_counting"]["verification"]["outcome"] == "exact"
    swap = next(e["data"] for e in sse_events(recorded["stream_detected_swap"]["sse"]) if e["event"] == "turn")
    notice = "llama-server now serves Orchard-3B-Q8_0.gguf (was Garden-7B-Q4_K_M.gguf)"
    assert swap["notices"] == recorded["diagnostics_detected"]["notices"] == [notice]
    assert [(t["model_id"], t["notices"]) for t in recorded["conversation_detected"]["turns"]] == [
        ("Garden-7B-Q4_K_M.gguf", []), ("Orchard-3B-Q8_0.gguf", [notice])]
    assert recorded["local_models"]["server"]["started_by"] is None
    assert [m["name"] for m in recorded["local_models"]["models"]] == ["Garden-7B-Q4_K_M.gguf", "Orchard-3B-Q8_0.gguf"]
    failed = recorded["local_models_failed"]["error"]
    assert (failed["code"], failed["exit_status"], failed["log"][-1]) == (
        "start_failed", 1, "fixture llama-server: failed to load model")
    assert recorded["local_models_refused"]["error"]["code"] == "load_refused"
    loaded = recorded["local_models_load"]
    assert loaded["local_models"]["server"]["started_by"] == "app" and loaded["binding"]["ready"] is True
    assert [m["loaded"] for m in loaded["local_models"]["models"]] == [False, True]
    detected = next(b for b in recorded["bindings"]["bindings"] if b["name"] == "detected")
    assert detected["model"]["file"] == "Orchard-3B-Q8_0.gguf" and detected["counting_basis"] == "not verified"
    # T44: a pin, its refusal past a scope's limit, an unpin, and turns that sent a pin or said why none went.
    assert recorded["pin"]["pinned"] is True and recorded["pin"]["pin_usage"]["used"] == len(PINNED)
    assert recorded["pin_refused"]["error"]["code"] == "invalid_memory"
    assert "over the limit of 1000 (995 used now)" in recorded["pin_refused"]["error"]["message"]
    assert recorded["unpin"]["pinned"] is False and recorded["unpin"]["pin_usage"]["used"] == 0
    assert [(s["scope"], s["used"]) for s in recorded["pins"]["scopes"]] == [("General", len(PINNED)),
                                                                             ("project garden", 995)]
    assert sum(m["pinned"] for m in recorded["memory_pinned"]["memory"]) == 2
    pinned = next(e["data"] for e in sse_events(recorded["stream_pinned"]["sse"]) if e["event"] == "turn")
    assert len(pinned["pinned"]["sent"]) == 1 and pinned["pinned"]["tokens"] is not None
    assert len(recorded["conversation_pinned"]["turns"][0]["pinned_used"]) == 1
    assert len(recorded["diagnostics_pinned"]["attempts"][0]["pinned_sent"]) == 1
    off = next(e["data"] for e in sse_events(recorded["stream_pinned_off"]["sse"]) if e["event"] == "turn")
    assert off["pinned"] == {"sent": [], "label": "off for this conversation", "tokens": None}
    text = json.dumps(recorded)
    assert str(tmp_path) not in text and "/Users/" not in text  # nothing from this machine's file system
    assert socket.gethostname() not in text and f'"{os.getpid()}"' not in text and f": {os.getpid()}," not in text

    if request.config.getoption("--update-ui-fixtures"):
        FIXTURES.mkdir(parents=True, exist_ok=True)
        for old in FIXTURES.glob("*.json"):
            if old.stem not in recorded:
                old.unlink()
        for name, value in recorded.items():
            (FIXTURES / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")
        return

    problems = []
    committed = {p.stem for p in FIXTURES.glob("*.json")}
    for name in sorted(set(recorded) | committed):
        if name not in committed:
            problems.append(f"{name}: no committed fixture")
            continue
        if name not in recorded:
            problems.append(f"{name}: committed but no longer recorded")
            continue
        old = comparable(name, json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))
        new = comparable(name, recorded[name])
        problems.extend(f"{name}: {d}" for d in differences(old, new))
    assert not problems, ("the API no longer matches the interface's fixtures; update the interface and run "
                          "`uv run pytest tests/test_ui_fixtures.py --update-ui-fixtures`:\n" + "\n".join(problems))


def test_shapes_merge_list_items_and_mark_missing_keys():
    a = shape([{"x": 1, "y": None}, {"x": "s"}])
    assert a == {"list": {"dict": {"x": {"types": ["number", "string"]}, "y": {"types": ["missing", "null"]}}}}
    assert differences(shape({"a": 1}), shape({"b": 1})) == ["$.dict.a: gone", "$.dict.b: new"]
