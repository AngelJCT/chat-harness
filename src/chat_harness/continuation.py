"""T51b fingerprints. Only the digest is kept with an attempt."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Sequence

from chat_harness.domain import Message


def digest(values: list) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def base_fingerprint(messages: Sequence[Message]) -> str:
    return "messages-v1:" + digest([[m.role.value, m.content] for m in messages])


def gguf_fingerprint(path: str) -> str | None:
    try:
        resolved = Path(path).resolve(strict=True)
        stat = resolved.stat()
    except (OSError, RuntimeError, ValueError):
        return None
    return "gguf-v1:" + digest([str(resolved), stat.st_size, stat.st_mtime_ns])
