"""Whether the answer's text was in what a turn sent (T38, DECISIONS D40).

For each answerable item whose turn was searched: is every `must_contain` string of its question (or, when the
question has none, any of its gold strings) in the titles and passages the turn sent? Read from the run's
database, opened read-only, so the file is not changed, nothing is created beside it, and an older store is
not upgraded. No model call.

It is a lower bound. A source can state the answer in other words, and then this says "not found" for an
answer that was sent. It separates two failures that a judged label cannot: the search did not bring the
answer, or it was sent and the answer is still wrong.

Compared after folding: case, accents and punctuation other than "." and ":" are ignored, so "1:59:30" and
"3.15" stay whole. A string is found only where it stands whole: no letter or digit right before or after it,
and a number does not continue past it through "." or ":" and another digit. So "1.9" is not found in "11.95"
or "1.9.2", and "4%" is not found in "4.00"; a "." or ":" that ends a sentence or a label does not count.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from chat_harness.memory import plain

_SENT = """SELECT e.title, p.text FROM turn_evidence t
           JOIN evidence_passages p ON p.id = t.passage_id JOIN evidence e ON e.id = p.evidence_id
           WHERE t.turn_id = ? AND t.alias IS NOT NULL"""
_SEPARATORS = re.compile(r"[^\w.:]+")


def fold(text: str) -> str:
    return " ".join(_SEPARATORS.sub(" ", plain(text.casefold())).split())


def _whole(folded: str, sent: str) -> bool:
    """`folded` stands in `sent` with no letter or digit beside it; a side where it has a digit also has no
    digit joined to it by "." or ":"."""
    before = r"(?<![^\W_])" + (r"(?<!\d[.:])" if folded[0].isdigit() else "")
    after = r"(?![^\W_])" + (r"(?![.:]\d)" if folded[-1].isdigit() else "")
    return re.search(before + re.escape(folded) + after, sent) is not None


def in_text(question: Mapping[str, Any], sent: str) -> bool:
    """`sent`: folded text. Every `must_contain` string, or else any gold string, each standing whole."""
    must = [fold(s) for s in question.get("must_contain") or [] if fold(s)]
    if must:
        return all(_whole(s, sent) for s in must)
    return any(fold(g) and _whole(fold(g), sent) for g in question.get("gold") or [])


def counted(item: Mapping[str, Any]) -> bool:
    """An answerable item whose turn was admitted and searched."""
    harness = item.get("harness") or {}
    web = harness.get("web") or {}
    return item["question"]["expected"] == "answer" and bool(harness.get("turn_id")) and bool(web.get("searched"))


def _read_only(database: Path) -> str:
    """A URI that reads the file and leaves nothing beside it. A plain read-only open of a store in WAL mode
    creates empty `-wal` and `-shm` files next to it; `immutable` does not. It is used only when no
    write-ahead log with content is waiting, since an immutable read would not see that content."""
    wal = database.with_name(database.name + "-wal")
    quiet = not wal.exists() or wal.stat().st_size == 0
    return f"file:{quote(str(database.resolve()))}?mode=ro" + ("&immutable=1" if quiet else "")


def answer_text_sent(items: Sequence[Mapping[str, Any]], database: Path) -> dict[str, bool] | None:
    """Question id -> whether the answer's text was sent, for the items `counted` counts. None when the
    database is missing or cannot be read as a store that keeps sent passages."""
    if not database.is_file():
        return None
    found: dict[str, bool] = {}
    try:
        with closing(sqlite3.connect(_read_only(database), uri=True)) as db:
            for item in items:
                if not counted(item):
                    continue
                rows = db.execute(_SENT, (item["harness"]["turn_id"],)).fetchall()
                sent = fold("\n".join(part for row in rows for part in row if part))
                found[item["question"]["id"]] = in_text(item["question"], sent)
    except sqlite3.Error:
        return None
    return found
