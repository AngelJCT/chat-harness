"""Load a model you pick (T13b): the model list, and llama-server started and stopped by the app.

The server is a fake `llama-server` executable (tests/fake_llama_server.py), a real process on a free loopback
port, reached over real HTTP. Covered: start, stop, and the forced stop; the startup deadline, and a crash with
its log lines; the busy refusals and a server the app did not start; the recorded process after a restart;
stopping on shutdown; a server that exits on its own; folder scans (split files, projectors, a symbolic link that
leaves the folder); the configuration rules; the API. Model files, paths, and contexts are synthetic.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.config import LocalModelsSettings, parse_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError
import chat_harness.local_models as local_runtime
from chat_harness.local_models import RECORD, LoadRefused, LocalModels, StartFailed, _spawn, scan
from chat_harness.pool import Busy
from chat_harness.providers.llama_server import LlamaServerError
from chat_harness.storage.store import ConversationStore
from support import drain, finished_pid, make_binding

pytestmark = pytest.mark.anyio

FAKE = Path(__file__).with_name("fake_llama_server.py")
DETECT = {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}
ORIGIN = "http://127.0.0.1:8765"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gguf(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + bytes(size - 4))  # synthetic bytes; nothing reads them but the fake server's -m
    return path


@pytest.fixture
def folder(tmp_path) -> Path:
    root = tmp_path / "models"
    gguf(root / "fixture-pub" / "Garden-7B" / "Garden-7B-Q4_K_M.gguf", 1000)
    gguf(root / "fixture-pub" / "Orchard-3B" / "Orchard-3B-Q8_0.gguf", 700)
    return root


@pytest.fixture
def executable(tmp_path) -> Path:
    exe = tmp_path / "bin" / "llama-server"
    exe.parent.mkdir()
    exe.write_text(f"#!{sys.executable}\n" + FAKE.read_text(encoding="utf-8"), encoding="utf-8")
    exe.chmod(0o755)
    return exe


@pytest.fixture
def port() -> int:
    return free_port()


def binding_for(port: int, **execution):
    # Fixture policy values, not measurements of any model.
    return make_binding("local", model=DETECT, execution=execution,
                        connection={"base_url": f"http://127.0.0.1:{port}/v1"},
                        llama_server={"base_url": f"http://127.0.0.1:{port}"})


def settings_for(port: int, folder: Path, executable: Path, *extra: str, startup: float = 10, stop: float = 2,
                 ctx: int = 4096) -> LocalModelsSettings:
    # Fixture policy values and launch flags, not measurements.
    return LocalModelsSettings(binding="local", folders=[str(folder)], executable=str(executable),
                               args=["--host", "127.0.0.1", "--port", str(port), "--ctx-size", str(ctx),
                                     "--parallel", "1", "--no-webui", *extra],
                               startup_deadline_s=startup, stop_deadline_s=stop)


class Harness:
    def __init__(self, tmp_path: Path, port: int, folder: Path, executable: Path, *extra: str, spawn=None,
                 **options) -> None:
        self.binding = binding_for(port)
        self.settings = settings_for(port, folder, executable, *extra, **options)
        self.data = tmp_path / "data"
        self.store = ConversationStore.open(tmp_path / "chat.db")
        self.models = LocalModels(self.settings, self.binding, data_dir=self.data, spawn=spawn)
        self.controller = Controller(self.store, {"local": self.binding}, local_models=self.models)

    def path(self, name: str) -> str:
        return next(m.path for m in self.models.models()[0] if m.name == name)

    async def close(self) -> None:
        await self.controller.shutdown()
        self.store.close()


@pytest.fixture
async def harness(tmp_path, port, folder, executable):
    made: list[Harness] = []

    def make(*extra: str, **options) -> Harness:
        made.append(Harness(tmp_path, port, folder, executable, *extra, **options))
        return made[-1]

    yield make
    for h in made:
        await h.close()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def spawn_until_first_line(log: Path, argv: list[str], log_fd: int):
    # The startup deadline is counted from spawn's return, and a newly written executable has taken over a second
    # to print its first line on this Mac; so return only once the log holds that line, or the process has exited.
    process = await _spawn(argv, log_fd)
    bound = asyncio.get_running_loop().time() + 30  # a test wait, not a measurement
    while process.returncode is None and b"\n" not in log.read_bytes():
        if asyncio.get_running_loop().time() > bound:
            process.kill()
            await process.wait()
            pytest.fail(f"the fake llama-server wrote no first line to {log} within 30 s of being spawned")
        await asyncio.sleep(0.02)
    return process


async def answer(controller: Controller, conversation_id: str, text: str = "hello there"):
    turn = await controller.new_turn(conversation_id, text, "local")
    try:
        stream = turn.dispatch()
        await drain(stream)
    finally:
        controller.release(turn)
    return turn, stream.result


# --- the model list ---------------------------------------------------------------------------------


def test_the_list_has_each_gguf_once_with_its_size_and_leaves_out_projectors_and_links_that_leave(tmp_path, folder):
    split = folder / "fixture-pub" / "Big-70B"
    for part in (1, 2, 3):
        gguf(split / f"Big-70B-Q4_K_M-0000{part}-of-00003.gguf", 100 * part)
    gguf(folder / "fixture-pub" / "Garden-7B" / "mmproj-Garden-7B-f16.gguf", 50)
    outside = gguf(tmp_path / "elsewhere" / "Outside-1B.gguf", 10)
    (folder / "Outside-link.gguf").symlink_to(outside)
    (folder / "linked-folder").symlink_to(outside.parent, target_is_directory=True)  # not followed
    (folder / "Garden-link.gguf").symlink_to(folder / "fixture-pub" / "Garden-7B" / "Garden-7B-Q4_K_M.gguf")
    (folder / "notes.txt").write_text("not a model")

    models, problems = scan([str(folder), str(tmp_path / "missing")])

    assert [(m.name, m.size_bytes, m.parts, m.parts_found) for m in models] == [
        ("Big-70B-Q4_K_M-00001-of-00003.gguf", 600, 3, 3),  # listed once, by its first part, with every part's size
        ("Garden-7B-Q4_K_M.gguf", 1000, None, None),  # its link inside the folder points to the same file
        ("Orchard-3B-Q8_0.gguf", 700, None, None),
    ]
    assert all(m.folder == str(folder) for m in models)
    assert problems == [f"folder not found: {tmp_path / 'missing'}"]


async def test_a_path_not_in_the_list_cannot_be_loaded(harness, tmp_path, folder):
    h = harness()
    outside = gguf(tmp_path / "elsewhere" / "Outside-1B.gguf", 10)
    (folder / "Outside-link.gguf").symlink_to(outside)
    for path in (str(outside), str(folder / "Outside-link.gguf"), str(folder / "fixture-pub")):
        with pytest.raises(LoadRefused, match="is not in the model list"):
            await h.controller.load_model(path)
    assert not h.models.running() and h.controller.pool.loading is None


# --- start, switch, stop -------------------------------------------------------------------------------


async def test_load_starts_the_server_and_a_second_load_stops_it_and_starts_the_new_one(harness):
    h = harness()
    garden, orchard = h.path("Garden-7B-Q4_K_M.gguf"), h.path("Orchard-3B-Q8_0.gguf")
    conversation = h.store.create_conversation().id

    model, lines, problem = await h.controller.load_model(garden)
    first = h.models.process.pid
    assert problem is None and model.name == "Garden-7B-Q4_K_M.gguf"
    assert lines == [f"started llama-server (pid {first}) with Garden-7B-Q4_K_M.gguf; /props reports it"]
    assert h.controller.identity("local").model_path == garden
    record = json.loads((h.data / RECORD).read_text())
    assert record["pid"] == first and record["argv"][1:3] == ["-m", garden] and record["owner_pid"] == os.getpid()
    assert (os.stat(h.data / RECORD).st_mode & 0o777, os.stat(h.models.log_path).st_mode & 0o777) == (0o600, 0o600)
    assert "loading model" in h.models.log_path.read_text()

    status = await h.models.status()
    assert status["server"]["started_by"] == "app" and status["server"]["serving_file"] == "Garden-7B-Q4_K_M.gguf"
    assert [m["loaded"] for m in status["models"]] == [True, False]

    turn, result = await answer(h.controller, conversation)
    assert result.text == "fake reply from Garden-7B-Q4_K_M.gguf" and h.store.get_turn(turn.turn_id).model_id == (
        "Garden-7B-Q4_K_M.gguf")

    _, lines, _ = await h.controller.load_model(orchard)
    second = h.models.process.pid
    assert lines[0].startswith(f"stopped llama-server (pid {first}, Garden-7B-Q4_K_M.gguf): it was stopped by "
                               "signal 15 (SIGTERM)")
    assert not alive(first) and second != first and json.loads((h.data / RECORD).read_text())["pid"] == second

    turn, result = await answer(h.controller, conversation, "and now?")
    assert result.text == "fake reply from Orchard-3B-Q8_0.gguf"
    assert turn.notices == ["llama-server now serves Orchard-3B-Q8_0.gguf (was Garden-7B-Q4_K_M.gguf)"]
    assert h.models.exited is None  # stopped by the app, not exited on its own


async def test_a_server_that_ignores_sigterm_is_killed_after_the_stop_deadline(harness):
    h = harness("--fixture-ignore-term", stop=0.5)
    await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))
    first = h.models.process.pid

    _, lines, _ = await h.controller.load_model(h.path("Orchard-3B-Q8_0.gguf"))

    assert "it was stopped by signal 9 (SIGKILL)" in lines[0] and not alive(first)


async def test_stopping_serve_stops_the_server_it_started(harness):
    h = harness()
    app = create_app(h.controller, port=8765)
    async with app.router.lifespan_context(app):
        await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))
        pid = h.models.process.pid
        assert alive(pid)
    assert not alive(pid) and not (h.data / RECORD).exists() and h.models.exited is None


# --- failed starts ------------------------------------------------------------------------------------------


async def test_a_crash_is_reported_with_its_exit_status_and_log_lines_and_not_retried(harness):
    h = harness("--fixture-crash", "3")

    with pytest.raises(StartFailed) as failed:
        await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))

    assert failed.value.exit_status == 3
    assert failed.value.log == ["fake llama-server: loading model " + h.path("Garden-7B-Q4_K_M.gguf"),
                                "fake llama-server: failed to load model"]
    assert str(failed.value).startswith("llama-server exited with status 3 before it reported Garden-7B-Q4_K_M.gguf")
    assert h.models.process is None and not (h.data / RECORD).exists() and h.controller.pool.loading is None
    with pytest.raises(LlamaServerError, match=r"exited with status 3 at .*; Load a model to start it again"):
        await h.controller.prepare("local")  # the binding is not ready, with the exit


async def test_a_server_that_does_not_report_its_model_by_the_startup_deadline_is_stopped(harness):
    h = harness("--fixture-start-delay", "30", startup=1,
                spawn=lambda argv, fd: spawn_until_first_line(h.models.log_path, argv, fd))

    with pytest.raises(StartFailed, match=r"did not report Garden-7B-Q4_K_M.gguf within startup_deadline_s 1 s, "
                                          r"so it was stopped: it was stopped by signal 15") as failed:
        await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))

    assert failed.value.exit_status == -signal.SIGTERM and failed.value.log[0].startswith("fake llama-server: loading")
    assert not h.models.running() and (await h.models.probe()) == (False, None)
    assert "Load a model to start it again" in h.models.exit_note()


async def test_a_server_that_exits_on_its_own_makes_the_binding_not_ready_with_its_exit_status(harness):
    h = harness()
    await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))
    pid = h.models.process.pid

    os.kill(pid, signal.SIGKILL)
    await asyncio.wait_for(h.models._watch, 5)

    note = f"llama-server started by the app with Garden-7B-Q4_K_M.gguf (pid {pid}) was stopped by signal 9 (SIGKILL)"
    assert h.models.exit_note().startswith(note) and not (h.data / RECORD).exists()
    async with client(h.controller) as c:
        local = (await c.get("/api/bindings")).json()["bindings"][0]
        status = (await c.get("/api/local-models")).json()
    assert local["ready"] is False and note in local["problem"]
    assert status["server"]["started_by"] is None and status["exited"]["status"] == -9


async def test_a_loaded_model_whose_context_cannot_take_the_profile_is_loaded_but_not_ready(harness):
    h = harness(ctx=64)  # reserve 64 + margin 32 leave no input room

    model, _, problem = await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))

    assert h.models.running() and "cut to the slot context 64, leaves no input room" in problem


# --- external runtime command verification ---------------------------------------------------------------


def test_matches_runtime_command_only_for_the_configured_runtime():
    assert local_runtime._matches_runtime_command("llama-server", "/opt/bin/llama-server -m /models/x.gguf")
    assert not local_runtime._matches_runtime_command("llama-server", "python3 /opt/bin/llama-server -m /models/x.gguf")
    assert local_runtime._matches_runtime_command("mlx", "/opt/bin/mlx_lm.server --model /models/x")
    assert local_runtime._matches_runtime_command("mlx", "python3 -m mlx_lm.server --model /models/x")
    assert local_runtime._matches_runtime_command("mlx", "python3 -m mlx_lm server --model /models/x")
    assert local_runtime._matches_runtime_command("lamq", "/opt/bin/lamq serve /models/packed --context 8192")
    assert not local_runtime._matches_runtime_command("lamq", "/opt/bin/lamq inspect /models/packed")
    for runtime in ("llama-server", "mlx", "lamq"):
        assert not local_runtime._matches_runtime_command(runtime, "python3 -m http.server 8080")
        assert not local_runtime._matches_runtime_command(runtime, "nginx -g daemon-off")


# --- refusals -------------------------------------------------------------------------------------------------


async def test_load_is_refused_while_an_answer_maintenance_a_verification_or_another_load_holds_the_pool(harness):
    h = harness("--fixture-start-delay", "0.6")
    garden = h.path("Garden-7B-Q4_K_M.gguf")
    pool = h.controller.pool

    await pool.claim_answer("conv_fixture")
    with pytest.raises(Busy, match="busy with conversation conv_fixture"):
        await h.controller.load_model(garden)
    pool.release_answer("conv_fixture")

    assert pool.try_maintenance()
    with pytest.raises(Busy, match="maintenance call"):
        await h.controller.load_model(garden)
    pool.release_maintenance()

    pool.claim_verification("local")
    with pytest.raises(Busy, match="verifying counting"):
        await h.controller.load_model(garden)
    pool.release_verification()

    loading = asyncio.create_task(h.controller.load_model(garden))
    await asyncio.sleep(0.2)
    with pytest.raises(Busy, match="busy loading Garden-7B-Q4_K_M.gguf"):
        await h.controller.load_model(h.path("Orchard-3B-Q8_0.gguf"))
    with pytest.raises(Busy, match="busy loading Garden-7B-Q4_K_M.gguf"):  # and an answer is refused meanwhile
        await h.controller.new_turn(h.store.create_conversation().id, "hello", "local")
    assert not pool.try_maintenance()
    await loading
    assert pool.loading is None and h.models.running()


async def test_load_is_refused_while_a_server_the_app_did_not_start_answers_on_the_port(harness, executable, port):
    h = harness()
    yours = subprocess.Popen([str(executable), "-m", "/models/yours/Yours-1B.gguf", "--host", "127.0.0.1", "--port",
                              str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if (await h.models.probe())[0]:
                break
            await asyncio.sleep(0.05)
        status = await h.models.status()
        assert (status["server"]["started_by"], status["server"]["serving_file"]) == ("you", "Yours-1B.gguf")

        with pytest.raises(LoadRefused, match=rf"a llama-server the app did not start answers at http://127.0.0.1:"
                                              rf"{port}, serving Yours-1B.gguf; stop it yourself first"):
            await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))
        assert yours.poll() is None  # never stopped by the app
    finally:
        yours.terminate()
        yours.wait(5)


# --- the recorded process ------------------------------------------------------------------------------------


async def test_a_server_left_by_an_earlier_run_is_shown_with_stop_and_never_adopted(harness):
    first = harness()
    await first.controller.load_model(first.path("Garden-7B-Q4_K_M.gguf"))
    pid = first.models.process.pid
    first.models.process = None  # as if that `serve` ended without stopping it (a crash, kill -9)

    later = harness()
    assert later.models.earlier.pid == pid
    status = await later.models.status()
    assert (status["server"]["started_by"], status["server"]["pid"]) == ("earlier", pid)
    with pytest.raises(LoadRefused, match=rf"started by an earlier run still runs Garden-7B-Q4_K_M.gguf \(pid {pid}\);"
                                          " Stop it first"):
        await later.controller.load_model(later.path("Orchard-3B-Q8_0.gguf"))
    assert alive(pid)

    lines = await later.controller.stop_earlier_server()
    assert lines == [f"stopped llama-server from an earlier run (pid {pid}, Garden-7B-Q4_K_M.gguf) with SIGTERM"]
    await asyncio.wait_for(first.models._watch, 5)  # this test process is its parent, and reaps it
    assert not alive(pid) and not (later.data / RECORD).exists() and later.models.earlier is None
    await later.controller.load_model(later.path("Orchard-3B-Q8_0.gguf"))
    assert later.models.running()


def write_record(data: Path, **fields) -> None:
    data.mkdir(parents=True, exist_ok=True)
    record = {"pid": 1, "argv": ["llama-server"], "model": "/models/x.gguf", "started_at": "t",
              "owner_host": socket.gethostname(), "owner_pid": os.getpid(), **fields}
    (data / RECORD).write_text(json.dumps(record))


async def test_a_record_whose_process_ended_or_runs_another_command_is_cleared(tmp_path, harness):
    for pid in (finished_pid(), os.getpid()):  # gone; alive, but running pytest, not the recorded command
        write_record(tmp_path / "data", pid=pid)
        h = harness()
        assert h.models.earlier is None and not (tmp_path / "data" / RECORD).exists()


async def test_a_server_recorded_by_another_running_serve_cannot_be_stopped_here(harness, tmp_path, executable, port):
    owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    server = subprocess.Popen([str(executable), "-m", "/models/fixture/Garden.gguf", "--host", "127.0.0.1", "--port",
                               str(port)], stdout=subprocess.DEVNULL)
    try:
        write_record(tmp_path / "data", pid=server.pid, owner_pid=owner.pid,
                     argv=[str(executable), "-m", "/models/fixture/Garden.gguf", "--host", "127.0.0.1", "--port",
                           str(port)])
        h = harness()
        assert (await h.models.status())["server"]["started_by"] == "other"
        with pytest.raises(LoadRefused, match=rf"another chat-harness process \(serve pid {owner.pid}\)"):
            await h.controller.stop_earlier_server()
        with pytest.raises(LoadRefused, match="another chat-harness process"):
            await h.controller.load_model(h.path("Garden-7B-Q4_K_M.gguf"))
        assert server.poll() is None
    finally:
        for p in (owner, server):
            p.kill()
            p.wait(5)


# --- configuration -----------------------------------------------------------------------------------------------


def config(local_models: dict, **binding) -> dict:
    local = {"connection": {"base_url": "http://127.0.0.1:8080/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
             "model": {"detect": True},
             "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 64, "attempt_deadline_s": 5,
                           "working_limit_tokens": 4096, "safety_margin_tokens": 32},
             "llama_server": {"base_url": "http://127.0.0.1:8080"}}
    for section, values in binding.items():
        local[section] = {**local[section], **values}
    settings = {"binding": "local", "folders": ["~/models"], "executable": "llama-server",
                "args": ["--host", "127.0.0.1", "--port", "8080"], "startup_deadline_s": 60, "stop_deadline_s": 10,
                **local_models}
    return {"bindings": {"local": local}, "local_models": settings}


def test_a_valid_local_models_section_reads_its_host_and_port():
    settings = parse_config(config({"args": ["--host=127.0.0.1", "--port", "8080", "--ctx-size", "8192"]})).local_models
    assert (settings.host, settings.port) == ("127.0.0.1", 8080)


@pytest.mark.parametrize("local_models, binding, error", [
    ({"binding": "other"}, {}, "is not a configured binding"),
    ({}, {"model": {"detect": False, "model_id": "m"}}, "must set model.detect = true"),
    ({}, {"llama_server": {"base_url": "http://127.0.0.1:9090"}}, r"llama_server.base_url .* does not match"),
    ({}, {"connection": {"base_url": "http://localhost:8080/v1"}}, r"connection.base_url .* does not match"),
    ({"args": ["--port", "8080"]}, {}, "needs --host"),
    ({"args": ["--host", "127.0.0.1"]}, {}, "needs --port"),
    ({"args": ["--host", "0.0.0.0", "--port", "8080"]}, {}, "one loopback host only"),
    ({"args": ["--host", "127.0.0.1", "--port", "8080", "-m", "x.gguf"]}, {}, r"must not choose the model \(-m\)"),
    ({"args": ["--host", "127.0.0.1", "--port", "8080", "--alias=x"]}, {}, r"\(--alias\)"),
    ({"args": ["--host", "127.0.0.1", "--port", "8080", "--models-dir", "/m"]}, {}, r"\(--models-dir\)"),
    ({"startup_deadline_s": None}, {}, "startup_deadline_s"),
    ({"stop_deadline_s": 0}, {}, "stop_deadline_s"),
])
def test_the_local_models_section_is_refused_when_it_cannot_serve_its_binding(local_models, binding, error):
    data = config(local_models, **binding)
    data["local_models"] = {k: v for k, v in data["local_models"].items() if v is not None}
    with pytest.raises(ConfigError, match=error):
        parse_config(data)


# --- API ---------------------------------------------------------------------------------------------------------------


def client(controller: Controller) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=8765)), base_url=ORIGIN)


async def test_the_api_lists_loads_and_refuses_with_reasons(harness):
    h = harness()
    garden = h.path("Garden-7B-Q4_K_M.gguf")
    async with client(h.controller) as c:
        listed = (await c.get("/api/local-models")).json()
        assert listed["configured"] is True and listed["server"]["started_by"] is None
        assert [(m["name"], m["size_bytes"], m["loaded"]) for m in listed["models"]] == [
            ("Garden-7B-Q4_K_M.gguf", 1000, False), ("Orchard-3B-Q8_0.gguf", 700, False)]

        loaded = await c.post("/api/local-models/load", json={"path": garden})
        body = loaded.json()
        assert loaded.status_code == 200 and body["loaded"] == garden
        assert body["binding"]["ready"] is True and body["binding"]["model"]["file"] == "Garden-7B-Q4_K_M.gguf"
        assert body["local_models"]["server"]["started_by"] == "app"

        refused = await c.post("/api/local-models/load", json={"path": "/nowhere/x.gguf"})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "load_refused"
        nothing = await c.post("/api/local-models/stop")
        assert nothing.status_code == 409 and "no llama-server recorded" in nothing.json()["error"]["message"]

        unloaded = await c.post("/api/local-models/unload")
        assert unloaded.status_code == 200, unloaded.text
        assert unloaded.json()["local_models"]["server"]["started_by"] is None
        again = await c.post("/api/local-models/unload")
        assert again.status_code == 409 and "no app-started local model" in again.json()["error"]["message"]


async def wait_external(models: LocalModels) -> None:
    for _ in range(100):
        if (await models.probe())[0]:
            return
        await asyncio.sleep(0.05)
    pytest.fail("external fixture server did not answer")


def patch_verified_external(monkeypatch, process: subprocess.Popen, command: str, *, pids=None, uid=None) -> None:
    monkeypatch.setattr(local_runtime, "_listening_loopback_pids", lambda port: [process.pid] if pids is None else pids)
    monkeypatch.setattr(local_runtime, "_uid_of", lambda pid: os.getuid() if uid is None else uid)
    monkeypatch.setattr(local_runtime, "_command_of",
                        lambda pid: command if pid == process.pid and process.poll() is None else None)


async def test_the_api_stops_a_verified_external_server_only_after_confirmation_path(harness, executable, port,
                                                                                     monkeypatch):
    h = harness()
    yours = subprocess.Popen([str(executable), "-m", "/models/yours/Yours-1B.gguf", "--host", "127.0.0.1", "--port",
                              str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await wait_external(h.models)
        command = f"llama-server -m /models/yours/Yours-1B.gguf --host 127.0.0.1 --port {port}"
        patch_verified_external(monkeypatch, yours, command)
        async with client(h.controller) as c:
            status = (await c.get("/api/local-models")).json()
            assert status["server"]["started_by"] == "you"
            assert status["server"]["pid"] == yours.pid and status["server"]["stoppable_external"] is True

            garden = h.path("Garden-7B-Q4_K_M.gguf")
            refused = await c.post("/api/local-models/load", json={"path": garden})
            assert refused.status_code == 409 and "stop it yourself first" in refused.json()["error"]["message"]
            assert yours.poll() is None  # Load never silently stops the external server.

            stopped = await c.post("/api/local-models/stop-external")
            assert stopped.status_code == 200, stopped.text
            assert stopped.json()["lines"] == [
                f"stopped external llama-server (pid {yours.pid}, Yours-1B.gguf) with SIGTERM"]
            assert stopped.json()["local_models"]["server"]["started_by"] is None
            assert h.controller.pool.loading is None

            loaded = await c.post("/api/local-models/load", json={"path": garden})
            assert loaded.status_code == 200, loaded.text  # the stop released the pool and freed the port
    finally:
        if yours.poll() is None:
            yours.terminate()
        yours.wait(5)


@pytest.mark.parametrize("case", ["wrong executable", "other uid", "ambiguous pids"])
async def test_stop_external_refuses_without_one_verified_user_owned_runtime(harness, executable, port, monkeypatch,
                                                                             case):
    h = harness()
    yours = subprocess.Popen([str(executable), "-m", "/models/yours/Yours-1B.gguf", "--host", "127.0.0.1", "--port",
                              str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await wait_external(h.models)
        command = f"llama-server -m /models/yours/Yours-1B.gguf --host 127.0.0.1 --port {port}"
        if case == "wrong executable":
            patch_verified_external(monkeypatch, yours, "python3 -m http.server")
        elif case == "other uid":
            patch_verified_external(monkeypatch, yours, command, uid=os.getuid() + 1)
        else:
            patch_verified_external(monkeypatch, yours, command, pids=[yours.pid, yours.pid + 1])
            monkeypatch.setattr(local_runtime, "_command_of", lambda pid: command if process_is_alive_for_test(yours, pid) else None)
        async with client(h.controller) as c:
            refused = await c.post("/api/local-models/stop-external")
        assert refused.status_code == 409
        assert "cannot verify a single user-owned llama-server" in refused.json()["error"]["message"]
        assert yours.poll() is None and h.controller.pool.loading is None
    finally:
        yours.terminate()
        yours.wait(5)


def process_is_alive_for_test(process: subprocess.Popen, pid: int) -> bool:
    return pid in (process.pid, process.pid + 1)


async def test_the_api_returns_a_failed_start_with_its_exit_status_and_log(harness):
    h = harness("--fixture-crash", "3")
    async with client(h.controller) as c:
        failed = await c.post("/api/local-models/load", json={"path": h.path("Garden-7B-Q4_K_M.gguf")})
    error = failed.json()["error"]
    assert failed.status_code == 502 and error["code"] == "start_failed" and error["exit_status"] == 3
    assert error["log"][-1] == "fake llama-server: failed to load model"


async def test_without_a_local_models_section_nothing_is_loaded(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        controller = Controller(store, {"local": binding_for(8080)})
        async with client(controller) as c:
            assert (await c.get("/api/local-models")).json()["configured"] is False
            refused = await c.post("/api/local-models/load", json={"path": "/models/x.gguf"})
        assert refused.status_code == 409 and "[local_models]" in refused.json()["error"]["message"]


def test_matches_runtime_command_and_listening_loopback_pids(monkeypatch):
    assert local_runtime._matches_runtime_command("lamq", "/opt/venv/bin/python3.13 /opt/venv/bin/lamq serve -m /m")
    assert not local_runtime._matches_runtime_command("lamq", "python3 /opt/venv/bin/lamq list")
    assert local_runtime._matches_runtime_command("mlx", "python3.13 -W ignore -m mlx_lm.server --port 8080")
    assert local_runtime._matches_runtime_command("mlx", "/usr/bin/python3 /venv/bin/mlx_lm.server --port 8080")
    assert not local_runtime._matches_runtime_command("mlx", "python3 evil.py mlx_lm.server")

    def fake_lsof(stdout: str):
        return subprocess.CompletedProcess(["lsof"], 0, stdout=stdout, stderr="")

    monkeypatch.setattr(local_runtime.subprocess, "run", lambda *a, **k: fake_lsof("p123\nn*:8080\n"))
    assert local_runtime._listening_loopback_pids(8080) == []
    monkeypatch.setattr(local_runtime.subprocess, "run", lambda *a, **k: fake_lsof("p123\nn0.0.0.0:8080\n"))
    assert local_runtime._listening_loopback_pids(8080) == []
    monkeypatch.setattr(local_runtime.subprocess, "run", lambda *a, **k: fake_lsof("p123\n"))
    assert local_runtime._listening_loopback_pids(8080) == []
    monkeypatch.setattr(local_runtime.subprocess, "run", lambda *a, **k: fake_lsof("p123\nn127.0.0.1:8080\n"))
    assert local_runtime._listening_loopback_pids(8080) == [123]
    monkeypatch.setattr(local_runtime.subprocess, "run", lambda *a, **k: fake_lsof("p123\nn[::1]:8080\n"))
    assert local_runtime._listening_loopback_pids(8080) == [123]


async def test_external_pid_refuses_sibling_chat_harness_parent_and_pid_mismatch(tmp_path, monkeypatch):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"gguf")
    cfg = LocalModelsSettings(
        binding="local", executable=sys.executable, folders=[str(tmp_path)],
        args=["--host", "127.0.0.1", "--port", "8080"], startup_deadline_s=5, stop_deadline_s=5,
    )
    lm = LocalModels(cfg, binding_for(8080), data_dir=tmp_path)
    monkeypatch.setattr(local_runtime, "_listening_loopback_pids", lambda _port: [4242])
    monkeypatch.setattr(local_runtime, "_uid_of", lambda _pid: os.getuid())
    monkeypatch.setattr(local_runtime, "_ppid_of", lambda _pid: 3131)
    monkeypatch.setattr(
        local_runtime, "_command_of",
        lambda pid: "python3 -m chat_harness serve" if pid == 3131 else "llama-server --port 8080",
    )
    assert lm._external_pid() is None

    monkeypatch.setattr(local_runtime, "_command_of", lambda pid: "init" if pid == 3131 else "llama-server --port 8080")
    assert lm._external_pid() == (4242, "llama-server --port 8080")

    async def fake_probe():
        return True, {"model_path": str(model)}

    monkeypatch.setattr(lm, "probe", fake_probe)
    with pytest.raises(LoadRefused, match="changed"):
        await lm.stop_external(expected_pid=9999)
