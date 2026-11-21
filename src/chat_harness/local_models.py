"""Models `serve` loads (T13b, D15): GGUF files from configured folders, started as llama-server one at a time.

The list is read from the file system on every request: each `.gguf` file
under a folder (recursively), with its size. A split model is listed once, by
its first part; vision projectors are left out. A file whose real path is
outside every folder (a symbolic link that leaves it) is not listed, and so
cannot be loaded.

Loading stops the server this process started, if any, then starts
`executable -m <file> *args` as an argument list with no shell, its output in
`llama-server.log` in the data folder (the database's folder). It waits until
/props reports the file, within the startup deadline. A start that fails (the
process exits, or the deadline passes) is reported with its exit status and
the last lines of its log. There is no automatic retry or restart.

The app never stops a server it did not start. It refuses to load while a
server it did not start answers on the port. The process it started is
recorded in `llama-server.json` (pid and command line). Stopping `serve`
stops that server and clears the record; a record left behind by a run that
ended without stopping (a crash, `kill -9`) is shown at the next start while
its process still runs that command, with Stop offered. It is never adopted.
A server that exits on its own is reported with its exit status.

The controller holds the local generation pool around a load (pool.py), so a
load is refused while an answer, a maintenance call, a verification, or
another load runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import datetime as dt
import json
import os
import re
import shutil
import signal
import socket
import subprocess
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

import httpx

from chat_harness.config import Binding, LocalModelsSettings
from chat_harness.domain import HarnessError
from chat_harness.storage.store import owner_alive

LOG = "llama-server.log"
RECORD = "llama-server.json"
LOG_LINES = 20  # the last lines of the server's log shown with a failed start or an exit
READY_POLL_S = 0.25  # how often a starting server is asked for /props: a polling interval, not a measurement
GONE_POLL_S = 0.1  # the same, for a server from an earlier run that was signalled to stop

# UNVERIFIED: llama.cpp's gguf-split names the parts <name>-00001-of-00003.gguf, and llama-server loads every part
# from the first one.
_SPLIT = re.compile(r"^(?P<stem>.+)-(?P<part>\d{5})-of-(?P<total>\d{5})\.gguf$", re.IGNORECASE)
# UNVERIFIED: a vision projector's file name contains "mmproj" (as in LM Studio's folders and Hugging Face uploads).
_PROJECTOR = "mmproj"


class LoadRefused(HarnessError):
    pass


class StartFailed(HarnessError):
    """llama-server exited, or did not report the model within the startup deadline."""

    def __init__(self, message: str, *, exit_status: int | None, log: list[str]) -> None:
        super().__init__(message)
        self.exit_status = exit_status
        self.log = log


@dataclasses.dataclass(frozen=True)
class LocalModel:
    path: str  # as found under its folder; passed to llama-server as -m
    name: str
    folder: str  # the configured folder it was found in, expanded
    size_bytes: int  # read from the file system; for a split model, every part found
    parts: int | None = None  # a split model's part count, from its name
    parts_found: int | None = None


@dataclasses.dataclass(frozen=True)
class ServerRecord:
    """A llama-server process the app started, as `llama-server.json` keeps it."""

    pid: int
    argv: list[str]
    model: str
    started_at: str
    owner_host: str  # the `serve` process that started it
    owner_pid: int

    @property
    def file_name(self) -> str:
        return os.path.basename(self.model)


@dataclasses.dataclass(frozen=True)
class Exit:
    """A server the app started that exited without being stopped."""

    pid: int
    model: str
    status: int
    at: str
    log: list[str]

    def note(self) -> str:
        return (f"llama-server started by the app with {os.path.basename(self.model)} (pid {self.pid}) "
                f"{describe(self.status)} at {self.at}; Load a model to start it again")


class Process(Protocol):
    pid: int
    returncode: int | None

    async def wait(self) -> int: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawn = Callable[[list[str], int], Awaitable[Process]]


async def _spawn(argv: list[str], log_fd: int) -> Process:
    # Its own session: Ctrl-C in serve's terminal reaches serve, which stops the server itself.
    return await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=log_fd,
                                                stderr=asyncio.subprocess.STDOUT, start_new_session=True)


def describe(status: int | None) -> str:
    if status is None:
        return "is still running"
    if status < 0:
        with contextlib.suppress(ValueError):
            return f"was stopped by signal {-status} ({signal.Signals(-status).name})"
        return f"was stopped by signal {-status}"
    return f"exited with status {status}"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _inside(path: str, root: str) -> bool:
    return os.path.commonpath([path, root]) == root


def scan(folders: list[str]) -> tuple[list[LocalModel], list[str]]:
    """The GGUF files under the folders, and a problem line for each folder that cannot be read."""
    by_file: dict[str, LocalModel] = {}  # real path -> the entry listed for it
    problems: list[str] = []
    for folder in folders:
        root = os.path.expanduser(folder)
        if not os.path.isdir(root):
            problems.append(f"folder not found: {root}")
            continue
        real_root = os.path.realpath(root)
        for directory, _, names in os.walk(root):  # symbolic links to folders are not followed
            found: dict[str, tuple[str, int]] = {}  # file name -> (real path, size), inside the folder only
            for name in names:
                if not name.lower().endswith(".gguf") or _PROJECTOR in name.lower():
                    continue
                path = os.path.join(directory, name)
                real = os.path.realpath(path)
                if not _inside(real, real_root) or not os.path.isfile(real):
                    continue
                with contextlib.suppress(OSError):
                    found[name] = (real, os.stat(real).st_size)
            for name in sorted(found):
                real, size = found[name]
                split = _SPLIT.match(name)
                parts = parts_found = None
                if split is not None:
                    if int(split["part"]) != 1:
                        continue  # listed with its first part
                    siblings = [n for n in found if (m := _SPLIT.match(n)) and m["stem"] == split["stem"]
                                and m["total"] == split["total"]]
                    parts, parts_found = int(split["total"]), len(siblings)
                    size = sum(found[n][1] for n in siblings)
                path = os.path.join(directory, name)
                listed = by_file.get(real)
                if listed is None or (os.path.islink(listed.path) and not os.path.islink(path)):
                    by_file[real] = LocalModel(path, name, root, size, parts, parts_found)  # the file over a link to it
    models = sorted(by_file.values(), key=lambda m: (m.name.casefold(), m.path))
    return models, problems


def _command(pid: int) -> str | None:
    """A process's command line, as ps prints it."""
    # UNVERIFIED: `ps -ww -o command= -p <pid>` prints the process's arguments joined by spaces; seen on macOS 15
    # (Darwin 24.6) only.
    try:
        done = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _runs(record: ServerRecord) -> bool:
    """The recorded process still runs, with the recorded command line (a reused pid does not)."""
    if owner_alive(record.owner_host, record.pid) is not True:
        return False
    command, expected = _command(record.pid), " ".join(record.argv)
    # A script with a #! line runs as `<interpreter> <script> ...`, so the command may start with the interpreter.
    return command is not None and (command == expected or command.endswith(" " + expected))


class LocalModels:
    def __init__(
        self,
        settings: LocalModelsSettings,
        binding: Binding,
        *,
        data_dir: Path,
        spawn: Spawn | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        environ: dict[str, str] | None = None,
    ) -> None:
        self.settings = settings
        self.binding = binding  # as configured: it detects its model
        self.data_dir = Path(data_dir)
        self._spawn = spawn or _spawn
        self._transport = transport
        self._environ = os.environ if environ is None else environ
        self.process: Process | None = None  # the server this process started, while it runs
        self.started: ServerRecord | None = None
        self.exited: Exit | None = None
        self._watch: asyncio.Task[None] | None = None
        self._stopping: Process | None = None
        self.earlier = self._recorded()  # a server from an earlier run that still runs; never adopted

    @property
    def binding_name(self) -> str:
        return self.binding.name

    @property
    def log_path(self) -> Path:
        return self.data_dir / LOG

    @property
    def record_path(self) -> Path:
        return self.data_dir / RECORD

    def running(self) -> bool:
        return self.process is not None and self.process.returncode is None

    def models(self) -> tuple[list[LocalModel], list[str]]:
        return scan(self.settings.folders)

    def find(self, path: str) -> LocalModel:
        """A model in the list now; any other path is refused."""
        for model in self.models()[0]:
            if model.path == path:
                return model
        raise LoadRefused(f"{path!r} is not in the model list (GGUF files under local_models.folders)")

    def exit_note(self) -> str | None:
        """Why the binding has no server, when the one the app started exited."""
        return None if self.running() or self.exited is None else self.exited.note()

    # --- what answers on the port ------------------------------------------------------

    async def probe(self) -> tuple[bool, dict[str, Any] | None]:
        """Whether anything answers at the binding's llama-server URL, and its /props when it gives them."""
        url = self.binding.llama_server.base_url.rstrip("/") + "/props"
        headers = {"Accept": "application/json"}
        key_env = self.binding.connection.api_key_env
        if key_env and self._environ.get(key_env):
            headers["Authorization"] = f"Bearer {self._environ[key_env]}"
        try:
            async with httpx.AsyncClient(transport=self._transport,
                                         timeout=httpx.Timeout(self.binding.connection.connect_timeout_s)) as client:
                response = await client.get(url, headers=headers)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return False, None
        except httpx.TransportError:
            return True, None  # something accepted the connection
        try:
            props = response.json() if response.status_code == 200 else None
        except ValueError:
            props = None
        return True, props if isinstance(props, dict) else None

    async def status(self, *, loading: str | None = None) -> dict[str, Any]:
        self._check_earlier()
        answering, props = await self.probe()
        serving = props.get("model_path") if props else None
        serving = serving if isinstance(serving, str) and serving else None
        if self.running():
            started_by = "app"
        elif self.earlier is not None:
            started_by = "other" if self._other_owner(self.earlier) else "earlier"
        else:
            started_by = "you" if answering else None
        models, problems = self.models()
        own = self.started if self.running() else None
        return {
            "configured": True, "binding": self.binding_name, "folders": [os.path.expanduser(f) for f in
                                                                          self.settings.folders],
            "problems": problems, "loading": loading,
            "server": {
                "started_by": started_by, "answering": answering, "serving": serving,
                "serving_file": None if serving is None else os.path.basename(serving),
                "pid": own.pid if own else self.earlier.pid if self.earlier else None,
                "started_at": own.started_at if own else self.earlier.started_at if self.earlier else None,
                "command": own.argv if own else self.earlier.argv if self.earlier else None,
                "log": str(self.log_path),
            },
            "exited": None if self.exit_note() is None else {**dataclasses.asdict(self.exited),
                                                             "note": self.exit_note()},
            "models": [{**dataclasses.asdict(m), "loaded": m.path == serving} for m in models],
        }

    # --- load --------------------------------------------------------------------------

    async def load(self, model: LocalModel) -> list[str]:
        """Stop the server the app started, then start one with `model` and wait until it reports it. The caller
        holds the local pool."""
        if model.parts is not None and (model.parts_found or 0) < model.parts:
            # Refused before the running server is stopped: a load that cannot work must not cost the model in use.
            raise LoadRefused(f"{model.name} is a split model with {model.parts_found or 0} of its {model.parts} "
                              "parts in the folder; nothing was stopped or started")
        argv = self._argv(model)
        lines: list[str] = []
        if self.running():
            old, record = self.process, self.started
            status = await self._stop(old)
            lines.append(f"stopped llama-server (pid {record.pid}, {record.file_name}): it {describe(status)}")
        else:
            self._refuse_foreign()
            answering, props = await self.probe()
            if answering:
                serving = (props or {}).get("model_path")
                what = f", serving {os.path.basename(serving)}" if isinstance(serving, str) and serving else ""
                raise LoadRefused(f"a llama-server the app did not start answers at "
                                  f"{self.binding.llama_server.base_url}{what}; stop it yourself first")
        process = await self._start(argv, model)
        await self._ready(process, model)
        lines.append(f"started llama-server (pid {process.pid}) with {model.name}; /props reports it")
        return lines

    def _argv(self, model: LocalModel) -> list[str]:
        executable = os.path.expanduser(self.settings.executable)
        if os.sep not in executable:
            found = shutil.which(executable)
            if found is None:
                raise LoadRefused(f"local_models.executable {executable!r} was not found on PATH")
            executable = found
        elif not (os.path.isfile(executable) and os.access(executable, os.X_OK)):
            raise LoadRefused(f"local_models.executable {executable!r} is not an executable file")
        return [executable, "-m", model.path, *self.launch_args()]

    def launch_args(self) -> list[str]:
        """The arguments a load passes after `-m <file>`, as it passes them."""
        return [os.path.expanduser(a) if a.startswith("~/") else a for a in self.settings.args]

    def _refuse_foreign(self) -> None:
        self._check_earlier()
        record = self.earlier
        if record is None:
            return
        if self._other_owner(record):
            raise LoadRefused(f"a llama-server started by another chat-harness process (serve pid {record.owner_pid})"
                              f" runs {record.file_name} (pid {record.pid}); stop that process first")
        raise LoadRefused(f"a llama-server started by an earlier run still runs {record.file_name} (pid "
                          f"{record.pid}); Stop it first")

    async def _start(self, argv: list[str], model: LocalModel) -> Process:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            process = await self._spawn(argv, fd)
        except OSError as exc:
            raise StartFailed(f"llama-server could not be started: {exc}", exit_status=None, log=[]) from None
        finally:
            os.close(fd)
        record = ServerRecord(process.pid, argv, model.path, _now(), socket.gethostname(), os.getpid())
        self.process, self.started, self.exited = process, record, None
        self._write_record(record)
        self._watch = asyncio.create_task(self._watch_exit(process, record))
        return process

    async def _ready(self, process: Process, model: LocalModel) -> None:
        """Wait until /props reports the model, the process exits, or the startup deadline passes."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.startup_deadline_s
        watch = self._watch
        while True:
            if process.returncode is not None:
                await asyncio.wait({watch})
                log = self._log_tail()
                raise StartFailed(f"llama-server {describe(process.returncode)} before it reported {model.name}"
                                  + _log_text(log, self.log_path), exit_status=process.returncode, log=log)
            # UNVERIFIED: llama-server answers HTTP 503 until the model is loaded, so /props naming the file means it is
            # ready. Seen on b11669 only (2026-11-01): no answer, then 503 "Loading model", then the -m path as model_path.
            _, props = await self.probe()
            if props is not None and props.get("model_path") == model.path:
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                status = await self._stop(process)
                log = self._log_tail()
                self.exited = Exit(process.pid, model.path, status, _now(), log)
                raise StartFailed(f"llama-server did not report {model.name} within startup_deadline_s "
                                  f"{self.settings.startup_deadline_s:g} s, so it was stopped: it {describe(status)}"
                                  + _log_text(log, self.log_path), exit_status=status, log=log)
            await asyncio.wait({watch}, timeout=min(READY_POLL_S, remaining))

    async def _watch_exit(self, process: Process, record: ServerRecord) -> None:
        status = await process.wait()
        if self.process is process:
            self.process = None
            self._clear_record(record.pid)
            if self._stopping is not process:
                self.exited = Exit(record.pid, record.model, status, _now(), self._log_tail())

    async def _stop(self, process: Process) -> int:
        """A polite signal (SIGTERM), then SIGKILL after the stop deadline."""
        self._stopping = process
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), self.settings.stop_deadline_s)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if self.process is process:
            self.process = None
            self._clear_record(process.pid)
        return process.returncode

    async def shutdown(self) -> None:
        """Stop the server the app started (when `serve` stops)."""
        if self.running():
            await self._stop(self.process)
        if self._watch is not None:
            await asyncio.gather(self._watch, return_exceptions=True)

    # --- a server from an earlier run ----------------------------------------------------

    async def stop_earlier(self) -> list[str]:
        """Stop the server an earlier run recorded, while it still runs the recorded command. The caller holds
        the local pool."""
        self._check_earlier()
        record = self.earlier
        if record is None:
            raise LoadRefused("no llama-server recorded by an earlier run is running")
        if self._other_owner(record):
            raise LoadRefused(f"that llama-server belongs to another chat-harness process (serve pid "
                              f"{record.owner_pid}), which still runs; stop that process instead")
        forced = False
        with contextlib.suppress(ProcessLookupError):
            os.kill(record.pid, signal.SIGTERM)
        if not await self._gone(record.pid):
            forced = True
            with contextlib.suppress(ProcessLookupError):
                os.kill(record.pid, signal.SIGKILL)
            await self._gone(record.pid)
        self.earlier = None
        self._clear_record(record.pid)
        how = (f"SIGKILL after stop_deadline_s {self.settings.stop_deadline_s:g} s" if forced else "SIGTERM")
        return [f"stopped llama-server from an earlier run (pid {record.pid}, {record.file_name}) with {how}"]

    async def _gone(self, pid: int) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.stop_deadline_s
        while owner_alive(socket.gethostname(), pid):
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(GONE_POLL_S)
        return True

    def _other_owner(self, record: ServerRecord) -> bool:
        """The record belongs to another `serve` process that still runs."""
        me = (socket.gethostname(), os.getpid())
        return (record.owner_host, record.owner_pid) != me and owner_alive(record.owner_host, record.owner_pid) is True

    def _recorded(self) -> ServerRecord | None:
        try:
            data = json.loads(self.record_path.read_text(encoding="utf-8"))
            record = ServerRecord(**data)
        except FileNotFoundError:
            return None
        except (ValueError, TypeError):
            self._clear_record(None)  # unreadable: nothing can be checked against it
            return None
        if not _runs(record):
            self._clear_record(record.pid)
            return None
        return record

    def _check_earlier(self) -> None:
        if self.earlier is not None and not _runs(self.earlier):
            self._clear_record(self.earlier.pid)
            self.earlier = None

    def _write_record(self, record: ServerRecord) -> None:
        temporary = self.record_path.with_suffix(".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(dataclasses.asdict(record), file)
        os.replace(temporary, self.record_path)

    def _clear_record(self, pid: int | None) -> None:
        """Remove the record, only while it is still the one for `pid` (None: whatever it holds)."""
        if pid is not None:
            try:
                if json.loads(self.record_path.read_text(encoding="utf-8")).get("pid") != pid:
                    return
            except (OSError, ValueError, AttributeError):
                pass
        with contextlib.suppress(FileNotFoundError):
            self.record_path.unlink()

    def _log_tail(self) -> list[str]:
        try:
            text = self.log_path.read_bytes()[-64 * 1024:].decode("utf-8", errors="replace")
        except OSError:
            return []
        return text.splitlines()[-LOG_LINES:]


def _log_text(log: list[str], path: Path) -> str:
    if not log:
        return f"; its log ({path}) is empty"
    return f". Last lines of its log ({path}):\n" + "\n".join(log)
