"""Conversation store: provider-neutral conversations, turns, messages, attempts.

Canonical history is, per turn in order, the user message followed by the
turn's answer (its latest completed attempt). Turns without a completed
answer stay stored but are left out of the history.

The database holds personal data, so its files are readable only by their
owner. Each dispatched attempt records the process that owns it; opening the
store marks attempts whose process is known to have ended as abandoned. They
still count against their turn's ceiling, because the request may already
have reached the provider. Dispatch checks the stored ceiling and other live
owners under the same SQLite write lock that records the attempt, so stale
controllers in separate processes cannot reserve the same remaining attempt.

Each turn records its destination (T5 data policy, chat_harness.policy). An
external turn is admitted only with an active grant for its host, which a
conversation's first turn creates; database triggers enforce the same rule.

A conversation has an optional project and the Remember across chats switch
(T9). Each attempt records the memory revisions it sent, in the transaction
that records its dispatch, so a memory forgotten or changed after packing
refuses the dispatch before anything is sent. A store created as synthetic
(fixtures only) is marked so once, while empty; only its memory may go to an
external destination. Memory records themselves live in storage/memory.py.

A conversation has a web mode (T7): new conversations start in Auto,
conversations stored before v6 in Off. Each turn records its routing and web
outcome once, in the transaction that admits it, with its evidence allowance.

Evidence (T8, storage/evidence.py): the same transaction stores the turn's
sources as snapshots and its candidates with the aliases they were sent
under. Each completed attempt's D8 check is recorded with its answer. History
sent to a model carries prior answers with turn-scoped citations and stubs.

A detecting llama-server binding (T13a) records the model each turn and
attempt ran on, and the notices a turn carried (such as a change of loaded
model), each with the attempt it came before.

A conversation can be archived (left out of the default list, undone by
unarchiving) or deleted (T16, D27). Delete keeps every row and clears the text
the conversation produced, as Forget does for a memory: its title, system
prompt, messages, web records' reasons and queries, notices, flag details,
error messages, rejected suggestions, and the web snapshots no conversation
that is not deleted uses. Memory goes off first, which withdraws its pending
suggestions and stops extraction. Triggers allow these columns to become NULL
only for a deleted conversation, and refuse new turns, attempts and messages in one.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import functools
import json
import os
import socket
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator, Sequence

from chat_harness.config import Binding
from chat_harness.continuation import base_fingerprint, gguf_fingerprint
from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptResult,
    AttemptStatus,
    ChatRequest,
    ContinueRefused,
    DocumentTarget,
    ContextPolicy,
    Exactness,
    ExecutionBudget,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
    new_id,
)
from chat_harness.context import Exchange, Pack
from chat_harness.computed import KINDS as COMPUTED_KINDS
from chat_harness.entities import entity_flags, with_entities
from chat_harness.grounding import Check, check, unsent_links, with_links
from chat_harness.grounding import links as answer_links
from chat_harness.search.passages import Passage, is_attached, is_file, origins as passage_origins
from chat_harness.search.pipeline import local_time, time_line
from chat_harness.storage.evidence import (
    Aliases,
    TurnSource,
    aliases,
    as_history,
    citations,
    read_check,
    seen,
    sent_sources,
    write_check,
    write_turn_evidence,
)
from chat_harness.policy import LOCAL, DestinationNotGranted, destination_of
from chat_harness.pool import Busy
from chat_harness.search.routing import DEFAULT_MODE, WebMode, web_mode as _web_mode
from chat_harness.storage.documents import Documents, DocumentRefused
from chat_harness.storage import migrations
from chat_harness.storage.migrations import StoreError, migrate

_TITLE_LIMIT = 60


class ConversationDeleted(StoreError):
    pass


def default_db_path() -> Path:
    """Outside the repository: conversations are personal data."""
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "chat-harness" / "chat.db"


def _make_private(path: Path) -> None:
    """Create the database file owner-only, and tighten existing database files."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    for file in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        if file.exists():
            os.chmod(file, 0o600)


def _stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def backup_before_upgrade(conn: sqlite3.Connection, path: Path) -> Path | None:
    """Copy a store that is about to be upgraded, next to it and owner-only, before any migration runs; None
    when nothing will be upgraded (a new store, or one already at LATEST). The copy is SQLite's online
    backup, so it includes what is still in the write-ahead log. Nothing deletes it: deleting a conversation
    later, or a migration that clears text, does not reach it (Angel chose "automatic, kept", 2026-11-09).
    It ends in .db, so the repository's ignore rules cover a copy of a store kept inside the checkout."""
    current = migrations.version(conn)
    if current == 0 or current >= migrations.LATEST:
        return None
    for n in range(1, 100):
        target = path.with_name(f"{path.name}.backup-v{current}-{_stamp()}{'' if n == 1 else f'-{n}'}.db")
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            continue
        except OSError as exc:
            raise StoreError(f"cannot create {target} to copy the store before upgrading it from v{current}: "
                             f"{exc.strerror}; the store was not upgraded") from None
    else:
        raise StoreError(f"cannot choose a backup name next to {path}")
    try:
        with contextlib.closing(sqlite3.connect(target)) as copy:
            conn.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")
    except BaseException as exc:
        for extra in ("", "-wal", "-shm"):
            Path(f"{target}{extra}").unlink(missing_ok=True)
        if isinstance(exc, sqlite3.Error):
            raise StoreError(f"cannot copy the store to {target} before upgrading it from v{current}: {exc}; "
                             "the store was not upgraded") from None
        raise
    return target


def owner_alive(host: str, pid: int) -> bool | None:
    """Whether an attempt's owning process still runs; None when this machine cannot tell."""
    if host != socket.gethostname() or os.name != "posix":
        return None
    try:
        os.kill(pid, 0)  # signal 0 checks existence; it sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ConversationRecord:
    id: str
    title: str | None
    system_prompt: str | None
    created_at: str
    updated_at: str
    project: str | None  # None: General
    memory_enabled: bool  # Remember across chats
    web_mode: WebMode
    archived_at: str | None = None  # left out of the default list (T16)
    deleted_at: str | None = None  # its text is cleared; it takes no more turns (T16, D27)


@dataclass(frozen=True)
class ConversationSummary:
    id: str
    title: str | None
    updated_at: str
    project: str | None
    memory_enabled: bool
    web_mode: WebMode
    turns: int
    answered: int
    archived_at: str | None = None


@dataclass(frozen=True)
class Deletion:
    """What deleting a conversation cleared (T16)."""

    conversation_id: str
    turns: int
    messages: int  # messages whose text was cleared
    snapshots_cleared: int  # web snapshots only this conversation used
    snapshots_kept: int  # web snapshots a conversation that is not deleted also uses
    log_truncated: bool | None  # False: another connection kept the write-ahead log from emptying
    mlx_cache: bool = False
    unknown_local_cache: bool = False
    lamq_cache: bool = False


@dataclass(frozen=True)
class GrantRecord:
    host: str
    granted_by: str  # first_turn | user
    granted_at: str
    revoked_at: str | None


@dataclass(frozen=True)
class WebRecord:
    """A turn's routing and web outcome (T7), written once when the turn is admitted."""

    mode: WebMode
    searched: bool
    reason: str
    query: str | None
    provider_host: str | None
    search_status: str  # not_run | ok | failed
    search_error: str | None
    results: int | None
    urls_supplied: int
    pages_read: int
    passages_sent: int
    from_sources: bool | None  # None: no web work; False: D9 "not from sources"
    no_source_reason: str | None
    as_of_utc: str
    timezone: str | None
    coverage: dict | None = None  # key-term coverage of the sent passages (T19); None: not recorded

    @classmethod
    def of(cls, pack: Pack) -> WebRecord | None:
        web = pack.web
        if web is None:
            return None
        return cls(
            mode=web.route.mode, searched=web.route.search, reason=web.route.reason, query=web.route.query,
            provider_host=web.provider_host, search_status=web.search_status, search_error=web.search_error,
            results=web.results, urls_supplied=len(web.route.urls),
            pages_read=sum(1 for f in web.fetches if f.status not in ("failed", "refused") and f.reason != "no_text"),
            # A turn that only read the library did no web work: its D9 mark is on its library record (T21).
            passages_sent=len(pack.evidence), from_sources=pack.from_sources if web.route.runs else None,
            no_source_reason=pack.none_reason,
            as_of_utc=web.as_of.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), timezone=web.timezone,
            coverage=None if pack.coverage is None else pack.coverage.to_dict(),
        )


@dataclass(frozen=True)
class LibraryRecord:
    """A turn's local-library lookup (T21, v19), written once when the turn is admitted. Counts and a status
    code only: nothing of the conversation's text."""

    status: str  # a key of pipeline.LIBRARY_STATUS
    hits: int
    files: int
    passages_sent: int  # library passages among the turn's sent aliases
    from_sources: bool | None  # the turn's D9 mark; None: the library was not searched
    index_built_at: str | None

    @classmethod
    def of(cls, pack: Pack | None) -> LibraryRecord | None:
        found = None if pack is None or pack.web is None else pack.web.library
        if found is None:
            return None
        return cls(found.status, found.hits, found.files, sum(1 for p in pack.evidence if is_file(p.url) and not is_attached(p.url)),
                   pack.from_sources if found.searched else None, found.built_at)

    @property
    def searched(self) -> bool:
        return self.status == "searched"


@dataclass(frozen=True)
class AttachmentRecord:
    """The file attached to a turn's message (T27, v21), written once when the turn is admitted."""

    name: str | None  # None once its conversation is deleted
    bytes: int
    sha256: str
    passages: int  # passages the file was cut into
    passages_sent: int
    whole: bool  # every passage was sent, in file order
    from_sources: bool  # the turn's D9 mark

    @classmethod
    def of(cls, pack: Pack | None) -> AttachmentRecord | None:
        found = None if pack is None or pack.web is None else pack.web.attachment
        if found is None:
            return None
        return cls(found.name, found.bytes, found.sha256, found.passages, pack.attached_sent, pack.whole_file,
                   bool(pack.from_sources))


@dataclass(frozen=True)
class TurnRecord:
    id: str
    conversation_id: str
    seq: int
    binding_name: str
    model_id: str
    destination: str | None  # 'local' or the external host; None for a turn stored before v4
    budget: ExecutionBudget
    context: ContextPolicy | None  # None for a turn stored before context admission (T6)
    user_text: str | None  # None once its conversation is deleted (T16)
    answer_text: str | None
    attempts: int  # every recorded dispatch, finished or not
    web: WebRecord | None = None  # None for a turn stored before v6 or admitted without routing
    library: LibraryRecord | None = None  # None before v19, or when no library is configured (T21)
    attachment: AttachmentRecord | None = None  # T27: the file attached to the message, when one was
    answer_attempt_id: str | None = None  # the attempt whose text is the answer
    answer_message_id: str | None = None  # the answer's message, which feedback names (T12a)
    model: ModelOnRecord | None = None  # what a detecting binding served at admission (T13a)
    runtime: str | None = None
    mlx_folder: str | None = None
    notices: tuple[str, ...] = ()  # e.g. a change of loaded model, in the order the attempts met them (T13a)
    workspace_file_id: str | None = None
    workspace_base_revision: int | None = None
    workspace_auto_capture: bool = False


@dataclass(frozen=True)
class ModelOnRecord:
    """A detected model as a turn or attempt stores it (T13a): file name, build, and chat template hash."""

    file: str
    build: str | None
    template_sha256: str | None

    @classmethod
    def of(cls, identity: ModelIdentity | None) -> ModelOnRecord | None:
        return None if identity is None else cls(identity.file_name, identity.build, identity.template_sha256)

    @classmethod
    def read(cls, row: sqlite3.Row) -> ModelOnRecord | None:
        return None if row["model_file"] is None else cls(row["model_file"], row["model_build"],
                                                          row["model_template_sha256"])

    def columns(self) -> tuple[str, str | None, str | None]:
        return (self.file, self.build, self.template_sha256)


def _counted_runtime(method: str | None) -> str | None:
    # Older attempts may carry an unambiguous native counting method.
    return {"mlx_folder_tokenizer": "mlx", "llama_server_tokenize": "llama-server"}.get(method)


def model_columns(identity: ModelIdentity | None) -> tuple[str | None, str | None, str | None]:
    record = ModelOnRecord.of(identity)
    return (None, None, None) if record is None else record.columns()


@dataclass(frozen=True)
class AttemptRecord:
    id: str
    seq: int
    status: str
    finished_at: str | None
    interrupted: bool | None  # None when unknown (an abandoned attempt)
    error_kind: str | None
    input_tokens: TokenCount | None  # provider-reported
    output_tokens: TokenCount | None
    admitted_input: TokenCount | None  # the count the turn was admitted with
    context_exchanges: int | None
    context_left_out: int | None
    server_prompt_tokens: int | None  # newly processed, as the server reported
    server_cached_tokens: int | None  # reused prefix, as the server reported
    server_generated_tokens: int | None
    started_at: str | None = None
    finish_reason: str | None = None
    error_message: str | None = None
    http_status: int | None = None
    reported_model: str | None = None
    delivered_chars: int | None = None
    model: ModelOnRecord | None = None  # what a detecting binding served at dispatch (T13a)
    model_id: str | None = None
    runtime: str | None = None
    continuation_parent_id: str | None = None
    base_messages_fingerprint: str | None = None
    producing_gguf_fingerprint: str | None = None
    no_lookup_note: bool | None = None  # the attempt sent the no-lookup note (T18); None: not recorded (before v15)
    answered_by: str | None = None  # "controller:<kind>" when the controller computed the answer (T25); None: a model


# Who may answer an attempt besides a model (T25). The schema does not list them; the store refuses any other.
ANSWERED_BY = frozenset(f"controller:{kind}" for kind in COMPUTED_KINDS)


class ConversationStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        from chat_harness.storage.combined_files import CombinedFiles

        self._conn = conn
        self.documents = Documents(conn, self._tx)
        self.combined_files = CombinedFiles(conn, self._tx)
        self.backup: Path | None = None  # the copy made before this open upgraded the store, if it did

    @classmethod
    def open(cls, path: str | Path, *, synthetic: bool = False) -> ConversationStore:
        """Open (or create) a store. `synthetic` marks a new, empty store as holding fixtures only."""
        target = str(path)
        conn: sqlite3.Connection | None = None
        try:
            if target != ":memory:":
                _make_private(Path(target))
            conn = sqlite3.connect(target, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA secure_delete = ON")  # freed space is zeroed, so forgotten text does not linger
            backup = None
            if target != ":memory:":
                backup = backup_before_upgrade(conn, Path(target))
                conn.execute("PRAGMA journal_mode = WAL")
            migrate(conn)
        except BaseException as exc:
            if conn is not None:
                conn.close()
            if isinstance(exc, (sqlite3.Error, OSError)):
                raise StoreError(f"cannot open conversation store {target}: {exc}") from None
            raise
        store = cls(conn)
        store.backup = backup
        try:
            if synthetic:
                with store._tx() as tx:
                    if not store.synthetic:
                        tx.execute("INSERT INTO store_marks (name, marked_at) VALUES ('synthetic', ?)", (_now(),))
            store.abandon_orphaned()
        except BaseException:
            conn.close()
            raise
        return store

    @property
    def synthetic(self) -> bool:
        """Whether this store was created for fixtures only (its memory may go to external destinations)."""
        return self._conn.execute("SELECT 1 FROM store_marks WHERE name = 'synthetic'").fetchone() is not None

    def checkpoint(self) -> bool | None:
        """Write the log into the database and empty it. False when a reader kept it from emptying; None
        when the store has no write-ahead log."""
        busy, log_frames, _ = self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return None if log_frames == -1 else busy == 0

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> ConversationStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextlib.contextmanager
    def _tx(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            self._conn.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise StoreError(f"cannot start a store transaction: {exc}") from None
        try:
            yield self._conn
            self._conn.execute("COMMIT")
        except BaseException as exc:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            if isinstance(exc, sqlite3.Error):
                raise StoreError(f"store write refused: {exc}") from None
            raise

    def abandon_orphaned(self) -> int:
        """Mark dispatched attempts whose process has ended as abandoned. Returns how many."""
        rows = self._conn.execute(
            "SELECT id, owner_host, owner_pid FROM attempts WHERE status = 'dispatched'"
        ).fetchall()
        orphaned = [r["id"] for r in rows if owner_alive(r["owner_host"], r["owner_pid"]) is False]
        if not orphaned:
            return 0
        with self._tx() as tx:
            for attempt_id in orphaned:
                # Outcome fields stay NULL: whether text was delivered, or the provider stopped, is unknown.
                tx.execute("UPDATE attempts SET status = 'abandoned' WHERE id = ? AND status = 'dispatched'", (attempt_id,))
        return len(orphaned)

    # --- conversations ------------------------------------------------------

    def create_conversation(
        self,
        system_prompt: str | None = None,
        *,
        project: str | None = None,
        memory_enabled: bool = True,
        web_mode: str = DEFAULT_MODE,
        cleanup_upload: str | None = None,
        document: tuple[str, Binding, str] | None = None,
    ) -> ConversationRecord:
        now = _now()
        project = project.strip() if project and project.strip() else None
        mode = _web_mode(web_mode)
        record = ConversationRecord(new_id("conv"), None, system_prompt, now, now, project, memory_enabled, mode)
        with self._tx() as tx:
            tx.execute(
                "INSERT INTO conversations (id, title, system_prompt, created_at, updated_at, project, memory_enabled, "
                "web_mode, cleanup_upload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record.id, record.title, record.system_prompt, record.created_at, record.updated_at, project,
                 int(memory_enabled), str(mode), cleanup_upload),
            )
            if document is not None:
                self.documents.create(tx, record.id, *document)
        return record

    def get_conversation(self, conversation_id: str) -> ConversationRecord | None:
        row = self._conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return None if row is None else _conversation(row)

    def latest_conversation(self) -> ConversationRecord | None:
        row = self._conn.execute(
            "SELECT * FROM conversations WHERE deleted_at IS NULL ORDER BY updated_at DESC, id LIMIT 1"
        ).fetchone()
        return None if row is None else _conversation(row)

    @staticmethod
    def _require_live(tx: sqlite3.Connection, conversation_id: str) -> None:
        row = tx.execute("SELECT deleted_at FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if row is None:
            raise StoreError(f"unknown conversation {conversation_id}")
        if row["deleted_at"] is not None:
            raise ConversationDeleted(f"conversation {conversation_id} was deleted")

    def set_archived(self, conversation_id: str, archived: bool) -> ConversationRecord:
        """Archive (leave out of the default list) or unarchive a conversation that is not deleted."""
        with self._tx() as tx:
            self._require_live(tx, conversation_id)
            tx.execute("UPDATE conversations SET archived_at = ? WHERE id = ?",
                       (_now() if archived else None, conversation_id))
        return self.get_conversation(conversation_id)

    def release_upload_cleanup(self, conversation_id: str, *, except_upload: str = "") -> None:
        """A replacement or removal ends the originating upload's permission to discard this chat."""
        with self._tx() as tx:
            tx.execute("UPDATE conversations SET cleanup_upload = NULL WHERE id = ? AND cleanup_upload != ?",
                       (conversation_id, except_upload))

    def mark_upload_refused(self, conversation_id: str, owner: str) -> None:
        with self._tx() as tx:
            tx.execute("UPDATE conversations SET cleanup_upload = ? WHERE id = ? AND cleanup_upload = ?",
                       ("refused:" + owner, conversation_id, owner))

    def delete_conversation(self, conversation_id: str, *, failed_upload: str | None = None) -> Deletion:
        """Clear every piece of text the conversation produced and keep its rows (T16, D27), in one transaction,
        then checkpoint the write-ahead log. Its memory goes off first: pending suggestions are withdrawn, and
        rejected ones erased. Notes and examples saved from it are not touched here."""
        with self._tx() as tx:
            row = tx.execute("SELECT deleted_at FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row is None:
                raise StoreError(f"unknown conversation {conversation_id}")
            if row["deleted_at"] is not None:
                raise ConversationDeleted(f"conversation {conversation_id} is already deleted")
            if failed_upload is not None:
                unused = tx.execute(
                    """SELECT 1 FROM conversations c WHERE id = ? AND cleanup_upload = ?
                       AND NOT EXISTS (SELECT 1 FROM turns WHERE conversation_id = c.id)
                       AND NOT EXISTS (SELECT 1 FROM memory_items WHERE source_conversation_id = c.id)
                       AND NOT EXISTS (SELECT 1 FROM conversation_grants WHERE conversation_id = c.id)""",
                    (conversation_id, "refused:" + failed_upload)).fetchone()
                if unused is None:
                    raise Busy("the conversation has been used or the upload was replaced; it was kept")
            runtimes = {r[0] or _counted_runtime(r[1]) for r in tx.execute(
                """SELECT DISTINCT a.runtime, a.admitted_input_method FROM attempts a JOIN turns t ON t.id = a.turn_id
                   WHERE t.conversation_id = ? AND t.destination = 'local' AND a.answered_by IS NULL""",
                (conversation_id,))}
            # Hold the same write lock used to record dispatches and claim jobs.
            if refusals := self.delete_refusals():
                raise Busy(f"not deleted: {'; '.join(refusals)}. Delete it when that ends")
            now = _now()
            turns = "SELECT id FROM turns WHERE conversation_id = :c"
            snapshots = [r[0] for r in tx.execute(
                """SELECT DISTINCT s.evidence_id FROM turn_snapshots s
                   JOIN turns t ON t.id = s.turn_id WHERE t.conversation_id = ?""", (conversation_id,))]
            tx.execute(
                """UPDATE conversations SET deleted_at = :now, updated_at = :now, archived_at = NULL, title = NULL,
                       system_prompt = NULL, memory_enabled = 0, cleanup_upload = NULL WHERE id = :c""",
                       {"now": now, "c": conversation_id})
            params = {"now": now, "c": conversation_id}
            tx.execute("UPDATE candidates SET status = 'erased', text = NULL, norm = NULL, decided_at = :now "
                       "WHERE conversation_id = :c AND status = 'rejected'", params)
            tx.execute("UPDATE conversation_grants SET revoked_at = :now WHERE conversation_id = :c "
                       "AND revoked_at IS NULL", params)
            messages = tx.execute("UPDATE messages SET content = NULL WHERE conversation_id = :c "
                                  "AND content IS NOT NULL", params).rowcount
            tx.execute(f"""UPDATE attempts SET base_messages_fingerprint = NULL, producing_gguf_fingerprint = NULL
                           WHERE turn_id IN ({turns}) AND (base_messages_fingerprint IS NOT NULL
                           OR producing_gguf_fingerprint IS NOT NULL)""", params)
            tx.execute(f"UPDATE attempts SET error_message = NULL WHERE error_message IS NOT NULL "
                       f"AND turn_id IN ({turns})", params)
            tx.execute(f"UPDATE turn_notices SET text = NULL WHERE text IS NOT NULL AND turn_id IN ({turns})", params)
            tx.execute(f"""UPDATE turn_web SET reason = NULL, query = NULL, search_error = NULL, no_source_reason = NULL,
                           coverage = NULL WHERE reason IS NOT NULL AND turn_id IN ({turns})""", params)
            tx.execute(f"UPDATE turn_attachments SET name = NULL WHERE name IS NOT NULL AND turn_id IN ({turns})",
                       params)  # T27: a file's name is the user's text
            tx.execute(f"""UPDATE answer_flags SET detail = NULL WHERE detail IS NOT NULL
                           AND attempt_id IN (SELECT id FROM attempts WHERE turn_id IN ({turns}))""", params)
            tx.execute("""UPDATE extraction_attempts SET error_message = NULL, invalid_reason = NULL
                          WHERE (error_message IS NOT NULL OR invalid_reason IS NOT NULL)
                            AND message_id IN (SELECT id FROM messages WHERE conversation_id = :c)""", params)
            tx.execute("""UPDATE extraction_results SET detail = NULL WHERE detail IS NOT NULL
                          AND message_id IN (SELECT id FROM messages WHERE conversation_id = :c)""", params)
            cleared = 0
            for evidence_id in snapshots:
                used = tx.execute(
                    """SELECT 1 FROM turn_snapshots s
                       JOIN turns t ON t.id = s.turn_id JOIN conversations c ON c.id = t.conversation_id
                       WHERE s.evidence_id = ? AND c.deleted_at IS NULL LIMIT 1""", (evidence_id,)).fetchone()
                if used is not None:
                    continue
                tx.execute("UPDATE evidence SET url = NULL, title = NULL, published = NULL, modified = NULL "
                           "WHERE id = ? AND url IS NOT NULL",
                           (evidence_id,))
                tx.execute("UPDATE evidence_passages SET text = NULL WHERE evidence_id = ? AND text IS NOT NULL",
                           (evidence_id,))
                cleared += 1
            turn_count = tx.execute("SELECT COUNT(*) FROM turns WHERE conversation_id = ?",
                                    (conversation_id,)).fetchone()[0]
        return Deletion(conversation_id, turn_count, messages, cleared, len(snapshots) - cleared, self.checkpoint(),
                        mlx_cache="mlx" in runtimes, unknown_local_cache=None in runtimes, lamq_cache="lamq" in runtimes)

    def delete_refusals(self) -> list[str]:
        """Work recorded by any live owner that prevents deletion."""
        reasons = ["an answer is in progress"] if self.answers_in_progress() else []
        return reasons + [f"{job} is running" for job in self.jobs_running()]

    def jobs_running(self) -> list[str]:
        """Extraction and maintenance jobs recorded as running by a process that may still run (any process)."""
        running = []
        for table, label in (("extraction_jobs", "a suggestions job"), ("maintenance_jobs", "a note-text job")):
            for r in self._conn.execute(f"SELECT owner_host, owner_pid FROM {table} WHERE status = 'running'"):
                if owner_alive(r["owner_host"], r["owner_pid"]) is not False:
                    running.append(f"{label} (pid {r['owner_pid']})")
        return running

    def answers_in_progress(self) -> list[str]:
        """Conversations with a dispatched attempt whose process may still run (any process)."""
        rows = self._conn.execute(
            """SELECT DISTINCT t.conversation_id, a.owner_host, a.owner_pid FROM attempts a
               JOIN turns t ON t.id = a.turn_id WHERE a.status = 'dispatched'""").fetchall()
        return sorted({r["conversation_id"] for r in rows if owner_alive(r["owner_host"], r["owner_pid"]) is not False})

    def set_memory_enabled(self, conversation_id: str, enabled: bool) -> ConversationRecord:
        """Turn Remember across chats on or off for later turns and remember commands. Turning it off
        also withdraws the conversation's pending candidates (T10b) and erases their text, by trigger."""
        with self._tx() as tx:
            self._require_live(tx, conversation_id)
            tx.execute("UPDATE conversations SET memory_enabled = ? WHERE id = ?", (int(enabled), conversation_id))
        return self.get_conversation(conversation_id)

    def set_web_mode(self, conversation_id: str, mode: str) -> ConversationRecord:
        """Set the conversation's web mode for later turns."""
        mode = _web_mode(mode)
        with self._tx() as tx:
            self._require_live(tx, conversation_id)
            tx.execute("UPDATE conversations SET web_mode = ? WHERE id = ?", (str(mode), conversation_id))
        return self.get_conversation(conversation_id)

    def list_conversations(
        self, limit: int = 20, *, archived: bool = False, after: tuple[str, str] | None = None
    ) -> list[ConversationSummary]:
        """Active or archived conversations in list order, optionally after an (updated_at, id) key."""
        updated_at, conversation_id = after if after is not None else (None, None)
        rows = self._conn.execute(
            """
            SELECT c.id, c.title, c.updated_at, c.project, c.memory_enabled, c.web_mode,
                   COUNT(t.id) AS turns, COUNT(t.answer_message_id) AS answered, c.archived_at
            FROM conversations c LEFT JOIN turns t ON t.conversation_id = c.id
            WHERE c.deleted_at IS NULL AND (c.archived_at IS NOT NULL) = ?
              AND (? IS NULL OR c.updated_at < ? OR (c.updated_at = ? AND c.id > ?))
            GROUP BY c.id ORDER BY c.updated_at DESC, c.id LIMIT ?
            """,
            (archived, updated_at, updated_at, updated_at, conversation_id, limit),
        ).fetchall()
        return [
            ConversationSummary(**{**dict(r), "memory_enabled": bool(r["memory_enabled"]),
                                   "web_mode": WebMode(r["web_mode"])})
            for r in rows
        ]

    # --- data policy grants (T5) ----------------------------------------------

    def grant(self, conversation_id: str, host: str) -> GrantRecord:
        """Allow this conversation's history to go to `host`. Granting an active host again changes nothing."""
        with self._tx() as tx:
            self._require_live(tx, conversation_id)
            if not self._active_grant(tx, conversation_id, host):
                tx.execute(
                    "INSERT INTO conversation_grants (id, conversation_id, host, granted_by, granted_at) "
                    "VALUES (?, ?, ?, 'user', ?)",
                    (new_id("grant"), conversation_id, host, _now()),
                )
        return next(g for g in self.grants(conversation_id) if g.host == host)

    def revoke(self, conversation_id: str, host: str) -> bool:
        """Refuse later turns and retries to `host`. Returns whether an active grant was revoked."""
        with self._tx() as tx:
            return tx.execute(
                "UPDATE conversation_grants SET revoked_at = ? WHERE conversation_id = ? AND host = ? AND revoked_at IS NULL",
                (_now(), conversation_id, host),
            ).rowcount == 1

    def grants(self, conversation_id: str) -> list[GrantRecord]:
        """Active grants, oldest first."""
        rows = self._conn.execute(
            "SELECT host, granted_by, granted_at, revoked_at FROM conversation_grants "
            "WHERE conversation_id = ? AND revoked_at IS NULL ORDER BY granted_at, host",
            (conversation_id,),
        ).fetchall()
        return [GrantRecord(**dict(r)) for r in rows]

    def has_grant(self, conversation_id: str, host: str) -> bool:
        return self._active_grant(self._conn, conversation_id, host)

    @staticmethod
    def _active_grant(conn: sqlite3.Connection, conversation_id: str, host: str) -> bool:
        return conn.execute(
            "SELECT 1 FROM conversation_grants WHERE conversation_id = ? AND host = ? AND revoked_at IS NULL",
            (conversation_id, host),
        ).fetchone() is not None

    def attempts_in_progress(self, conversation_id: str) -> list[tuple[str, str, int]]:
        """Dispatched attempts without an outcome: (attempt id, owner host, owner pid)."""
        rows = self._conn.execute(
            """SELECT a.id, a.owner_host, a.owner_pid FROM attempts a JOIN turns t ON t.id = a.turn_id
               WHERE t.conversation_id = ? AND a.status = 'dispatched'""",
            (conversation_id,),
        ).fetchall()
        return [(r["id"], r["owner_host"], r["owner_pid"]) for r in rows]

    def require_no_other_answer(self, conversation_id: str) -> None:
        """Refuse another live process's answer; this process's claims stay in the controller."""
        me = (socket.gethostname(), os.getpid())
        for _, host, pid in self.attempts_in_progress(conversation_id):
            # Preserve the existing policy: an owner this machine cannot check does not block.
            if (host, pid) != me and owner_alive(host, pid):
                raise Busy(f"conversation {conversation_id} has an answer in progress in another process (pid {pid})")

    def history(self, conversation_id: str, *, before_seq: int | None = None) -> list[Message]:
        """Canonical history: system prompt, then each answered turn's user message and answer."""
        conversation = self.get_conversation(conversation_id)
        if conversation is None:
            raise StoreError(f"unknown conversation {conversation_id}")
        messages = [Message(Role.SYSTEM, conversation.system_prompt)] if conversation.system_prompt else []
        for exchange in self.exchanges(conversation_id, before_seq=before_seq):
            messages += exchange
        return messages

    def user_messages(self, conversation_id: str) -> list[tuple[int, str]]:
        """Each turn's number and user message, in order, answered or not (T25's recall reads them)."""
        rows = self._conn.execute(
            """SELECT t.seq, u.content FROM turns t JOIN messages u ON u.turn_id = t.id AND u.role = 'user'
               WHERE t.conversation_id = ? ORDER BY t.seq""", (conversation_id,)).fetchall()
        return [(r["seq"], r["content"]) for r in rows]

    def exchanges(
        self, conversation_id: str, *, before_seq: int | None = None, as_sent: bool = False
    ) -> list[Exchange]:
        """Each answered turn's user message and answer, in order. `as_sent`: answers as they go to a
        model, with turn-scoped citations and a stub per cited source (T8)."""
        rows = self._conn.execute(
            """
            SELECT t.seq, u.content AS user_text, a.content AS answer_text
            FROM turns t
            JOIN messages u ON u.turn_id = t.id AND u.role = 'user'
            JOIN messages a ON a.id = t.answer_message_id
            WHERE t.conversation_id = ? AND (? IS NULL OR t.seq < ?)
            ORDER BY t.seq
            """,
            (conversation_id, before_seq, before_seq),
        ).fetchall()
        known = self.aliases(conversation_id) if as_sent else None

        def answer(row: sqlite3.Row) -> str:
            return row["answer_text"] if known is None else as_history(row["answer_text"], row["seq"], known)

        return [(Message(Role.USER, r["user_text"]), Message(Role.ASSISTANT, answer(r))) for r in rows]

    def cites_stored_source(self, conversation_id: str, *, before_seq: int | None = None) -> bool:
        """Whether an answered turn (before `before_seq`) cites a source the store holds: the no-lookup note's
        condition (T18). An unknown citation, or one to a turn whose sources predate storage, does not count."""
        known = self.aliases(conversation_id)
        if not known.sent:
            return False
        rows = self._conn.execute(
            """SELECT t.seq, a.content FROM turns t JOIN messages a ON a.id = t.answer_message_id
               WHERE t.conversation_id = ? AND (? IS NULL OR t.seq < ?) AND a.content IS NOT NULL ORDER BY t.seq""",
            (conversation_id, before_seq, before_seq),
        ).fetchall()
        # A marker inside code is not a citation here either: the note speaks of sources the history lists.
        return any(c.source is not None for r in rows for c in citations(r["content"], r["seq"], known))

    # --- turns and attempts -------------------------------------------------

    def require_regular_chat(self, conversation_id: str) -> None:
        self.documents.authorize(conversation_id, None)

    def admit_turn(
        self,
        conversation_id: str,
        user_text: str,
        binding: Binding,
        *,
        context: ContextPolicy | None = None,
        web: WebRecord | None = None,
        evidence: Pack | None = None,
        extraction_cue: str | None = None,
        identity: ModelIdentity | None = None,
        document: DocumentTarget | None = None,
        workspace_file_id: str | None = None,
        workspace_base_revision: int | None = None,
        workspace_auto_capture: bool = False,
    ) -> TurnRecord:
        """Persist the user message and freeze the turn's binding, budget, context policy, and
        destination, before any dispatch, with its web record and the sources of its web work
        (`evidence`, the admitted pack). An external destination needs an active grant, except on
        a conversation's first turn, which creates it. A message matching an extraction cue (T10b,
        the matched category) is queued for extraction while the conversation's memory is on. A detecting
        binding's turn stores the model it was admitted on (`identity`, T13a)."""
        if context is not None and context.reserve_tokens != binding.execution.max_output_tokens:
            raise StoreError("a context policy's reserve must be the turn's max_output_tokens")
        budget = binding.execution.budget()
        destination = destination_of(binding).label
        turn_id, now = new_id("turn"), _now()
        title = user_text.strip().splitlines()[0][:_TITLE_LIMIT] if user_text.strip() else None
        with self._tx() as tx:
            self._require_live(tx, conversation_id)
            part = self.documents.authorize(conversation_id, document)
            if part is not None and part["turn_id"] is not None:
                raise DocumentRefused("This section already owns a turn.")
            seq = tx.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM turns WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()[0]
            if destination != LOCAL and not self._active_grant(tx, conversation_id, destination):
                if seq != 1:
                    raise DestinationNotGranted(conversation_id, destination)
                tx.execute(
                    "INSERT INTO conversation_grants (id, conversation_id, host, granted_by, granted_at) "
                    "VALUES (?, ?, ?, 'first_turn', ?)",
                    (new_id("grant"), conversation_id, destination, now),
                )
            tx.execute(
                """INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts,
                                      max_output_tokens, attempt_deadline_s, working_limit_tokens,
                                      soft_limit_tokens, safety_margin_tokens, memory_limit_tokens,
                                      evidence_limit_tokens, exemplar_limit_tokens, destination, created_at,
                                      model_file, model_build, model_template_sha256, runtime, mlx_folder, max_continuations,
                                      workspace_file_id, workspace_base_revision, workspace_auto_capture)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (turn_id, conversation_id, seq, binding.name, binding.model.model_id, budget.max_attempts,
                 budget.max_output_tokens, budget.attempt_deadline_s,
                 None if context is None else context.working_limit_tokens,
                 None if context is None else context.soft_limit_tokens,
                 None if context is None else context.safety_margin_tokens,
                 None if context is None else context.memory_limit_tokens,
                 None if context is None else context.evidence_limit_tokens,
                 None if context is None else context.exemplar_limit_tokens, destination, now,
                 *model_columns(identity), binding.runtime or "openai-chat",
                 str(Path(binding.mlx.model_folder).resolve()) if binding.mlx else None, budget.max_continuations,
                 workspace_file_id, workspace_base_revision, int(workspace_auto_capture)),
            )
            if part is not None:
                tx.execute("UPDATE document_parts SET turn_id=? WHERE conversation_id=? AND position=?",
                           (turn_id, conversation_id, document.position))
            if web is not None:
                tx.execute(
                    """INSERT INTO turn_web (turn_id, mode, searched, reason, query, provider_host, search_status,
                                             search_error, results, urls_supplied, pages_read, passages_sent,
                                             from_sources, no_source_reason, as_of_utc, timezone, coverage)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (turn_id, str(web.mode), int(web.searched), web.reason, web.query, web.provider_host,
                     web.search_status, web.search_error, web.results, web.urls_supplied, web.pages_read,
                     web.passages_sent, None if web.from_sources is None else int(web.from_sources),
                     web.no_source_reason, web.as_of_utc, web.timezone,
                     None if web.coverage is None else json.dumps(web.coverage, ensure_ascii=False)),
                )
            library = LibraryRecord.of(evidence)
            if library is not None:
                tx.execute(
                    """INSERT INTO turn_library (turn_id, status, hits, files, passages_sent, from_sources,
                                                 index_built_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (turn_id, library.status, library.hits, library.files, library.passages_sent,
                     None if library.from_sources is None else int(library.from_sources), library.index_built_at),
                )
            attachment = AttachmentRecord.of(evidence)
            if attachment is not None:
                tx.execute(
                    """INSERT INTO turn_attachments (turn_id, name, bytes, sha256, passages, passages_sent, whole,
                                                     from_sources) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (turn_id, attachment.name, attachment.bytes, attachment.sha256, attachment.passages,
                     attachment.passages_sent, int(attachment.whole), int(attachment.from_sources)),
                )
            if evidence is not None and evidence.web is not None and evidence.web.runs:
                write_turn_evidence(tx, turn_id, evidence.web, evidence.evidence, now)
            message_id = new_id("msg")
            tx.execute(
                "INSERT INTO messages (id, conversation_id, turn_id, role, content, created_at) VALUES (?, ?, ?, 'user', ?, ?)",
                (message_id, conversation_id, turn_id, user_text, now),
            )
            if extraction_cue is not None:
                tx.execute(
                    """INSERT INTO extraction_queue (message_id, conversation_id, scope_key, reason, cue, queued_at)
                       SELECT ?, c.id, CASE WHEN c.project IS NULL THEN 'general' ELSE 'project:' || c.project END,
                              'cue', ?, ?
                       FROM conversations c WHERE c.id = ? AND c.memory_enabled = 1""",
                    (message_id, extraction_cue, now, conversation_id),
                )
            tx.execute(
                "UPDATE conversations SET updated_at = ?, title = COALESCE(title, ?) WHERE id = ?",
                (now, title, conversation_id),
            )
        return self.get_turn(turn_id)

    def get_turn(self, turn_id: str) -> TurnRecord:
        row = self._conn.execute(
            """
            SELECT t.*, u.content AS user_text, a.content AS answer_text, a.attempt_id AS answer_attempt_id,
                   a.id AS answer_id,
                   (SELECT COUNT(*) FROM attempts WHERE turn_id = t.id) AS attempt_count
            FROM turns t
            JOIN messages u ON u.turn_id = t.id AND u.role = 'user'
            LEFT JOIN messages a ON a.id = t.answer_message_id
            WHERE t.id = ?
            """,
            (turn_id,),
        ).fetchone()
        if row is None:
            raise StoreError(f"unknown turn {turn_id}")
        context = None
        if row["working_limit_tokens"] is not None:
            context = ContextPolicy(
                working_limit_tokens=row["working_limit_tokens"],
                soft_limit_tokens=row["soft_limit_tokens"],
                safety_margin_tokens=row["safety_margin_tokens"],
                reserve_tokens=row["max_output_tokens"],
                memory_limit_tokens=row["memory_limit_tokens"],
                evidence_limit_tokens=row["evidence_limit_tokens"],
                exemplar_limit_tokens=row["exemplar_limit_tokens"],
            )
        web = self._conn.execute("SELECT * FROM turn_web WHERE turn_id = ?", (turn_id,)).fetchone()
        library = (self._conn.execute("SELECT * FROM turn_library WHERE turn_id = ?", (turn_id,)).fetchone()
                   if self._has_library else None)
        attached = (self._conn.execute("SELECT * FROM turn_attachments WHERE turn_id = ?", (turn_id,)).fetchone()
                    if self._has_attachments else None)
        notices = self._conn.execute("SELECT text FROM turn_notices WHERE turn_id = ? ORDER BY attempt, seq",
                                     (turn_id,)).fetchall()
        return TurnRecord(
            id=row["id"],
            conversation_id=row["conversation_id"],
            seq=row["seq"],
            binding_name=row["binding_name"],
            model_id=row["model_id"],
            destination=row["destination"],
            budget=ExecutionBudget(row["max_attempts"], row["max_output_tokens"], row["attempt_deadline_s"],
                                   row["max_continuations"] if "max_continuations" in row.keys() else 0),
            context=context,
            user_text=row["user_text"],
            answer_text=row["answer_text"],
            attempts=row["attempt_count"],
            web=None if web is None else _web(web),
            library=None if library is None else LibraryRecord(
                library["status"], library["hits"], library["files"], library["passages_sent"],
                None if library["from_sources"] is None else bool(library["from_sources"]),
                library["index_built_at"]),
            attachment=None if attached is None else AttachmentRecord(
                attached["name"], attached["bytes"], attached["sha256"], attached["passages"],
                attached["passages_sent"], bool(attached["whole"]), bool(attached["from_sources"])),
            answer_attempt_id=row["answer_attempt_id"],
            answer_message_id=row["answer_id"],
            model=ModelOnRecord.read(row), runtime=row["runtime"], mlx_folder=row["mlx_folder"],
            notices=tuple(n["text"] for n in notices),
            workspace_file_id=row["workspace_file_id"] if "workspace_file_id" in row.keys() else None,
            workspace_base_revision=row["workspace_base_revision"] if "workspace_base_revision" in row.keys() else None,
            workspace_auto_capture=bool(row["workspace_auto_capture"]) if "workspace_auto_capture" in row.keys() else False,
        )

    @functools.cached_property
    def _has_library(self) -> bool:
        """Whether this database has `turn_library` (v19). A store is migrated when it is opened, so only a
        test that holds one at an older version sees False."""
        return self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'turn_library'").fetchone() is not None

    @functools.cached_property
    def _has_attachments(self) -> bool:
        """Whether this database has `turn_attachments` (v21); False only in a test that holds an older one."""
        return self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'turn_attachments'").fetchone() is not None

    def record_notices(self, turn_id: str, attempt: int, notices: Sequence[str]) -> None:
        """Keep the notices shown before a turn's attempt (T13a)."""
        if not notices:
            return
        now = _now()
        with self._tx() as tx:
            tx.executemany(
                "INSERT INTO turn_notices (turn_id, attempt, seq, text, noticed_at) VALUES (?, ?, ?, ?, ?)",
                [(turn_id, attempt, n, text, now) for n, text in enumerate(notices, 1)],
            )

    def turns(self, conversation_id: str) -> list[TurnRecord]:
        rows = self._conn.execute("SELECT id FROM turns WHERE conversation_id = ? ORDER BY seq", (conversation_id,))
        return [self.get_turn(r["id"]) for r in rows.fetchall()]

    def last_turn(self, conversation_id: str) -> TurnRecord | None:
        row = self._conn.execute(
            "SELECT id FROM turns WHERE conversation_id = ? ORDER BY seq DESC LIMIT 1", (conversation_id,)
        ).fetchone()
        return None if row is None else self.get_turn(row["id"])

    def record_dispatch(self, request: ChatRequest, context: Pack | None = None) -> None:
        if request.answered_by is not None and request.answered_by not in ANSWERED_BY:
            raise StoreError(f"unknown answered_by {request.answered_by!r}")
        admitted = [None] * 6
        if context is not None:
            count = context.input_count
            admitted = [count.value, count.method, str(count.exactness), context.exchanges, context.left_out,
                        int(context.no_lookup_note)]
        with self._tx() as tx:
            # BEGIN IMMEDIATE serializes this check and insertion with every other
            # writer. Neither a controller's attempt count nor the current profile
            # is authoritative: all recorded attempts use the turn's frozen limit.
            turn = tx.execute(
                """SELECT t.conversation_id, c.deleted_at, t.max_attempts, t.max_continuations, COUNT(a.id) AS used,
                          COUNT(a.continuation_parent_id) AS continuations,
                          COALESCE(MAX(a.seq), 0) + 1 AS next_seq
                   FROM turns t JOIN conversations c ON c.id = t.conversation_id
                   LEFT JOIN attempts a ON a.turn_id = t.id
                   WHERE t.id = ? GROUP BY t.id""", (request.turn_id,),
            ).fetchone()
            if turn is None:
                raise StoreError(f"unknown turn {request.turn_id}")
            if turn["deleted_at"] is not None:
                raise ConversationDeleted(f"conversation {turn['conversation_id']} was deleted")
            if turn["used"] >= turn["max_attempts"]:
                raise AttemptCeilingReached(
                    f"attempt ceiling reached ({turn['used']}/{turn['max_attempts']}) for turn {request.turn_id}"
                )
            self.documents.dispatch(turn["conversation_id"], request.document, request.turn_id)
            self.require_no_other_answer(turn["conversation_id"])
            target = request.continuation
            model = base = None
            if (turn["max_continuations"] and request.runtime == "llama-server" and request.answered_by is None
                    and request.model_identity is not None and request.model_identity.file_size is not None):
                if request.producing_gguf == gguf_fingerprint(request.model_identity.model_path):
                    model = request.producing_gguf
                if model:
                    base = base_fingerprint(request.messages if target is None else request.messages[:-1])
            if target is None and turn["continuations"] and tx.execute(
                "SELECT 1 FROM attempts WHERE turn_id = ? AND continuation_parent_id IS NOT NULL AND status = 'dispatched'",
                (request.turn_id,),
            ).fetchone():
                raise Busy("a continuation of this turn is in progress")
            if target is not None:
                if turn["continuations"] >= turn["max_continuations"]:
                    raise ContinueRefused("this turn has no continuation allowance remaining")
                parent = tx.execute(
                    """SELECT m.content, a.base_messages_fingerprint, a.producing_gguf_fingerprint
                       FROM turns t JOIN messages m ON m.id = t.answer_message_id
                       JOIN attempts a ON a.id = m.attempt_id AND a.turn_id = t.id
                       WHERE t.id = ? AND m.id = ? AND a.id = ? AND a.finish_reason = 'length'
                         AND a.status = 'completed' AND t.conversation_id = ?
                         AND NOT EXISTS (SELECT 1 FROM turns n WHERE n.conversation_id = t.conversation_id
                                         AND n.seq > t.seq)
                         AND NOT EXISTS (SELECT 1 FROM attempts x WHERE x.turn_id = t.id
                                         AND x.status = 'dispatched')""",
                    (request.turn_id, target.answer_message_id, target.attempt_id, request.conversation_id),
                ).fetchone()
                if parent is None:
                    raise ContinueRefused("the latest kept cutoff is no longer available to continue")
                if not base or base != parent["base_messages_fingerprint"]:
                    raise ContinueRefused("the packed base changed or its fingerprint is unavailable")
                if not model or model != parent["producing_gguf_fingerprint"]:
                    raise ContinueRefused("the model differs from the one that produced this answer")
                if not parent["content"].strip() or request.messages[-1] != Message(Role.ASSISTANT, parent["content"]):
                    raise ContinueRefused("the assistant prefix differs from the kept answer")
            tx.execute(
                """INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid,
                                         admitted_input_tokens, admitted_input_method, admitted_input_exactness,
                                         context_exchanges, context_left_out, no_lookup_note, model_file,
                                         model_build, model_template_sha256, model_id, answered_by, runtime,
                                         continuation_parent_id, base_messages_fingerprint, producing_gguf_fingerprint)
                   VALUES (?, ?, ?, 'dispatched', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (request.attempt_id, request.turn_id, turn["next_seq"], _now(), socket.gethostname(), os.getpid(), *admitted,
                 *model_columns(request.model_identity), request.model_id, request.answered_by, request.runtime,
                 target.attempt_id if target else None, base, model),
            )
            # Triggers refuse a memory that changed after packing, or that this attempt may not send, and (T44) a
            # pin removed since.
            for ref in () if context is None else context.pins:
                tx.execute(
                    "INSERT INTO attempt_memory (attempt_id, memory_id, revision, pinned) VALUES (?, ?, ?, 1)",
                    (request.attempt_id, ref.id, ref.revision),
                )
            for ref in () if context is None else (*context.memory, *context.exemplars):
                tx.execute(
                    "INSERT INTO attempt_memory (attempt_id, memory_id, revision) VALUES (?, ?, ?)",
                    (request.attempt_id, ref.id, ref.revision),
                )

    def record_outcome(
        self, turn_id: str, result: AttemptResult, context: Pack | None = None, *, links: bool = False,
        corroborate: bool = False, entities: bool = False,
    ) -> None:
        """Finish a dispatched attempt. Only a completed attempt with text writes an answer, with its D8 check
        against the passages that attempt sent (`context`, its pack). A completed attempt with no text is
        recorded (status completed, delivered_chars 0) and the turn stays unanswered, so it can be retried."""
        usage = result.usage
        counts = []
        for count in (usage.input_tokens if usage else None, usage.output_tokens if usage else None):
            # An unavailable count is stored as unknown: NULL, never zero.
            known = count is not None and count.exactness is not Exactness.UNAVAILABLE
            counts += [count.value, count.method, str(count.exactness)] if known else [None, None, None]
        error = result.error
        now = _now()
        with self._tx() as tx:
            updated = tx.execute(
                """UPDATE attempts SET status = ?, finished_at = ?, finish_reason = ?, error_kind = ?,
                       error_message = ?, http_status = ?, interrupted = ?, delivered_chars = ?, client_closed = ?,
                       remote_stopped = ?, response_id = ?, reported_model = ?,
                       input_tokens = ?, input_tokens_method = ?, input_tokens_exactness = ?,
                       output_tokens = ?, output_tokens_method = ?, output_tokens_exactness = ?,
                       server_prompt_tokens = ?, server_cached_tokens = ?, server_generated_tokens = ?
                   WHERE id = ? AND turn_id = ? AND status = 'dispatched'""",
                (
                    str(result.status), now,
                    None if result.finish_reason is None else str(result.finish_reason),
                    None if error is None else str(error.kind),
                    None if error is None else error.message,
                    None if error is None else error.http_status,
                    int(result.interrupted), len(result.text), int(result.client_closed),
                    None if result.remote_stopped is None else int(result.remote_stopped),
                    result.diagnostics.response_id, result.diagnostics.reported_model,
                    *counts,
                    result.diagnostics.server_prompt_tokens, result.diagnostics.server_cached_tokens,
                    result.diagnostics.server_generated_tokens,
                    result.attempt_id, turn_id,
                ),
            ).rowcount
            if updated != 1:
                raise StoreError(f"attempt {result.attempt_id} is not a dispatched attempt of turn {turn_id}")
            if not result.has_answer:  # a completion with no text leaves the turn unanswered (T14)
                return
            answer = tx.execute(
                """SELECT t.conversation_id, t.answer_message_id, m.id AS parent_message, m.content AS prefix,
                          a.continuation_parent_id FROM attempts a JOIN turns t ON t.id = a.turn_id
                   LEFT JOIN messages m ON m.id = t.answer_message_id AND m.attempt_id = a.continuation_parent_id
                   WHERE a.id = ?""", (result.attempt_id,),
            ).fetchone()
            conversation_id = answer["conversation_id"]
            text = result.text
            if answer["continuation_parent_id"]:
                if answer["parent_message"] is None:
                    return  # a replacement answer already owns this turn
                text = answer["prefix"] + text
                if context is not None:
                    context = replace(context, messages=context.messages[:-1])
                prior = read_check(tx, answer["continuation_parent_id"])
                if prior is not None:
                    links = links or prior.unsent is not None
                    entities = entities or prior.entities > 0
                    corroborate = corroborate or prior.single > 0
            message_id = new_id("msg")
            tx.execute(
                """INSERT INTO messages (id, conversation_id, turn_id, role, content, attempt_id, created_at)
                   VALUES (?, ?, ?, 'assistant', ?, ?, ?)""",
                (message_id, conversation_id, turn_id, text, result.attempt_id, now),
            )
            tx.execute("UPDATE turns SET answer_message_id = ? WHERE id = ?", (message_id, turn_id))
            tx.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            self.documents.keep(conversation_id, turn_id, message_id, text, result.finish_reason)
            verdict = self.check_answer(turn_id, text, context, links=links, corroborate=corroborate,
                                        entities=entities)
            if verdict is not None:
                write_check(tx, result.attempt_id, verdict)

    # --- evidence (T8) -------------------------------------------------------

    def turn_sources(self, turn_id: str) -> list[TurnSource]:
        """The passages a turn sent, in alias order (none for a turn stored before v7)."""
        return sent_sources(self._conn, turn_id)

    def aliases(self, conversation_id: str) -> Aliases:
        return aliases(self._conn, conversation_id)

    def answer_check(self, attempt_id: str | None) -> Check | None:
        return None if attempt_id is None else read_check(self._conn, attempt_id)

    def check_answer(self, turn_id: str, text: str, context: Pack | None, *, links: bool = False,
                     corroborate: bool = False, entities: bool = False) -> Check | None:
        """Check numbers against sent passages and, with `links` and the attempt's pack, URLs against the whole
        request (D28). An answer with URLs can have a link check even when the number check does not apply.
        With `corroborate`, the single-source rule runs too (rules 6, T22); with `entities`, the name rule
        (rules 7, T24), against the passages and the request the attempt sent."""
        record = self.get_turn(turn_id)
        passages = () if context is None else context.evidence
        sent = {f"S{n}": seen(p) for n, p in enumerate(passages, 1)}
        found = self._check(record, text, sent, _origins(passages) if corroborate else None,
                            sent_urls=[p.url for p in passages])
        if found is not None and entities:
            known = self._known(record) if context is None else [m.content for m in context.messages]
            found = with_entities(found, entity_flags(text, sources=sent, known=known))
        if context is None or not links:
            return found
        if found is None:
            if not answer_links(text):
                return None
            found = Check(0, 0, 0, 0, ())
        return with_links(found, unsent_links(text, [m.content for m in context.messages]))

    def recheck_answer(self, turn_id: str, text: str, *, corroborate: bool = False,
                       entities: bool = False) -> Check | None:
        """D8 under the current number rules for a stored answer, against the passages its turn sent (T8b). The
        request itself is not stored, so the link rule cannot run again; its result does not depend on the
        number rules, so the stored check's link flags and count carry over unchanged. A check stored without
        a link count (before v15, or by a controller with the guards off) gets none. With `corroborate`,
        the single-source rule runs over the stored passages (rules 6, T22). With `entities`, the name rule
        (rules 7, T24) runs against the stored passages, the turn's message and the conversation's earlier
        messages and answers; a system prompt or a memory note the request carried is not among them."""
        record = self.get_turn(turn_id)
        sources = self.turn_sources(turn_id)
        sent = {s.alias: seen(s.passage) for s in sources}
        by_alias = dict(zip((s.alias for s in sources), passage_origins([s.passage for s in sources])))
        found = self._check(record, text, sent, by_alias if corroborate else None,
                            sent_urls=[s.passage.url for s in sources])
        if found is not None and entities:
            found = with_entities(found, entity_flags(text, sources=sent, known=self._known(record)))
        stored = self.answer_check(record.answer_attempt_id)
        if stored is None or stored.unsent is None:
            return found
        if found is None:
            if not answer_links(text):
                return None
            found = Check(0, 0, 0, 0, ())
        return with_links(found, [f for f in stored.flags if f.kind == "unsent_link"])

    def _known(self, record: TurnRecord) -> list[str]:
        """What the name rule may find a name in besides the sources, where the request is not at hand: the
        turn's message, and the earlier messages and answers of its conversation (T24)."""
        earlier = self.exchanges(record.conversation_id, before_seq=record.seq)
        return [record.user_text, *(m.content for exchange in earlier for m in exchange)]

    def _check(self, record: TurnRecord, text: str, sent: dict[str, str],
               origins: dict[str, str] | None = None, sent_urls: Sequence[str] = ()) -> Check | None:
        echoes, today = [record.user_text], set()
        web = record.web
        looked_up = record.library is not None and record.library.searched  # T21: that block has the line too
        attached = record.attachment is not None  # T27: so has the block of a turn that only had a file
        if web is not None and (web.searched or web.urls_supplied or looked_up or attached):  # it showed a time line
            as_of = dt.datetime.fromisoformat(web.as_of_utc)
            echoes.append(time_line(as_of, web.timezone))
            today = {local_time(as_of, web.timezone).date(), as_of.astimezone(dt.timezone.utc).date()}
        known = self.aliases(record.conversation_id)
        return check(text, sources=sent, resolves=known.resolves, turn=record.seq, echoes=echoes, today=today,
                     origins=origins, sent_urls=sent_urls)

    def attempts(self, turn_id: str) -> list[AttemptRecord]:
        rows = self._conn.execute("SELECT * FROM attempts WHERE turn_id = ? ORDER BY seq", (turn_id,)).fetchall()

        def count(row: sqlite3.Row, column: str, prefix: str) -> TokenCount | None:
            if row[column] is None:
                return None
            return TokenCount(row[column], row[f"{prefix}_method"], Exactness(row[f"{prefix}_exactness"]))

        return [
            AttemptRecord(
                id=r["id"], seq=r["seq"], status=r["status"], finished_at=r["finished_at"],
                interrupted=None if r["interrupted"] is None else bool(r["interrupted"]), error_kind=r["error_kind"],
                input_tokens=count(r, "input_tokens", "input_tokens"),
                output_tokens=count(r, "output_tokens", "output_tokens"),
                admitted_input=count(r, "admitted_input_tokens", "admitted_input"),
                context_exchanges=r["context_exchanges"], context_left_out=r["context_left_out"],
                server_prompt_tokens=r["server_prompt_tokens"], server_cached_tokens=r["server_cached_tokens"],
                server_generated_tokens=r["server_generated_tokens"], started_at=r["started_at"],
                finish_reason=r["finish_reason"], error_message=r["error_message"], http_status=r["http_status"],
                reported_model=r["reported_model"], delivered_chars=r["delivered_chars"],
                model=ModelOnRecord.read(r), model_id=r["model_id"] if "model_id" in r.keys() else None,
                runtime=r["runtime"] or _counted_runtime(r["admitted_input_method"]),
                no_lookup_note=None if r["no_lookup_note"] is None else bool(r["no_lookup_note"]),
                continuation_parent_id=r["continuation_parent_id"] if "continuation_parent_id" in r.keys() else None,
                base_messages_fingerprint=r["base_messages_fingerprint"] if "base_messages_fingerprint" in r.keys() else None,
                producing_gguf_fingerprint=r["producing_gguf_fingerprint"] if "producing_gguf_fingerprint" in r.keys() else None,
                answered_by=r["answered_by"] if "answered_by" in r.keys() else None,  # absent before v20
            )
            for r in rows
        ]


def _conversation(row: sqlite3.Row) -> ConversationRecord:
    fields = dict(row)
    fields.pop("cleanup_upload")
    fields.update(memory_enabled=bool(row["memory_enabled"]), web_mode=WebMode(row["web_mode"]))
    return ConversationRecord(**fields)


def _web(row: sqlite3.Row) -> WebRecord:
    fields = {k: row[k] for k in row.keys() if k != "turn_id"}
    from_sources = fields["from_sources"]
    return WebRecord(**{**fields, "mode": WebMode(fields["mode"]), "searched": bool(fields["searched"]),
                        "from_sources": None if from_sources is None else bool(from_sources),
                        "coverage": None if fields["coverage"] is None else json.loads(fields["coverage"])})


def _origins(passages: Sequence[Passage]) -> dict[str, str]:
    """Each sent alias's origin (T22)."""
    return {f"S{n}": origin for n, origin in enumerate(passage_origins(passages), 1)}


class StoreRecorder:
    """Records a Turn's dispatches and outcomes in the store (Turn's recorder hook); a completed
    answer is checked (D8) against the passages its own attempt sent, and with `links` against the
    links of its whole request (D28)."""

    def __init__(self, store: ConversationStore, *, links: bool = False, corroborate: bool = False,
                 entities: bool = False) -> None:
        self._store = store
        self._links = links
        self._corroborate = corroborate  # the single-source rule (rules 6, T22)
        self._entities = entities  # the name rule (rules 7, T24)
        self._contexts: dict[str, Pack | None] = {}

    def attempt_dispatched(self, request: ChatRequest, context: Pack | None) -> None:
        self._store.record_dispatch(request, context)
        self._contexts[request.attempt_id] = context

    def attempt_finished(self, turn_id: str, result: AttemptResult) -> None:
        self._store.record_outcome(turn_id, result, context=self._contexts.pop(result.attempt_id, None),
                                   links=self._links, corroborate=self._corroborate, entities=self._entities)
