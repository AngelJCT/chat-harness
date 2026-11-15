"""A file attached to one message (T27, DECISIONS D34).

The file is read once, by the readers the local library uses (`.md`, `.txt`, `.html`, `.htm`, `.pdf`), and
cut into passages by the same `chunk` a page goes through. It is a source the user supplied, as a URL in the
message is: its passages are fitted to the turn's evidence allowance, sent as `[S1]…`, stored with the turn,
and checked like any source.

- It is named `attached:<file name>`. The folder it came from is in no request and no stored row.
- Its text goes to a local binding only; the controller refuses a hosted one before anything is sent.
- When every passage fits the evidence allowance the file goes whole, in file order (`context.pack_context`);
  a larger file is selected against the message.
- Nothing here writes the file's bytes anywhere: the passages live in memory until the message is sent,
  then in the store with the turn.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass
from pathlib import Path

from chat_harness.domain import HarnessError
from chat_harness.search.library import read_data
from chat_harness.search.passages import ATTACHED, Attached, FileInfo, Source, chunk

MAX_NAME_CHARS = 200  # a policy value


class AttachmentRefused(HarnessError):
    pass


@dataclass(frozen=True)
class Attachment:
    info: Attached
    source: Source  # every passage of the file, in file order, marked supplied


def clean_name(name: str) -> str:
    """The file's own name: no folder, no control characters, at most MAX_NAME_CHARS."""
    last = name.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(c for c in last if c.isprintable()).strip()
    if not cleaned or cleaned in (".", ".."):
        raise AttachmentRefused("the attached file has no name")
    if len(cleaned) > MAX_NAME_CHARS:
        suffix = Path(cleaned).suffix[:16]
        cleaned = cleaned[: MAX_NAME_CHARS - len(suffix)] + suffix
    return cleaned


def read_attachment(name: str, data: bytes, *, passage_words: int, max_bytes: int,
                    keep_code: bool = False) -> Attachment:
    """The file as an attachment, or `AttachmentRefused` saying why it cannot be one. `keep_code` (T35): its
    code blocks keep their lines."""
    name = clean_name(name)
    url = ATTACHED + name
    page = read_data(name, data, url, max_bytes=max_bytes, keep_code=keep_code)
    if isinstance(page, str):
        raise AttachmentRefused(f"{name} {page}; nothing was attached")
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    source = chunk(page, passage_words, fetched_at=now, supplied=True)
    if not source.passages:
        raise AttachmentRefused(f"{name} has no text that could be read (a scanned PDF has none); nothing was "
                                "attached")
    digest = hashlib.sha256(data).hexdigest()
    info = Attached(name, len(data), digest, len(source.passages))
    return Attachment(info, Source(url, source.passages, True, FileInfo(len(data), digest)))
