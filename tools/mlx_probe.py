"""MLX server probe: T47 Step 0 (DECISIONS D53).

Angel runs this against an `mlx_lm.server` that Angel started on loopback.
It sends a fixed set of small synthetic requests and writes what the server
answered (shapes, field names, the counts it reports) to one JSON file. That
file is a result: agents do not create or edit it (AGENTS.md).

It records no timings or durations of any kind, and judges no answer. Every
fact about the server's API in T47 comes from documentation, so each step is
tolerant: an error status, a non-JSON body or a malformed stream is recorded
and the run goes on. One request per step, no retries.

    uv run python tools/mlx_probe.py --base-url http://127.0.0.1:8081 \\
        --model-folder <folder> --read-timeout-s <seconds> \\
        [--out <path>] [--max-tokens N] [--missing-model]

Without --out the file goes to
<repo>/measurements/<UTC date>-mlx-probe-<folder name>.json. An existing
file is never overwritten.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import os
import platform
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

TOOL_VERSION = "mlx_probe 1"

# Policy bound, not a measurement: how long to wait for a loopback connection.
CONNECT_TIMEOUT_S = 5.0
# Policy bound, not a measurement: the cap sent as max_tokens with each
# generating request (the cap step sends 1).
DEFAULT_MAX_TOKENS = 64

# Policy bounds on how much of an answer is read.
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024
ERROR_READ_BYTES = 64 * 1024
HEAD_CHARS = 200
ERROR_HEAD_CHARS = 500
MAX_MODEL_IDS = 50

HASHED_FILES = ("chat_template.jinja", "tokenizer.json", "tokenizer_config.json", "config.json")
MISSING_MODEL = "/nonexistent/chat-harness-mlx-probe"

# The harness's existing counting-probe texts.
SYSTEM = "You answer in one short sentence."
U1 = "Name a color."
A1 = "Blue."
U2 = "Name another one."
CAP_PROMPT = "Count from one to twenty in words."

KNOWN_CHUNK_KEYS = frozenset({"id", "object", "created", "model", "system_fingerprint", "choices", "usage"})
THINK_TAG = "<think>"

REPO_ROOT = Path(__file__).resolve().parent.parent


class ProbeRefused(ValueError):
    """The probe will not run with these arguments; nothing was sent."""


class ServerUnreachable(Exception):
    """The first request could not connect."""


# ---------------------------------------------------------------- arguments

def check_base_url(base_url: str) -> str:
    """Return the server root without a trailing slash; refuse non-loopback hosts."""
    try:
        url = httpx.URL(base_url)
    except (httpx.InvalidURL, TypeError) as exc:
        raise ProbeRefused(f"not a URL: {base_url!r} ({exc})") from exc
    if url.scheme not in ("http", "https"):
        raise ProbeRefused(f"base URL must be http or https: {base_url!r}")
    host = url.host
    loopback = host == "localhost"
    if not loopback:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
    if not loopback:
        raise ProbeRefused(f"base URL host is not loopback: {host!r}")
    if url.path not in ("", "/") or url.query:
        raise ProbeRefused(f"base URL must be the server root (no path such as /v1): {base_url!r}")
    return str(url).rstrip("/")


def check_folder(model_folder: str | os.PathLike[str]) -> Path:
    """Return the folder as an absolute path; refuse one without config.json."""
    folder = Path(os.path.abspath(os.path.expanduser(os.fspath(model_folder))))
    if not folder.is_dir():
        raise ProbeRefused(f"model folder does not exist: {folder}")
    if not (folder / "config.json").is_file():
        raise ProbeRefused(f"model folder has no config.json: {folder}")
    return folder


def default_out_path(root: Path, folder: Path, date: dt.date) -> Path:
    return Path(root) / "measurements" / f"{date.isoformat()}-mlx-probe-{Path(folder).name}.json"


# ------------------------------------------------------------------- folder

def _utc_iso(timestamp: float) -> str:
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _dig(data: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def describe_folder(folder: Path) -> dict[str, Any]:
    """What the folder holds, read from disk. Weight files are never opened."""
    files: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        for name in sorted(filenames):
            path = Path(dirpath) / name
            entry: dict[str, Any] = {"name": path.relative_to(folder).as_posix()}
            try:
                st = path.stat()
                entry["size_bytes"] = st.st_size
                entry["modified_utc"] = _utc_iso(st.st_mtime)
            except OSError as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
            files.append(entry)

    sha256: dict[str, Any] = {}
    for name in HASHED_FILES:
        path = folder / name
        if not path.is_file():
            sha256[name] = None
            continue
        try:
            sha256[name] = _sha256(path)
        except OSError as exc:
            sha256[name] = {"error": f"{type(exc).__name__}: {exc}"}

    config: dict[str, Any] = {
        "architectures": None,
        "model_type": None,
        "quantization_bits": None,
        "text_config_max_position_embeddings": None,
        "has_vision_config": None,
    }
    config_path = folder / "config.json"
    if config_path.is_file():
        try:
            with config_path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            config["error"] = f"{type(exc).__name__}: {exc}"
        else:
            config["architectures"] = _dig(data, "architectures")
            config["model_type"] = _dig(data, "model_type")
            config["quantization_bits"] = _dig(data, "quantization", "bits")
            config["text_config_max_position_embeddings"] = _dig(data, "text_config", "max_position_embeddings")
            config["has_vision_config"] = isinstance(data, dict) and "vision_config" in data

    return {"path": str(folder), "files": files, "sha256": sha256, "config": config}


# ---------------------------------------------------------------- answers

def _text_summary(text: str) -> dict[str, Any]:
    return {"chars": len(text), "head": text[:HEAD_CHARS]}


def _read_health(data: Any) -> dict[str, Any]:
    return {"body": data}


def _read_models(folder: Path) -> Callable[[Any], dict[str, Any]]:
    def read(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            return {"top_level_type": type(data).__name__}
        entries = data.get("data")
        out: dict[str, Any] = {"top_level_keys": list(data), "data_count": None,
                               "entry_keys": None, "ids": None,
                               "id_matches_folder_path": None, "id_matches_folder_name": None}
        if isinstance(entries, list):
            keys: list[str] = []
            ids: list[Any] = []
            for entry in entries:
                if isinstance(entry, dict):
                    keys.extend(k for k in entry if k not in keys)
                    if "id" in entry:
                        ids.append(entry["id"])
            out["data_count"] = len(entries)
            out["entry_keys"] = keys
            out["ids"] = ids[:MAX_MODEL_IDS]
            out["id_matches_folder_path"] = str(folder) in ids
            out["id_matches_folder_name"] = folder.name in ids
        return out
    return read


def _read_completion(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"top_level_type": type(data).__name__}
    out: dict[str, Any] = {
        "top_level_keys": list(data),
        "model": data.get("model"),
        "system_fingerprint": data.get("system_fingerprint"),
        "usage": data.get("usage"),
        "first_choice_keys": None,
        "finish_reason": None,
        "message_keys": None,
        "message_text": {},
    }
    texts: dict[str, str] = {}
    choices = data.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else None
    if isinstance(first, dict):
        out["first_choice_keys"] = list(first)
        out["finish_reason"] = first.get("finish_reason")
        message = first.get("message")
        if isinstance(message, dict):
            out["message_keys"] = list(message)
            texts = {k: v for k, v in message.items() if isinstance(v, str)}
    out["message_text"] = {k: _text_summary(v) for k, v in texts.items()}
    out["think_tag_in_text"] = any(THINK_TAG in v for v in texts.values())
    return out


class _StreamSummary:
    """Accumulates what a Server-Sent Events answer carried, line by line."""

    def __init__(self) -> None:
        self.data_chunks = 0  # JSON-object data lines; usage chunk_index counts these from 0
        self.chunk_keys: list[str] = []
        self.delta_keys: list[str] = []
        self.delta_text: dict[str, list[str]] = {}
        self.usage_seen: list[dict[str, Any]] = []
        self.models_seen: list[Any] = []
        self.fingerprints_seen: list[Any] = []
        self.finish_reasons: list[Any] = []
        self.done_received = False
        self.non_json_count = 0  # data lines that are not a JSON object
        self.non_json_first_head: str | None = None
        self.non_data_lines = 0
        self.other_chunk_keys: dict[str, Any] = {}
        self.truncated = False
        self.lines_seen = 0

    def feed(self, line: str) -> None:
        if not line.strip():
            return
        self.lines_seen += 1
        if not line.startswith("data:"):
            self.non_data_lines += 1
            return
        payload = line[5:]
        if payload.startswith(" "):
            payload = payload[1:]
        if payload.strip() == "[DONE]":
            self.done_received = True
            return
        try:
            chunk = json.loads(payload)
        except ValueError:
            chunk = None
        if not isinstance(chunk, dict):
            self.non_json_count += 1
            if self.non_json_first_head is None:
                self.non_json_first_head = payload[:HEAD_CHARS]
            return

        index = self.data_chunks
        self.data_chunks += 1
        self.chunk_keys.extend(k for k in chunk if k not in self.chunk_keys)
        if "model" in chunk and chunk["model"] not in self.models_seen:
            self.models_seen.append(chunk["model"])
        if "system_fingerprint" in chunk and chunk["system_fingerprint"] not in self.fingerprints_seen:
            self.fingerprints_seen.append(chunk["system_fingerprint"])
        if chunk.get("usage") is not None:
            self.usage_seen.append({"chunk_index": index, "usage": chunk["usage"]})
        for key, value in chunk.items():
            if key not in KNOWN_CHUNK_KEYS:
                self.other_chunk_keys[key] = value
        choices = chunk.get("choices")
        if isinstance(choices, list):
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                delta = choice.get("delta")
                if isinstance(delta, dict):
                    for key, value in delta.items():
                        if key not in self.delta_keys:
                            self.delta_keys.append(key)
                        if isinstance(value, str):
                            self.delta_text.setdefault(key, []).append(value)
                if choice.get("finish_reason") is not None:
                    self.finish_reasons.append(choice["finish_reason"])

    def result(self) -> dict[str, Any]:
        texts = {k: "".join(parts) for k, parts in self.delta_text.items()}
        return {
            "data_chunks": self.data_chunks,
            "chunk_keys": self.chunk_keys,
            "delta_keys": self.delta_keys,
            "delta_text": {k: _text_summary(v) for k, v in texts.items()},
            "usage_seen": self.usage_seen,
            "models_seen": self.models_seen,
            "system_fingerprints_seen": self.fingerprints_seen,
            "finish_reasons": self.finish_reasons,
            "done_received": self.done_received,
            "non_json_data_lines": {"count": self.non_json_count, "first_head": self.non_json_first_head},
            "non_data_lines": self.non_data_lines,
            "other_chunk_keys": self.other_chunk_keys,
            "truncated": self.truncated,
            "think_tag_in_text": any(THINK_TAG in v for v in texts.values()),
        }


def _read_bounded(response: httpx.Response, limit: int) -> tuple[bytes, bool]:
    body = bytearray()
    for piece in response.iter_bytes():
        body.extend(piece)
        if len(body) > limit:
            return bytes(body[:limit]), True
    return bytes(body), False


def _read_stream(response: httpx.Response, summary: _StreamSummary) -> None:
    buffer = b""
    total = 0
    for piece in response.iter_bytes():
        total += len(piece)
        if total > MAX_BODY_BYTES:
            summary.truncated = True
            return
        buffer += piece
        while (newline := buffer.find(b"\n")) >= 0:
            line, buffer = buffer[:newline], buffer[newline + 1:]
            if len(line) > MAX_LINE_BYTES:
                summary.truncated = True
                return
            summary.feed(line.rstrip(b"\r").decode("utf-8", "replace"))
        if len(buffer) > MAX_LINE_BYTES:
            summary.truncated = True
            return
    if buffer.strip():
        summary.feed(buffer.rstrip(b"\r").decode("utf-8", "replace"))


# -------------------------------------------------------------------- steps

def _is_2xx(status: int) -> bool:
    return 200 <= status < 300


def _exception_error(exc: Exception) -> dict[str, str]:
    return {"type": type(exc).__name__, "message": str(exc)}


def _json_step(client: httpx.Client, record: dict[str, Any], reader: Callable[[Any], dict[str, Any]]) -> None:
    request = record["request"]
    kwargs = {} if request["body"] is None else {"json": request["body"]}
    with client.stream(request["method"], request["path"], **kwargs) as response:
        record["status"] = response.status_code
        raw, truncated = _read_bounded(response, MAX_BODY_BYTES)
    text_head = raw[: ERROR_HEAD_CHARS * 4].decode("utf-8", "replace")[:ERROR_HEAD_CHARS]
    if not _is_2xx(response.status_code):
        record["error"] = {"type": "http_status", "body_head": text_head}
        return
    try:
        data = json.loads(raw)
    except ValueError:
        record["error"] = {"type": "not_json", "body_head": text_head, "truncated": truncated}
        return
    record["result"] = reader(data)


def _stream_step(client: httpx.Client, record: dict[str, Any]) -> None:
    request = record["request"]
    summary = _StreamSummary()
    try:
        with client.stream(request["method"], request["path"], json=request["body"]) as response:
            record["status"] = response.status_code
            if not _is_2xx(response.status_code):
                raw, _ = _read_bounded(response, ERROR_READ_BYTES)
                record["error"] = {"type": "http_status",
                                   "body_head": raw.decode("utf-8", "replace")[:ERROR_HEAD_CHARS]}
                return
            _read_stream(response, summary)
    except httpx.HTTPError:
        if summary.lines_seen:
            record["result"] = summary.result()  # what arrived before the failure
        raise
    record["result"] = summary.result()


def _plan(folder: Path, max_tokens: int, missing_model: bool) -> list[tuple[str, str, str, dict[str, Any] | None, bool]]:
    """(step, method, path, body, streamed) in the order they are sent."""
    model = str(folder)
    opening = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": U1}]
    follow_up = opening + [{"role": "assistant", "content": A1}, {"role": "user", "content": U2}]
    usage_on = {"include_usage": True}
    chat = "/v1/chat/completions"

    def body(messages: list[dict[str, str]], *, stream: bool, cap: int = max_tokens,
             name: str = model, **extra: Any) -> dict[str, Any]:
        return {"model": name, "messages": messages, "max_tokens": cap, "stream": stream, **extra}

    plan: list[tuple[str, str, str, dict[str, Any] | None, bool]] = [
        ("health", "GET", "/health", None, False),
        ("models", "GET", "/v1/models", None, False),
        ("answer", "POST", chat, body([{"role": "user", "content": U1}], stream=False), False),
        ("stream_usage", "POST", chat, body(opening, stream=True, stream_options=usage_on), True),
        ("stream_follow_up", "POST", chat, body(follow_up, stream=True, stream_options=usage_on), True),
        ("stream_no_options", "POST", chat, body(opening, stream=True), True),
        ("thinking_off", "POST", chat, body(opening, stream=True, stream_options=usage_on,
                                            chat_template_kwargs={"enable_thinking": False}), True),
        ("thinking_on", "POST", chat, body(opening, stream=True, stream_options=usage_on,
                                           chat_template_kwargs={"enable_thinking": True}), True),
        ("cap", "POST", chat, body([{"role": "user", "content": CAP_PROMPT}], stream=False, cap=1), False),
    ]
    if missing_model:
        plan.append(("missing_model", "POST", chat,
                     body([{"role": "user", "content": U1}], stream=False, name=MISSING_MODEL), False))
    return plan


def run_probe(base_url: str, model_folder: str | os.PathLike[str], *, read_timeout_s: float,
              max_tokens: int = DEFAULT_MAX_TOKENS, missing_model: bool = False,
              transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Send the fixed steps and return the record. Raises ProbeRefused before
    any request for bad arguments, ServerUnreachable if the first request
    cannot connect."""
    base = check_base_url(base_url)
    folder = check_folder(model_folder)
    if not read_timeout_s > 0:
        raise ProbeRefused("--read-timeout-s must be positive")
    if max_tokens < 1:
        raise ProbeRefused("--max-tokens must be at least 1")

    record: dict[str, Any] = {
        "probe": {
            "tool": TOOL_VERSION,
            "run_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "base_url": base,
            "python": platform.python_version(),
            "httpx": httpx.__version__,
            "options": {"max_tokens": max_tokens, "read_timeout_s": read_timeout_s,
                        "missing_model": missing_model},
        },
        "folder": describe_folder(folder),
        "steps": [],
    }

    # Write and pool waits use the read bound too; all are policy values.
    timeout = httpx.Timeout(read_timeout_s, connect=CONNECT_TIMEOUT_S)
    with httpx.Client(base_url=base, timeout=timeout, transport=transport) as client:
        for position, (name, method, path, body, streamed) in enumerate(_plan(folder, max_tokens, missing_model)):
            step: dict[str, Any] = {"step": name,
                                    "request": {"method": method, "path": path, "body": body},
                                    "status": None}
            try:
                if streamed:
                    _stream_step(client, step)
                elif name == "health":
                    _json_step(client, step, _read_health)
                elif name == "models":
                    _json_step(client, step, _read_models(folder))
                else:
                    _json_step(client, step, _read_completion)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if position == 0:
                    raise ServerUnreachable(f"{type(exc).__name__}: {exc}") from exc
                step["error"] = _exception_error(exc)
            except httpx.HTTPError as exc:
                step["error"] = _exception_error(exc)
            record["steps"].append(step)
    return record


# --------------------------------------------------------------------- main

def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe an mlx_lm.server on loopback (T47 Step 0).")
    parser.add_argument("--base-url", required=True, help="server root, without /v1")
    parser.add_argument("--model-folder", required=True, help="MLX model folder on this machine")
    parser.add_argument("--read-timeout-s", type=float, required=True,
                        help="read timeout per request (a policy value; required)")
    parser.add_argument("--out", default=None, help="output file (never overwritten)")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS,
                        help=f"max_tokens sent with each generating request (default {DEFAULT_MAX_TOKENS})")
    parser.add_argument("--missing-model", action="store_true",
                        help="also send one request naming a folder that does not exist")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    args = _parse_args(argv)
    try:
        check_base_url(args.base_url)
        folder = check_folder(args.model_folder)
    except ProbeRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1

    if args.out is not None:
        out = Path(os.path.expanduser(args.out))
    else:
        out = default_out_path(REPO_ROOT, folder, dt.datetime.now(dt.timezone.utc).date())
    if out.exists():
        print(f"refused: {out} already exists; it is not overwritten", file=sys.stderr)
        return 1

    try:
        record = run_probe(args.base_url, folder, read_timeout_s=args.read_timeout_s,
                           max_tokens=args.max_tokens, missing_model=args.missing_model,
                           transport=transport)
    except ProbeRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except ServerUnreachable as exc:
        print(f"server unreachable, no file written: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        print(f"refused: {out} already exists; it is not overwritten", file=sys.stderr)
        return 1

    for step in record["steps"]:
        status = step["status"] if step["status"] is not None else "no status"
        error = step.get("error")
        suffix = f"  error: {error.get('type')}" if error else ""
        if error and "message" in error:
            suffix += f": {error['message']}"
        print(f"{step['step']}: {status}{suffix}")
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
