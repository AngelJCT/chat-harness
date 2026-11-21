"""JSONL records for evaluation runs. Every value written is observed, never filled in."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Iterator, Mapping

from chat_harness.domain import AttemptError, AttemptResult, ModelIdentity, TokenCount, Usage
from chat_harness.evaluation.questions import Question

TIMING_FIELDS = ("admission_s", "counting_s", "first_visible_text_s", "generation_s")  # client-side seconds (T15)
# T26: the fields of llama-server's own `timings` an item keeps, as the stream sent them: prompt tokens processed
# and their milliseconds, reused prompt tokens, generated tokens and their milliseconds.
SERVER_TIMING_FIELDS = ("prompt_n", "prompt_ms", "cache_n", "predicted_n", "predicted_ms")


def count_to_dict(count: TokenCount | None) -> dict[str, Any] | None:
    if count is None:
        return None
    return {"value": count.value, "method": count.method, "exactness": str(count.exactness)}


def usage_to_dict(usage: Usage | None) -> dict[str, Any] | None:
    if usage is None:
        return None
    return {
        "input": count_to_dict(usage.input_tokens),
        "output": count_to_dict(usage.output_tokens),
        "cached_input": count_to_dict(usage.cached_input_tokens),
        "reasoning": count_to_dict(usage.reasoning_tokens),
    }


def error_to_dict(error: AttemptError | None) -> dict[str, Any] | None:
    if error is None:
        return None
    return {"kind": str(error.kind), "message": error.message, "http_status": error.http_status}


def attempt_fields(result: AttemptResult) -> dict[str, Any]:
    return {
        "attempt_id": result.attempt_id,
        "status": str(result.status),
        "text": result.text,
        "interrupted": result.interrupted,
        "finish_reason": None if result.finish_reason is None else str(result.finish_reason),
        "usage": usage_to_dict(result.usage),
        "error": error_to_dict(result.error),
        "reported_model": result.diagnostics.reported_model,
        "reasoning_chars": result.diagnostics.reasoning_chars,
        "warnings": list(result.diagnostics.warnings),
    }


def server_timings(result: AttemptResult | None) -> dict[str, Any] | None:
    """T26: the server's own timings for the attempt, as its stream's last `timings` object carried them (read
    only; nothing is asked for). None when the stream carried none. A field the server did not send is None."""
    # UNVERIFIED: on any build but 11669, and in which chunk. Seen on b11669 (rows of 2026-11-17 and -18, 270
    # items, both row models): a streamed chat completion carries `timings` with prompt_n, cache_n, predicted_n,
    # prompt_ms and predicted_ms without being asked.
    timings = None if result is None else result.diagnostics.extra.get("timings")
    if not isinstance(timings, Mapping):
        return None
    return {name: value if isinstance(value := timings.get(name), (int, float)) and not isinstance(value, bool)
            else None for name in SERVER_TIMING_FIELDS}


def refused_fields(error: Exception) -> dict[str, Any]:
    """The attempt fields of a turn the harness refused before dispatch: nothing was sent."""
    return {
        "attempt_id": None,
        "status": "refused",
        "text": "",
        "interrupted": False,
        "finish_reason": None,
        "usage": None,
        "error": {"kind": "refused", "message": str(error), "http_status": None},
        "reported_model": None,
        "reasoning_chars": None,
        "warnings": [],
    }


def identity_fields(identity: ModelIdentity | None) -> dict[str, Any] | None:
    """What a detecting binding's server reported as loaded (T13a), for a run header or an item (T15).
    None for a binding that names its model."""
    if identity is None:
        return None
    return {"file": identity.file_name, "path": identity.model_path, "size_bytes": identity.file_size,
            "modified": identity.file_mtime, "build": identity.build, "template_sha256": identity.template_sha256,
            "capacity": identity.capacity, "slots": identity.slots, "read_at": identity.read_at}


def launch_fields(props: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """How the loaded llama-server was launched, as far as /props reports it (plan 2026-11-08, step 1.2): the
    slot count and the default generation settings, as sent. A field /props did not send is None; None when no
    /props was read (a binding that is not llama-server)."""
    if props is None:
        return None
    settings = props.get("default_generation_settings")
    slots = props.get("total_slots")
    return {"total_slots": slots if isinstance(slots, int) and not isinstance(slots, bool) else None,
            "default_generation_settings": settings if isinstance(settings, dict) else None}


def seconds(started: float, ended: float | None) -> float | None:
    """A monotonic-clock difference rounded to milliseconds; None when the end was never reached."""
    return None if ended is None else round(ended - started, 3)


def question_snapshot(q: Question) -> dict[str, Any]:
    """The question as an item records it. T38's optional fields are present only when the question has
    them, so an item of a set without them is what it was."""
    snapshot: dict[str, Any] = {
        "id": q.id,
        "language": q.language,
        "category": str(q.category),
        "expected": str(q.expected),
        "question": q.question,
        "gold": list(q.gold),
        "gold_as_of": None if q.gold_as_of is None else q.gold_as_of.isoformat(),
        "notes": q.notes,
    }
    if q.kind is not None:
        snapshot["kind"] = q.kind
    if q.must_contain:
        snapshot["must_contain"] = list(q.must_contain)
    if q.valid_until is not None:
        snapshot["valid_until"] = q.valid_until.isoformat()
    return snapshot


def harness_revision(root: Path) -> dict[str, Any]:
    """The git commit and dirty flag of the harness code, or nulls when unknown."""

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout if done.returncode == 0 else None

    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain")
    return {
        "commit": commit.strip() if commit else None,
        "dirty": None if status is None else bool(status.strip()),
    }


class JsonlWriter:
    """Writes one record per line and flushes it, so an interrupted run keeps what finished."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._file = path.open("x", encoding="utf-8")  # never overwrite results

    def write(self, record: dict[str, Any]) -> None:
        self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> JsonlWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)
