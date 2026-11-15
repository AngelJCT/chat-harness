"""Memory records in the conversation store (T9).

Every change writes a whole revision first, then the memory row; database
triggers keep the full-text index in the same transaction and refuse edits
that skip a revision, change a memory's identity or scope, or touch a
forgotten memory.

Forgetting keeps the memory's id, kind, scope, dates, and revision count, and
removes its text from the row, from every revision, and from the index. The
connection zeroes freed space (PRAGMA secure_delete) and the index removes
deleted terms at once (FTS5 secure-delete); the write-ahead log is then
checkpointed so its older pages go too. Copies outside these files (backups,
exports, a provider that received the text) are out of reach.

Maintenance (T10a) writes its own revisions (with the job's id) through
`apply_derived`, inside the job's commit. Undo writes a revision restoring the
one before a job's. Neither makes a maintenance event; every user change does.

Exemplars (T12a) are written by the feedback store (storage/feedback.py)
through `insert_note`, and edited and forgotten here like notes. Their request
and phrase are part of every revision and are redacted with the answer. Note
retrieval never returns one; `exemplars` lists those in scope for matching.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import Any, Iterable

from chat_harness.domain import new_id
from chat_harness.memory import (
    EXEMPLAR,
    PROVENANCE,
    SHORT_ID,
    InvalidMemory,
    MemoryConflict,
    MemoryForgotten,
    MemoryItem,
    MemoryOff,
    MemoryRef,
    MemoryRevision,
    UndoRefused,
    UnknownMemory,
    clean_aliases,
    clean_applicability,
    clean_kind,
    clean_language,
    clean_optional,
    clean_project,
    clean_text,
    distinct,
    match_query,
)
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore, _now


class _Unchanged:
    def __repr__(self) -> str:
        return "UNCHANGED"


UNCHANGED: Any = _Unchanged()


@dataclass(frozen=True)
class Forgotten:
    item: MemoryItem  # what remains: metadata only
    log_truncated: bool | None  # False: a reader kept the write-ahead log from emptying; None: no log


class MemoryStore:
    def __init__(self, store: ConversationStore) -> None:
        self._store = store
        self._conn = store._conn

    # --- changes ------------------------------------------------------------------

    def remember(
        self,
        text: str,
        *,
        project: str | None = None,
        kind: str = "note",
        language: str | None = None,
        canonical_en: str | None = None,
        aliases: Iterable[str] = (),
        source_conversation_id: str | None = None,
    ) -> MemoryItem:
        """Commit the user's literal note as revision 1."""
        item = new_note(text, project=project, kind=kind, language=language, canonical_en=canonical_en,
                        aliases=aliases, source_conversation_id=source_conversation_id)
        with self._store._tx() as tx:
            insert_note(tx, item)
        return item

    def edit(
        self,
        memory_id: str,
        *,
        revision: int,
        text: str | None = None,
        kind: str | None = None,
        language: Any = UNCHANGED,
        canonical_en: Any = UNCHANGED,
        aliases: Any = UNCHANGED,
        request: str | None = None,
        applicability: str | None = None,
    ) -> MemoryItem:
        """Correct a memory, keeping its identity. `revision` is the one the editor last saw.

        Changing the original text drops the canonical text and aliases derived
        from the old text, unless this edit supplies new ones. An edit that
        changes nothing writes no revision. An exemplar's request, phrase, and
        (when it was corrected) answer can change; its kind cannot, and it has
        no language, canonical text, or aliases.
        """
        with self._store._tx() as tx:
            current = self._current(tx, memory_id)
            if current.revision != revision:
                raise MemoryConflict(
                    f"memory {memory_id} is at revision {current.revision}, not {revision}; reload it and edit again"
                )
            if current.is_exemplar:
                return self._edit_exemplar(tx, current, text=text, kind=kind, request=request,
                                           applicability=applicability,
                                           derived=(language, canonical_en, aliases))
            if request is not None or applicability is not None:
                raise InvalidMemory(f"{memory_id[:SHORT_ID]} is a note; only an exemplar has a request and a phrase")
            new_text = current.original_text if text is None else clean_text(text)
            changed_text = new_text != current.original_text
            # A field the user gives is theirs; one kept from before keeps its mark.
            updated = replace(
                current,
                kind=current.kind if kind is None else clean_kind(kind),
                original_text=new_text,
                original_language=current.original_language if language is UNCHANGED else clean_language(language),
                canonical_text_en=(
                    clean_optional(canonical_en) if canonical_en is not UNCHANGED
                    else None if changed_text else current.canonical_text_en
                ),
                canonical_derived=(
                    canonical_en is UNCHANGED and not changed_text and current.canonical_derived
                ),
                aliases=(
                    clean_aliases(aliases or ()) if aliases is not UNCHANGED
                    else () if changed_text else current.aliases
                ),
                aliases_derived=aliases is UNCHANGED and not changed_text and current.aliases_derived,
            )
            if updated.payload() == current.payload():
                return current
            updated = replace(updated, revision=current.revision + 1, updated_at=_now())
            _write(tx, current, updated)
        return updated

    def _edit_exemplar(
        self, tx: sqlite3.Connection, current: MemoryItem, *, text: str | None, kind: str | None,
        request: str | None, applicability: str | None, derived: tuple[Any, Any, Any],
    ) -> MemoryItem:
        if kind is not None and kind != EXEMPLAR:
            raise InvalidMemory(f"{current.id[:SHORT_ID]} is an exemplar and stays one; save a note separately")
        if any(value is not UNCHANGED and value not in (None, [], ()) for value in derived):
            raise InvalidMemory("an exemplar has no language tag, canonical text, or aliases")
        answer = current.original_text if text is None else clean_text(text, "an answer")
        if answer != current.original_text and current.outcome == "approved":
            raise InvalidMemory(f"{current.id[:SHORT_ID]} keeps the answer you approved; correct the answer "
                                "instead to save a different one")
        updated = replace(
            current, original_text=answer,
            request_text=current.request_text if request is None else clean_text(request, "a request"),
            applicability=current.applicability if applicability is None else clean_applicability(applicability),
        )
        if updated.payload() == current.payload():
            return current
        updated = replace(updated, revision=current.revision + 1, updated_at=_now())
        _write(tx, current, updated)
        return updated

    def undo(self, memory_id: str, *, revision: int) -> MemoryItem:
        """Restore the revision before a maintenance job's. `revision` is the one the user saw, and must be
        the job's. The undo is a new revision and makes no maintenance event."""
        with self._store._tx() as tx:
            current = self._current(tx, memory_id)
            if current.revision != revision:
                raise MemoryConflict(
                    f"memory {memory_id} is at revision {current.revision}, not {revision}; reload it first"
                )
            row = tx.execute("SELECT job_id FROM memory_revisions WHERE memory_id = ? AND revision = ?",
                             (memory_id, revision)).fetchone()
            if row["job_id"] is None:
                raise UndoRefused(f"revision {revision} of {memory_id[:SHORT_ID]} was not written by maintenance; "
                                  "edit the note to change it")
            previous = json.loads(tx.execute(
                "SELECT payload FROM memory_revisions WHERE memory_id = ? AND revision = ?", (memory_id, revision - 1)
            ).fetchone()["payload"])
            restored = replace(
                current,
                kind=previous["kind"], original_text=previous["original_text"],
                original_language=previous["original_language"], canonical_text_en=previous["canonical_text_en"],
                aliases=tuple(previous["aliases"]), canonical_derived=previous.get("canonical_derived", False),
                aliases_derived=previous.get("aliases_derived", False),
                revision=revision + 1, updated_at=_now(),
            )
            _write(tx, current, restored, restores=revision - 1)
        return restored

    def forget(self, memory_id: str) -> Forgotten:
        with self._store._tx() as tx:
            current = self._current(tx, memory_id)
            now = _now()
            revision = current.revision + 1
            tx.execute(
                "INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at) "
                "VALUES (?, ?, 'forget', NULL, ?)",
                (memory_id, revision, now),
            )
            tx.execute("UPDATE memory_revisions SET payload = NULL WHERE memory_id = ? AND payload IS NOT NULL",
                       (memory_id,))
            tx.execute(
                """UPDATE memory_items SET status = 'deleted', deleted_at = ?, updated_at = ?, revision = ?,
                       original_text = NULL, original_language = NULL, canonical_text_en = NULL, aliases = NULL,
                       canonical_derived = 0, aliases_derived = 0, request_text = NULL, applicability = NULL
                   WHERE id = ?""",
                (now, now, revision, memory_id),
            )
        return Forgotten(self.get(memory_id), self._store.checkpoint())

    def _current(self, conn: sqlite3.Connection, memory_id: str) -> MemoryItem:
        row = conn.execute("SELECT * FROM memory_items WHERE id = ?", (memory_id,)).fetchone()
        if row is None:
            raise UnknownMemory(f"no memory {memory_id!r}")
        if row["status"] == "deleted":
            raise MemoryForgotten(f"memory {memory_id} was forgotten")
        return _item(row)

    # --- reading --------------------------------------------------------------------

    def get(self, memory_id: str) -> MemoryItem | None:
        row = self._conn.execute("SELECT * FROM memory_items WHERE id = ?", (memory_id,)).fetchone()
        return None if row is None else _item(row)

    def resolve(self, given: str) -> str:
        """A memory id from its full form or a unique prefix (as shown by the CLI)."""
        return resolve_id(self._conn, "memory_items", "memory", UnknownMemory, given)

    def items(self, *, include_forgotten: bool = False, kind: str | None = None) -> list[MemoryItem]:
        """Every memory (of one kind, when given), most recently changed first."""
        rows = self._conn.execute(
            "SELECT * FROM memory_items WHERE (? OR status = 'active') AND (? IS NULL OR kind = ?) "
            "ORDER BY updated_at DESC, id",
            (include_forgotten, kind, kind),
        ).fetchall()
        return [_item(r) for r in rows]

    def from_conversation(self, conversation_id: str) -> list[MemoryItem]:
        """Active notes and examples saved from a conversation (T16 asks whether to keep them)."""
        rows = self._conn.execute(
            "SELECT * FROM memory_items WHERE status = 'active' AND source_conversation_id = ? ORDER BY created_at, id",
            (conversation_id,),
        ).fetchall()
        return [_item(r) for r in rows]

    def in_scope(self, project: str | None) -> list[MemoryItem]:
        """Active memories a conversation of this project can retrieve: General plus its own."""
        rows = self._conn.execute(
            "SELECT * FROM memory_items WHERE status = 'active' AND (project IS NULL OR project = ?) "
            "ORDER BY updated_at DESC, id",
            (project,),
        ).fetchall()
        return [_item(r) for r in rows]

    def revisions(self, memory_id: str) -> list[MemoryRevision]:
        rows = self._conn.execute(
            "SELECT * FROM memory_revisions WHERE memory_id = ? ORDER BY revision", (memory_id,)
        ).fetchall()
        return [
            MemoryRevision(r["revision"], r["reason"], None if r["payload"] is None else json.loads(r["payload"]),
                           r["created_at"], r["job_id"], r["restores"])
            for r in rows
        ]

    def retrieve(self, text: str, *, project: str | None) -> list[MemoryItem]:
        """Active memories in scope that share a content word with `text`, best match first."""
        query = match_query(text)
        if query is None:
            return []
        rows = self._conn.execute(
            """SELECT m.* FROM memory_fts JOIN memory_items m ON m.num = memory_fts.rowid
               WHERE memory_fts MATCH ? AND m.status = 'active' AND m.kind != 'exemplar'
                 AND (m.project IS NULL OR m.project = ?)
               ORDER BY bm25(memory_fts), m.updated_at DESC, m.id""",
            (query, project),
        ).fetchall()
        return distinct(_item(r) for r in rows)

    def exemplars(self, *, project: str | None) -> list[MemoryItem]:
        """Active exemplars a conversation of this project may match: General plus its own."""
        rows = self._conn.execute(
            "SELECT * FROM memory_items WHERE kind = 'exemplar' AND status = 'active' "
            "AND (project IS NULL OR project = ?) ORDER BY updated_at DESC, id",
            (project,),
        ).fetchall()
        return [_item(r) for r in rows]

    def written_by_job(self, memory_id: str, revision: int) -> str | None:
        """The maintenance job that wrote this revision, or None (the user's, or an undo)."""
        row = self._conn.execute("SELECT job_id FROM memory_revisions WHERE memory_id = ? AND revision = ?",
                                 (memory_id, revision)).fetchone()
        return None if row is None else row["job_id"]

    def used(self, attempt_id: str) -> list[MemoryRef]:
        """The memory revisions an attempt sent."""
        rows = self._conn.execute(
            "SELECT memory_id, revision FROM attempt_memory WHERE attempt_id = ? ORDER BY rowid", (attempt_id,)
        ).fetchall()
        return [MemoryRef(r["memory_id"], r["revision"]) for r in rows]


def resolve_id(conn: sqlite3.Connection, table: str, noun: str, unknown: type[Exception], given: str) -> str:
    """A row's id from its full form or a unique prefix (as shown by the CLI). `table` is a name from this
    package, never input."""
    rows = conn.execute(
        f"SELECT id FROM {table} WHERE id = ? OR substr(id, 1, length(?)) = ? LIMIT 3", (given, given, given)
    ).fetchall()
    if any(r["id"] == given for r in rows):
        return given
    if len(given) < SHORT_ID:
        raise unknown(f"no {noun} {given!r}; give at least {SHORT_ID} characters of its id")
    if len(rows) == 1:
        return rows[0]["id"]
    if rows:
        raise unknown(f"{given!r} matches more than one {noun}; give more of its id")
    raise unknown(f"no {noun} {given!r}")


def apply_derived(
    conn: sqlite3.Connection,
    current: MemoryItem,
    *,
    canonical_en: str | None,
    aliases: tuple[str, ...],
    job_id: str,
) -> MemoryItem:
    """Fill a note's missing canonical text and aliases from a job, marked derived, as its next revision.
    Called inside the job's commit, which has checked that `current` is still the note's state."""
    updated = replace(
        current,
        canonical_text_en=current.canonical_text_en or canonical_en,
        canonical_derived=current.canonical_derived or (current.canonical_text_en is None and canonical_en is not None),
        aliases=current.aliases or aliases,
        aliases_derived=current.aliases_derived or (not current.aliases and bool(aliases)),
        revision=current.revision + 1,
        updated_at=_now(),
    )
    _write(conn, current, updated, job_id=job_id)
    return updated


def new_note(
    text: str,
    *,
    project: str | None = None,
    kind: str = "note",
    language: str | None = None,
    canonical_en: str | None = None,
    aliases: Iterable[str] = (),
    source_conversation_id: str | None = None,
) -> MemoryItem:
    """A note at revision 1, validated, not yet stored. Its provenance is the user's own statement."""
    now = _now()
    return MemoryItem(
        id=new_id("mem"), kind=clean_kind(kind), project=clean_project(project), original_text=clean_text(text),
        original_language=clean_language(language), canonical_text_en=clean_optional(canonical_en),
        aliases=clean_aliases(aliases), provenance=PROVENANCE, source_conversation_id=source_conversation_id,
        status="active", revision=1, created_at=now, updated_at=now, deleted_at=None,
    )


def insert_note(conn: sqlite3.Connection, item: MemoryItem) -> None:
    """Store a new note or exemplar and its remember revision, inside the caller's transaction (remember,
    accepting a candidate in T10b, and feedback in T12a). From a conversation, its switch must be on."""
    source = item.source_conversation_id
    if source is not None:
        row = conn.execute("SELECT memory_enabled FROM conversations WHERE id = ?", (source,)).fetchone()
        if row is None:
            raise StoreError(f"unknown conversation {source}")
        if not row["memory_enabled"]:
            raise MemoryOff(f"Remember across chats is off for conversation {source}")
    conn.execute(
        """INSERT INTO memory_items (id, kind, project, original_text, original_language, canonical_text_en,
                                     aliases, provenance, source_conversation_id, status, revision,
                                     created_at, updated_at, request_text, applicability, source_message_id,
                                     outcome)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 1, ?, ?, ?, ?, ?, ?)""",
        (item.id, item.kind, item.project, item.original_text, item.original_language, item.canonical_text_en,
         _aliases_json(item.aliases), item.provenance, source, item.created_at, item.updated_at,
         item.request_text, item.applicability, item.source_message_id, item.outcome),
    )
    _record_revision(conn, item, "remember")


def current_item(conn: sqlite3.Connection, memory_id: str) -> MemoryItem | None:
    row = conn.execute("SELECT * FROM memory_items WHERE id = ?", (memory_id,)).fetchone()
    return None if row is None else _item(row)


def _aliases_json(aliases: tuple[str, ...]) -> str | None:
    return json.dumps(list(aliases), ensure_ascii=False) if aliases else None


def _write(
    conn: sqlite3.Connection, current: MemoryItem, updated: MemoryItem, *, job_id: str | None = None,
    restores: int | None = None,
) -> None:
    """Record `updated` as the next revision, then the row, from the revision it was based on."""
    _record_revision(conn, updated, "edit", job_id=job_id, restores=restores)
    changed = conn.execute(
        """UPDATE memory_items SET kind = ?, original_text = ?, original_language = ?, canonical_text_en = ?,
               aliases = ?, canonical_derived = ?, aliases_derived = ?, revision = ?, updated_at = ?,
               request_text = ?, applicability = ?
           WHERE id = ? AND revision = ? AND status = 'active'""",
        (updated.kind, updated.original_text, updated.original_language, updated.canonical_text_en,
         _aliases_json(updated.aliases), int(updated.canonical_derived), int(updated.aliases_derived),
         updated.revision, updated.updated_at, updated.request_text, updated.applicability, current.id,
         current.revision),
    ).rowcount
    if changed != 1:
        raise StoreError(f"memory {current.id} changed while it was being written")


def _record_revision(
    conn: sqlite3.Connection, item: MemoryItem, reason: str, *, job_id: str | None = None,
    restores: int | None = None,
) -> None:
    conn.execute(
        "INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at, job_id, restores) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (item.id, item.revision, reason, json.dumps(item.payload(), ensure_ascii=False, sort_keys=True),
         item.updated_at, job_id, restores),
    )


def _item(row: sqlite3.Row) -> MemoryItem:
    return MemoryItem(
        id=row["id"], kind=row["kind"], project=row["project"], original_text=row["original_text"],
        original_language=row["original_language"], canonical_text_en=row["canonical_text_en"],
        aliases=tuple(json.loads(row["aliases"])) if row["aliases"] else (), provenance=row["provenance"],
        source_conversation_id=row["source_conversation_id"], status=row["status"], revision=row["revision"],
        created_at=row["created_at"], updated_at=row["updated_at"], deleted_at=row["deleted_at"],
        canonical_derived=bool(row["canonical_derived"]), aliases_derived=bool(row["aliases_derived"]),
        request_text=row["request_text"], applicability=row["applicability"],
        source_message_id=row["source_message_id"], outcome=row["outcome"],
    )
