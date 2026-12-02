"""A conversation as a Markdown file (plan 2026-11-08 step 9.1, the conversation part).

Written from the store only: each turn's message, its stored answer, who answered, the check's label and
flags, what the turn's lookup did, and the sources it sent (title, address, dates; not the passage text).
Nothing is sent anywhere: the caller writes the text to a file or hands it to the browser as a download.
Memory notes are not part of a conversation and are not exported.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

from chat_harness.domain import HarnessError
from chat_harness.storage.store import ConversationStore
from chat_harness.views import source_views


class ExportRefused(HarnessError):
    pass


def _read_only_uri(database: Path, *, immutable: bool = False) -> str:
    return f"file:{quote(str(database.resolve()))}?mode=ro" + ("&immutable=1" if immutable else "")


def _copy_store_file(db: Path, copy_path: Path) -> None:
    try:
        with closing(sqlite3.connect(_read_only_uri(db), uri=True)) as source:
            source.row_factory = sqlite3.Row
            source.execute("PRAGMA busy_timeout = 5000")
            with closing(sqlite3.connect(copy_path)) as copy:
                source.backup(copy)  # includes what is still in the write-ahead log
                copy.execute("PRAGMA journal_mode = DELETE")  # one file, with no -wal or -shm beside it
    except sqlite3.OperationalError:
        wal = db.with_name(db.name + "-wal")
        if wal.exists() and wal.stat().st_size > 0:
            raise
        with closing(sqlite3.connect(_read_only_uri(db, immutable=True), uri=True)) as source:
            source.row_factory = sqlite3.Row
            with closing(sqlite3.connect(copy_path)) as copy:
                source.backup(copy)
                copy.execute("PRAGMA journal_mode = DELETE")


def export_store(db: Path, out: Path, *, stamp: str | None = None) -> tuple[Path, Path, dict[str, int]]:
    """The whole store, written twice into `out` (plan step 9.1): a copy of the SQLite file, which `--db`
    opens as it is, and a JSONL dump for reading with other tools. Returns both paths and the rows written
    per table.

    The store is opened read-only and is not upgraded. The JSONL's first line names the schema version and
    the tables; each further line is one row, `{"table": ..., "row": {...}}`, in primary-key order. The
    full-text index is derived from the notes and is not dumped. Both files hold every conversation's text
    and every note: they are created owner-only, and nothing here sends them anywhere. A deleted
    conversation's rows are in both, with the text already cleared.

    There is no import: the store's rules (rows written once, deleted text never written back) refuse a
    replay of dumped rows, and an import that set them aside could restore deleted text. Restore by
    opening the copied file."""
    if not db.is_file():
        raise ExportRefused(f"no store at {db}")
    stamp = stamp or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    copy_path, dump_path = out / f"store-{stamp}.db", out / f"store-{stamp}.jsonl"
    created: list[Path] = []
    counts: dict[str, int] = {}
    try:
        out.mkdir(parents=True, exist_ok=True)
        for target in (copy_path, dump_path):
            try:
                os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                created.append(target)
            except FileExistsError:
                raise ExportRefused(f"{target} already exists; nothing was written over it") from None
        _copy_store_file(db, copy_path)
        with closing(sqlite3.connect(_read_only_uri(copy_path, immutable=True), uri=True)) as conn:  # dump what was copied
            conn.row_factory = sqlite3.Row
            virtual = [r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL TABLE%'")]
            tables = [r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
                if not any(r["name"] == v or r["name"].startswith(v + "_") for v in virtual)]
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            with open(dump_path, "w", encoding="utf-8") as dump:
                dump.write(json.dumps({"chat_harness_store": True, "schema_version": version,
                                       "exported_at": stamp, "tables": tables}) + "\n")
                for table in tables:
                    keys = [r["name"] for r in conn.execute(f'PRAGMA table_info("{table}")') if r["pk"]]
                    order = ", ".join(f'"{k}"' for k in keys) or "rowid"
                    counts[table] = 0
                    for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY {order}'):
                        values = {k: ({"$bytes": base64.b64encode(v).decode("ascii")} if isinstance(v, bytes) else v)
                                  for k, v in zip(row.keys(), row)}
                        dump.write(json.dumps({"table": table, "row": values}, ensure_ascii=False) + "\n")
                        counts[table] += 1
    except ExportRefused:
        for target in created:
            target.unlink(missing_ok=True)
        raise
    except (sqlite3.Error, OSError) as exc:
        for target in created:
            target.unlink(missing_ok=True)
        for extra in ("-wal", "-shm"):
            Path(f"{copy_path}{extra}").unlink(missing_ok=True)
        raise ExportRefused(f"the store at {db} could not be exported: {exc}") from None
    return copy_path, dump_path, counts


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines()) or ">"


def conversation_markdown(store: ConversationStore, conversation_id: str, *, exported_at: str) -> str:
    record = store.get_conversation(conversation_id)
    if record is None or record.deleted_at is not None:
        raise ExportRefused(f"conversation {conversation_id} cannot be exported")
    turns = store.turns(conversation_id)
    lines = [f"# {record.title or '(untitled)'}", "",
             f"- Conversation: {record.id}",
             f"- Project: {record.project or 'General'}",
             f"- Created: {record.created_at}",
             f"- Exported: {exported_at} by chat-harness, from its store",
             f"- Turns: {len(turns)}"]
    if record.system_prompt:
        lines += ["", "## System prompt", "", _quote(record.system_prompt)]
    for turn in turns:
        attempts = store.attempts(turn.id)
        answer_attempt = next((a for a in attempts if a.id == turn.answer_attempt_id), None)
        by = None if answer_attempt is None else answer_attempt.answered_by
        answer_model = (answer_attempt.model_id if answer_attempt and answer_attempt.model_id else None) or turn.model_id
        who = (f"computed by the harness ({by.partition(':')[2]}); no model was called" if by
               else f"{turn.binding_name} ({answer_model})")
        lines += ["", f"## Turn {turn.seq}", "", "**You**", "", _quote(turn.user_text), ""]
        if turn.answer_text is None:
            last = attempts[-1].status if attempts else "none"
            lines += [f"**No answer stored** (attempts {turn.attempts}/{turn.budget.max_attempts}; last attempt: {last})"]
        else:
            lines += [f"**Answer** · {who} · attempts {turn.attempts}/{turn.budget.max_attempts}", "", turn.answer_text]
        notes = []
        web = turn.web
        if web is not None:
            notes.append(f"Lookup: {web.reason}" if not web.searched else
                         f"Lookup: searched {web.provider_host or 'the search provider'} for “{web.query}”")
            from_sources = web.from_sources
            if from_sources is None and turn.library is not None and turn.library.searched:
                from_sources = turn.library.from_sources
            if from_sources is None and turn.attachment is not None:
                from_sources = turn.attachment.from_sources
            if from_sources is False:
                notes.append(f"Not from sources: {web.no_source_reason or 'no usable passage'}")
        check = store.answer_check(turn.answer_attempt_id)
        if check is not None and turn.answer_text is not None:
            notes.append(f"Check: {check.label()}")
            notes += [f"  - {f.kind}: “{' '.join(turn.answer_text[f.start:f.end].split())}” ({f.detail})"
                      for f in check.flags]
        sources = source_views([(s.alias, s.passage) for s in store.turn_sources(turn.id)])
        if sources:
            notes.append("Sources sent:")
            notes += [f"  - {', '.join(s['aliases'])}: {s['title'] or '(untitled)'} — {s['url']} ({s['dates']})"
                      for s in sources]
        if notes:
            lines += ["", *(n if n.startswith("  - ") else f"- {n}" for n in notes)]
    return "\n".join(lines) + "\n"
