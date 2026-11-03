"""Extraction records (T10b): the message queue, jobs, attempts, results, and candidates.

A user message is queued at most once (a cue when it is stored, or Suggest
notes), and only when Remember across chats was on when it was stored and is
still on. Per scope, a watermark over the queue marks what is finished; jobs
claim a pending range as T10a's do (`JobTables`), and read each message as it
is then. No job, attempt, or result row holds message or candidate text.

A commit, in one transaction, rechecks each message's eligibility, drops
proposed candidates that copy a rejected one (`suppressed`) or duplicate an
active note or a pending candidate (`duplicate`), stores the rest as pending,
records each message's outcome and counts, and advances the watermark.

A candidate keeps its text only while pending or rejected. Accepting stores a
note through the remember path in the same transaction and erases the
candidate's text; rejecting keeps it, for suppression, until it is erased.
Switching memory off for a conversation withdraws its pending candidates and
erases their text (a trigger, in the same transaction as the switch).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Mapping

from chat_harness.domain import HarnessError, ModelIdentity, TokenCount, new_id
from chat_harness.extraction import Proposal, normalize
from chat_harness.memory import SHORT_ID, MemoryItem, MemoryOff, scope_key
from chat_harness.storage.maintenance import JobRecord, JobTables, ScopeBacklog
from chat_harness.storage.memory import UNCHANGED, insert_note, new_note
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import _now, model_columns

KIND = "extract_candidates"
OUTCOMES = ("proposed", "nothing_found", "memory_off", "invalid_output", "too_long")
STATUSES = ("pending", "accepted", "rejected", "withdrawn", "erased")

# The message, its conversation, and whether it may be read now (stored with memory on, still on).
_ELIGIBLE = """
    SELECT m.id, m.content, m.conversation_id, c.project,
           (m.role = 'user' AND COALESCE(mm.memory_on, 0) = 1 AND c.memory_enabled = 1) AS eligible
    FROM messages m JOIN conversations c ON c.id = m.conversation_id
                    LEFT JOIN message_memory mm ON mm.message_id = m.id
    WHERE m.id = ?"""


class UnknownCandidate(HarnessError):
    pass


class CandidateRefused(HarnessError):
    """The candidate is not in a state that allows the change (for example, it was already decided)."""


@dataclass(frozen=True)
class MessageWork:
    """A queued message as the job read it at claim time. `text` is None when it may not be read."""

    seq: int
    message_id: str
    conversation_id: str
    text: str | None


@dataclass(frozen=True)
class ExtractClaim:
    job: JobRecord
    messages: tuple[MessageWork, ...]  # in queue order


@dataclass(frozen=True)
class MessageOutcome:
    """What a job found for one message, before its commit rechecks it."""

    outcome: str
    proposals: tuple[Proposal, ...] = ()  # grounded, within the limit
    ungrounded: int = 0
    over_limit: int = 0
    detail: str | None = None


@dataclass(frozen=True)
class ExtractResult:
    job_id: str
    message_id: str
    outcome: str
    stored: int
    duplicate: int
    suppressed: int
    ungrounded: int
    over_limit: int
    detail: str | None


@dataclass(frozen=True)
class Candidate:
    num: int
    id: str
    scope_key: str
    project: str | None
    conversation_id: str
    message_id: str
    job_id: str
    binding_name: str
    model_id: str
    kind: str
    text: str | None  # None once accepted, withdrawn, or erased
    status: str
    memory_id: str | None
    created_at: str
    decided_at: str | None
    source_text: str  # the user's message it came from (conversation history, kept separately)

    @property
    def short_id(self) -> str:
        return self.id[:SHORT_ID]

    @property
    def scope(self) -> str:
        return "General" if self.project is None else f"project {self.project}"

    @property
    def label(self) -> str:
        return f"suggested by {self.model_id} from your message"


class ExtractionStore(JobTables):
    KIND = KIND
    JOBS = "extraction_jobs"
    ATTEMPTS = "extraction_attempts"
    SCOPES = "extraction_scopes"

    # --- queueing -------------------------------------------------------------------------

    def suggest(self, conversation_id: str) -> int:
        """Queue every eligible user message of the conversation that is not queued yet (Suggest notes).
        Returns how many were queued."""
        with self._store._tx() as tx:
            row = tx.execute("SELECT memory_enabled FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row is None:
                raise StoreError(f"unknown conversation {conversation_id}")
            if not row["memory_enabled"]:
                raise MemoryOff(f"Remember across chats is off for conversation {conversation_id}; "
                                "nothing was queued")
            return tx.execute(
                """INSERT INTO extraction_queue (message_id, conversation_id, scope_key, reason, cue, queued_at)
                   SELECT m.id, m.conversation_id,
                          CASE WHEN c.project IS NULL THEN 'general' ELSE 'project:' || c.project END,
                          'request', NULL, ?
                   FROM messages m JOIN turns t ON t.id = m.turn_id
                                   JOIN conversations c ON c.id = m.conversation_id
                                   JOIN message_memory mm ON mm.message_id = m.id
                   WHERE m.conversation_id = ? AND m.role = 'user' AND mm.memory_on = 1 AND c.memory_enabled = 1
                     AND NOT EXISTS (SELECT 1 FROM extraction_queue q WHERE q.message_id = m.id)
                   ORDER BY t.seq, m.created_at""",
                (_now(), conversation_id),
            ).rowcount

    def queued(self, message_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM extraction_queue WHERE message_id = ?", (message_id,)).fetchone()

    # --- backlog ----------------------------------------------------------------------------

    def backlog(self) -> list[ScopeBacklog]:
        """Scopes with pending queue entries, the one with the oldest pending entry first."""
        rows = self._conn.execute(
            """SELECT q.scope_key, COALESCE(s.processed_through, 0) AS processed_through,
                      COUNT(*) AS pending, MIN(q.queued_at) AS oldest_pending_at, MIN(q.seq) AS first_seq,
                      MAX(q.seq) AS latest_event
               FROM extraction_queue q LEFT JOIN extraction_scopes s ON s.scope_key = q.scope_key
               WHERE q.seq > COALESCE(s.processed_through, 0)
               GROUP BY q.scope_key ORDER BY first_seq"""
        ).fetchall()
        return [
            ScopeBacklog(
                scope_key=r["scope_key"], processed_through=r["processed_through"], pending_events=r["pending"],
                pending_notes=r["pending"], oldest_pending_at=r["oldest_pending_at"], latest_event=r["latest_event"],
                last_job=self._last_job(r["scope_key"]), running=self._running(r["scope_key"]), kind=KIND,
            )
            for r in rows
        ]

    # --- jobs -------------------------------------------------------------------------------

    def claim(
        self, scope_key: str, *, binding_name: str, model_id: str, destination: str, max_messages: int
    ) -> ExtractClaim | None:
        """Start a job over the scope's pending range. None when nothing is pending."""
        with self._store._tx() as tx:
            self._require_free(tx, scope_key)
            after = self._watermark(tx, scope_key)
            entries = tx.execute(
                "SELECT seq, message_id, conversation_id FROM extraction_queue WHERE scope_key = ? AND seq > ? "
                "ORDER BY seq LIMIT ?", (scope_key, after, max_messages),
            ).fetchall()
            if not entries:
                return None
            job_id = self._start(tx, scope_key, after=after, through=entries[-1]["seq"], binding_name=binding_name,
                                 model_id=model_id, destination=destination)
            work = []
            for entry in entries:
                row = tx.execute(_ELIGIBLE, (entry["message_id"],)).fetchone()
                work.append(MessageWork(entry["seq"], entry["message_id"], entry["conversation_id"],
                                        row["content"] if row["eligible"] else None))
        return ExtractClaim(self.job(job_id), tuple(work))

    def dispatch(self, job_id: str, message_id: str, *, seq: int, attempt_id: str, admitted: TokenCount,
                 identity: ModelIdentity | None = None) -> None:
        """Record a dispatch before anything is sent, with the model a detecting binding serves (T13a).
        Triggers refuse it when the message may not be read (memory was off when it was stored, or is off
        now), or when the data policy does not allow the job's destination."""
        with self._store._tx() as tx:
            tx.execute(
                """INSERT INTO extraction_attempts (id, job_id, message_id, seq, status, started_at,
                                                    admitted_input_tokens, admitted_input_method,
                                                    admitted_input_exactness, model_file, model_build,
                                                    model_template_sha256)
                   VALUES (?, ?, ?, ?, 'dispatched', ?, ?, ?, ?, ?, ?, ?)""",
                (attempt_id, job_id, message_id, seq, _now(), admitted.value, admitted.method,
                 str(admitted.exactness), *model_columns(identity)),
            )

    def eligible(self, message_id: str) -> bool:
        row = self._conn.execute(_ELIGIBLE, (message_id,)).fetchone()
        return row is not None and bool(row["eligible"])

    def commit(self, job_id: str, outcomes: Mapping[str, MessageOutcome]) -> list[ExtractResult]:
        """Store a job's candidates and outcomes and advance its scope's watermark, in one transaction."""
        with self._store._tx() as tx:
            job = self._committable(tx, job_id)
            if job is None:
                return self.results(job_id)
            in_range = [r["message_id"] for r in tx.execute(
                "SELECT message_id FROM extraction_queue WHERE scope_key = ? AND seq > ? AND seq <= ? ORDER BY seq",
                (job.scope_key, job.after_event, job.through_event))]
            if sorted(in_range) != sorted(outcomes):
                raise StoreError(f"extraction job {job_id} has outcomes for other messages than its range's")
            for message_id in in_range:
                given = outcomes[message_id]
                if given.outcome not in OUTCOMES:
                    raise StoreError(f"unknown extraction outcome {given.outcome!r}")
                outcome, counts, detail = self._rechecked(tx, job, message_id, given)
                tx.execute(
                    """INSERT INTO extraction_results (job_id, message_id, outcome, stored, duplicate, suppressed,
                                                       ungrounded, over_limit, detail)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (job_id, message_id, outcome, *counts, detail),
                )
            self._advance(tx, job)
        return self.results(job_id)

    def _rechecked(
        self, conn: sqlite3.Connection, job: JobRecord, message_id: str, given: MessageOutcome
    ) -> tuple[str, tuple[int, int, int, int, int], str | None]:
        """The outcome a message gets at commit, storing the candidates that survive the checks."""
        zero = (0, 0, 0, 0, 0)
        row = conn.execute(_ELIGIBLE, (message_id,)).fetchone()
        if not row["eligible"]:
            detail = given.detail if given.outcome == "memory_off" else "memory was switched off while the job ran"
            return "memory_off", zero, detail
        if given.outcome != "proposed":
            return given.outcome, zero, given.detail
        project = row["project"]
        key = scope_key(project)
        notes = _note_forms(conn, project)
        stored = duplicate = suppressed = 0
        for proposal in given.proposals:
            norm = normalize(proposal.text)
            if _has(conn, key, norm, "rejected"):
                suppressed += 1
            elif norm in notes or _has(conn, key, norm, "pending"):
                duplicate += 1
            else:
                conn.execute(
                    """INSERT INTO candidates (id, scope_key, project, conversation_id, message_id, job_id,
                                               binding_name, model_id, kind, text, norm, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                    (new_id("cnd"), key, project, row["conversation_id"], message_id, job.id, job.binding_name,
                     job.model_id, proposal.kind, proposal.text, norm, _now()),
                )
                stored += 1
        return "proposed", (stored, duplicate, suppressed, given.ungrounded, given.over_limit), given.detail

    # --- reading jobs ---------------------------------------------------------------------

    def results(self, job_id: str) -> list[ExtractResult]:
        rows = self._conn.execute("SELECT * FROM extraction_results WHERE job_id = ? ORDER BY rowid",
                                  (job_id,)).fetchall()
        return [ExtractResult(**dict(r)) for r in rows]

    def attempts_for(self, job_id: str, message_id: str) -> list[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM extraction_attempts WHERE job_id = ? AND message_id = ? "
                                  "ORDER BY seq", (job_id, message_id)).fetchall()

    # --- candidates -------------------------------------------------------------------------

    def candidates(
        self, *, status: str | None = "pending", conversation_id: str | None = None, project: Any = UNCHANGED
    ) -> list[Candidate]:
        """Candidates, oldest first. `status` None lists every status; `project` None is General."""
        where, args = [], []
        if status is not None:
            if status not in STATUSES:
                raise CandidateRefused(f"status {status!r} is not one of: {', '.join(STATUSES)}")
            where.append("k.status = ?")
            args.append(status)
        if conversation_id is not None:
            where.append("k.conversation_id = ?")
            args.append(conversation_id)
        if project is not UNCHANGED:
            where.append("k.scope_key = ?")
            args.append(scope_key(project))
        rows = self._conn.execute(
            "SELECT k.*, m.content AS source_text FROM candidates k JOIN messages m ON m.id = k.message_id"
            + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY k.num", args,
        ).fetchall()
        return [_candidate(r) for r in rows]

    def get(self, candidate_id: str) -> Candidate | None:
        return self._get(self._conn, candidate_id)

    def _get(self, conn: sqlite3.Connection, candidate_id: str) -> Candidate | None:
        row = conn.execute("SELECT k.*, m.content AS source_text FROM candidates k JOIN messages m "
                           "ON m.id = k.message_id WHERE k.id = ?", (candidate_id,)).fetchone()
        return None if row is None else _candidate(row)

    def resolve(self, given: str) -> str:
        """A candidate id from its full form or a unique prefix (as shown by the CLI)."""
        rows = self._conn.execute(
            "SELECT id FROM candidates WHERE id = ? OR substr(id, 1, length(?)) = ? LIMIT 3", (given, given, given)
        ).fetchall()
        if any(r["id"] == given for r in rows):
            return given
        if len(given) < SHORT_ID:
            raise UnknownCandidate(f"no candidate {given!r}; give at least {SHORT_ID} characters of its id")
        if len(rows) == 1:
            return rows[0]["id"]
        if rows:
            raise UnknownCandidate(f"{given!r} matches more than one candidate; give more of its id")
        raise UnknownCandidate(f"no candidate {given!r}")

    def pending_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM candidates WHERE status = 'pending'").fetchone()[0]

    def accept(
        self, candidate_id: str, *, text: str | None = None, kind: str | None = None, project: Any = UNCHANGED
    ) -> tuple[Candidate, MemoryItem]:
        """Save the candidate (or the user's edit of it) as a note through the remember path, and erase the
        candidate's text, in one transaction. Refused unless it is pending and memory is on for its
        conversation."""
        with self._store._tx() as tx:
            candidate = self._pending(tx, candidate_id, "accepted")
            item = new_note(candidate.text if text is None else text,
                            project=candidate.project if project is UNCHANGED else project,
                            kind=candidate.kind if kind is None else kind,
                            source_conversation_id=candidate.conversation_id)
            insert_note(tx, item)
            tx.execute("UPDATE candidates SET status = 'accepted', text = NULL, norm = NULL, memory_id = ?, "
                       "decided_at = ? WHERE id = ? AND status = 'pending'", (item.id, _now(), candidate.id))
        return self.get(candidate.id), item

    def reject(self, candidate_id: str) -> Candidate:
        """Keep the candidate's text, so the same text is not proposed again in its scope."""
        with self._store._tx() as tx:
            candidate = self._pending(tx, candidate_id, "rejected")
            tx.execute("UPDATE candidates SET status = 'rejected', decided_at = ? WHERE id = ? AND status = 'pending'",
                       (_now(), candidate.id))
        return self.get(candidate.id)

    def erase(self, candidate_id: str) -> tuple[Candidate, bool | None]:
        """Remove a rejected candidate's text; its suppression ends. Returns whether the write-ahead log
        emptied (None: no log)."""
        with self._store._tx() as tx:
            candidate = self._get(tx, candidate_id)
            if candidate is None:
                raise UnknownCandidate(f"no candidate {candidate_id!r}")
            if candidate.status != "rejected":
                raise CandidateRefused(f"candidate {candidate.short_id} is {candidate.status}; only a rejected "
                                       "candidate's text is erased this way")
            tx.execute("UPDATE candidates SET status = 'erased', text = NULL, norm = NULL, decided_at = ? "
                       "WHERE id = ? AND status = 'rejected'", (_now(), candidate.id))
        return self.get(candidate.id), self._store.checkpoint()

    def _pending(self, conn: sqlite3.Connection, candidate_id: str, becoming: str) -> Candidate:
        candidate = self._get(conn, candidate_id)
        if candidate is None:
            raise UnknownCandidate(f"no candidate {candidate_id!r}")
        if candidate.status != "pending":
            raise CandidateRefused(f"candidate {candidate.short_id} is {candidate.status}; only a pending "
                                   f"candidate can be {becoming}")
        return candidate


def _candidate(row: sqlite3.Row) -> Candidate:
    fields = dict(row)
    del fields["norm"]  # the comparison form stays in the store
    return Candidate(**fields)


def _note_forms(conn: sqlite3.Connection, project: str | None) -> set[str]:
    """The normalized original and canonical text of active notes (not exemplars) in the scope and in General."""
    rows = conn.execute(
        "SELECT original_text, canonical_text_en FROM memory_items WHERE status = 'active' AND kind != 'exemplar' "
        "AND (project IS NULL OR project IS ?)", (project,)
    ).fetchall()
    return {normalize(text) for r in rows for text in (r["original_text"], r["canonical_text_en"]) if text}


def _has(conn: sqlite3.Connection, key: str, norm: str, status: str) -> bool:
    return conn.execute("SELECT 1 FROM candidates WHERE scope_key = ? AND norm = ? AND status = ?",
                        (key, norm, status)).fetchone() is not None
