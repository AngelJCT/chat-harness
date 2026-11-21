"""Evidence snapshots, turn aliases, and answer checks in the conversation store (T8).

A snapshot is one source's extracted content: a page with every passage the
extractor cut from it (whole pages, by Angel's choice), or a provider snippet.
It is identified by URL, kind, and a hash of its title, stated dates, and
passage texts, so refetching unchanged content reuses it and changed content
makes a new one. Raw HTML is never stored.

A turn's candidates are recorded in rank order, each with the alias it was
sent under (S1, ...) or none, in the transaction that admits the turn.
Elsewhere a passage is named `t<seq>:S<k>`. When a prior answer goes out as
history, its bare citations become turn-scoped and a stub follows for each
source it cites, saying its passage is not in the request (T18; before T18 it
said "passage omitted; retrieve before relying on it"). The stub is not
evidence for a new answer.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Mapping, Sequence

from chat_harness.domain import new_id
from chat_harness.grounding import _ELEMENT_IN, FLAG_KINDS, MARKER, Check, Flag, Ref, code_spans, refs
from chat_harness.search.passages import Passage, Source, is_file
from chat_harness.search.pipeline import WebTurn, source_dates
from chat_harness.storage.migrations import StoreError

# Every kind of stored source. Since v18 the schema no longer lists them: a new kind is added here.
EVIDENCE_KINDS = frozenset({"page", "snippet", "file"})  # "file": a local library file (T21)

_BARE = re.compile(r"(?<![:\w])S(\d+)")  # a bare alias inside a marker: [S1, t2:S3] -> S1


@dataclass(frozen=True)
class TurnSource:
    """A passage as a turn sent it: its alias, where it is stored, and what the model saw."""

    seq: int
    alias: str
    passage_id: str
    evidence_id: str
    passage: Passage


def seen(passage: Passage) -> str:
    """What the model saw for a source that can support a claim: title, stated dates, and text.
    Not its URL or the harness's fetch time."""
    return "\n".join(x for x in (passage.title, passage.published, passage.modified, passage.text) if x)


@dataclass(frozen=True)
class Aliases:
    """A conversation's sent aliases, and its turns whose sources were sent but not stored (before v7)."""

    sent: Mapping[tuple[int, str], TurnSource]
    unstored: frozenset[int]

    def resolves(self, seq: int, alias: str) -> bool:
        return (seq, alias) in self.sent


@dataclass(frozen=True)
class Citation:
    ref: Ref
    seq: int  # the turn the reference names
    status: str  # current | earlier | unknown
    source: TurnSource | None


def content_hash(source: Source) -> str:
    first = source.passages[0]
    payload = [first.snippet, first.title, first.published, first.modified, first.truncated,
               [p.text for p in source.passages]]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


def write_turn_evidence(tx: sqlite3.Connection, turn_id: str, web: WebTurn, sent: Sequence[Passage], now: str) -> None:
    """Link all source snapshots to the turn, then record the ranked candidates used to pack evidence."""
    stored: dict[int, str] = {}  # id(passage) -> passage row id
    for source in web.sources:
        if not source.passages:
            continue
        first = source.passages[0]
        kind = "file" if is_file(source.url) else "snippet" if first.snippet else "page"
        if kind not in EVIDENCE_KINDS:
            raise StoreError(f"unknown evidence kind {kind!r}")
        digest = content_hash(source)
        row = tx.execute("SELECT id FROM evidence WHERE url = ? AND kind = ? AND content_hash = ?",
                         (source.url, kind, digest)).fetchone()
        if row is None:
            evidence_id = new_id("ev")
            tx.execute(
                """INSERT INTO evidence (id, url, kind, content_hash, title, published, modified, truncated,
                                         first_fetched_at, created_at, file_bytes, file_sha256)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (evidence_id, source.url, kind, digest, first.title, first.published, first.modified,
                 int(first.truncated), None if first.snippet else first.fetched_at, now,
                 None if source.file is None else source.file.bytes,
                 None if source.file is None else source.file.sha256),
            )
            for ordinal, passage in enumerate(source.passages, 1):
                tx.execute("INSERT INTO evidence_passages (id, evidence_id, ordinal, text) VALUES (?, ?, ?, ?)",
                           (new_id("psg"), evidence_id, ordinal, passage.text))
        else:
            evidence_id = row["id"]
        tx.execute("INSERT INTO turn_snapshots (turn_id, evidence_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
                   (turn_id, evidence_id))
        ids = [r["id"] for r in tx.execute(
            "SELECT id FROM evidence_passages WHERE evidence_id = ? ORDER BY ordinal", (evidence_id,))]
        stored.update((id(p), pid) for p, pid in zip(source.passages, ids))
    aliases = {id(p): f"S{n}" for n, p in enumerate(sent, 1)}
    for rank, passage in enumerate(web.candidates, 1):
        tx.execute(
            """INSERT INTO turn_evidence (turn_id, rank, passage_id, alias, fetched_at, stale, supplied)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (turn_id, rank, stored[id(passage)], aliases.get(id(passage)), passage.fetched_at,
             int(passage.stale), int(passage.supplied)),
        )


_SENT = """
SELECT t.seq, te.alias, te.passage_id, te.fetched_at, te.stale, te.supplied, p.text, p.evidence_id,
       e.url, e.kind, e.title, e.published, e.modified, e.truncated
FROM turn_evidence te
JOIN turns t ON t.id = te.turn_id
JOIN evidence_passages p ON p.id = te.passage_id
JOIN evidence e ON e.id = p.evidence_id
WHERE te.alias IS NOT NULL AND {where}
ORDER BY t.seq, CAST(substr(te.alias, 2) AS INTEGER)
"""


def _turn_source(row: sqlite3.Row) -> TurnSource:
    passage = Passage(row["url"], row["title"], row["text"], row["kind"] == "snippet", row["fetched_at"],
                      row["published"], row["modified"], bool(row["stale"]), bool(row["supplied"]),
                      bool(row["truncated"]))
    return TurnSource(row["seq"], row["alias"], row["passage_id"], row["evidence_id"], passage)


def sent_sources(conn: sqlite3.Connection, turn_id: str) -> list[TurnSource]:
    """The passages a turn sent, in alias order."""
    return [_turn_source(r) for r in conn.execute(_SENT.format(where="te.turn_id = ?"), (turn_id,))]


def aliases(conn: sqlite3.Connection, conversation_id: str) -> Aliases:
    rows = conn.execute(_SENT.format(where="t.conversation_id = ?"), (conversation_id,)).fetchall()
    unstored = conn.execute(
        """SELECT t.seq FROM turns t JOIN turn_web w ON w.turn_id = t.id
           WHERE t.conversation_id = ? AND w.passages_sent > 0
             AND NOT EXISTS (SELECT 1 FROM turn_evidence te WHERE te.turn_id = t.id)""",
        (conversation_id,),
    ).fetchall()
    sources = [_turn_source(r) for r in rows]
    return Aliases({(s.seq, s.alias): s for s in sources}, frozenset(r["seq"] for r in unstored))


def citations(text: str, seq: int, known: Aliases) -> list[Citation]:
    """Every reference in an answer of turn `seq`, resolved against the stored aliases."""
    found = []
    for ref in refs(text):
        named = seq if ref.turn is None else ref.turn
        source = known.sent.get((named, ref.alias))
        status = "unknown" if source is None else "current" if named == seq else "earlier"
        found.append(Citation(ref, named, status, source))
    return found


def as_history(answer: str, seq: int, known: Aliases) -> str:
    """A prior answer as it goes out in history: turn-scoped citations, then a stub per cited source.
    Code is sent as it was written (Angel, 2026-11-14): `arr[S1]` in a code block or a code span is not a
    citation, so it is neither rewritten to `arr[t2:S1]` nor listed under the answer."""
    if not refs(answer):
        return answer
    code = code_spans(answer)

    def element(found: re.Match[str]) -> str:
        if found.group(1) is not None and found.group(4) is not None and found.group(3) is None:
            return found.group(0)  # [t1:S2–S5]: `refs` reads the bare end in the start's turn, so it stays (T46)
        return _BARE.sub(lambda r: f"t{seq}:S{r.group(1)}", found.group(0))

    def scoped(marker: re.Match[str]) -> str:
        if any(start <= marker.start() < end for start, end in code):
            return marker.group(0)
        return _ELEMENT_IN.sub(element, marker.group(0))

    text = MARKER.sub(scoped, answer)
    lines, seen = [], set()
    for citation in citations(answer, seq, known):
        key = (citation.seq, citation.ref.alias)
        if key in seen:
            continue
        seen.add(key)
        name = f"t{citation.seq}:{citation.ref.alias}"
        if citation.source is not None:
            p = citation.source.passage
            lines.append(f"{name} {p.title or '(untitled)'} — {p.url} · {source_dates(p)}")
        elif citation.seq in known.unstored:
            lines.append(f"{name} — not stored (that turn predates evidence storage)")
        else:
            lines.append(f"{name} — no such source was sent")
    # UNVERIFIED: that the old line ("Passage omitted; retrieve before relying on it.") invited invented sources,
    # since the model cannot retrieve anything (T18, a hypothesis from one reviewed conversation). Changing it
    # changes every conversation's history text, so each one with stubs misses its prompt cache once.
    stub = "[Sources cited above: id, title and link only. Their passages are not in this request.]"
    return text + "\n\n" + "\n".join([stub, *lines])


def write_check(tx: sqlite3.Connection, attempt_id: str, check: Check) -> None:
    unknown = sorted({f.kind for f in check.flags} - FLAG_KINDS)
    if unknown:
        raise StoreError(f"unknown flag kind {unknown[0]!r}; the kinds are grounding.FLAG_KINDS")
    tx.execute(
        """INSERT INTO answer_checks (attempt_id, checked, unsupported, uncited, unknown_citations, unsent_links)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (attempt_id, check.checked, check.unsupported, check.uncited, check.unknown, check.unsent),
    )
    for ordinal, flag in enumerate(check.flags, 1):
        tx.execute(
            """INSERT INTO answer_flags (attempt_id, ordinal, span_start, span_end, kind, detail)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (attempt_id, ordinal, flag.start, flag.end, flag.kind, flag.detail),
        )


def read_check(conn: sqlite3.Connection, attempt_id: str) -> Check | None:
    row = conn.execute("SELECT * FROM answer_checks WHERE attempt_id = ?", (attempt_id,)).fetchone()
    if row is None:
        return None
    flags = conn.execute(
        "SELECT * FROM answer_flags WHERE attempt_id = ? ORDER BY ordinal", (attempt_id,)
    ).fetchall()
    return Check(row["checked"], row["unsupported"], row["uncited"], row["unknown_citations"],
                 tuple(Flag(f["span_start"], f["span_end"], f["kind"], f["detail"]) for f in flags),
                 unsent=row["unsent_links"])
