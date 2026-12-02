"""An MLX model folder served by `mlx_lm.server` on loopback (T47a; DECISIONS D53).

Generation goes through the OpenAI-shaped /v1/chat/completions, as on the plain adapter. What this adds:
- `prepare` checks the folder (config.json, tokenizer.json, a chat template), the server's /health, and that
  /v1/models lists the folder's resolved path (the server was started with this folder);
- requests name the model by the configured folder path, and carry `chat_template_kwargs` when the binding
  sets template arguments;
- an identity for records: the folder, its files' total size and latest modification time, the template's
  SHA-256, and the `system_fingerprint` the server reports in its answers;
- `refresh` before each later turn checks /health and /v1/models and rereads the folder.

The server's shape is what mlx-lm 0.32.2 did on 2026-11-22 (measurements/2026-11-22-mlx-probe-*.json): /health
at the server root answers {"status": "ok"}; /v1/models lists the Hugging Face cache's repositories and, when
the server was started with `--model <path>` and the path exists, that path resolved; each streamed chunk
carries `model` (the path sent) and `system_fingerprint`. Weight files are never opened: sizes and times only.

T47b: input is counted with the folder's own tokenizer and chat template (`mlx_counting`), labeled exact only
with a passing Verify counting record for the counting identity (`counting_identity`): the folder, its tokenizer
assets, its template with the binding's arguments, and the server's version. When the folder's files cannot count, the
session counts with `utf8_bytes` estimates and a prepare note says why.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from chat_harness.attempt import DiagnosticsBuilder
from chat_harness.config import Binding
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    CallRole,
    CapabilityReport,
    ChatRequest,
    ConfigError,
    Exactness,
    HarnessError,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
    Usage,
)
from chat_harness.providers.folder_verification import dispatch_probe, reported_probe
from chat_harness.providers.llama_server import VERIFY_PROBES, Probe, VerificationIncomplete
from chat_harness.providers.mlx_counting import METHOD, CountingUnavailable, FolderCounter
from chat_harness.providers.openai_chat import OpenAIChatAdapter

_TEMPLATE_FILE = "chat_template.jinja"
_TOKENIZER_CONFIG = "tokenizer_config.json"
_REQUIRED_FILES = ("config.json", "tokenizer.json")
_WARNING_PREFIX = "MLX answer identity:"
_PROBE = (Message(Role.USER, "counting probe"),)  # synthetic; rendered and tokenized here, never sent
VERSION_UNKNOWN = "not verified: the server's version is not known until its first answer"


class MlxServerError(HarnessError):
    """The MLX server or the model folder cannot be used."""


@dataclasses.dataclass(frozen=True)
class _Folder:
    size: int
    mtime: str | None
    template_sha256: str
    tokenizer_sha256: str | None
    template: bytes = dataclasses.field(repr=False, default=b"")


def _utc(timestamp: float) -> str:
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat(timespec="seconds")


# A tokenizer can be large. Rehash only when its filesystem identity or timestamps change.
_FileStamp = tuple[int, int, int, int, int]


def _counting_files(folder: str, cache: dict[str, tuple[_FileStamp, str]]) -> str | None:
    parts = []
    for name in ("config.json", "tokenizer.json", _TOKENIZER_CONFIG, "special_tokens_map.json"):
        path = Path(folder) / name
        try:
            info = path.stat()
            stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if name not in cache or cache[name][0] != stamp:
                with path.open("rb") as stream:
                    cache[name] = stamp, hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            cache.pop(name, None)
        except OSError:
            cache.pop(name, None)
            return None
        parts.append((name, cache[name][1] if name in cache else None))
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _read_folder(folder: str, cache: dict[str, tuple[_FileStamp, str]]) -> _Folder:
    """The folder as the identity needs it. Raises MlxServerError naming what is missing."""
    if not os.path.isdir(folder):
        raise MlxServerError(f"the model folder {folder} does not exist or is not a folder")
    missing = [name for name in _REQUIRED_FILES if not os.path.isfile(os.path.join(folder, name))]
    template = _template_bytes(folder)
    if template is None:
        missing.append(f"a chat template ({_TEMPLATE_FILE}, or a chat_template string in {_TOKENIZER_CONFIG})")
    if missing:
        raise MlxServerError(f"the model folder {folder} cannot be used: it lacks {', '.join(missing)}")
    size, latest = 0, None
    for path in _files(folder):
        try:
            info = os.stat(path)  # follows a link to its file; never opens it
        except OSError:
            continue  # a dangling link is not a file of the folder
        if not stat.S_ISREG(info.st_mode):
            continue
        size += info.st_size
        latest = info.st_mtime if latest is None else max(latest, info.st_mtime)
    return _Folder(size, None if latest is None else _utc(latest), hashlib.sha256(template).hexdigest(),
                   _counting_files(folder, cache), template)


def _files(folder: str):
    """Every entry under the folder that is not a directory. Linked directories are not followed (no cycles);
    a linked file is counted as the file it points to, as in a Hugging Face snapshot."""
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            yield os.path.join(root, name)


def _template_bytes(folder: str) -> bytes | None:
    # UNVERIFIED: that transformers 5.24.0 prefers chat_template.jinja over a chat_template string in
    # tokenizer_config.json when a folder has both; the three recorded folders have only the .jinja file.
    path = os.path.join(folder, _TEMPLATE_FILE)
    if os.path.isfile(path):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None
        return data if data.strip() else None
    config = os.path.join(folder, _TOKENIZER_CONFIG)
    if not os.path.isfile(config):
        return None
    try:
        with open(config, "rb") as f:
            parsed = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    template = parsed.get("chat_template") if isinstance(parsed, dict) else None
    return template.encode("utf-8") if isinstance(template, str) and template else None


class MlxServerAdapter(OpenAIChatAdapter):
    def __init__(
        self,
        binding: Binding,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(binding, transport=transport, environ=environ)
        if binding.mlx is None:
            raise ConfigError(f"binding {binding.name!r} has no [mlx] section")
        self.folder = binding.mlx.model_folder  # sent as `model`, exactly as configured
        self.template_args = dict(binding.mlx.chat_template_args)
        parts = urlsplit(binding.connection.base_url)
        self.root = f"{parts.scheme}://{parts.netloc}"
        self._host = parts.hostname or ""
        self._port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        self.identity: ModelIdentity | None = None  # the folder, once prepared
        self.notes: list[str] = []  # the last prepare's notes
        self._pending: list[str] = []  # notices for the binding's next answer, from an answer that differed
        self._build: str | None = None  # the system_fingerprint answers last reported in this process
        # T47b: own counting. None with `_counting_problem` set: this session counts with utf8_bytes estimates.
        self._file_hashes: dict[str, tuple[_FileStamp, str]] = {}
        self._counter: FolderCounter | None = None
        self._counting_problem: str | None = "the model folder has not been read"
        self._template: bytes = b""  # the template the counter was loaded from
        self._contradicted = False  # this session saw an exact count contradicted
        self._verified = False  # a passing verification record matches the counting identity
        self.counting_basis: str | None = None
        # Set by the controller, which reads the store: given the counting identity, whether a passing record
        # matches it, and the basis to show.
        self.counting_records: Callable[[ModelIdentity], tuple[bool, str]] | None = None
        # Called with the request (its model_identity replaced by the counting identity) when a reported total
        # contradicts an exact count.
        self.on_contradiction: Callable[[ChatRequest], None] | None = None

    def __repr__(self) -> str:
        return f"MlxServerAdapter(binding={self.binding.name!r})"

    # --- session start --------------------------------------------------------

    async def prepare(self) -> list[str]:
        folder = _read_folder(self.folder, self._file_hashes)
        await self._health()
        await self._started_with_folder()
        self.identity = self._identity_of(folder)
        self._load_counter(folder)
        self.resolve_counting_basis()  # also writes this session's notes
        return self.notes

    def _notes(self) -> list[str]:
        model = self.binding.model
        notes = [
            f"MLX server: {self.root} · model folder {self.identity.file_name}",
            f"capacity {model.context_limit_tokens} tokens, from config: {model.context_limit_source}; the server "
            "reports none",
        ]
        if self._counter is None:
            notes.append(f"warning: own counting unavailable ({self._counting_problem}); this session counts with "
                         "utf8_bytes estimates")
        else:
            notes.append(f"input counting: {METHOD} ({self._exactness()}, {self.counting_basis})")
        if self.template_args:
            notes.append(f"template arguments sent with every request: {self._args_text()}")
        return notes

    def _load_counter(self, folder: _Folder) -> None:
        """Load the tokenizer and compile the template once, then count a fixed synthetic message. A failure
        leaves this session on utf8_bytes estimates (T2n's rule)."""
        self._counter, self._template, self._verified = None, folder.template, False
        if folder.tokenizer_sha256 is None:
            self._counting_problem = "the counting files could not be fingerprinted"
            return
        try:
            counter = FolderCounter(self.folder, folder.template, self.template_args)
            counter.count(_PROBE)
        except CountingUnavailable as exc:
            self._counting_problem = str(exc)
            return
        self._counter, self._counting_problem = counter, None

    async def refresh(self) -> str | None:
        """Before each later turn: the server must still answer, and the folder is read again. Returns a notice
        for the next answer (a changed folder, or an answer that differed), or None. Raises when either cannot
        be used, so no turn is admitted."""
        if self.identity is None:
            await self.prepare()
            return self._take_pending([])
        await self._health()
        await self._started_with_folder()
        folder = _read_folder(self.folder, self._file_hashes)
        before = self.identity
        changed = []
        if folder.tokenizer_sha256 != before.tokenizer_sha256:
            changed.append("tokenizer or counting configuration changed")
        if folder.size != before.file_size:
            changed.append(f"size {before.file_size} -> {folder.size} bytes")
        if folder.mtime != before.file_mtime:
            changed.append(f"latest modification {before.file_mtime} -> {folder.mtime}")
        if folder.template_sha256 != before.template_sha256:
            changed.append("chat template changed (SHA-256 "
                           f"{(before.template_sha256 or '')[:12]} -> {folder.template_sha256[:12]})")
        self.identity = self._identity_of(folder)
        if changed:
            self._load_counter(folder)
        self.resolve_counting_basis()  # the notes follow the basis: a version now known, a contradiction
        if not changed:
            return self._take_pending([])
        return self._take_pending([f"the model folder {before.file_name} changed on disk: {'; '.join(changed)}"])

    def _take_pending(self, lines: list[str]) -> str | None:
        lines, self._pending = [*self._pending, *lines], []
        return "; ".join(lines) if lines else None

    def _identity_of(self, folder: _Folder) -> ModelIdentity:
        return ModelIdentity(
            model_path=self.folder, request_model=self.folder, capacity=self.binding.model.context_limit_tokens,
            read_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), file_size=folder.size,
            file_mtime=folder.mtime, build=self._build, template_sha256=folder.template_sha256, slots=None,
            tokenizer_sha256=folder.tokenizer_sha256,
        )

    def _args_text(self) -> str:
        return ", ".join(f"{k}={json.dumps(v)}" for k, v in self.template_args.items())

    def _start_command(self) -> str:
        return f"mlx_lm.server --model {self.folder} --host {self._host} --port {self._port} (DECISIONS D53)."

    def _unusable(self, reason: str) -> MlxServerError:
        return MlxServerError(f"cannot use the MLX server at {self.root}: {reason}. Start it first: "
                              f"{self._start_command()}")

    async def _get(self, path: str) -> httpx.Response:
        try:
            async with self._client() as client:
                return await client.get(self.root + path, headers={"Accept": "application/json"})
        except httpx.TimeoutException:
            raise self._unusable(f"{path}: no answer within the timeout") from None
        except httpx.TransportError:
            raise self._unusable(f"{path}: could not connect") from None

    async def _health(self) -> None:
        response = await self._get("/health")
        # mlx-lm 0.32.2, mlx_lm/server.py (handle_health_check, is_healthy): /health answers 503 exactly when the
        # generation thread is no longer alive or generation failed, and it does not recover; the process keeps
        # running. Seen 2026-11-22 when the 27B ran out of GPU memory.
        if response.status_code == 503:
            raise MlxServerError(
                f"cannot use the MLX server at {self.root}: /health returned HTTP 503, so it is running but can no "
                "longer generate (its own log says why; running out of memory does this). Stop it and start it "
                f"again: {self._start_command()}"
            )
        if response.status_code != 200:
            raise self._unusable(f"/health returned HTTP {response.status_code}")

    async def _started_with_folder(self) -> None:
        response = await self._get("/v1/models")
        if response.status_code != 200:
            raise self._unusable(f"/v1/models returned HTTP {response.status_code}")
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        data = parsed.get("data") if isinstance(parsed, dict) else None
        if not isinstance(data, list):
            raise self._unusable("/v1/models did not return a list of models")
        ids = [m["id"] for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]
        # mlx-lm 0.32.2 lists the path it was started with as str(Path(path).resolve()) (read in its source and
        # seen in the 2026-11-22 records); the cache's repositories are listed too, and are not named here.
        if str(Path(self.folder).resolve()) in ids:
            return
        paths = [i for i in ids if i.startswith("/")]
        listed = f"it lists {', '.join(paths)}" if paths else "it lists no model folder"
        raise MlxServerError(
            f"the MLX server at {self.root} was not started with the model folder {self.folder} ({listed}). "
            f"Start it with --model {self.folder}: mlx_lm.server --model {self.folder} --host {self._host} "
            f"--port {self._port} (DECISIONS D53)."
        )

    # --- counting (T47b) ------------------------------------------------------------

    def counting_identity(self) -> ModelIdentity | None:
        """The identity Verify counting records are keyed by: the turn identity, except that `template_sha256`
        covers the template together with the binding's template arguments. With no arguments it is the
        template's own SHA-256; with arguments it is the SHA-256 of the template's bytes, a NUL byte, and the
        arguments as canonical JSON (sorted keys, compact, UTF-8), so it is NOT the template file's hash."""
        if self.identity is None:
            return None
        return dataclasses.replace(self.identity, template_sha256=self._counting_hash(self._template))

    def _counting_hash(self, template: bytes) -> str:
        if not self.template_args:
            return hashlib.sha256(template).hexdigest()
        args = json.dumps(self.template_args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(template + b"\0" + args.encode("utf-8")).hexdigest()

    def _counting_identity_of(self, identity: ModelIdentity | None) -> ModelIdentity | None:
        """The counting identity for a turn identity recorded on a request, while its template is the one loaded."""
        if identity is None or identity.template_sha256 != hashlib.sha256(self._template).hexdigest():
            return None
        return dataclasses.replace(identity, template_sha256=self._counting_hash(self._template))

    def resolve_counting_basis(self, *, verified_now: bool = False) -> None:
        """Look up the verification records for the counting identity again. Runs in prepare and refresh, not
        while an answer streams. A verification that just ran (`verified_now`) supersedes this session's
        earlier contradiction."""
        if verified_now:
            self._contradicted = False
        if self._counter is None:
            self._verified, self.counting_basis = False, f"byte estimate (utf8_bytes): {self._counting_problem}"
        elif self._build is None:
            self._verified, self.counting_basis = False, VERSION_UNKNOWN
        elif self.counting_records is None or self.identity is None:
            self._verified, self.counting_basis = False, "not verified"
        else:
            self._verified, self.counting_basis = self.counting_records(self.counting_identity())
            if self._contradicted and self._verified:
                self.counting_basis = "the runtime or input count differed this session; verify again"
        if self.identity is not None:
            self.notes = self._notes()  # the counting note always says the exactness and basis just resolved

    def _exactness(self) -> Exactness:
        exact = self._counter is not None and not self._contradicted and self._build is not None and self._verified
        return Exactness.EXACT if exact else Exactness.ESTIMATE

    def capabilities(self) -> CapabilityReport:
        return dataclasses.replace(super().capabilities(), input_counting=self._exactness())

    async def count_input(self, messages: Sequence[Message]) -> TokenCount:
        counter = self._counter
        if counter is None:
            return utf8_bytes_estimate(messages)
        try:
            tokens = await asyncio.to_thread(counter.count, messages)
        except CountingUnavailable as exc:
            return TokenCount.unavailable(f"{METHOD}: {exc}")
        return TokenCount(tokens, METHOD, self._exactness())

    def _count_contradicted(self, request: ChatRequest, admitted: TokenCount, warning: str) -> None:
        if admitted.exactness is not Exactness.EXACT:
            return
        self._contradicted = True  # this session's later counts are estimates
        counted = self._counting_identity_of(request.model_identity)
        if counted is not None and self.on_contradiction is not None:
            self.on_contradiction(dataclasses.replace(request, model_identity=counted))

    async def verify_counting(self) -> tuple[list[Probe], int]:
        """T2n's two fixed probes on this folder: for each, the own count against the input total the server
        reports. Each probe is one dispatch under the binding's budget. Returns the probes and the dispatch
        count; raises VerificationIncomplete when a probe gives no total or the probes report two versions."""
        if self.identity is None:
            raise ConfigError(f"binding {self.binding.name!r}: Verify counting needs the model folder read first")
        if self._counter is None:
            raise MlxServerError(f"own counting is unavailable for this folder ({self._counting_problem}), so "
                                 "there is nothing to verify")
        probes, dispatches, versions = [], 0, []
        for n, messages in enumerate(VERIFY_PROBES, 1):
            try:
                native = self._counter.count(messages)
            except CountingUnavailable as exc:
                raise VerificationIncomplete(f"probe {n} could not be counted ({exc})", dispatches) from None
            dispatches += 1
            result = await dispatch_probe(self, self.identity, messages, n)
            observed = result.diagnostics
            version = observed.extra.get("mlx_fingerprint")
            if not version or observed.reported_model != self.folder or observed.extra.get("mlx_identity_conflict"):
                self._contradicted = True
                raise VerificationIncomplete(f"probe {n}: the stream did not consistently identify the expected "
                                             "model and build", dispatches)
            versions.append(version)
            if version != versions[0]:
                self._contradicted = True
                raise VerificationIncomplete(f"the probes reported different server versions ({versions})", dispatches)
            probes.append(reported_probe(native, result.usage, n))
        return probes, dispatches

    # --- request ----------------------------------------------------------------

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        body = super()._body(request)
        body["model"] = self.folder
        if self.template_args:
            body["chat_template_kwargs"] = dict(self.template_args)
        return body

    # --- answer -------------------------------------------------------------------

    def _usage(self, raw: Mapping[str, Any], request: ChatRequest, diag: DiagnosticsBuilder) -> Usage:
        usage = super()._usage(raw, request, diag)
        # The reused prefix, as the server reported it (mlx-lm 0.32.2, Step 0's record). The server reports no
        # newly processed count, so server_prompt_tokens stays None; none is derived by subtraction.
        details = raw.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        if isinstance(cached, int) and not isinstance(cached, bool) and cached >= 0:
            diag.server_cached_tokens = cached
        return usage

    def _on_chunk(self, request: ChatRequest, chunk: Mapping[str, Any], diag: DiagnosticsBuilder) -> None:
        fingerprint = chunk.get("system_fingerprint")
        model = chunk.get("model")
        model_mismatch = isinstance(model, str) and model != self.folder
        differences, notices = [], []
        if model_mismatch:
            diag.extra["mlx_identity_conflict"] = True
            if not diag.extra.get("mlx_model_warned"):
                diag.extra["mlx_model_warned"] = True
                differences.append(f"expected model {self.folder}, got {model}")
                notices.append(f"the MLX server answered as {model}, not the folder sent ({self.folder})")
        if isinstance(fingerprint, str) and fingerprint:
            first = diag.extra.setdefault("mlx_fingerprint", fingerprint)
            if fingerprint != first:
                diag.extra["mlx_identity_conflict"] = True
        if isinstance(fingerprint, str) and fingerprint and fingerprint != self._build:
            if self._build is not None and not diag.extra.get("mlx_build_warned"):
                diag.extra["mlx_build_warned"] = True
                differences.append(f"expected system_fingerprint {self._build}, got {fingerprint}")
                notices.append(f"the MLX server now reports {fingerprint} (was {self._build})")
            if not model_mismatch or self._build is None:
                self._build = fingerprint  # the first one seen in this process, or what arrived instead
                if self.identity is not None:
                    self.identity = dataclasses.replace(self.identity, build=fingerprint)
        if not differences:
            return
        if request.call_role is not CallRole.VERIFICATION and request.admitted_input is not None:
            # Even the first (estimated) answer in a new process cannot establish the build for a different model.
            self._contradicted = True
            self._count_contradicted(request, request.admitted_input, "; ".join(differences))
        diag.warnings.append(f"{_WARNING_PREFIX} {'; '.join(differences)}")
        if request.call_role is not CallRole.VERIFICATION:
            self._pending.extend(notices)

    def _before_completion(self, request: ChatRequest, state, diag: DiagnosticsBuilder) -> None:
        if (request.call_role is not CallRole.VERIFICATION and request.admitted_input is not None
                and request.admitted_input.exactness is Exactness.EXACT):
            missing = []
            if diag.reported_model != self.folder:
                missing.append(f"expected model {self.folder}, got {diag.reported_model or 'none'}")
            if not diag.extra.get("mlx_fingerprint"):
                missing.append("missing system_fingerprint")
            if missing:
                diag.extra["mlx_identity_conflict"] = True
                if not diag.extra.get("mlx_model_warned"):
                    diag.warnings.append(f"{_WARNING_PREFIX} {'; '.join(missing)}")
                self._contradicted = True
                self._count_contradicted(request, request.admitted_input, "; ".join(missing))
        super()._before_completion(request, state, diag)
