"""Discover GGUF files and MLX folders and manage their loopback servers (T13b/T47c).

The controller reserves the local pool for a switch. Each launcher checks process
ownership and endpoint availability before an owned process is stopped. Startup
requires the runtime to report the selected model. Each runtime keeps its own
child log and process record in the data directory for exit and orphan reporting.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import datetime as dt
import functools
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol, Sequence
from urllib.parse import urlsplit

import httpx

from chat_harness.config import (
    Binding,
    LamqModelsSettings,
    LocalModelsSettings,
    MlxModelsSettings,
    _loopback,
)
from chat_harness.continuation import digest, gguf_fingerprint
from chat_harness.domain import HarnessError, ModelIdentity
from chat_harness.gguf_compatibility import (
    Compatibility,
    assess,
    metadata,
    runtime,
    signature,
)
from chat_harness.providers.lamq import reported_folder
from chat_harness.storage.store import owner_alive

LOG = "llama-server.log"
RECORD = "llama-server.json"
LOG_LINES = 20  # the last lines of the server's log shown with a failed start or an exit
READY_POLL_S = 0.25  # how often a starting server is asked for /props: a polling interval, not a measurement
GONE_POLL_S = 0.1  # the same, for a server from an earlier run that was signalled to stop

# UNVERIFIED: llama.cpp's gguf-split names the parts <name>-00001-of-00003.gguf, and llama-server loads every part
# from the first one.
_SPLIT = re.compile(r"^(?P<stem>.+)-(?P<part>\d{5})-of-(?P<total>\d{5})\.gguf$", re.IGNORECASE)
_MLX_SPLIT = re.compile(r"model-(\d+)-of-(\d+)\.safetensors")
# UNVERIFIED: a vision projector's file name contains "mmproj" (as in LM Studio's folders and Hugging Face uploads).
_PROJECTOR = "mmproj"


class LoadRefused(HarnessError):
    pass


class StartFailed(HarnessError):
    """The local server could not start or confirm the requested model."""

    def __init__(self, message: str, *, exit_status: int | None, log: list[str]) -> None:
        super().__init__(message)
        self.exit_status = exit_status
        self.log = log


@dataclasses.dataclass(frozen=True)
class LocalModel:
    path: str  # local file or directory passed to the runtime
    name: str
    folder: str  # the configured folder it was found in, expanded
    size_bytes: int  # read from the file system; for a split model, every part found
    parts: int | None = None  # a split model's part count, from its name
    parts_found: int | None = None
    runtime: str = "llama-server"


@dataclasses.dataclass(frozen=True)
class ServerRecord:
    """An app-owned server's identity, persisted in its runtime's process record."""

    pid: int
    argv: list[str]
    model: str
    started_at: str
    owner_host: str  # the `serve` process that started it
    owner_pid: int
    backend: str | None = None  # T56: "nari"; absent in earlier records, same llama-server protocol
    thinking: dict | None = None  # T57: explicit load choice; absent means the configured runtime default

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

    def note(self, runtime: str = "llama-server") -> str:
        return (f"{runtime} started by the app with {os.path.basename(self.model)} (pid {self.pid}) "
                f"{describe(self.status)} at {self.at}; Load a model to start it again")


class Process(Protocol):
    pid: int
    returncode: int | None

    async def wait(self) -> int: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawn = Callable[[list[str], int], Awaitable[Process]]


async def _spawn(argv: list[str], log_fd: int, *, env: dict[str, str] | None = None) -> Process:
    # Its own session: Ctrl-C in serve's terminal reaches serve, which stops the server itself.
    return await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=log_fd,
                                                stderr=asyncio.subprocess.STDOUT, start_new_session=True, env=env)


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


def packed_notice(folder: Path) -> str:
    return f"{folder} contains packed NPZ weights. mlx_lm.server requires model*.safetensors to load it."


def _inkling_pack(folder: Path, names: set[str]) -> bool:
    # The pinned lamq loader gives artifact.json precedence over an Inkling manifest.
    required = {"manifest.json", "config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
                "embed_meta.json", "embed_packed.npz", "head_meta.json", "head_packed.npz", "luts.npz",
                "steering.safetensors"}
    if "artifact.json" in names or not required <= names:
        return False
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if not isinstance(manifest, dict) or not str(manifest.get("format")).startswith("inkling2-packed"):
        return False
    config = json.loads((folder / "config.json").read_bytes())
    text_config = config.get("text_config") if isinstance(config, dict) else None
    layers = text_config.get("num_hidden_layers") if isinstance(text_config, dict) else None
    if type(layers) is not int or not 0 < layers <= len(names) // 2:
        return False
    required.update(f"layer_{i:02d}_{suffix}" for i in range(layers) for suffix in ("meta.json", "packed.npz"))
    return required <= names and all((folder / name).stat().st_size > 0 for name in required)


def scan_mlx(folders: list[str], *, lamq: bool = False) -> tuple[list[LocalModel], list[str]]:
    """Discover complete local folders. Never read weights to list them."""
    roots = [Path(f).expanduser().resolve() for f in folders]
    found: dict[Path, LocalModel] = {}
    problems = []
    packed_folders: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            problems.append(f"folder not found: {root}")
            continue
        for directory, dirs, names in os.walk(root):
            if not {"config.json", "tokenizer.json"} <= set(names):
                continue
            folder = Path(directory)
            if lamq:
                if "manifest.json" not in names or not any(n.endswith("_packed.npz") for n in names):
                    continue
                try:
                    size = _mlx_folder_size(folder, roots)
                    if size is not None and _inkling_pack(folder, set(names)):
                        found[folder] = LocalModel(str(folder), folder.name, str(root), size, runtime="lamq")
                        dirs.clear()
                except (OSError, ValueError, RuntimeError):
                    pass
                continue
            shards = {n for n in names if n.startswith("model") and n.endswith(".safetensors")}
            if not shards:
                if any(n.endswith("_packed.npz") for n in names):
                    packed_folders.add(Path(directory))
                continue
            parts = [(int(m[1]), int(m[2])) for name in shards if (m := _MLX_SPLIT.fullmatch(name))]
            if parts and (len({p for p, _ in parts}) != len(parts) or
                          any(total != len(parts) or not 1 <= p <= total for p, total in parts)):
                continue
            try:
                size = _mlx_folder_size(folder, roots)
                if size is None:
                    continue
                index = folder / "model.safetensors.index.json"
                if index.is_file():
                    manifest = json.loads(index.read_bytes())
                    weights = manifest.get("weight_map") if isinstance(manifest, dict) else None
                    if not isinstance(weights, dict) or not weights or not all(
                            isinstance(name, str) and name in shards for name in weights.values()):
                        continue
                template_file = folder / "chat_template.jinja"
                if template_file.is_file():
                    if not template_file.stat().st_size:
                        continue
                else:
                    config = json.loads((folder / "tokenizer_config.json").read_bytes())
                    template = config.get("chat_template") if isinstance(config, dict) else None
                    if not isinstance(template, str) or not template.strip():
                        continue
            except (OSError, ValueError, RuntimeError):
                continue
            found[folder] = LocalModel(str(folder), folder.name, str(root), size, runtime="mlx")
            dirs.clear()
    problems.extend(packed_notice(folder) for folder in sorted(packed_folders))
    return sorted(found.values(), key=lambda model: (model.name.casefold(), model.path)), problems


def _mlx_folder_size(folder: Path, roots: list[Path]) -> int | None:
    total = 0

    def unreadable(exc: OSError) -> None:
        raise exc

    for base, dirs, names in os.walk(folder, onerror=unreadable):
        if any((Path(base) / name).is_symlink() for name in dirs):
            return None
        for name in names:
            file = Path(base) / name
            if file.is_symlink() and not any(file.resolve(strict=True).is_relative_to(root) for root in roots):
                return None
            if not file.is_file():
                return None
            total += file.stat().st_size
    return total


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


def _listening_loopback_pids(port: int) -> list[int]:
    """Positive PIDs listening on loopback TCP `port`, or none if lsof fails or any listener is non-loopback."""
    try:
        done = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pn"], capture_output=True,
                              text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode != 0:
        return []
    out: list[int] = []
    saw_name = False
    for line in done.stdout.splitlines():
        if line.startswith("p"):
            try:
                pid = int(line[1:].strip())
            except ValueError:
                continue
            if pid > 0 and pid not in out:
                out.append(pid)
        elif line.startswith("n"):
            addr = line[1:].strip()
            host, sep, _ = addr.rpartition(":")
            if not sep or not _loopback(host):
                return []
            saw_name = True
    return out if saw_name else []


def _uid_of(pid: int) -> int | None:
    try:
        done = subprocess.run(["ps", "-o", "uid=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        return int(done.stdout.strip())
    except ValueError:
        return None


def _ppid_of(pid: int) -> int | None:
    try:
        done = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        return int(done.stdout.strip())
    except ValueError:
        return None


_PYTHON_EXE = re.compile(r"python(?:\d+(?:\.\d+)*)?(?:-.*)?$")
_PYTHON_VAL_FLAGS = frozenset({"-W", "-X"})


def _split_command(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _python_entry(argv: list[str]) -> tuple[str | None, list[str]]:
    """After stripping a leading Python interpreter and its flags, return (entry_type, remaining_argv)."""
    if not argv or not _PYTHON_EXE.fullmatch(os.path.basename(argv[0])):
        return None, argv
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "-m":
            return "module", argv[i + 1:]
        if tok in _PYTHON_VAL_FLAGS:
            i += 2
            continue
        if tok.startswith("-") and not tok.startswith("--"):
            i += 1
            continue
        return "script", argv[i:]
    return None, []


def _is_chat_harness_command(command: str) -> bool:
    argv = _split_command(command)
    if not argv:
        return False
    if os.path.basename(argv[0]) == "chat-harness":
        return True
    kind, rest = _python_entry(argv)
    if kind == "module" and rest:
        return rest[0] == "chat_harness"
    if kind == "script" and rest:
        return os.path.basename(rest[0]) == "chat-harness"
    return False


def _matches_runtime_command(runtime: str, command: str) -> bool:
    """Whether a command line is exactly the managed runtime, never merely a lookalike argument."""
    argv = _split_command(command)
    if not argv:
        return False
    executable = os.path.basename(argv[0])
    if runtime == "llama-server":
        return executable == "llama-server"
    kind, rest = _python_entry(argv)
    if runtime == "mlx":
        if executable == "mlx_lm.server":
            return True
        if kind == "script" and rest:
            return os.path.basename(rest[0]) == "mlx_lm.server"
        if kind == "module" and rest:
            return rest[0] == "mlx_lm.server" or (len(rest) >= 2 and rest[0] == "mlx_lm" and rest[1] == "server")
        return False
    if runtime == "lamq":
        if executable == "lamq":
            return len(argv) >= 2 and argv[1] == "serve"
        if kind == "script" and rest:
            return os.path.basename(rest[0]) == "lamq" and len(rest) >= 2 and rest[1] == "serve"
        if kind == "module" and rest:
            return rest[0] == "lamq" and len(rest) >= 2 and rest[1] == "serve"
        return False
    return False


_command_of = _command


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
        settings: LocalModelsSettings | MlxModelsSettings | LamqModelsSettings,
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
        self.runtime = binding.runtime
        self.server_name = {"mlx": "mlx_lm.server", "lamq": "lamq serve", "llama-server": "llama-server"}[self.runtime]
        self._file_stem = {"mlx": "mlx-server", "lamq": "lamq-server", "llama-server": "llama-server"}[self.runtime]
        self.root_url = (binding.connection.base_url.rstrip("/").removesuffix("/v1") if binding.mlx is not None
                         else binding.llama_server.base_url.rstrip("/"))
        self._environ = os.environ if environ is None else environ
        self._spawn = spawn or _spawn
        if self.runtime == "mlx" and spawn is None:
            # mlx-lm 0.32.2 enumerates the Hub cache on /v1/models, even for a local path.
            self._spawn = functools.partial(_spawn, env={**os.environ, "HF_HUB_OFFLINE": "1",
                                                          "HF_HUB_CACHE": str(self.data_dir / "mlx-hub-cache")})
        if self.runtime == "lamq" and spawn is None:
            env = {**os.environ, "HF_HUB_OFFLINE": "1"}
            # lamq reads one fixed environment name; use only the credential selected by this binding.
            env.pop("LAMQ_API_KEY", None)
            key_env = binding.connection.api_key_env
            if key_env and self._environ.get(key_env):
                env["LAMQ_API_KEY"] = self._environ[key_env]
            self._spawn = functools.partial(_spawn, env=env)
        self._transport = transport
        self.process: Process | None = None  # the server this process started, while it runs
        self.started: ServerRecord | None = None
        self.loaded_gguf: str | None = None
        self.launch_options_known = False
        self.exited: Exit | None = None
        self._watch: asyncio.Task[None] | None = None
        self._stopping: Process | None = None
        self.earlier = self._recorded()  # a server from an earlier run that still runs; never adopted

    @property
    def config_section(self) -> str:
        return f"{self.runtime}_models" if self.binding.mlx else "local_models"

    @property
    def binding_name(self) -> str:
        return self.binding.name

    @property
    def log_path(self) -> Path:
        return self.data_dir / f"{self._file_stem}.log"

    @property
    def record_path(self) -> Path:
        return self.data_dir / f"{self._file_stem}.json"

    def running(self) -> bool:
        return self.process is not None and self.process.returncode is None

    def managed_launch(self, binding: Binding, identity: ModelIdentity | None) -> tuple | None:
        if (identity is None or not binding.llama_server or not identity.build or not identity.template_sha256
                or self.binding_name != binding.name or not self.running() or not self.launch_options_known):
            return None
        record = self.started
        if (record is None or record.pid != self.process.pid or record.argv[1:3] != ["-m", record.model]
                or self.root_url != binding.llama_server.base_url.rstrip("/")
                or binding.connection.base_url.rstrip("/") != self.root_url + "/v1"
                or not self.loaded_gguf or self.loaded_gguf != gguf_fingerprint(identity.model_path)):
            return None
        path = str(Path(identity.model_path).resolve())
        if path != str(Path(record.model).resolve()):
            return None
        return (path, identity.file_size, identity.file_mtime, identity.build, identity.template_sha256,
                digest(record.argv[3:]))

    def qualified_for_continue(self, binding: Binding, identity: ModelIdentity | None) -> bool:
        launch = self.managed_launch(binding, identity)
        if launch is None:
            return False
        return any((q.model_path, q.file_size, q.file_mtime, q.build, q.template_sha256, q.launch_args_sha256)
                   == launch
                   for q in binding.llama_server.continuations)

    def models(self) -> tuple[list[LocalModel], list[str]]:
        if self.binding.mlx:
            return scan_mlx(self.settings.folders, lamq=self.runtime == "lamq")
        return scan(self.settings.folders)

    def find(self, path: str) -> LocalModel:
        """A model in the list now; any other path is refused."""
        for model in self.models()[0]:
            if model.path == path:
                return model
        raise LoadRefused(f"{path!r} is not in the model list under {self.config_section}.folders")

    def exit_note(self) -> str | None:
        """Why the binding has no server, when the one the app started exited."""
        return None if self.running() or self.exited is None else self.exited.note(self.server_name)

    # --- what answers on the port ------------------------------------------------------

    async def probe(self) -> tuple[bool, dict[str, Any] | None]:
        """Whether the endpoint answers, and its model path when the runtime can identify it."""
        headers = {"Accept": "application/json"}
        key_env = self.binding.connection.api_key_env
        if key_env and self._environ.get(key_env):
            headers["Authorization"] = f"Bearer {self._environ[key_env]}"
        try:
            async with httpx.AsyncClient(transport=self._transport, trust_env=False,
                                         timeout=httpx.Timeout(self.binding.connection.connect_timeout_s)) as client:
                if self.binding.mlx:
                    health = await client.get(self.root_url + "/health", headers=headers)
                    if health.status_code != 200:
                        return True, None
                    response = await client.get(self.root_url + "/v1/models", headers=headers)
                    body = response.json() if response.status_code == 200 else None
                    if self.runtime == "lamq":
                        path = reported_folder(body, self.binding.model.context_limit_tokens)
                        return True, {"model_path": path} if path else None
                    entries = body.get("data") if isinstance(body, dict) else None
                    paths = [m["id"] for m in entries if isinstance(m, dict) and isinstance(m.get("id"), str)
                             and os.path.isabs(m["id"])] if isinstance(entries, list) else []
                    return True, {"model_path": paths[0]} if len(paths) == 1 else None
                response = await client.get(self.root_url + "/props", headers=headers)
        except ValueError:
            return True, None
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return False, None
        except httpx.TransportError:
            return True, None  # something accepted the connection
        try:
            props = response.json() if response.status_code == 200 else None
        except ValueError:
            props = None
        return True, props if isinstance(props, dict) else None

    def _external_pid(self) -> tuple[int, str] | None:
        """One verified user-owned runtime process listening on this launcher's loopback port."""
        try:
            parsed = urlsplit(self.root_url)
            if not parsed.hostname or not _loopback(parsed.hostname):
                return None
            port = parsed.port
        except ValueError:
            return None
        if port is None:
            return None
        pids = _listening_loopback_pids(port)
        if len(pids) != 1:
            return None
        pid = pids[0]
        if pid == os.getpid() or _uid_of(pid) != os.getuid():
            return None
        ppid = _ppid_of(pid)
        if ppid is not None and ppid > 1 and ppid != os.getpid():
            pcmd = _command_of(ppid)
            if pcmd is not None and _is_chat_harness_command(pcmd):
                return None
        cmd = _command_of(pid)
        if cmd is not None and _matches_runtime_command(self.runtime, cmd):
            return (pid, cmd)
        return None

    async def stop_external(self, *, expected_pid: int | None = None) -> list[str]:
        """Stop one explicitly confirmed external runtime after proving its endpoint, owner, and command."""
        if self.running():
            raise LoadRefused("use Unload for the app-started server")
        self.earlier = self._recorded()
        self._refuse_foreign()
        answering, props = await self.probe()
        if not answering:
            raise LoadRefused(f"no {self.server_name} answers at {self.root_url}")
        ext = await asyncio.to_thread(self._external_pid)
        if ext is None:
            raise LoadRefused(f"cannot verify a single user-owned {self.server_name} listening on {self.root_url}; "
                              "stop it manually")
        pid, cmd = ext
        if expected_pid is not None and pid != expected_pid:
            raise LoadRefused(f"the {self.server_name} at {self.root_url} changed (now pid {pid}, expected {expected_pid}); "
                              "refresh Models before stopping")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError as exc:
            raise LoadRefused(f"could not signal external {self.server_name} (pid {pid}): {exc}") from None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.stop_deadline_s
        while await asyncio.to_thread(_command_of, pid) == cmd and loop.time() < deadline:
            await asyncio.sleep(GONE_POLL_S)
        forced = False
        if await asyncio.to_thread(_command_of, pid) == cmd:
            forced = True
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                raise LoadRefused(f"could not kill external {self.server_name} (pid {pid}): {exc}") from None
            deadline = loop.time() + self.settings.stop_deadline_s
            while await asyncio.to_thread(_command_of, pid) == cmd and loop.time() < deadline:
                await asyncio.sleep(GONE_POLL_S)
            if await asyncio.to_thread(_command_of, pid) == cmd:
                raise LoadRefused(f"external {self.server_name} (pid {pid}) is still running after SIGKILL")
        serving = (props or {}).get("model_path")
        file_note = f", {os.path.basename(serving)}" if isinstance(serving, str) and serving else ""
        how = f"SIGKILL after stop_deadline_s {self.settings.stop_deadline_s:g} s" if forced else "SIGTERM"
        return [f"stopped external {self.server_name} (pid {pid}{file_note}) with {how}"]

    async def status(self, *, loading: str | None = None) -> dict[str, Any]:
        models, problems = self.models()
        compatibility = await asyncio.to_thread(self._compatibilities, models)
        thinking_modes = await asyncio.to_thread(self._thinking_modes, models)
        # Inspect first, then snapshot the serving process: a switch can finish while inspection yields.
        if not self.running():
            self.earlier = self._recorded()
        answering, props = await self.probe()
        serving = props.get("model_path") if props else None
        serving = serving if isinstance(serving, str) and serving else None
        if self.running():
            started_by = "app"
        elif self.earlier is not None:
            started_by = "other" if self._other_owner(self.earlier) else "earlier"
        else:
            started_by = "you" if answering else None
        own = self.started if self.running() else None
        record = own or self.earlier
        return {
            "configured": True, "binding": self.binding_name, "folders": [os.path.expanduser(f) for f in
                                                                          self.settings.folders],
            "problems": problems, "loading": loading,
            "server": {
                "started_by": started_by, "answering": answering, "serving": serving,
                "serving_file": None if serving is None else os.path.basename(serving),
                "pid": own.pid if own else self.earlier.pid if self.earlier else None,
                **({"pid": ext[0], "stoppable_external": True}
                   if started_by == "you" and (ext := await asyncio.to_thread(self._external_pid)) is not None else {}),
                "started_at": own.started_at if own else self.earlier.started_at if self.earlier else None,
                "command": own.argv if own else self.earlier.argv if self.earlier else None,
                "log": str(self.log_path),
                **({"backend": record.backend} if record and record.backend else {}),
                **({"thinking": record.thinking} if record and record.thinking else {}),
            },
            "exited": None if self.exit_note() is None else {**dataclasses.asdict(self.exited),
                                                             "note": self.exit_note()},
            "models": [{**{k: v for k, v in vars(m).items() if k != "runtime"}, "loaded": m.path == serving,
                        **({"thinking_modes": thinking_modes[m.path]} if len(thinking_modes[m.path]) > 1 else {}),
                        **({"backend": "nari"} if self._backend(m) == "nari" else {}),
                        **({"compatibility": dataclasses.asdict(compatibility[m.path])} if m.path in compatibility else {})}
                       for m in models],
        }

    def _compatibilities(self, models: Sequence[LocalModel]) -> dict[str, Compatibility]:
        if self.runtime != "llama-server" or not models:
            return {}
        supports, results = {}, {}
        for model in models:
            try:
                executable = self._argv(model)[0]
            except LoadRefused as exc:
                results[model.path] = Compatibility("blocked", None, str(exc))
                continue
            if executable not in supports:
                supports[executable] = runtime(executable)
            results[model.path] = assess(metadata(model.path), supports[executable])
        return results

    def _backend(self, model: LocalModel) -> str | None:
        if (self.runtime == "llama-server" and self.settings.nari_executable
                and metadata(model.path).trellis):
            return "nari"
        return None

    def _thinking_modes(self, models: Sequence[LocalModel]) -> dict[str, tuple[str, ...]]:
        from chat_harness.thinking import modes

        result = {}
        for model in models:
            try:
                result[model.path] = modes(self.runtime, self._argv(model)[0])
            except LoadRefused:
                result[model.path] = ("default",)
        return result

    def counting_identity(self, identity: ModelIdentity) -> ModelIdentity:
        """A rendering-policy key for verification only; attempt/Continue model identity stays literal."""
        record = self.started if self.running() else self.earlier
        if self.runtime != "llama-server" or not record or not record.thinking:
            return identity
        if self.running() and record.pid != self.process.pid:
            return identity
        try:
            same_model = Path(identity.model_path).resolve() == Path(record.model).resolve()
        except OSError:
            return identity
        if not same_model:
            return identity
        return dataclasses.replace(identity, template_sha256=digest([
            "thinking-template-v1", identity.template_sha256, record.argv[3:]]))

    # --- load --------------------------------------------------------------------------

    async def load(self, model: LocalModel, *, peers: Sequence[LocalModels] = (), thinking=None) -> list[str]:
        """Check every managed endpoint before unloading an owned server. The caller holds the pool."""
        self._check_parts(model)
        for launcher in (self, *peers):
            await launcher._require_available()
        # Port checks yield to the event loop. Rescan before any stop, including MLX links and shard indexes.
        model = self.find(model.path)
        self._check_parts(model)
        argv = self._argv(model)
        from chat_harness.thinking import ThinkingChoice, launch_args

        thinking = thinking or ThinkingChoice()
        if thinking.mode != "default":
            try:
                before_thinking = signature(model.path), signature(argv[0])
            except OSError as exc:
                raise LoadRefused("The model or runtime disappeared during thinking inspection. Nothing was stopped.") from exc
            available = (await asyncio.to_thread(self._thinking_modes, [model]))[model.path]
            if thinking.mode not in available:
                raise LoadRefused("This runtime does not advertise the selected thinking control. Nothing was stopped.")
            if self.runtime == "llama-server" and (any(
                    k.startswith("LLAMA_ARG_") and k != "LLAMA_ARG_API_KEY" for k in self._environ)
                    or any(arg.partition("=")[0] == "--models-preset" for arg in argv[3:])):
                raise LoadRefused("Environment overrides or runtime presets prevent applying a known thinking choice. Nothing was stopped.")
            # The control probe yields too: routing/selection must still name the inspected executable.
            model = self.find(model.path)
            self._check_parts(model)
            try:
                changed = self._argv(model) != argv or before_thinking != (signature(model.path), signature(argv[0]))
            except OSError as exc:
                raise LoadRefused("The model or runtime disappeared during thinking inspection. Nothing was stopped.") from exc
            if changed:
                raise LoadRefused("The model or runtime changed during thinking inspection. Nothing was stopped.")
            argv = [*argv[:3], *launch_args(self.runtime, argv[3:], thinking)]
            if self.runtime == "llama-server" and thinking.mode in ("off", "on", "budget") and "low" in available:
                argv += ["--reasoning-effort", "default"]
        if self.runtime == "llama-server":
            try:
                before = signature(model.path), signature(argv[0])
                compatibility = (await asyncio.to_thread(self._compatibilities, [model]))[model.path]
                # Inspection yields: revalidate both the selection and executable before stopping any peer.
                model = self.find(model.path)
                self._check_parts(model)
                if before != (signature(model.path), signature(argv[0])):
                    raise LoadRefused("The model or runtime changed during inspection; retry the load. Nothing was stopped.")
            except OSError as exc:
                raise LoadRefused("The model or runtime disappeared during inspection; nothing was stopped.") from exc
            if compatibility.status == "blocked":
                raise LoadRefused(compatibility.message + " Nothing was stopped or started.")
        lines = []
        for launcher in (*peers, self):
            lines.extend(await launcher._stop_owned())
        process = await self._start(argv, model, thinking=thinking.model_dump(exclude_none=True)
                                    if thinking.mode != "default" else None)
        try:
            await self._ready(process, model)
        except BaseException:
            if process.returncode is None:
                await self._stop(process)
            raise
        source = "/health and /v1/models confirm it" if self.binding.mlx else "/props reports it"
        lines.append(f"started {self.server_name} (pid {process.pid}) with {model.name}; {source}")
        return lines

    @staticmethod
    def _check_parts(model: LocalModel) -> None:
        if model.parts is not None and (model.parts_found or 0) < model.parts:
            raise LoadRefused(f"{model.name} is a split model with {model.parts_found or 0} of its {model.parts} "
                              "parts in the folder; nothing was stopped or started")

    @contextlib.contextmanager
    def switch_lock(self):
        """Serialize switches by MLX-capable serve processes sharing this data directory on the Mac."""
        import fcntl

        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.data_dir / "local-model-switch.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LoadRefused("another process is switching local models") from None
            yield
        finally:
            os.close(fd)

    async def _require_available(self) -> None:
        if self.running():
            return
        self.earlier = self._recorded()
        self._refuse_foreign()
        answering, props = await self.probe()
        if answering:
            serving = (props or {}).get("model_path")
            what = f", serving {os.path.basename(serving)}" if isinstance(serving, str) and serving else ""
            raise LoadRefused(f"a {self.server_name} the app did not start answers at "
                              f"{self.root_url}{what}; stop it yourself first")

    async def _stop_owned(self) -> list[str]:
        if not self.running():
            return []
        record = self.started
        status = await self._stop(self.process)
        return [f"stopped {self.server_name} (pid {record.pid}, {record.file_name}): it {describe(status)}"]

    def _argv(self, model: LocalModel) -> list[str]:
        nari = self._backend(model) == "nari"
        setting = "local_models.nari_executable" if nari else f"{self.config_section}.executable"
        executable = os.path.expanduser(self.settings.nari_executable if nari else self.settings.executable)
        if os.sep not in executable:
            found = shutil.which(executable)
            if found is None:
                raise LoadRefused(f"{setting} {executable!r} was not found on PATH")
            executable = found
        elif not (os.path.isfile(executable) and os.access(executable, os.X_OK)):
            raise LoadRefused(f"{setting} {executable!r} is not an executable file")
        if self.runtime == "lamq":
            key_env = self.binding.connection.api_key_env
            if key_env and not self._environ.get(key_env):
                raise LoadRefused(f"lamq requires the configured credential in {key_env} before loading")
            return [executable, "serve", model.path, "--model-id", model.path,
                    "--context", str(self.binding.model.context_limit_tokens), *self.launch_args()]
        return [executable, "--model" if self.runtime == "mlx" else "-m", model.path, *self.launch_args()]

    def launch_args(self) -> list[str]:
        """The arguments a load passes after `-m <file>`, as it passes them."""
        return [os.path.expanduser(a) if a.startswith("~/") else a for a in self.settings.args]

    def _refuse_foreign(self) -> None:
        self._check_earlier()
        record = self.earlier
        if record is None:
            return
        if self._other_owner(record):
            raise LoadRefused(f"a {self.server_name} started by another chat-harness process (serve pid {record.owner_pid})"
                              f" runs {record.file_name} (pid {record.pid}); stop that process first")
        raise LoadRefused(f"a {self.server_name} started by an earlier run still runs {record.file_name} (pid "
                          f"{record.pid}); Stop it first")

    async def _start(self, argv: list[str], model: LocalModel, *, thinking: dict | None = None) -> Process:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.runtime == "mlx":
            (self.data_dir / "mlx-hub-cache").mkdir(mode=0o700, exist_ok=True)
        fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            # Capture the file and possible llama.cpp argument overrides at launch. /props omits reasoning mode.
            loaded = gguf_fingerprint(model.path) if self.runtime == "llama-server" else None
            env_override = any(k.startswith("LLAMA_ARG_") and k != "LLAMA_ARG_API_KEY" for k in self._environ)
            preset = any(arg.partition("=")[0] == "--models-preset" for arg in argv[3:])
            known = not env_override and not preset
            backend = self._backend(model)
            process = await self._spawn(argv, fd)
        except OSError as exc:
            raise StartFailed(f"{self.server_name} could not be started: {exc}", exit_status=None, log=[]) from None
        finally:
            os.close(fd)
        record = ServerRecord(process.pid, argv, model.path, _now(), socket.gethostname(), os.getpid(), backend, thinking)
        self.process, self.started, self.exited = process, record, None
        self.loaded_gguf, self.launch_options_known = loaded, known
        self._watch = asyncio.create_task(self._watch_exit(process, record))
        try:
            self._write_record(record)
        except OSError as exc:
            await self._stop(process)
            raise StartFailed(f"could not record {self.server_name}: {exc}", exit_status=process.returncode,
                              log=self._log_tail()) from None
        return process

    async def _ready(self, process: Process, model: LocalModel) -> None:
        """Wait for the selected model, child exit, or the startup deadline."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.startup_deadline_s
        watch = self._watch
        while True:
            if process.returncode is not None:
                await asyncio.wait({watch})
                log = self._log_tail()
                raise StartFailed(f"{self.server_name} {describe(process.returncode)} before it reported {model.name}"
                                  + _log_text(log, self.log_path), exit_status=process.returncode, log=log)
            # UNVERIFIED: llama-server answers HTTP 503 until the model is loaded, so /props naming the file means it is
            # ready. Seen on b11669 only (2026-11-01): no answer, then 503 "Loading model", then the -m path as model_path.
            try:
                async with asyncio.timeout_at(deadline):
                    _, props = await self.probe()
            except TimeoutError:
                props = None
            if process.returncode is None and props is not None and props.get("model_path") == model.path:
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                status = await self._stop(process)
                log = self._log_tail()
                self.exited = Exit(process.pid, model.path, status, _now(), log)
                raise StartFailed(f"{self.server_name} did not report {model.name} within startup_deadline_s "
                                  f"{self.settings.startup_deadline_s:g} s, so it was stopped: it {describe(status)}"
                                  + _log_text(log, self.log_path), exit_status=status, log=log)
            await asyncio.wait({watch}, timeout=min(READY_POLL_S, remaining))

    async def _watch_exit(self, process: Process, record: ServerRecord) -> None:
        status = await process.wait()
        if self.process is process:
            self.process = None
            self.started = None
            self.loaded_gguf = None
            self.launch_options_known = False
            self._clear_record(record.pid)
            if self._stopping is not process:
                self.exited = Exit(record.pid, record.model, status, _now(), self._log_tail())

    async def _stop(self, process: Process) -> int:
        """A polite signal (SIGTERM), then SIGKILL after the stop deadline."""
        self._stopping = process
        use_pg = isinstance(process, asyncio.subprocess.Process)
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                if use_pg:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except OSError:
                        process.terminate()
                else:
                    process.terminate()
            try:
                await asyncio.wait_for(process.wait(), self.settings.stop_deadline_s)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    if use_pg:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except OSError:
                            process.kill()
                    else:
                        process.kill()
                await process.wait()
        if self.process is process:
            self.process = None
            self.started = None
            self.loaded_gguf = None
            self.launch_options_known = False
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
            raise LoadRefused(f"no {self.server_name} recorded by an earlier run is running")
        if self._other_owner(record):
            raise LoadRefused(f"that {self.server_name} belongs to another chat-harness process (serve pid "
                              f"{record.owner_pid}), which still runs; stop that process instead")
        forced = False
        with contextlib.suppress(ProcessLookupError):
            os.kill(record.pid, signal.SIGTERM)
        if not await self._gone(record):
            forced = True
            with contextlib.suppress(ProcessLookupError):
                os.kill(record.pid, signal.SIGKILL)
            if not await self._gone(record):
                raise LoadRefused(f"{self.server_name} (pid {record.pid}) is still running after SIGKILL")
        self.earlier = None
        self._clear_record(record.pid)
        how = (f"SIGKILL after stop_deadline_s {self.settings.stop_deadline_s:g} s" if forced else "SIGTERM")
        return [f"stopped {self.server_name} from an earlier run (pid {record.pid}, {record.file_name}) with {how}"]

    async def _gone(self, record: ServerRecord) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.stop_deadline_s
        while await asyncio.to_thread(_runs, record):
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
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            self._clear_record(None)  # unreadable: nothing can be checked against it
            return None
        if not isinstance(data, dict):
            self._clear_record(None)
            return None
        known = {f.name for f in dataclasses.fields(ServerRecord)}
        try:
            record = ServerRecord(**{k: v for k, v in data.items() if k in known})
        except TypeError:
            return None
        if (type(record.pid) is not int or record.pid <= 0 or not isinstance(record.argv, list)
                or not all(isinstance(a, str) for a in record.argv)
                or not isinstance(record.model, str) or not isinstance(record.owner_host, str)
                or type(record.owner_pid) is not int):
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
        temporary = self.record_path.with_name(f"{self.record_path.name}.{os.getpid()}.tmp")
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
