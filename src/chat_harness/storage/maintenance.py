"""Maintenance records (T10a): events, watermarks, jobs, attempts, and results.

A user's memory change is an event (written by a trigger with its revision).
Per scope, `processed_through` is the last event finished. A claim takes the
scope's pending range from the watermark up to the highest pending event at
claim time, cut short at a number of distinct notes, and reads those notes as
they are then. Their text stays in memory; nothing here stores it.

A commit, in one transaction, rechecks each note (still active, still at the
revision the job read), writes the derived revisions, records every note's
outcome, advances the watermark from the value the job started at, and marks
the job committed. Committing a committed job changes nothing. A job that
fails or is cancelled commits nothing, so its whole range stays pending.

A running job whose process has ended is cancelled (interrupted) before the
next claim, and its dispatched attempts are marked abandoned.

T10b's extraction jobs (storage/extraction.py) keep the same rules in their
own tables; `JobTables` holds what both share.
"""

from __future__ import annotations

import os
import socket
import sqlite3
from dataclasses import dataclass, field
from typing import Mapping

from chat_harness.domain import AttemptResult, AttemptStatus, ErrorKind, Exactness, ModelIdentity, TokenCount, new_id
from chat_harness.memory import MemoryItem
from chat_harness.storage.memory import apply_derived, current_item
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore, _now, model_columns, owner_alive

OUTCOMES = ("derived", "nothing_to_derive", "changed_since", "forgotten", "invalid_output", "too_long")
KIND = "derive_note_text"
# Provider messages could quote the text they were sent, so only the harness's own are stored.
_PROVIDER_WORDED = (ErrorKind.HTTP_STATUS, ErrorKind.PROVIDER_ERROR)


class ScopeBusy(StoreError):
    """Another job is running for the scope."""


@dataclass(frozen=True)
class JobRecord:
    id: str
    kind: str
    scope_key: str
    after_event: int
    through_event: int
    binding_name: str
    model_id: str
    destination: str
    status: str  # running | committed | failed | cancelled
    owner_host: str
    owner_pid: int
    started_at: str
    finished_at: str | None
    error: str | None


@dataclass(frozen=True)
class NoteWork:
    """A note as the job read it at claim time. `item` is None when it was already forgotten."""

    memory_id: str
    item: MemoryItem | None

    @property
    def revision(self) -> int | None:
        return None if self.item is None else self.item.revision


@dataclass(frozen=True)
class Claim:
    job: JobRecord
    notes: tuple[NoteWork, ...]  # in the order of their first event in the range


@dataclass(frozen=True)
class NoteOutcome:
    """What a job found for one note, before its commit rechecks the note."""

    outcome: str
    read_revision: int | None
    canonical_en: str | None = None
    aliases: tuple[str, ...] = ()
    detail: str | None = None


@dataclass(frozen=True)
class ResultRecord:
    job_id: str
    memory_id: str
    read_revision: int | None
    outcome: str
    derived_revision: int | None
    detail: str | None


@dataclass(frozen=True)
class ScopeBacklog:
    scope_key: str
    processed_through: int
    pending_events: int
    pending_notes: int  # T10b: pending messages
    oldest_pending_at: str | None
    latest_event: int
    last_job: JobRecord | None = None
    running: JobRecord | None = None
    kind: str = KIND

    @property
    def waiting_for_change(self) -> bool:
        """The scope's last job failed and nothing changed since: the worker leaves it until a new
        event or Run now, so a broken binding is not called in a loop."""
        job = self.last_job
        return job is not None and job.status == "failed" and self.latest_event <= job.through_event


@dataclass(frozen=True)
class AttemptCounts:
    dispatched: int
    by_status: dict[str, int] = field(default_factory=dict)


class JobTables:
    """What T10a's and T10b's job tables share: the lease, reaping, ending a job, recording an attempt's
    end, and the compare-and-set watermark. Subclasses name their tables."""

    KIND = KIND
    JOBS = "maintenance_jobs"
    ATTEMPTS = "maintenance_attempts"
    SCOPES = "maintenance_scopes"

    def __init__(self, store: ConversationStore) -> None:
        self._store = store
        self._conn = store._conn

    def _last_job(self, scope_key: str) -> JobRecord | None:
        row = self._conn.execute(
            f"SELECT * FROM {self.JOBS} WHERE scope_key = ? AND status != 'running' "
            "ORDER BY finished_at DESC, rowid DESC LIMIT 1", (scope_key,)
        ).fetchone()
        return None if row is None else JobRecord(**dict(row))

    def _running(self, scope_key: str) -> JobRecord | None:
        row = self._conn.execute(
            f"SELECT * FROM {self.JOBS} WHERE scope_key = ? AND status = 'running'", (scope_key,)
        ).fetchone()
        return None if row is None else JobRecord(**dict(row))

    # --- jobs -------------------------------------------------------------------------------

    def reap(self) -> int:
        """Cancel running jobs whose process has ended, and abandon their dispatched attempts."""
        rows = self._conn.execute(
            f"SELECT id, owner_host, owner_pid FROM {self.JOBS} WHERE status = 'running'"
        ).fetchall()
        gone = [r["id"] for r in rows if owner_alive(r["owner_host"], r["owner_pid"]) is False]
        if not gone:
            return 0
        with self._store._tx() as tx:
            for job_id in gone:
                # Whether those requests reached the provider is unknown; they still count.
                tx.execute(f"UPDATE {self.ATTEMPTS} SET status = 'abandoned' WHERE job_id = ? "
                           "AND status = 'dispatched'", (job_id,))
                tx.execute(f"UPDATE {self.JOBS} SET status = 'cancelled', finished_at = ?, "
                           "error = 'interrupted: its process ended' WHERE id = ? AND status = 'running'",
                           (_now(), job_id))
        return len(gone)

    def _require_free(self, conn: sqlite3.Connection, scope_key: str) -> None:
        running = conn.execute(f"SELECT owner_pid FROM {self.JOBS} WHERE scope_key = ? AND status = 'running'",
                               (scope_key,)).fetchone()
        if running is not None:
            raise ScopeBusy(f"a maintenance job is already running for {scope_key} (pid {running['owner_pid']})")

    def _start(
        self, conn: sqlite3.Connection, scope_key: str, *, after: int, through: int, binding_name: str,
        model_id: str, destination: str,
    ) -> str:
        job_id = new_id("job")
        conn.execute(
            f"""INSERT INTO {self.JOBS} (id, kind, scope_key, after_event, through_event, binding_name, model_id,
                                         destination, status, owner_host, owner_pid, started_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)""",
            (job_id, self.KIND, scope_key, after, through, binding_name, model_id, destination,
             socket.gethostname(), os.getpid(), _now()),
        )
        return job_id

    def finish_attempt(self, attempt_id: str, result: AttemptResult, *, invalid_reason: str | None = None) -> None:
        usage = result.usage
        counts = []
        for count in (usage.input_tokens if usage else None, usage.output_tokens if usage else None):
            known = count is not None and count.exactness is not Exactness.UNAVAILABLE
            counts += [count.value, count.method, str(count.exactness)] if known else [None, None, None]
        error = result.error
        message = None
        if error is not None:
            message = (f"{error.kind}: the provider's message is not stored" if error.kind in _PROVIDER_WORDED
                       else error.message)
        with self._store._tx() as tx:
            updated = tx.execute(
                f"""UPDATE {self.ATTEMPTS} SET status = ?, finished_at = ?, finish_reason = ?, error_kind = ?,
                        error_message = ?, http_status = ?, invalid_reason = ?,
                        input_tokens = ?, input_tokens_method = ?, input_tokens_exactness = ?,
                        output_tokens = ?, output_tokens_method = ?, output_tokens_exactness = ?
                    WHERE id = ? AND status = 'dispatched'""",
                (str(result.status), _now(), None if result.finish_reason is None else str(result.finish_reason),
                 None if error is None else str(error.kind), message, None if error is None else error.http_status,
                 invalid_reason if result.status is AttemptStatus.COMPLETED else None, *counts, attempt_id),
            ).rowcount
            if updated != 1:
                raise StoreError(f"maintenance attempt {attempt_id} is not dispatched")

    def _committable(self, conn: sqlite3.Connection, job_id: str) -> JobRecord | None:
        """The running job to commit, or None when it already committed (a second commit changes nothing)."""
        job = self._job(conn, job_id)
        if job.status == "committed":
            return None
        if job.status != "running":
            raise StoreError(f"maintenance job {job_id} is {job.status}; it cannot commit")
        return job

    def _advance(self, conn: sqlite3.Connection, job: JobRecord) -> None:
        """Move the scope's watermark to the job's end, only from where the job started, and mark the job
        committed."""
        conn.execute(f"INSERT OR IGNORE INTO {self.SCOPES} (scope_key, processed_through) VALUES (?, 0)",
                     (job.scope_key,))
        moved = conn.execute(
            f"UPDATE {self.SCOPES} SET processed_through = ? WHERE scope_key = ? AND processed_through = ?",
            (job.through_event, job.scope_key, job.after_event),
        ).rowcount
        if moved != 1:
            raise StoreError(f"the watermark of {job.scope_key} moved while job {job.id} ran")
        conn.execute(f"UPDATE {self.JOBS} SET status = 'committed', finished_at = ? WHERE id = ?", (_now(), job.id))

    def finish(self, job_id: str, status: str, error: str) -> None:
        """End a job without committing: its range stays pending."""
        if status not in ("failed", "cancelled"):
            raise ValueError(f"a job ends failed or cancelled, not {status}")
        with self._store._tx() as tx:
            tx.execute(f"UPDATE {self.ATTEMPTS} SET status = 'abandoned' WHERE job_id = ? AND status = 'dispatched'",
                       (job_id,))
            tx.execute(f"UPDATE {self.JOBS} SET status = ?, finished_at = ?, error = ? "
                       "WHERE id = ? AND status = 'running'", (status, _now(), error, job_id))

    # --- reading ------------------------------------------------------------------------

    def job(self, job_id: str) -> JobRecord:
        return self._job(self._conn, job_id)

    def _job(self, conn: sqlite3.Connection, job_id: str) -> JobRecord:
        row = conn.execute(f"SELECT * FROM {self.JOBS} WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise StoreError(f"unknown maintenance job {job_id}")
        return JobRecord(**dict(row))

    def jobs(self, limit: int = 20) -> list[JobRecord]:
        rows = self._conn.execute(f"SELECT * FROM {self.JOBS} ORDER BY started_at DESC, rowid DESC LIMIT ?",
                                  (limit,)).fetchall()
        return [JobRecord(**dict(r)) for r in rows]

    def last(self, status: str) -> JobRecord | None:
        row = self._conn.execute(
            f"SELECT * FROM {self.JOBS} WHERE status = ? ORDER BY finished_at DESC, rowid DESC LIMIT 1", (status,)
        ).fetchone()
        return None if row is None else JobRecord(**dict(row))

    def last_finished(self) -> JobRecord | None:
        row = self._conn.execute(
            f"SELECT * FROM {self.JOBS} WHERE status != 'running' ORDER BY finished_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return None if row is None else JobRecord(**dict(row))

    def attempt_counts(self, job_id: str) -> AttemptCounts:
        rows = self._conn.execute(f"SELECT status, COUNT(*) AS n FROM {self.ATTEMPTS} WHERE job_id = ? "
                                  "GROUP BY status", (job_id,)).fetchall()
        by_status = {r["status"]: r["n"] for r in rows}
        return AttemptCounts(sum(by_status.values()), by_status)

    def watermark(self, scope_key: str) -> int:
        return self._watermark(self._conn, scope_key)

    def _watermark(self, conn: sqlite3.Connection, scope_key: str) -> int:
        row = conn.execute(f"SELECT processed_through FROM {self.SCOPES} WHERE scope_key = ?",
                           (scope_key,)).fetchone()
        return 0 if row is None else row["processed_through"]


class MaintenanceStore(JobTables):
    # --- the paused switch (shared by both job kinds) -----------------------------------------

    @property
    def paused(self) -> bool:
        return self._conn.execute("SELECT 1 FROM maintenance_state WHERE name = 'paused'").fetchone() is not None

    def set_paused(self, paused: bool) -> None:
        with self._store._tx() as tx:
            if paused:
                tx.execute("INSERT OR IGNORE INTO maintenance_state (name, since) VALUES ('paused', ?)", (_now(),))
            else:
                tx.execute("DELETE FROM maintenance_state WHERE name = 'paused'")

    # --- backlog ----------------------------------------------------------------------------

    def backlog(self) -> list[ScopeBacklog]:
        """Scopes with pending events, the one with the oldest pending event first."""
        rows = self._conn.execute(
            """SELECT e.scope_key, COALESCE(s.processed_through, 0) AS processed_through,
                      COUNT(*) AS pending_events, COUNT(DISTINCT e.memory_id) AS pending_notes,
                      MIN(e.created_at) AS oldest_pending_at, MIN(e.seq) AS first_seq, MAX(e.seq) AS latest_event
               FROM memory_events e LEFT JOIN maintenance_scopes s ON s.scope_key = e.scope_key
               WHERE e.seq > COALESCE(s.processed_through, 0)
               GROUP BY e.scope_key ORDER BY first_seq"""
        ).fetchall()
        return [
            ScopeBacklog(
                scope_key=r["scope_key"], processed_through=r["processed_through"],
                pending_events=r["pending_events"], pending_notes=r["pending_notes"],
                oldest_pending_at=r["oldest_pending_at"], latest_event=r["latest_event"],
                last_job=self._last_job(r["scope_key"]), running=self._running(r["scope_key"]),
            )
            for r in rows
        ]

    # --- jobs -------------------------------------------------------------------------------

    def claim(
        self, scope_key: str, *, binding_name: str, model_id: str, destination: str, max_notes: int
    ) -> Claim | None:
        """Start a job over the scope's pending range. None when nothing is pending."""
        with self._store._tx() as tx:
            self._require_free(tx, scope_key)
            after = self._watermark(tx, scope_key)
            events = tx.execute(
                "SELECT seq, memory_id FROM memory_events WHERE scope_key = ? AND seq > ? ORDER BY seq",
                (scope_key, after),
            ).fetchall()
            if not events:
                return None
            notes: dict[str, None] = {}
            through = after
            for event in events:
                if event["memory_id"] not in notes and len(notes) == max_notes:
                    break
                notes[event["memory_id"]] = None
                through = event["seq"]
            job_id = self._start(tx, scope_key, after=after, through=through, binding_name=binding_name,
                                 model_id=model_id, destination=destination)
            work = []
            for memory_id in notes:
                item = current_item(tx, memory_id)
                work.append(NoteWork(memory_id, item if item is not None and item.status == "active" else None))
        return Claim(self.job(job_id), tuple(work))

    def dispatch(self, job_id: str, item: MemoryItem, *, seq: int, attempt_id: str, admitted: TokenCount,
                 identity: ModelIdentity | None = None) -> None:
        """Record a dispatch before anything is sent, with the model a detecting binding serves (T13a). Triggers
        refuse it when the note changed or was forgotten since the job read it, or when the data policy does
        not allow the job's destination."""
        with self._store._tx() as tx:
            tx.execute(
                """INSERT INTO maintenance_attempts (id, job_id, memory_id, revision, seq, status, started_at,
                                                     admitted_input_tokens, admitted_input_method,
                                                     admitted_input_exactness, model_file, model_build,
                                                     model_template_sha256)
                   VALUES (?, ?, ?, ?, ?, 'dispatched', ?, ?, ?, ?, ?, ?, ?)""",
                (attempt_id, job_id, item.id, item.revision, seq, _now(), admitted.value, admitted.method,
                 str(admitted.exactness), *model_columns(identity)),
            )

    def commit(self, job_id: str, outcomes: Mapping[str, NoteOutcome]) -> list[ResultRecord]:
        """Apply a job's outcomes and advance its scope's watermark, in one transaction."""
        with self._store._tx() as tx:
            job = self._committable(tx, job_id)
            if job is None:
                return self.results(job_id)
            in_range = [r["memory_id"] for r in tx.execute(
                "SELECT memory_id, MIN(seq) FROM memory_events WHERE scope_key = ? AND seq > ? AND seq <= ? "
                "GROUP BY memory_id ORDER BY MIN(seq)", (job.scope_key, job.after_event, job.through_event))]
            if sorted(in_range) != sorted(outcomes):
                raise StoreError(f"maintenance job {job_id} has outcomes for other notes than its range's")
            for memory_id in in_range:
                given = outcomes[memory_id]
                if given.outcome not in OUTCOMES:
                    raise StoreError(f"unknown maintenance outcome {given.outcome!r}")
                outcome, detail, derived = _rechecked(tx, memory_id, given, job_id)
                tx.execute(
                    """INSERT INTO maintenance_results (job_id, memory_id, read_revision, outcome, derived_revision,
                                                        detail) VALUES (?, ?, ?, ?, ?, ?)""",
                    (job_id, memory_id, given.read_revision, outcome, derived, detail),
                )
            self._advance(tx, job)
        return self.results(job_id)

    # --- reading ------------------------------------------------------------------------

    def results(self, job_id: str) -> list[ResultRecord]:
        rows = self._conn.execute("SELECT * FROM maintenance_results WHERE job_id = ? ORDER BY rowid",
                                  (job_id,)).fetchall()
        return [ResultRecord(**dict(r)) for r in rows]

    def attempts_for(self, job_id: str, memory_id: str) -> list[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM maintenance_attempts WHERE job_id = ? AND memory_id = ? "
                                  "ORDER BY seq", (job_id, memory_id)).fetchall()


def _rechecked(
    conn: sqlite3.Connection, memory_id: str, given: NoteOutcome, job_id: str
) -> tuple[str, str | None, int | None]:
    """The outcome a note gets at commit: a forgotten or changed note gets nothing from the job."""
    current = current_item(conn, memory_id)
    if current is None or current.status != "active":
        return "forgotten", given.detail if given.outcome == "forgotten" else "forgotten while the job ran", None
    if given.read_revision is None or current.revision != given.read_revision:
        return "changed_since", f"changed to revision {current.revision} after the job read it", None
    if given.outcome != "derived":
        return given.outcome, given.detail, None
    canonical = given.canonical_en if current.canonical_text_en is None else None
    aliases = given.aliases if not current.aliases else ()
    if canonical is None and not aliases:
        return "nothing_to_derive", "its fields were already filled", None
    updated = apply_derived(conn, current, canonical_en=canonical, aliases=aliases, job_id=job_id)
    filled = [name for name, given_value in (("English text", canonical), ("aliases", aliases)) if given_value]
    return "derived", f"filled {' and '.join(filled)}", updated.revision
