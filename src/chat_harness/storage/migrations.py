"""Versioned schema migrations. Append new versions; never edit an applied one.

Each migration runs in one transaction together with its schema_migrations row.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from chat_harness.domain import HarnessError


class StoreError(HarnessError):
    pass


V1 = """
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,
    title TEXT,
    system_prompt TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE turns (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    seq INTEGER NOT NULL,
    binding_name TEXT NOT NULL,
    model_id TEXT NOT NULL,
    max_attempts INTEGER NOT NULL CHECK (max_attempts >= 1),
    max_output_tokens INTEGER NOT NULL CHECK (max_output_tokens >= 1),
    attempt_deadline_s REAL NOT NULL CHECK (attempt_deadline_s > 0),
    answer_message_id TEXT REFERENCES messages(id),
    created_at TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);

CREATE TABLE attempts (
    id TEXT PRIMARY KEY,
    turn_id TEXT NOT NULL REFERENCES turns(id),
    seq INTEGER NOT NULL,
    -- abandoned: its process ended without recording an outcome; what happened remotely is unknown.
    status TEXT NOT NULL CHECK (status IN ('dispatched', 'completed', 'failed', 'cancelled', 'abandoned')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    finish_reason TEXT,
    error_kind TEXT,
    error_message TEXT,
    http_status INTEGER,
    interrupted INTEGER CHECK (interrupted IN (0, 1)),
    delivered_chars INTEGER,
    client_closed INTEGER CHECK (client_closed IN (0, 1)),
    remote_stopped INTEGER CHECK (remote_stopped IN (0, 1)),
    response_id TEXT,
    reported_model TEXT,
    owner_host TEXT NOT NULL,
    owner_pid INTEGER NOT NULL,
    input_tokens INTEGER,
    input_tokens_method TEXT,
    input_tokens_exactness TEXT CHECK (input_tokens_exactness IN ('exact', 'estimate')),
    output_tokens INTEGER,
    output_tokens_method TEXT,
    output_tokens_exactness TEXT CHECK (output_tokens_exactness IN ('exact', 'estimate')),
    UNIQUE (turn_id, seq),
    CHECK ((input_tokens IS NULL) = (input_tokens_exactness IS NULL)),
    CHECK ((input_tokens IS NULL) = (input_tokens_method IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_exactness IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_method IS NULL))
);

CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    turn_id TEXT NOT NULL REFERENCES turns(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    attempt_id TEXT REFERENCES attempts(id),
    created_at TEXT NOT NULL,
    CHECK ((role = 'assistant') = (attempt_id IS NOT NULL))
);

CREATE INDEX turns_by_conversation ON turns (conversation_id, seq);
CREATE INDEX messages_by_turn ON messages (turn_id);
CREATE INDEX attempts_by_turn ON attempts (turn_id, seq);

-- A finished attempt is final: late events cannot revive or rewrite it.
CREATE TRIGGER attempts_finished_are_final
BEFORE UPDATE ON attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished');
END;

-- An assistant message can only come from a completed attempt of its own turn.
CREATE TRIGGER assistant_messages_need_completed_attempt
BEFORE INSERT ON messages
WHEN NEW.role = 'assistant' AND NOT EXISTS (
    SELECT 1 FROM attempts a WHERE a.id = NEW.attempt_id AND a.turn_id = NEW.turn_id AND a.status = 'completed'
)
BEGIN
    SELECT RAISE(ABORT, 'assistant message without a completed attempt of this turn');
END;

-- A turn's answer must be an assistant message of that turn.
CREATE TRIGGER turn_answer_belongs_to_turn
BEFORE UPDATE OF answer_message_id ON turns
WHEN NEW.answer_message_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM messages m WHERE m.id = NEW.answer_message_id AND m.turn_id = NEW.id AND m.role = 'assistant'
)
BEGIN
    SELECT RAISE(ABORT, 'answer must be an assistant message of this turn');
END;
"""

# T6: context admission. A turn freezes its context policy; an attempt records
# the input count it was admitted with, separate from provider-reported usage.
# Turns stored before v2 keep NULL policy columns.
V2 = """
ALTER TABLE turns ADD COLUMN working_limit_tokens INTEGER CHECK (working_limit_tokens >= 1);
ALTER TABLE turns ADD COLUMN soft_limit_tokens INTEGER CHECK (soft_limit_tokens >= 1);
ALTER TABLE turns ADD COLUMN safety_margin_tokens INTEGER CHECK (safety_margin_tokens >= 0);

ALTER TABLE attempts ADD COLUMN admitted_input_tokens INTEGER CHECK (admitted_input_tokens >= 0);
ALTER TABLE attempts ADD COLUMN admitted_input_method TEXT;
ALTER TABLE attempts ADD COLUMN admitted_input_exactness TEXT
    CHECK (admitted_input_exactness IN ('exact', 'estimate'));
ALTER TABLE attempts ADD COLUMN context_exchanges INTEGER CHECK (context_exchanges >= 0);
ALTER TABLE attempts ADD COLUMN context_left_out INTEGER CHECK (context_left_out >= 0);

-- A turn's context policy is all or nothing.
CREATE TRIGGER turns_context_policy_complete
BEFORE INSERT ON turns
WHEN (NEW.working_limit_tokens IS NULL) != (NEW.safety_margin_tokens IS NULL)
  OR (NEW.working_limit_tokens IS NULL AND NEW.soft_limit_tokens IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'a context policy needs a working limit and a margin');
END;

-- An admitted input count always states its method and exactness.
CREATE TRIGGER attempts_admitted_count_complete
BEFORE INSERT ON attempts
WHEN (NEW.admitted_input_tokens IS NULL) != (NEW.admitted_input_method IS NULL)
  OR (NEW.admitted_input_tokens IS NULL) != (NEW.admitted_input_exactness IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'an admitted input count needs its method and exactness');
END;
"""

# T2n: server-reported prompt processing per attempt (llama-server `timings`).
# NULL when the server did not report it.
V3 = """
ALTER TABLE attempts ADD COLUMN server_prompt_tokens INTEGER CHECK (server_prompt_tokens >= 0);
ALTER TABLE attempts ADD COLUMN server_cached_tokens INTEGER CHECK (server_cached_tokens >= 0);
ALTER TABLE attempts ADD COLUMN server_generated_tokens INTEGER CHECK (server_generated_tokens >= 0);
"""

# T5: data policy. Each turn records where it was admitted to go: 'local' or the
# external host (NULL for turns stored before v4). External turns and their
# attempts need an active grant for that host in their conversation.
V4 = """
ALTER TABLE turns ADD COLUMN destination TEXT CHECK (destination != '');

CREATE TABLE conversation_grants (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    host TEXT NOT NULL CHECK (host != '' AND host != 'local'),
    granted_by TEXT NOT NULL CHECK (granted_by IN ('first_turn', 'user')),
    granted_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE UNIQUE INDEX conversation_grants_one_active ON conversation_grants (conversation_id, host)
    WHERE revoked_at IS NULL;

-- A grant is never edited; it can only be revoked, once.
CREATE TRIGGER conversation_grants_only_revoke
BEFORE UPDATE ON conversation_grants
WHEN OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
  OR NEW.id != OLD.id OR NEW.conversation_id != OLD.conversation_id OR NEW.host != OLD.host
  OR NEW.granted_by != OLD.granted_by OR NEW.granted_at != OLD.granted_at
BEGIN
    SELECT RAISE(ABORT, 'a grant can only be revoked, once');
END;

CREATE TRIGGER turns_record_destination
BEFORE INSERT ON turns
WHEN NEW.destination IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a turn records its destination');
END;

CREATE TRIGGER turns_external_need_grant
BEFORE INSERT ON turns
WHEN NEW.destination != 'local' AND NOT EXISTS (
    SELECT 1 FROM conversation_grants g
    WHERE g.conversation_id = NEW.conversation_id AND g.host = NEW.destination AND g.revoked_at IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'external turn without an active grant for its host');
END;

CREATE TRIGGER attempts_external_need_grant
BEFORE INSERT ON attempts
WHEN EXISTS (
    SELECT 1 FROM turns t
    WHERE t.id = NEW.turn_id AND t.destination != 'local' AND NOT EXISTS (
        SELECT 1 FROM conversation_grants g
        WHERE g.conversation_id = t.conversation_id AND g.host = t.destination AND g.revoked_at IS NULL
    )
)
BEGIN
    SELECT RAISE(ABORT, 'external attempt without an active grant for its host');
END;
"""

# T9: explicit memory. Conversations get a project (NULL: General) and the
# Remember across chats switch. A memory changes only by whole revisions; a
# forgotten one keeps non-content metadata and loses its text everywhere. Each
# attempt records the memory revisions it sent, checked when it is dispatched.
# UNVERIFIED: FTS5 'secure-delete' needs SQLite 3.42 or later (recalled from SQLite's
# release history, not checked here); exercised only on Python's bundled SQLite 3.50.4.
V5 = """
ALTER TABLE conversations ADD COLUMN project TEXT CHECK (project != '');
ALTER TABLE conversations ADD COLUMN memory_enabled INTEGER NOT NULL DEFAULT 1 CHECK (memory_enabled IN (0, 1));
ALTER TABLE turns ADD COLUMN memory_limit_tokens INTEGER CHECK (memory_limit_tokens >= 1);

CREATE TABLE memory_items (
    num INTEGER PRIMARY KEY,  -- the full-text rowid; VACUUM may renumber an implicit rowid
    id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('note', 'preference', 'environment_fact', 'decision', 'constraint', 'terminology')),
    project TEXT CHECK (project != ''),  -- NULL: General
    original_text TEXT CHECK (original_text != ''),
    original_language TEXT CHECK (original_language != ''),
    canonical_text_en TEXT CHECK (canonical_text_en != ''),
    aliases TEXT CHECK (aliases IS NULL OR (json_valid(aliases) AND json_type(aliases) = 'array')),
    provenance TEXT NOT NULL CHECK (provenance IN ('explicit_user_statement')),
    source_conversation_id TEXT REFERENCES conversations(id),
    status TEXT NOT NULL CHECK (status IN ('active', 'deleted')),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    CHECK ((status = 'deleted') = (deleted_at IS NOT NULL)),
    CHECK ((status = 'active') = (original_text IS NOT NULL)),
    CHECK (status = 'active' OR (original_language IS NULL AND canonical_text_en IS NULL AND aliases IS NULL))
);

-- payload: the complete retrievable representation at that revision (JSON); NULL once forgotten.
CREATE TABLE memory_revisions (
    memory_id TEXT NOT NULL REFERENCES memory_items(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    reason TEXT NOT NULL CHECK (reason IN ('remember', 'edit', 'forget')),
    payload TEXT CHECK (payload IS NULL OR json_valid(payload)),
    created_at TEXT NOT NULL,
    PRIMARY KEY (memory_id, revision),
    CHECK (reason != 'forget' OR payload IS NULL)
);

-- A store holding fixtures only. Its memory may go to external destinations.
CREATE TABLE store_marks (
    name TEXT PRIMARY KEY CHECK (name = 'synthetic'),
    marked_at TEXT NOT NULL
);

CREATE TABLE attempt_memory (
    attempt_id TEXT NOT NULL REFERENCES attempts(id),
    memory_id TEXT NOT NULL REFERENCES memory_items(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    PRIMARY KEY (attempt_id, memory_id)
);

CREATE VIRTUAL TABLE memory_fts USING fts5(
    original_text, canonical_text_en, aliases, tokenize = 'unicode61 remove_diacritics 2'
);
-- Deleting a row removes its terms from the index at once (with PRAGMA secure_delete, no copy stays behind).
INSERT INTO memory_fts (memory_fts, rank) VALUES ('secure-delete', 1);

CREATE TRIGGER memory_fts_on_insert AFTER INSERT ON memory_items
WHEN NEW.status = 'active'
BEGIN
    INSERT INTO memory_fts (rowid, original_text, canonical_text_en, aliases)
    VALUES (NEW.num, NEW.original_text, NEW.canonical_text_en,
            (SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases)));
END;

CREATE TRIGGER memory_fts_on_update AFTER UPDATE ON memory_items
BEGIN
    DELETE FROM memory_fts WHERE rowid = OLD.num;
    INSERT INTO memory_fts (rowid, original_text, canonical_text_en, aliases)
    SELECT NEW.num, NEW.original_text, NEW.canonical_text_en,
           (SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases))
    WHERE NEW.status = 'active';
END;

CREATE TRIGGER memory_starts_active BEFORE INSERT ON memory_items
WHEN NEW.status != 'active' OR NEW.revision != 1
BEGIN
    SELECT RAISE(ABORT, 'a memory starts active at revision 1');
END;

CREATE TRIGGER memory_source_has_memory_on BEFORE INSERT ON memory_items
WHEN NEW.source_conversation_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM conversations c WHERE c.id = NEW.source_conversation_id AND c.memory_enabled = 1
)
BEGIN
    SELECT RAISE(ABORT, 'memory is off for the source conversation');
END;

CREATE TRIGGER memory_items_kept BEFORE DELETE ON memory_items
BEGIN
    SELECT RAISE(ABORT, 'a memory is forgotten, not deleted');
END;

CREATE TRIGGER memory_forgotten_is_final BEFORE UPDATE ON memory_items
WHEN OLD.status = 'deleted'
BEGIN
    SELECT RAISE(ABORT, 'a forgotten memory cannot change');
END;

CREATE TRIGGER memory_identity_fixed BEFORE UPDATE ON memory_items
WHEN NEW.id != OLD.id OR NEW.num != OLD.num OR NEW.project IS NOT OLD.project
  OR NEW.provenance != OLD.provenance OR NEW.source_conversation_id IS NOT OLD.source_conversation_id
  OR NEW.created_at != OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'a memory keeps its identity, scope, provenance, and source');
END;

CREATE TRIGGER memory_revision_recorded_first BEFORE UPDATE ON memory_items
WHEN NEW.revision != OLD.revision + 1 OR NOT EXISTS (
    SELECT 1 FROM memory_revisions r WHERE r.memory_id = NEW.id AND r.revision = NEW.revision
)
BEGIN
    SELECT RAISE(ABORT, 'a memory change needs the next revision, recorded first');
END;

-- A revision is never edited. Forgetting redacts it, once the forget revision exists.
CREATE TRIGGER memory_revisions_only_redacted BEFORE UPDATE ON memory_revisions
WHEN NEW.payload IS NOT NULL OR NEW.memory_id != OLD.memory_id OR NEW.revision != OLD.revision
  OR NEW.reason != OLD.reason OR NEW.created_at != OLD.created_at
  OR NOT EXISTS (SELECT 1 FROM memory_revisions r WHERE r.memory_id = OLD.memory_id AND r.reason = 'forget')
BEGIN
    SELECT RAISE(ABORT, 'a memory revision is never edited; forgetting only redacts it');
END;

CREATE TRIGGER memory_revisions_kept BEFORE DELETE ON memory_revisions
BEGIN
    SELECT RAISE(ABORT, 'memory revisions are kept; forgetting redacts them');
END;

CREATE TRIGGER store_marks_new_store_only BEFORE INSERT ON store_marks
WHEN EXISTS (SELECT 1 FROM conversations) OR EXISTS (SELECT 1 FROM memory_items)
BEGIN
    SELECT RAISE(ABORT, 'only a new, empty store can be marked synthetic');
END;

CREATE TRIGGER store_marks_permanent_update BEFORE UPDATE ON store_marks
BEGIN
    SELECT RAISE(ABORT, 'a store mark is permanent');
END;

CREATE TRIGGER store_marks_permanent_delete BEFORE DELETE ON store_marks
BEGIN
    SELECT RAISE(ABORT, 'a store mark is permanent');
END;

-- Checked when an attempt is dispatched, before anything is sent.
CREATE TRIGGER attempt_memory_current BEFORE INSERT ON attempt_memory
WHEN NOT EXISTS (
    SELECT 1 FROM memory_items m WHERE m.id = NEW.memory_id AND m.status = 'active' AND m.revision = NEW.revision
)
BEGIN
    SELECT RAISE(ABORT, 'a memory was changed or forgotten after this message was packed; send it again');
END;

CREATE TRIGGER attempt_memory_in_scope BEFORE INSERT ON attempt_memory
WHEN NOT EXISTS (
    SELECT 1 FROM attempts a JOIN turns t ON t.id = a.turn_id JOIN conversations c ON c.id = t.conversation_id
    JOIN memory_items m ON m.id = NEW.memory_id
    WHERE a.id = NEW.attempt_id AND a.status = 'dispatched' AND c.memory_enabled = 1
      AND (m.project IS NULL OR m.project = c.project)
)
BEGIN
    SELECT RAISE(ABORT, 'memory is off for this conversation, or the memory is outside its scope');
END;

CREATE TRIGGER attempt_memory_destination BEFORE INSERT ON attempt_memory
WHEN EXISTS (
    SELECT 1 FROM attempts a JOIN turns t ON t.id = a.turn_id
    WHERE a.id = NEW.attempt_id AND t.destination != 'local'
) AND NOT EXISTS (SELECT 1 FROM store_marks WHERE name = 'synthetic')
BEGIN
    SELECT RAISE(ABORT, 'memory from a store that is not synthetic never goes to an external destination');
END;
"""

# T7: web search. Each conversation has a web mode; conversations stored before
# this version start Off, since nobody chose search for them (new ones start in
# Auto, set by the store). Each turn freezes its evidence allowance and records
# its routing and web outcome once, when it is admitted. Passages and snapshots
# are T8.
V6 = """
ALTER TABLE conversations ADD COLUMN web_mode TEXT NOT NULL DEFAULT 'off' CHECK (web_mode IN ('off', 'auto', 'on'));
ALTER TABLE turns ADD COLUMN evidence_limit_tokens INTEGER CHECK (evidence_limit_tokens >= 1);

CREATE TABLE turn_web (
    turn_id TEXT PRIMARY KEY REFERENCES turns(id),
    mode TEXT NOT NULL CHECK (mode IN ('off', 'auto', 'on')),
    searched INTEGER NOT NULL CHECK (searched IN (0, 1)),
    reason TEXT NOT NULL,
    query TEXT,
    provider_host TEXT,
    search_status TEXT NOT NULL CHECK (search_status IN ('not_run', 'ok', 'failed')),
    search_error TEXT,
    results INTEGER CHECK (results >= 0),
    urls_supplied INTEGER NOT NULL CHECK (urls_supplied >= 0),
    pages_read INTEGER NOT NULL CHECK (pages_read >= 0),
    passages_sent INTEGER NOT NULL CHECK (passages_sent >= 0),
    from_sources INTEGER CHECK (from_sources IN (0, 1)),  -- NULL: the turn did no web work
    no_source_reason TEXT,
    as_of_utc TEXT NOT NULL,
    timezone TEXT,
    CHECK ((searched = 1) = (query IS NOT NULL AND provider_host IS NOT NULL)),
    CHECK (searched = 1 OR (search_status = 'not_run' AND results IS NULL)),
    CHECK ((search_status = 'failed') = (search_error IS NOT NULL)),
    CHECK (mode != 'off' OR (searched = 0 AND urls_supplied = 0 AND pages_read = 0)),
    CHECK ((from_sources IS NULL) = (searched = 0 AND urls_supplied = 0)),
    CHECK (from_sources IS NULL OR (from_sources = 1) = (passages_sent > 0)),
    CHECK ((from_sources = 0) = (no_source_reason IS NOT NULL))
);

CREATE TRIGGER turn_web_recorded_once
BEFORE UPDATE ON turn_web
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is written once, when the turn is admitted');
END;

CREATE TRIGGER turn_web_kept
BEFORE DELETE ON turn_web
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is kept');
END;
"""

# T8: evidence. A snapshot is one source's extracted content (a page with every
# passage the extractor cut from it, or a provider snippet), identified by URL,
# kind, and content hash; refetching unchanged content reuses it. A turn's
# candidates are recorded with the alias each was sent under (S1, ...), in the
# transaction that admits the turn. Each completed attempt's D8 check is
# recorded with its answer. Raw HTML is never stored. Everything is written once.
V7 = """
CREATE TABLE evidence (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('page', 'snippet')),
    content_hash TEXT NOT NULL,
    title TEXT,
    published TEXT,
    modified TEXT,
    truncated INTEGER NOT NULL CHECK (truncated IN (0, 1)),
    first_fetched_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (url, kind, content_hash),
    CHECK ((kind = 'snippet') = (first_fetched_at IS NULL))
);

CREATE TABLE evidence_passages (
    id TEXT PRIMARY KEY,
    evidence_id TEXT NOT NULL REFERENCES evidence(id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    text TEXT NOT NULL,
    UNIQUE (evidence_id, ordinal)
);

CREATE TABLE turn_evidence (
    turn_id TEXT NOT NULL REFERENCES turns(id),
    rank INTEGER NOT NULL CHECK (rank >= 1),
    passage_id TEXT NOT NULL REFERENCES evidence_passages(id),
    alias TEXT CHECK (alias GLOB 'S[1-9]*'),  -- NULL: a candidate that was not sent
    fetched_at TEXT,
    stale INTEGER NOT NULL CHECK (stale IN (0, 1)),
    supplied INTEGER NOT NULL CHECK (supplied IN (0, 1)),
    PRIMARY KEY (turn_id, rank),
    UNIQUE (turn_id, alias)
);

CREATE TRIGGER turn_evidence_needs_web_work
BEFORE INSERT ON turn_evidence
WHEN NOT EXISTS (SELECT 1 FROM turn_web WHERE turn_id = NEW.turn_id AND (searched = 1 OR urls_supplied > 0))
BEGIN
    SELECT RAISE(ABORT, 'evidence belongs to a turn that searched or fetched');
END;

CREATE TABLE answer_checks (
    attempt_id TEXT PRIMARY KEY REFERENCES attempts(id),
    checked INTEGER NOT NULL CHECK (checked >= 0),
    unsupported INTEGER NOT NULL CHECK (unsupported >= 0 AND unsupported <= checked),
    uncited INTEGER NOT NULL CHECK (uncited >= 0),
    unknown_citations INTEGER NOT NULL CHECK (unknown_citations >= 0)
);

CREATE TABLE answer_flags (
    attempt_id TEXT NOT NULL REFERENCES answer_checks(attempt_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    span_start INTEGER NOT NULL CHECK (span_start >= 0),
    span_end INTEGER NOT NULL CHECK (span_end > span_start),
    kind TEXT NOT NULL CHECK (kind IN ('unsupported', 'uncited', 'unknown_citation')),
    detail TEXT NOT NULL,
    PRIMARY KEY (attempt_id, ordinal)
);

CREATE TRIGGER answer_checks_need_completed_attempt
BEFORE INSERT ON answer_checks
WHEN NOT EXISTS (SELECT 1 FROM attempts WHERE id = NEW.attempt_id AND status = 'completed')
BEGIN
    SELECT RAISE(ABORT, 'a check belongs to a completed attempt');
END;
""" + "".join(
    f"""
CREATE TRIGGER {table}_written_once BEFORE UPDATE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are written once');
END;

CREATE TRIGGER {table}_kept BEFORE DELETE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are kept');
END;
"""
    for table in ("evidence", "evidence_passages", "turn_evidence", "answer_checks", "answer_flags")
)

# T10a: maintenance. Each user-made memory change (remember, or an edit that is
# neither a job's nor an undo) is an event with an increasing number, in its
# scope ('general' or 'project:<name>'); notes active at this migration get one
# each. A scope's watermark is the last event it has finished, and only
# advances. A job claims one scope's pending range from the watermark, makes
# one call per note (each dispatch recorded first, checked against the note's
# revision and the data policy), and commits its notes' outcomes, its derived
# revisions, and the advanced watermark in one transaction. Jobs keep no note
# text: no prompt, no reply, and no provider message.
V8 = """
CREATE TABLE maintenance_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('derive_note_text')),
    scope_key TEXT NOT NULL CHECK (scope_key = 'general' OR scope_key GLOB 'project:?*'),
    after_event INTEGER NOT NULL CHECK (after_event >= 0),
    through_event INTEGER NOT NULL CHECK (through_event > after_event),
    binding_name TEXT NOT NULL,
    model_id TEXT NOT NULL,
    destination TEXT NOT NULL CHECK (destination != ''),
    -- failed: a call failed; cancelled: paused, shut down, or its process ended
    status TEXT NOT NULL CHECK (status IN ('running', 'committed', 'failed', 'cancelled')),
    owner_host TEXT NOT NULL,
    owner_pid INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error TEXT,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK ((status IN ('failed', 'cancelled')) = (error IS NOT NULL))
);

CREATE UNIQUE INDEX maintenance_jobs_one_running ON maintenance_jobs (scope_key) WHERE status = 'running';

ALTER TABLE memory_items ADD COLUMN canonical_derived INTEGER NOT NULL DEFAULT 0
    CHECK (canonical_derived IN (0, 1) AND (canonical_derived = 0 OR canonical_text_en IS NOT NULL));
ALTER TABLE memory_items ADD COLUMN aliases_derived INTEGER NOT NULL DEFAULT 0
    CHECK (aliases_derived IN (0, 1) AND (aliases_derived = 0 OR aliases IS NOT NULL));
-- job_id: the job that wrote this revision; restores: the revision an undo brought back.
ALTER TABLE memory_revisions ADD COLUMN job_id TEXT REFERENCES maintenance_jobs(id)
    CHECK (job_id IS NULL OR reason = 'edit');
ALTER TABLE memory_revisions ADD COLUMN restores INTEGER
    CHECK (restores IS NULL OR (restores >= 1 AND reason = 'edit' AND job_id IS NULL));

CREATE UNIQUE INDEX memory_revisions_one_per_job ON memory_revisions (memory_id, job_id) WHERE job_id IS NOT NULL;

DROP TRIGGER memory_revisions_only_redacted;
CREATE TRIGGER memory_revisions_only_redacted BEFORE UPDATE ON memory_revisions
WHEN NEW.payload IS NOT NULL OR NEW.memory_id != OLD.memory_id OR NEW.revision != OLD.revision
  OR NEW.reason != OLD.reason OR NEW.created_at != OLD.created_at
  OR NEW.job_id IS NOT OLD.job_id OR NEW.restores IS NOT OLD.restores
  OR NOT EXISTS (SELECT 1 FROM memory_revisions r WHERE r.memory_id = OLD.memory_id AND r.reason = 'forget')
BEGIN
    SELECT RAISE(ABORT, 'a memory revision is never edited; forgetting only redacts it');
END;

CREATE TRIGGER memory_revisions_job_running BEFORE INSERT ON memory_revisions
WHEN NEW.job_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM maintenance_jobs WHERE id = NEW.job_id AND status = 'running')
BEGIN
    SELECT RAISE(ABORT, 'a maintenance revision belongs to a running job');
END;

CREATE TABLE memory_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,  -- never reused
    memory_id TEXT NOT NULL REFERENCES memory_items(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    scope_key TEXT NOT NULL CHECK (scope_key = 'general' OR scope_key GLOB 'project:?*'),
    created_at TEXT NOT NULL,
    UNIQUE (memory_id, revision)
);

CREATE INDEX memory_events_by_scope ON memory_events (scope_key, seq);

CREATE TRIGGER memory_events_on_user_change AFTER INSERT ON memory_revisions
WHEN NEW.reason IN ('remember', 'edit') AND NEW.job_id IS NULL AND NEW.restores IS NULL
BEGIN
    INSERT INTO memory_events (memory_id, revision, scope_key, created_at)
    SELECT NEW.memory_id, NEW.revision, CASE WHEN m.project IS NULL THEN 'general' ELSE 'project:' || m.project END,
           NEW.created_at
    FROM memory_items m WHERE m.id = NEW.memory_id;
END;

INSERT INTO memory_events (memory_id, revision, scope_key, created_at)
SELECT id, revision, CASE WHEN project IS NULL THEN 'general' ELSE 'project:' || project END, updated_at
FROM memory_items WHERE status = 'active' ORDER BY updated_at, num;

CREATE TABLE maintenance_scopes (
    scope_key TEXT PRIMARY KEY CHECK (scope_key = 'general' OR scope_key GLOB 'project:?*'),
    processed_through INTEGER NOT NULL CHECK (processed_through >= 0)
);

CREATE TRIGGER maintenance_scopes_only_advance BEFORE UPDATE ON maintenance_scopes
WHEN NEW.scope_key != OLD.scope_key OR NEW.processed_through < OLD.processed_through
BEGIN
    SELECT RAISE(ABORT, 'a scope''s watermark only advances');
END;

CREATE TRIGGER maintenance_jobs_start_running BEFORE INSERT ON maintenance_jobs
WHEN NEW.status != 'running'
  OR NEW.after_event != COALESCE((SELECT processed_through FROM maintenance_scopes WHERE scope_key = NEW.scope_key), 0)
BEGIN
    SELECT RAISE(ABORT, 'a job starts running, at its scope''s watermark');
END;

CREATE TRIGGER maintenance_jobs_destination BEFORE INSERT ON maintenance_jobs
WHEN NEW.destination != 'local' AND NOT EXISTS (SELECT 1 FROM store_marks WHERE name = 'synthetic')
BEGIN
    SELECT RAISE(ABORT, 'notes from a store that is not synthetic never go to an external destination');
END;

CREATE TRIGGER maintenance_jobs_finished_are_final BEFORE UPDATE ON maintenance_jobs
WHEN OLD.status != 'running' OR NEW.id != OLD.id OR NEW.scope_key != OLD.scope_key
  OR NEW.after_event != OLD.after_event OR NEW.through_event != OLD.through_event
  OR NEW.destination != OLD.destination OR NEW.owner_pid != OLD.owner_pid
BEGIN
    SELECT RAISE(ABORT, 'a finished job is final, and a running job keeps its range');
END;

CREATE TRIGGER maintenance_jobs_commit_advances BEFORE UPDATE OF status ON maintenance_jobs
WHEN NEW.status = 'committed' AND NOT EXISTS (
    SELECT 1 FROM maintenance_scopes WHERE scope_key = NEW.scope_key AND processed_through = NEW.through_event
)
BEGIN
    SELECT RAISE(ABORT, 'a job commits with its scope''s watermark at its end');
END;

-- One row per generative dispatch, recorded before anything is sent. `revision` is the note revision it sent.
CREATE TABLE maintenance_attempts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES maintenance_jobs(id),
    memory_id TEXT NOT NULL REFERENCES memory_items(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    status TEXT NOT NULL CHECK (status IN ('dispatched', 'completed', 'failed', 'cancelled', 'abandoned')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    finish_reason TEXT,
    error_kind TEXT,
    error_message TEXT,  -- written by the harness; a provider's own message is not stored
    http_status INTEGER,
    invalid_reason TEXT,  -- a completed reply that failed validation
    admitted_input_tokens INTEGER NOT NULL CHECK (admitted_input_tokens >= 0),
    admitted_input_method TEXT NOT NULL,
    admitted_input_exactness TEXT NOT NULL CHECK (admitted_input_exactness IN ('exact', 'estimate')),
    input_tokens INTEGER,
    input_tokens_method TEXT,
    input_tokens_exactness TEXT CHECK (input_tokens_exactness IN ('exact', 'estimate')),
    output_tokens INTEGER,
    output_tokens_method TEXT,
    output_tokens_exactness TEXT CHECK (output_tokens_exactness IN ('exact', 'estimate')),
    UNIQUE (job_id, memory_id, seq),
    CHECK ((input_tokens IS NULL) = (input_tokens_exactness IS NULL)),
    CHECK ((input_tokens IS NULL) = (input_tokens_method IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_exactness IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_method IS NULL)),
    CHECK (invalid_reason IS NULL OR status = 'completed')
);

CREATE TRIGGER maintenance_attempts_need_running_job BEFORE INSERT ON maintenance_attempts
WHEN NEW.status != 'dispatched' OR NOT EXISTS (SELECT 1 FROM maintenance_jobs WHERE id = NEW.job_id AND status = 'running')
BEGIN
    SELECT RAISE(ABORT, 'a maintenance attempt is dispatched for a running job');
END;

-- Checked when an attempt is dispatched, before anything is sent.
CREATE TRIGGER maintenance_attempts_note_current BEFORE INSERT ON maintenance_attempts
WHEN NOT EXISTS (
    SELECT 1 FROM memory_items m WHERE m.id = NEW.memory_id AND m.status = 'active' AND m.revision = NEW.revision
)
BEGIN
    SELECT RAISE(ABORT, 'the note was changed or forgotten after this job read it');
END;

CREATE TRIGGER maintenance_attempts_destination BEFORE INSERT ON maintenance_attempts
WHEN EXISTS (SELECT 1 FROM maintenance_jobs j WHERE j.id = NEW.job_id AND j.destination != 'local')
 AND NOT EXISTS (SELECT 1 FROM store_marks WHERE name = 'synthetic')
BEGIN
    SELECT RAISE(ABORT, 'notes from a store that is not synthetic never go to an external destination');
END;

CREATE TRIGGER maintenance_attempts_finished_are_final BEFORE UPDATE ON maintenance_attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'a maintenance attempt already finished');
END;

-- Each note's outcome, written when its job commits. `read_revision` is the revision the job read
-- (NULL: forgotten before the job read it); `derived_revision` is the revision the job wrote.
CREATE TABLE maintenance_results (
    job_id TEXT NOT NULL REFERENCES maintenance_jobs(id),
    memory_id TEXT NOT NULL REFERENCES memory_items(id),
    read_revision INTEGER CHECK (read_revision >= 1),
    outcome TEXT NOT NULL CHECK (outcome IN
        ('derived', 'nothing_to_derive', 'changed_since', 'forgotten', 'invalid_output', 'too_long')),
    derived_revision INTEGER CHECK (derived_revision >= 2),
    detail TEXT,  -- written by the harness, never note text
    PRIMARY KEY (job_id, memory_id),
    CHECK ((outcome = 'derived') = (derived_revision IS NOT NULL))
);

CREATE TRIGGER maintenance_results_at_commit BEFORE INSERT ON maintenance_results
WHEN NOT EXISTS (SELECT 1 FROM maintenance_jobs WHERE id = NEW.job_id AND status = 'running')
BEGIN
    SELECT RAISE(ABORT, 'results are written when their running job commits');
END;

-- Present: the worker is paused, across restarts.
CREATE TABLE maintenance_state (
    name TEXT PRIMARY KEY CHECK (name = 'paused'),
    since TEXT NOT NULL
);
""" + "".join(
    f"""
CREATE TRIGGER {table}_kept BEFORE DELETE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are kept');
END;
"""
    for table in ("maintenance_jobs", "memory_events", "maintenance_scopes", "maintenance_attempts",
                  "maintenance_results")
) + "".join(
    f"""
CREATE TRIGGER {table}_written_once BEFORE UPDATE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are written once');
END;
"""
    for table in ("memory_events", "maintenance_results")
)

_SCOPE = "CHECK (scope_key = 'general' OR scope_key GLOB 'project:?*')"
_KINDS = "('note', 'preference', 'environment_fact', 'decision', 'constraint', 'terminology')"
# The scope key of conversation `c`, as T10a's memory events compute it from a note's project.
_SCOPE_OF = "CASE WHEN c.project IS NULL THEN 'general' ELSE 'project:' || c.project END"
_NOW = "strftime('%Y-%m-%dT%H:%M:%f', 'now') || '+00:00'"

# T10b: candidate memories from the user's own messages. Each user message
# records whether Remember across chats was on when it was stored (messages from
# before this version have no record and are never read). An eligible message
# (memory on then and now) is queued at most once: by a cue rule when it is
# stored, or by Suggest notes. Extraction jobs mirror T10a's (a per-scope
# watermark over the queue, one running job per scope, every dispatch recorded
# first and checked against the message's eligibility and the data policy) in
# their own tables, since T10a's name a note and its revision. Candidates keep
# their text only while pending or rejected; accepting moves it into a note
# (through the remember path), and switching memory off withdraws a
# conversation's pending candidates and erases their text. No job, attempt, or
# result row holds message or candidate text.
V9 = f"""
CREATE TABLE message_memory (
    message_id TEXT PRIMARY KEY REFERENCES messages(id),
    memory_on INTEGER NOT NULL CHECK (memory_on IN (0, 1))
);

CREATE TRIGGER message_memory_on_user_message AFTER INSERT ON messages
WHEN NEW.role = 'user'
BEGIN
    INSERT INTO message_memory (message_id, memory_on)
    SELECT NEW.id, c.memory_enabled FROM conversations c WHERE c.id = NEW.conversation_id;
END;

CREATE TABLE extraction_queue (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,  -- never reused
    message_id TEXT NOT NULL UNIQUE REFERENCES messages(id),  -- a message is read at most once
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    scope_key TEXT NOT NULL {_SCOPE},
    reason TEXT NOT NULL CHECK (reason IN ('cue', 'request')),
    cue TEXT CHECK (cue != ''),  -- the cue category that matched, never message text
    queued_at TEXT NOT NULL,
    CHECK ((reason = 'cue') = (cue IS NOT NULL))
);

CREATE INDEX extraction_queue_by_scope ON extraction_queue (scope_key, seq);

CREATE TRIGGER extraction_queue_eligible BEFORE INSERT ON extraction_queue
WHEN NOT EXISTS (
    SELECT 1 FROM messages m JOIN message_memory mm ON mm.message_id = m.id
                             JOIN conversations c ON c.id = m.conversation_id
    WHERE m.id = NEW.message_id AND m.role = 'user' AND mm.memory_on = 1 AND c.memory_enabled = 1
      AND c.id = NEW.conversation_id AND NEW.scope_key = {_SCOPE_OF}
)
BEGIN
    SELECT RAISE(ABORT, 'only a user message stored with memory on, in a conversation with memory still on, is queued');
END;

CREATE TABLE extraction_scopes (
    scope_key TEXT PRIMARY KEY {_SCOPE},
    processed_through INTEGER NOT NULL CHECK (processed_through >= 0)
);

CREATE TRIGGER extraction_scopes_only_advance BEFORE UPDATE ON extraction_scopes
WHEN NEW.scope_key != OLD.scope_key OR NEW.processed_through < OLD.processed_through
BEGIN
    SELECT RAISE(ABORT, 'a scope''s watermark only advances');
END;

-- after_event / through_event: the queue range (extraction_queue.seq), as T10a's jobs name their events.
CREATE TABLE extraction_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('extract_candidates')),
    scope_key TEXT NOT NULL {_SCOPE},
    after_event INTEGER NOT NULL CHECK (after_event >= 0),
    through_event INTEGER NOT NULL CHECK (through_event > after_event),
    binding_name TEXT NOT NULL,
    model_id TEXT NOT NULL,
    destination TEXT NOT NULL CHECK (destination != ''),
    status TEXT NOT NULL CHECK (status IN ('running', 'committed', 'failed', 'cancelled')),
    owner_host TEXT NOT NULL,
    owner_pid INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error TEXT,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK ((status IN ('failed', 'cancelled')) = (error IS NOT NULL))
);

CREATE UNIQUE INDEX extraction_jobs_one_running ON extraction_jobs (scope_key) WHERE status = 'running';

CREATE TRIGGER extraction_jobs_start_running BEFORE INSERT ON extraction_jobs
WHEN NEW.status != 'running'
  OR NEW.after_event != COALESCE((SELECT processed_through FROM extraction_scopes WHERE scope_key = NEW.scope_key), 0)
BEGIN
    SELECT RAISE(ABORT, 'a job starts running, at its scope''s watermark');
END;

CREATE TRIGGER extraction_jobs_destination BEFORE INSERT ON extraction_jobs
WHEN NEW.destination != 'local' AND NOT EXISTS (SELECT 1 FROM store_marks WHERE name = 'synthetic')
BEGIN
    SELECT RAISE(ABORT, 'messages from a store that is not synthetic never go to an external destination');
END;

CREATE TRIGGER extraction_jobs_finished_are_final BEFORE UPDATE ON extraction_jobs
WHEN OLD.status != 'running' OR NEW.id != OLD.id OR NEW.scope_key != OLD.scope_key
  OR NEW.after_event != OLD.after_event OR NEW.through_event != OLD.through_event
  OR NEW.destination != OLD.destination OR NEW.owner_pid != OLD.owner_pid
BEGIN
    SELECT RAISE(ABORT, 'a finished job is final, and a running job keeps its range');
END;

CREATE TRIGGER extraction_jobs_commit_advances BEFORE UPDATE OF status ON extraction_jobs
WHEN NEW.status = 'committed' AND NOT EXISTS (
    SELECT 1 FROM extraction_scopes WHERE scope_key = NEW.scope_key AND processed_through = NEW.through_event
)
BEGIN
    SELECT RAISE(ABORT, 'a job commits with its scope''s watermark at its end');
END;

-- One row per generative dispatch, recorded before anything is sent.
CREATE TABLE extraction_attempts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES extraction_jobs(id),
    message_id TEXT NOT NULL REFERENCES messages(id),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    status TEXT NOT NULL CHECK (status IN ('dispatched', 'completed', 'failed', 'cancelled', 'abandoned')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    finish_reason TEXT,
    error_kind TEXT,
    error_message TEXT,  -- written by the harness; a provider's own message is not stored
    http_status INTEGER,
    invalid_reason TEXT,  -- a completed reply that failed validation
    admitted_input_tokens INTEGER NOT NULL CHECK (admitted_input_tokens >= 0),
    admitted_input_method TEXT NOT NULL,
    admitted_input_exactness TEXT NOT NULL CHECK (admitted_input_exactness IN ('exact', 'estimate')),
    input_tokens INTEGER,
    input_tokens_method TEXT,
    input_tokens_exactness TEXT CHECK (input_tokens_exactness IN ('exact', 'estimate')),
    output_tokens INTEGER,
    output_tokens_method TEXT,
    output_tokens_exactness TEXT CHECK (output_tokens_exactness IN ('exact', 'estimate')),
    UNIQUE (job_id, message_id, seq),
    CHECK ((input_tokens IS NULL) = (input_tokens_exactness IS NULL)),
    CHECK ((input_tokens IS NULL) = (input_tokens_method IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_exactness IS NULL)),
    CHECK ((output_tokens IS NULL) = (output_tokens_method IS NULL)),
    CHECK (invalid_reason IS NULL OR status = 'completed')
);

CREATE TRIGGER extraction_attempts_need_running_job BEFORE INSERT ON extraction_attempts
WHEN NEW.status != 'dispatched' OR NOT EXISTS (SELECT 1 FROM extraction_jobs WHERE id = NEW.job_id AND status = 'running')
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt is dispatched for a running job');
END;

-- Checked when an attempt is dispatched, before anything is sent.
CREATE TRIGGER extraction_attempts_message_eligible BEFORE INSERT ON extraction_attempts
WHEN NOT EXISTS (
    SELECT 1 FROM messages m JOIN message_memory mm ON mm.message_id = m.id
                             JOIN conversations c ON c.id = m.conversation_id
    WHERE m.id = NEW.message_id AND m.role = 'user' AND mm.memory_on = 1 AND c.memory_enabled = 1
)
BEGIN
    SELECT RAISE(ABORT, 'the message was not stored with memory on, or memory is now off for its conversation');
END;

CREATE TRIGGER extraction_attempts_destination BEFORE INSERT ON extraction_attempts
WHEN EXISTS (SELECT 1 FROM extraction_jobs j WHERE j.id = NEW.job_id AND j.destination != 'local')
 AND NOT EXISTS (SELECT 1 FROM store_marks WHERE name = 'synthetic')
BEGIN
    SELECT RAISE(ABORT, 'messages from a store that is not synthetic never go to an external destination');
END;

CREATE TRIGGER extraction_attempts_finished_are_final BEFORE UPDATE ON extraction_attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt already finished');
END;

-- Each message's outcome, written when its job commits, with counts of what happened to the candidates
-- its reply proposed. `proposed`: the reply listed some (they may all have been dropped).
CREATE TABLE extraction_results (
    job_id TEXT NOT NULL REFERENCES extraction_jobs(id),
    message_id TEXT NOT NULL REFERENCES messages(id),
    outcome TEXT NOT NULL CHECK (outcome IN ('proposed', 'nothing_found', 'memory_off', 'invalid_output', 'too_long')),
    stored INTEGER NOT NULL CHECK (stored >= 0),
    duplicate INTEGER NOT NULL CHECK (duplicate >= 0),
    suppressed INTEGER NOT NULL CHECK (suppressed >= 0),
    ungrounded INTEGER NOT NULL CHECK (ungrounded >= 0),
    over_limit INTEGER NOT NULL CHECK (over_limit >= 0),
    detail TEXT,  -- written by the harness, never message text
    PRIMARY KEY (job_id, message_id),
    CHECK (outcome = 'proposed' OR stored + duplicate + suppressed + ungrounded + over_limit = 0)
);

CREATE TRIGGER extraction_results_at_commit BEFORE INSERT ON extraction_results
WHEN NOT EXISTS (SELECT 1 FROM extraction_jobs WHERE id = NEW.job_id AND status = 'running')
BEGIN
    SELECT RAISE(ABORT, 'results are written when their running job commits');
END;

-- norm: the text normalized for exact-duplicate and suppression checks; it goes when the text goes.
CREATE TABLE candidates (
    num INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    scope_key TEXT NOT NULL {_SCOPE},
    project TEXT CHECK (project != ''),  -- NULL: General
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    message_id TEXT NOT NULL REFERENCES messages(id),
    job_id TEXT NOT NULL REFERENCES extraction_jobs(id),
    binding_name TEXT NOT NULL,
    model_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN {_KINDS}),  -- as proposed; accepting may choose another
    text TEXT CHECK (text != ''),
    norm TEXT CHECK (norm != ''),
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected', 'withdrawn', 'erased')),
    memory_id TEXT REFERENCES memory_items(id),  -- the note an accepted candidate became
    created_at TEXT NOT NULL,
    decided_at TEXT,
    CHECK ((status IN ('pending', 'rejected')) = (text IS NOT NULL)),
    CHECK ((text IS NULL) = (norm IS NULL)),
    CHECK ((status = 'accepted') = (memory_id IS NOT NULL)),
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK (scope_key = CASE WHEN project IS NULL THEN 'general' ELSE 'project:' || project END)
);

CREATE INDEX candidates_by_norm ON candidates (scope_key, norm) WHERE norm IS NOT NULL;
CREATE INDEX candidates_by_conversation ON candidates (conversation_id, status);

CREATE TRIGGER candidates_at_commit BEFORE INSERT ON candidates
WHEN NEW.status != 'pending'
  OR NOT EXISTS (SELECT 1 FROM extraction_jobs WHERE id = NEW.job_id AND status = 'running')
  OR NOT EXISTS (
    SELECT 1 FROM messages m JOIN message_memory mm ON mm.message_id = m.id
                             JOIN conversations c ON c.id = m.conversation_id
    WHERE m.id = NEW.message_id AND m.role = 'user' AND mm.memory_on = 1 AND c.memory_enabled = 1
      AND c.id = NEW.conversation_id AND NEW.scope_key = {_SCOPE_OF}
  )
BEGIN
    SELECT RAISE(ABORT, 'a candidate starts pending, from an eligible message, when its running job commits');
END;

-- pending -> accepted | rejected | withdrawn; rejected -> erased. Nothing else changes.
CREATE TRIGGER candidates_decided BEFORE UPDATE ON candidates
WHEN NEW.id != OLD.id OR NEW.num != OLD.num OR NEW.scope_key != OLD.scope_key OR NEW.project IS NOT OLD.project
  OR NEW.conversation_id != OLD.conversation_id OR NEW.message_id != OLD.message_id OR NEW.job_id != OLD.job_id
  OR NEW.binding_name != OLD.binding_name OR NEW.model_id != OLD.model_id OR NEW.kind != OLD.kind
  OR NEW.created_at != OLD.created_at
  OR NOT ((OLD.status = 'pending' AND NEW.status IN ('accepted', 'rejected', 'withdrawn'))
          OR (OLD.status = 'rejected' AND NEW.status = 'erased'))
  OR (NEW.status = 'rejected' AND (NEW.text IS NOT OLD.text OR NEW.norm IS NOT OLD.norm))
BEGIN
    SELECT RAISE(ABORT, 'a candidate is decided once; only a rejected one may then be erased');
END;

CREATE TRIGGER candidates_accepted_note BEFORE UPDATE OF status ON candidates
WHEN NEW.status = 'accepted' AND NOT EXISTS (
    SELECT 1 FROM memory_items m
    WHERE m.id = NEW.memory_id AND m.status = 'active' AND m.source_conversation_id = NEW.conversation_id
)
BEGIN
    SELECT RAISE(ABORT, 'an accepted candidate names the note saved from its conversation');
END;

CREATE TRIGGER candidates_withdrawn_when_memory_off AFTER UPDATE OF memory_enabled ON conversations
WHEN OLD.memory_enabled = 1 AND NEW.memory_enabled = 0
BEGIN
    UPDATE candidates SET status = 'withdrawn', text = NULL, norm = NULL, decided_at = {_NOW}
    WHERE conversation_id = NEW.id AND status = 'pending';
END;
""" + "".join(
    f"""
CREATE TRIGGER {table}_kept BEFORE DELETE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are kept');
END;
"""
    for table in ("message_memory", "extraction_queue", "extraction_scopes", "extraction_jobs",
                  "extraction_attempts", "extraction_results", "candidates")
) + "".join(
    f"""
CREATE TRIGGER {table}_written_once BEFORE UPDATE ON {table}
BEGIN
    SELECT RAISE(ABORT, '{table} rows are written once');
END;
"""
    for table in ("message_memory", "extraction_queue", "extraction_results")
)

_ITEM_COLUMNS = ("num, id, kind, project, original_text, original_language, canonical_text_en, aliases, provenance, "
                 "source_conversation_id, status, revision, created_at, updated_at, deleted_at, canonical_derived, "
                 "aliases_derived")

# T12a: exemplars (D11) and feedback. An exemplar is a memory item of kind
# 'exemplar': its original_text is the answer (the user's correction, or the
# stored answer the user approved), with the request it answered, the
# applicability phrase that retrieval matches, and the answer it came from.
# Exemplars stay out of the full-text index and out of maintenance; forgetting
# one redacts its request and phrase with its answer. An approval of an answer
# carrying D8 flags is refused here too. SQLite cannot alter a CHECK, so
# memory_items is rebuilt, keeping every num (the full-text rowid) and
# recreating its triggers; `migrate` runs this with foreign keys off and the
# legacy rename, as SQLite's own procedure for schema changes does, and checks
# the foreign keys before committing. A feedback row names the answer, its
# turn, attempt, conversation, binding and model, and the memory item saved
# from it: references only, never text, so forgetting the item reaches every
# copy. Each turn freezes its exemplar allowance.
V10 = f"""
CREATE TABLE memory_items_v10 (
    num INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('note', 'preference', 'environment_fact', 'decision', 'constraint', 'terminology', 'exemplar')),
    project TEXT CHECK (project != ''),
    original_text TEXT CHECK (original_text != ''),  -- an exemplar's answer
    original_language TEXT CHECK (original_language != ''),
    canonical_text_en TEXT CHECK (canonical_text_en != ''),
    aliases TEXT CHECK (aliases IS NULL OR (json_valid(aliases) AND json_type(aliases) = 'array')),
    provenance TEXT NOT NULL CHECK (provenance IN ('explicit_user_statement', 'explicit_user_approval')),
    source_conversation_id TEXT REFERENCES conversations(id),
    status TEXT NOT NULL CHECK (status IN ('active', 'deleted')),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    canonical_derived INTEGER NOT NULL DEFAULT 0
        CHECK (canonical_derived IN (0, 1) AND (canonical_derived = 0 OR canonical_text_en IS NOT NULL)),
    aliases_derived INTEGER NOT NULL DEFAULT 0
        CHECK (aliases_derived IN (0, 1) AND (aliases_derived = 0 OR aliases IS NOT NULL)),
    request_text TEXT CHECK (request_text != ''),
    applicability TEXT CHECK (applicability != ''),
    source_message_id TEXT REFERENCES messages(id),  -- the answer corrected or approved; kept after forgetting
    outcome TEXT CHECK (outcome IN ('corrected', 'approved')),
    CHECK ((status = 'deleted') = (deleted_at IS NOT NULL)),
    CHECK ((status = 'active') = (original_text IS NOT NULL)),
    CHECK (status = 'active' OR (original_language IS NULL AND canonical_text_en IS NULL AND aliases IS NULL)),
    CHECK ((kind = 'exemplar') = (outcome IS NOT NULL)),
    CHECK ((kind = 'exemplar') = (source_message_id IS NOT NULL)),
    CHECK (kind != 'exemplar' OR source_conversation_id IS NOT NULL),
    CHECK ((status = 'active' AND kind = 'exemplar') = (request_text IS NOT NULL)),
    CHECK ((status = 'active' AND kind = 'exemplar') = (applicability IS NOT NULL)),
    CHECK (kind != 'exemplar' OR (original_language IS NULL AND canonical_text_en IS NULL AND aliases IS NULL)),
    CHECK ((provenance = 'explicit_user_approval') = (outcome IS 'approved'))
);

INSERT INTO memory_items_v10 ({_ITEM_COLUMNS}) SELECT {_ITEM_COLUMNS} FROM memory_items;
DROP TABLE memory_items;
ALTER TABLE memory_items_v10 RENAME TO memory_items;

CREATE UNIQUE INDEX memory_one_approval ON memory_items (source_message_id)
    WHERE outcome = 'approved' AND status = 'active';

-- Exemplars stay out of the full-text index; note retrieval never sees them.
CREATE TRIGGER memory_fts_on_insert AFTER INSERT ON memory_items
WHEN NEW.status = 'active' AND NEW.kind != 'exemplar'
BEGIN
    INSERT INTO memory_fts (rowid, original_text, canonical_text_en, aliases)
    VALUES (NEW.num, NEW.original_text, NEW.canonical_text_en,
            (SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases)));
END;

CREATE TRIGGER memory_fts_on_update AFTER UPDATE ON memory_items
BEGIN
    DELETE FROM memory_fts WHERE rowid = OLD.num;
    INSERT INTO memory_fts (rowid, original_text, canonical_text_en, aliases)
    SELECT NEW.num, NEW.original_text, NEW.canonical_text_en,
           (SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases))
    WHERE NEW.status = 'active' AND NEW.kind != 'exemplar';
END;

CREATE TRIGGER memory_starts_active BEFORE INSERT ON memory_items
WHEN NEW.status != 'active' OR NEW.revision != 1
BEGIN
    SELECT RAISE(ABORT, 'a memory starts active at revision 1');
END;

CREATE TRIGGER memory_source_has_memory_on BEFORE INSERT ON memory_items
WHEN NEW.source_conversation_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM conversations c WHERE c.id = NEW.source_conversation_id AND c.memory_enabled = 1
)
BEGIN
    SELECT RAISE(ABORT, 'memory is off for the source conversation');
END;

CREATE TRIGGER memory_exemplar_source BEFORE INSERT ON memory_items
WHEN NEW.kind = 'exemplar' AND NOT EXISTS (
    SELECT 1 FROM messages a JOIN turns t ON t.id = a.turn_id
    WHERE a.id = NEW.source_message_id AND a.role = 'assistant' AND a.conversation_id = NEW.source_conversation_id
      AND t.answer_message_id = a.id
)
BEGIN
    SELECT RAISE(ABORT, 'an exemplar comes from its turn''s stored answer, in its source conversation');
END;

-- D11: marking good is refused for an answer carrying D8 flags.
CREATE TRIGGER memory_approval_unflagged BEFORE INSERT ON memory_items
WHEN NEW.outcome = 'approved' AND EXISTS (
    SELECT 1 FROM messages a JOIN answer_flags f ON f.attempt_id = a.attempt_id WHERE a.id = NEW.source_message_id
)
BEGIN
    SELECT RAISE(ABORT, 'an answer carrying D8 flags cannot be marked good');
END;

CREATE TRIGGER memory_items_kept BEFORE DELETE ON memory_items
BEGIN
    SELECT RAISE(ABORT, 'a memory is forgotten, not deleted');
END;

CREATE TRIGGER memory_forgotten_is_final BEFORE UPDATE ON memory_items
WHEN OLD.status = 'deleted'
BEGIN
    SELECT RAISE(ABORT, 'a forgotten memory cannot change');
END;

CREATE TRIGGER memory_identity_fixed BEFORE UPDATE ON memory_items
WHEN NEW.id != OLD.id OR NEW.num != OLD.num OR NEW.project IS NOT OLD.project
  OR NEW.provenance != OLD.provenance OR NEW.source_conversation_id IS NOT OLD.source_conversation_id
  OR NEW.created_at != OLD.created_at
  OR (NEW.kind = 'exemplar') != (OLD.kind = 'exemplar') OR NEW.outcome IS NOT OLD.outcome
  OR NEW.source_message_id IS NOT OLD.source_message_id
BEGIN
    SELECT RAISE(ABORT, 'a memory keeps its identity, scope, provenance, and source, and a note never becomes an exemplar');
END;

CREATE TRIGGER memory_approved_answer_fixed BEFORE UPDATE ON memory_items
WHEN OLD.outcome = 'approved' AND NEW.status = 'active' AND NEW.original_text IS NOT OLD.original_text
BEGIN
    SELECT RAISE(ABORT, 'an approved answer is kept as approved; correct the answer instead');
END;

CREATE TRIGGER memory_revision_recorded_first BEFORE UPDATE ON memory_items
WHEN NEW.revision != OLD.revision + 1 OR NOT EXISTS (
    SELECT 1 FROM memory_revisions r WHERE r.memory_id = NEW.id AND r.revision = NEW.revision
)
BEGIN
    SELECT RAISE(ABORT, 'a memory change needs the next revision, recorded first');
END;

-- Maintenance derives notes only: an exemplar's change makes no event.
DROP TRIGGER memory_events_on_user_change;
CREATE TRIGGER memory_events_on_user_change AFTER INSERT ON memory_revisions
WHEN NEW.reason IN ('remember', 'edit') AND NEW.job_id IS NULL AND NEW.restores IS NULL
BEGIN
    INSERT INTO memory_events (memory_id, revision, scope_key, created_at)
    SELECT NEW.memory_id, NEW.revision, CASE WHEN m.project IS NULL THEN 'general' ELSE 'project:' || m.project END,
           NEW.created_at
    FROM memory_items m WHERE m.id = NEW.memory_id AND m.kind != 'exemplar';
END;

ALTER TABLE turns ADD COLUMN exemplar_limit_tokens INTEGER
    CHECK (exemplar_limit_tokens IS NULL
           OR (memory_limit_tokens IS NOT NULL AND exemplar_limit_tokens BETWEEN 1 AND memory_limit_tokens));

CREATE TABLE feedback (
    id TEXT PRIMARY KEY,
    feedback_type TEXT NOT NULL CHECK (feedback_type IN ('correction', 'approval')),
    saved_as TEXT NOT NULL CHECK (saved_as IN ('note', 'exemplar')),
    memory_id TEXT NOT NULL UNIQUE REFERENCES memory_items(id),
    message_id TEXT NOT NULL REFERENCES messages(id),
    turn_id TEXT NOT NULL REFERENCES turns(id),
    attempt_id TEXT NOT NULL REFERENCES attempts(id),
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    binding_name TEXT NOT NULL,
    model_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (feedback_type = 'correction' OR saved_as = 'exemplar')
);

CREATE INDEX feedback_by_message ON feedback (message_id);

CREATE TRIGGER feedback_names_its_answer BEFORE INSERT ON feedback
WHEN NOT EXISTS (
    SELECT 1 FROM messages a JOIN turns t ON t.id = a.turn_id JOIN conversations c ON c.id = a.conversation_id
                             JOIN memory_items m ON m.id = NEW.memory_id
    WHERE a.id = NEW.message_id AND a.role = 'assistant' AND t.answer_message_id = a.id
      AND a.turn_id = NEW.turn_id AND a.attempt_id = NEW.attempt_id AND a.conversation_id = NEW.conversation_id
      AND t.binding_name = NEW.binding_name AND t.model_id = NEW.model_id AND c.memory_enabled = 1
      AND m.status = 'active' AND m.revision = 1 AND m.source_conversation_id = NEW.conversation_id
      AND (m.kind = 'exemplar') = (NEW.saved_as = 'exemplar')
      AND (NEW.saved_as = 'note' OR (m.source_message_id = NEW.message_id
           AND m.outcome = CASE NEW.feedback_type WHEN 'approval' THEN 'approved' ELSE 'corrected' END))
)
BEGIN
    SELECT RAISE(ABORT, 'feedback names a stored answer and the memory just saved from it, with memory on');
END;

CREATE TRIGGER feedback_written_once BEFORE UPDATE ON feedback
BEGIN
    SELECT RAISE(ABORT, 'feedback rows are written once');
END;

CREATE TRIGGER feedback_kept BEFORE DELETE ON feedback
BEGIN
    SELECT RAISE(ABORT, 'feedback rows are kept');
END;
"""

# T13a: the model a detecting llama-server binding served. Turns and attempts name its file, build, and chat
# template (NULL for earlier rows, and for bindings that name their model in config). Verify counting stores
# each run's outcome and its probes' numbers; no prompt text is stored, since the probes are fixed.
_IDENTITY_COLUMNS = "".join(
    f"""ALTER TABLE {table} ADD COLUMN model_file TEXT CHECK (model_file != '');
ALTER TABLE {table} ADD COLUMN model_build TEXT;
ALTER TABLE {table} ADD COLUMN model_template_sha256 TEXT;
""" for table in ("turns", "attempts", "maintenance_attempts", "extraction_attempts"))

V11 = _IDENTITY_COLUMNS + """
CREATE TABLE count_verifications (
    id TEXT PRIMARY KEY,
    binding_name TEXT NOT NULL,
    -- the identity it was run on (ModelIdentity.key); file_size and file_mtime are NULL when the file was not
    -- readable on this machine
    model_path TEXT NOT NULL CHECK (model_path != ''),
    model_file TEXT NOT NULL CHECK (model_file != ''),
    file_size INTEGER CHECK (file_size >= 0),
    file_mtime TEXT,
    build TEXT,
    template_sha256 TEXT,
    -- exact: every probe's native count equalled prompt_n + cache_n; mismatch: one did not;
    -- contradicted: it was exact, and a later report during use contradicted an exact count
    outcome TEXT NOT NULL CHECK (outcome IN ('exact', 'mismatch', 'contradicted')),
    dispatches INTEGER NOT NULL CHECK (dispatches >= 1),
    verified_at TEXT NOT NULL,
    contradicted_at TEXT,
    contradicted_turn_id TEXT,  -- the request's turn: an answer's turn id, or a maintenance call's job:subject
    contradicted_attempt_id TEXT,
    CHECK ((outcome = 'contradicted') = (contradicted_at IS NOT NULL)),
    CHECK ((contradicted_at IS NULL) = (contradicted_turn_id IS NULL)),
    CHECK ((contradicted_at IS NULL) = (contradicted_attempt_id IS NULL))
);

CREATE INDEX count_verifications_by_model ON count_verifications (model_path, verified_at);

CREATE TABLE count_verification_probes (
    verification_id TEXT NOT NULL REFERENCES count_verifications(id),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    native_tokens INTEGER NOT NULL CHECK (native_tokens >= 0),  -- /apply-template + /tokenize
    prompt_n INTEGER NOT NULL CHECK (prompt_n >= 0),  -- as the stream's timings reported them
    cache_n INTEGER NOT NULL CHECK (cache_n >= 0),
    PRIMARY KEY (verification_id, seq)
);

CREATE TRIGGER count_verifications_start_compared BEFORE INSERT ON count_verifications
WHEN NEW.outcome = 'contradicted'
BEGIN
    SELECT RAISE(ABORT, 'a verification is recorded as exact or mismatch; only use can contradict it');
END;

CREATE TRIGGER count_verifications_only_contradicted BEFORE UPDATE ON count_verifications
WHEN OLD.outcome != 'exact' OR NEW.outcome != 'contradicted'
  OR NEW.id != OLD.id OR NEW.binding_name != OLD.binding_name OR NEW.model_path != OLD.model_path
  OR NEW.model_file != OLD.model_file OR NEW.file_size IS NOT OLD.file_size OR NEW.file_mtime IS NOT OLD.file_mtime
  OR NEW.build IS NOT OLD.build OR NEW.template_sha256 IS NOT OLD.template_sha256
  OR NEW.dispatches != OLD.dispatches OR NEW.verified_at != OLD.verified_at
BEGIN
    SELECT RAISE(ABORT, 'a verification record changes only from exact to contradicted');
END;

CREATE TRIGGER count_verifications_kept BEFORE DELETE ON count_verifications
BEGIN
    SELECT RAISE(ABORT, 'verification records are kept');
END;

CREATE TRIGGER count_verification_probes_fixed BEFORE UPDATE ON count_verification_probes
BEGIN
    SELECT RAISE(ABORT, 'verification probes are written once');
END;

CREATE TRIGGER count_verification_probes_kept BEFORE DELETE ON count_verification_probes
BEGIN
    SELECT RAISE(ABORT, 'verification probes are kept');
END;
"""

# T13a, after its live check: the notices a turn carried, such as a change of loaded model, so they outlive the
# stream. Each names the attempt it came before (1 for a new turn).
V12 = """
CREATE TABLE turn_notices (
    turn_id TEXT NOT NULL REFERENCES turns(id),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    text TEXT NOT NULL CHECK (text != ''),
    noticed_at TEXT NOT NULL,
    PRIMARY KEY (turn_id, attempt, seq)
);

CREATE TRIGGER turn_notices_fixed BEFORE UPDATE ON turn_notices
BEGIN
    SELECT RAISE(ABORT, 'turn notices are written once');
END;

CREATE TRIGGER turn_notices_kept BEFORE DELETE ON turn_notices
BEGIN
    SELECT RAISE(ABORT, 'turn notices are kept');
END;
"""

# Feedback must name the answering attempt, including a retry on a different detected model.
# Old attempts did not store their readable name. Keep that unknown; readers use the recorded
# file when available, otherwise the pinned turn's model. Do not guess a lost alias.
V13 = """
ALTER TABLE attempts ADD COLUMN model_id TEXT CHECK (model_id IS NULL OR model_id != '');

CREATE TRIGGER attempt_model_fixed BEFORE UPDATE OF model_id ON attempts
WHEN NEW.model_id IS NOT OLD.model_id
BEGIN
    SELECT RAISE(ABORT, 'an attempt model is recorded at dispatch and cannot change');
END;

DROP TRIGGER feedback_written_once;
UPDATE feedback SET model_id = (SELECT a.model_file FROM attempts a WHERE a.id = feedback.attempt_id)
WHERE EXISTS (
    SELECT 1 FROM attempts a JOIN turns t ON t.id = a.turn_id
    WHERE a.id = feedback.attempt_id AND a.model_file IS NOT NULL AND a.model_file IS NOT t.model_file
);
CREATE TRIGGER feedback_written_once BEFORE UPDATE ON feedback
BEGIN
    SELECT RAISE(ABORT, 'feedback rows are written once');
END;

DROP TRIGGER feedback_names_its_answer;
CREATE TRIGGER feedback_names_its_answer BEFORE INSERT ON feedback
WHEN NOT EXISTS (
    SELECT 1 FROM messages a JOIN turns t ON t.id = a.turn_id JOIN conversations c ON c.id = a.conversation_id
                             JOIN attempts p ON p.id = a.attempt_id AND p.turn_id = t.id
                             JOIN memory_items m ON m.id = NEW.memory_id
    WHERE a.id = NEW.message_id AND a.role = 'assistant' AND t.answer_message_id = a.id
      AND a.turn_id = NEW.turn_id AND a.attempt_id = NEW.attempt_id AND a.conversation_id = NEW.conversation_id
      AND t.binding_name = NEW.binding_name AND COALESCE(p.model_id, p.model_file, t.model_id) = NEW.model_id
      AND c.memory_enabled = 1
      AND m.status = 'active' AND m.revision = 1 AND m.source_conversation_id = NEW.conversation_id
      AND (m.kind = 'exemplar') = (NEW.saved_as = 'exemplar')
      AND (NEW.saved_as = 'note' OR (m.source_message_id = NEW.message_id
           AND m.outcome = CASE NEW.feedback_type WHEN 'approval' THEN 'approved' ELSE 'corrected' END))
)
BEGIN
    SELECT RAISE(ABORT, 'feedback names a stored answer and the memory just saved from it, with memory on');
END;
"""

# v14 (T16, D27): archive and delete conversations. Delete keeps every row and clears the text a conversation
# produced, as Forget does for a memory. Columns that held text NOT NULL become nullable (table rebuilds), and
# each written-once rule gains one exception: these columns may become NULL, only once the conversation is
# deleted (web snapshots: once no conversation that is not deleted uses them). The written-once triggers name
# their fixed columns (UPDATE OF ...); tests/test_conversation_delete.py checks each list against its table,
# so a column added later must be added to its list.
_DELETED_CONVERSATION = "EXISTS (SELECT 1 FROM conversations c WHERE c.id = {} AND c.deleted_at IS NOT NULL)"
_DELETED_TURN = ("EXISTS (SELECT 1 FROM turns t JOIN conversations c ON c.id = t.conversation_id "
                 "WHERE t.id = {} AND c.deleted_at IS NOT NULL)")
_DELETED_ATTEMPT = ("EXISTS (SELECT 1 FROM attempts a JOIN turns t ON t.id = a.turn_id "
                    "JOIN conversations c ON c.id = t.conversation_id WHERE a.id = {} AND c.deleted_at IS NOT NULL)")
_DELETED_MESSAGE = ("EXISTS (SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id "
                    "WHERE m.id = {} AND c.deleted_at IS NOT NULL)")
_UNUSED_SNAPSHOT = ("NOT EXISTS (SELECT 1 FROM evidence_passages p JOIN turn_evidence te ON te.passage_id = p.id "
                    "JOIN turns t ON t.id = te.turn_id JOIN conversations c ON c.id = t.conversation_id "
                    "WHERE p.evidence_id = {} AND c.deleted_at IS NULL)")

V14 = f"""
ALTER TABLE conversations ADD COLUMN archived_at TEXT;
ALTER TABLE conversations ADD COLUMN deleted_at TEXT;

CREATE TRIGGER conversations_deleted_is_final BEFORE UPDATE ON conversations
WHEN OLD.deleted_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'a deleted conversation does not change');
END;

CREATE TRIGGER conversations_delete_clears BEFORE UPDATE OF deleted_at ON conversations
WHEN NEW.deleted_at IS NOT NULL AND (NEW.title IS NOT NULL OR NEW.system_prompt IS NOT NULL
                                     OR NEW.memory_enabled != 0 OR NEW.archived_at IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'deleting a conversation clears its title and system prompt and turns its memory off');
END;

CREATE TRIGGER turns_not_in_deleted BEFORE INSERT ON turns
WHEN {_DELETED_CONVERSATION.format("NEW.conversation_id")}
BEGIN
    SELECT RAISE(ABORT, 'the conversation was deleted');
END;

-- Rows are kept (D27): these four tables had no rule of their own; their rows were kept only by the code.
CREATE TRIGGER conversations_kept BEFORE DELETE ON conversations
BEGIN
    SELECT RAISE(ABORT, 'conversations are kept; deleting one clears its text');
END;

CREATE TRIGGER turns_kept BEFORE DELETE ON turns
BEGIN
    SELECT RAISE(ABORT, 'turns are kept');
END;

CREATE TRIGGER attempts_kept BEFORE DELETE ON attempts
BEGIN
    SELECT RAISE(ABORT, 'attempts are kept');
END;

CREATE TRIGGER conversation_grants_not_in_deleted BEFORE INSERT ON conversation_grants
WHEN {_DELETED_CONVERSATION.format("NEW.conversation_id")}
BEGIN
    SELECT RAISE(ABORT, 'the conversation was deleted');
END;

-- messages: content becomes nullable.
CREATE TABLE messages_v14 (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    turn_id TEXT NOT NULL REFERENCES turns(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT,  -- NULL only once its conversation is deleted
    attempt_id TEXT REFERENCES attempts(id),
    created_at TEXT NOT NULL,
    CHECK ((role = 'assistant') = (attempt_id IS NOT NULL))
);
INSERT INTO messages_v14 (id, conversation_id, turn_id, role, content, attempt_id, created_at)
    SELECT id, conversation_id, turn_id, role, content, attempt_id, created_at FROM messages;
DROP TABLE messages;
ALTER TABLE messages_v14 RENAME TO messages;
CREATE INDEX messages_by_turn ON messages (turn_id);

CREATE TRIGGER assistant_messages_need_completed_attempt
BEFORE INSERT ON messages
WHEN NEW.role = 'assistant' AND NOT EXISTS (
    SELECT 1 FROM attempts a WHERE a.id = NEW.attempt_id AND a.turn_id = NEW.turn_id AND a.status = 'completed'
)
BEGIN
    SELECT RAISE(ABORT, 'assistant message without a completed attempt of this turn');
END;

CREATE TRIGGER message_memory_on_user_message AFTER INSERT ON messages
WHEN NEW.role = 'user'
BEGIN
    INSERT INTO message_memory (message_id, memory_on)
    SELECT NEW.id, c.memory_enabled FROM conversations c WHERE c.id = NEW.conversation_id;
END;

CREATE TRIGGER messages_kept BEFORE DELETE ON messages
BEGIN
    SELECT RAISE(ABORT, 'messages are kept; deleting their conversation clears them');
END;

CREATE TRIGGER messages_written_with_text BEFORE INSERT ON messages
WHEN NEW.content IS NULL OR {_DELETED_CONVERSATION.format("NEW.conversation_id")}
BEGIN
    SELECT RAISE(ABORT, 'a message is stored with its text, in a conversation that is not deleted');
END;

CREATE TRIGGER messages_fixed BEFORE UPDATE OF id, conversation_id, turn_id, role, attempt_id, created_at ON messages
BEGIN
    SELECT RAISE(ABORT, 'a message is never edited');
END;

CREATE TRIGGER messages_cleared_on_delete BEFORE UPDATE OF content ON messages
WHEN NOT (NEW.content IS NULL AND {_DELETED_CONVERSATION.format("OLD.conversation_id")})
BEGIN
    SELECT RAISE(ABORT, 'a message is never edited; deleting its conversation clears it');
END;

-- turn_web: reason becomes nullable; a cleared record (reason NULL) has no query, error, or reason.
CREATE TABLE turn_web_v14 (
    turn_id TEXT PRIMARY KEY REFERENCES turns(id),
    mode TEXT NOT NULL CHECK (mode IN ('off', 'auto', 'on')),
    searched INTEGER NOT NULL CHECK (searched IN (0, 1)),
    reason TEXT,  -- NULL only once its conversation is deleted
    query TEXT,
    provider_host TEXT,
    search_status TEXT NOT NULL CHECK (search_status IN ('not_run', 'ok', 'failed')),
    search_error TEXT,
    results INTEGER CHECK (results >= 0),
    urls_supplied INTEGER NOT NULL CHECK (urls_supplied >= 0),
    pages_read INTEGER NOT NULL CHECK (pages_read >= 0),
    passages_sent INTEGER NOT NULL CHECK (passages_sent >= 0),
    from_sources INTEGER CHECK (from_sources IN (0, 1)),  -- NULL: the turn did no web work
    no_source_reason TEXT,
    as_of_utc TEXT NOT NULL,
    timezone TEXT,
    CHECK (reason IS NULL OR (searched = 1) = (query IS NOT NULL AND provider_host IS NOT NULL)),
    CHECK (searched = 1 OR (search_status = 'not_run' AND results IS NULL)),
    CHECK (reason IS NULL OR (search_status = 'failed') = (search_error IS NOT NULL)),
    CHECK (mode != 'off' OR (searched = 0 AND urls_supplied = 0 AND pages_read = 0)),
    CHECK ((from_sources IS NULL) = (searched = 0 AND urls_supplied = 0)),
    CHECK (from_sources IS NULL OR (from_sources = 1) = (passages_sent > 0)),
    CHECK (reason IS NULL OR (from_sources = 0) = (no_source_reason IS NOT NULL)),
    CHECK (reason IS NOT NULL OR (query IS NULL AND search_error IS NULL AND no_source_reason IS NULL))
);
INSERT INTO turn_web_v14 SELECT turn_id, mode, searched, reason, query, provider_host, search_status, search_error,
    results, urls_supplied, pages_read, passages_sent, from_sources, no_source_reason, as_of_utc, timezone
    FROM turn_web;
DROP TABLE turn_web;
ALTER TABLE turn_web_v14 RENAME TO turn_web;

CREATE TRIGGER turn_web_written_with_reason BEFORE INSERT ON turn_web
WHEN NEW.reason IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is written with its reason');
END;

CREATE TRIGGER turn_web_recorded_once
BEFORE UPDATE OF turn_id, mode, searched, provider_host, search_status, results, urls_supplied, pages_read,
                 passages_sent, from_sources, as_of_utc, timezone ON turn_web
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is written once, when the turn is admitted');
END;

CREATE TRIGGER turn_web_cleared_on_delete BEFORE UPDATE OF reason, query, search_error, no_source_reason ON turn_web
WHEN NOT (NEW.reason IS NULL AND NEW.query IS NULL AND NEW.search_error IS NULL AND NEW.no_source_reason IS NULL
          AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is written once; deleting its conversation clears its text');
END;

CREATE TRIGGER turn_web_kept BEFORE DELETE ON turn_web
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is kept');
END;

-- turn_notices: text becomes nullable.
CREATE TABLE turn_notices_v14 (
    turn_id TEXT NOT NULL REFERENCES turns(id),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    text TEXT CHECK (text != ''),  -- NULL only once its conversation is deleted
    noticed_at TEXT NOT NULL,
    PRIMARY KEY (turn_id, attempt, seq)
);
INSERT INTO turn_notices_v14 SELECT turn_id, attempt, seq, text, noticed_at FROM turn_notices;
DROP TABLE turn_notices;
ALTER TABLE turn_notices_v14 RENAME TO turn_notices;

CREATE TRIGGER turn_notices_written_with_text BEFORE INSERT ON turn_notices
WHEN NEW.text IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a turn notice is written with its text');
END;

CREATE TRIGGER turn_notices_fixed BEFORE UPDATE OF turn_id, attempt, seq, noticed_at ON turn_notices
BEGIN
    SELECT RAISE(ABORT, 'turn notices are written once');
END;

CREATE TRIGGER turn_notices_cleared_on_delete BEFORE UPDATE OF text ON turn_notices
WHEN NOT (NEW.text IS NULL AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'turn notices are written once; deleting their conversation clears them');
END;

CREATE TRIGGER turn_notices_kept BEFORE DELETE ON turn_notices
BEGIN
    SELECT RAISE(ABORT, 'turn notices are kept');
END;

-- answer_flags: detail (which can quote the answer's numbers) becomes nullable.
CREATE TABLE answer_flags_v14 (
    attempt_id TEXT NOT NULL REFERENCES answer_checks(attempt_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    span_start INTEGER NOT NULL CHECK (span_start >= 0),
    span_end INTEGER NOT NULL CHECK (span_end > span_start),
    kind TEXT NOT NULL CHECK (kind IN ('unsupported', 'uncited', 'unknown_citation')),
    detail TEXT,  -- NULL only once its conversation is deleted
    PRIMARY KEY (attempt_id, ordinal)
);
INSERT INTO answer_flags_v14 SELECT attempt_id, ordinal, span_start, span_end, kind, detail FROM answer_flags;
DROP TABLE answer_flags;
ALTER TABLE answer_flags_v14 RENAME TO answer_flags;

CREATE TRIGGER answer_flags_written_with_detail BEFORE INSERT ON answer_flags
WHEN NEW.detail IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a flag is written with its detail');
END;

CREATE TRIGGER answer_flags_written_once BEFORE UPDATE OF attempt_id, ordinal, span_start, span_end, kind ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once');
END;

CREATE TRIGGER answer_flags_cleared_on_delete BEFORE UPDATE OF detail ON answer_flags
WHEN NOT (NEW.detail IS NULL AND {_DELETED_ATTEMPT.format("OLD.attempt_id")})
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once; deleting their conversation clears their detail');
END;

CREATE TRIGGER answer_flags_kept BEFORE DELETE ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are kept');
END;

-- evidence: url becomes nullable. A cleared snapshot has no url or title, so a later fetch of the same page
-- stores a new one.
CREATE TABLE evidence_v14 (
    id TEXT PRIMARY KEY,
    url TEXT,  -- NULL only once no conversation that is not deleted uses the snapshot
    kind TEXT NOT NULL CHECK (kind IN ('page', 'snippet')),
    content_hash TEXT NOT NULL,
    title TEXT,
    published TEXT,
    modified TEXT,
    truncated INTEGER NOT NULL CHECK (truncated IN (0, 1)),
    first_fetched_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (url, kind, content_hash),
    CHECK ((kind = 'snippet') = (first_fetched_at IS NULL))
);
INSERT INTO evidence_v14 SELECT id, url, kind, content_hash, title, published, modified, truncated, first_fetched_at,
    created_at FROM evidence;
DROP TABLE evidence;
ALTER TABLE evidence_v14 RENAME TO evidence;

CREATE TRIGGER evidence_written_with_url BEFORE INSERT ON evidence
WHEN NEW.url IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a snapshot is written with its url');
END;

CREATE TRIGGER evidence_written_once
BEFORE UPDATE OF id, kind, content_hash, published, modified, truncated, first_fetched_at, created_at ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once');
END;

CREATE TRIGGER evidence_cleared_when_unused BEFORE UPDATE OF url, title ON evidence
WHEN NOT (NEW.url IS NULL AND NEW.title IS NULL AND {_UNUSED_SNAPSHOT.format("OLD.id")})
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once; a snapshot is cleared only when no kept conversation uses it');
END;

CREATE TRIGGER evidence_kept BEFORE DELETE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are kept');
END;

-- evidence_passages: text becomes nullable.
CREATE TABLE evidence_passages_v14 (
    id TEXT PRIMARY KEY,
    evidence_id TEXT NOT NULL REFERENCES evidence(id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    text TEXT,  -- NULL only once no conversation that is not deleted uses its snapshot
    UNIQUE (evidence_id, ordinal)
);
INSERT INTO evidence_passages_v14 SELECT id, evidence_id, ordinal, text FROM evidence_passages;
DROP TABLE evidence_passages;
ALTER TABLE evidence_passages_v14 RENAME TO evidence_passages;

CREATE TRIGGER evidence_passages_written_with_text BEFORE INSERT ON evidence_passages
WHEN NEW.text IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a passage is written with its text');
END;

CREATE TRIGGER evidence_passages_written_once BEFORE UPDATE OF id, evidence_id, ordinal ON evidence_passages
BEGIN
    SELECT RAISE(ABORT, 'evidence_passages rows are written once');
END;

CREATE TRIGGER evidence_passages_cleared_when_unused BEFORE UPDATE OF text ON evidence_passages
WHEN NOT (NEW.text IS NULL AND {_UNUSED_SNAPSHOT.format("OLD.evidence_id")})
BEGIN
    SELECT RAISE(ABORT, 'evidence_passages rows are written once; a passage is cleared only when no kept conversation uses its snapshot');
END;

CREATE TRIGGER evidence_passages_kept BEFORE DELETE ON evidence_passages
BEGIN
    SELECT RAISE(ABORT, 'evidence_passages rows are kept');
END;

-- attempts and extraction attempts: a finished one may change only by clearing its error message, once its
-- conversation is deleted (a provider's error can quote the request).
DROP TRIGGER attempts_finished_are_final;
CREATE TRIGGER attempts_finished_are_final
BEFORE UPDATE OF id, turn_id, seq, status, started_at, finished_at, finish_reason, error_kind, http_status,
                 interrupted, delivered_chars, client_closed, remote_stopped, response_id, reported_model,
                 owner_host, owner_pid, input_tokens, input_tokens_method, input_tokens_exactness, output_tokens,
                 output_tokens_method, output_tokens_exactness, admitted_input_tokens, admitted_input_method,
                 admitted_input_exactness, context_exchanges, context_left_out, server_prompt_tokens,
                 server_cached_tokens, server_generated_tokens, model_file, model_build, model_template_sha256,
                 model_id ON attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished');
END;

CREATE TRIGGER attempts_error_cleared_on_delete BEFORE UPDATE OF error_message ON attempts
WHEN OLD.status != 'dispatched' AND NOT (NEW.error_message IS NULL AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished; deleting its conversation clears its error message');
END;

DROP TRIGGER extraction_attempts_finished_are_final;
CREATE TRIGGER extraction_attempts_finished_are_final
BEFORE UPDATE OF id, job_id, message_id, seq, status, started_at, finished_at, finish_reason, error_kind,
                 http_status, invalid_reason, admitted_input_tokens, admitted_input_method, admitted_input_exactness,
                 input_tokens, input_tokens_method, input_tokens_exactness, output_tokens, output_tokens_method,
                 output_tokens_exactness, model_file, model_build, model_template_sha256 ON extraction_attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt already finished');
END;

CREATE TRIGGER extraction_attempts_error_cleared_on_delete BEFORE UPDATE OF error_message ON extraction_attempts
WHEN OLD.status != 'dispatched' AND NOT (NEW.error_message IS NULL AND {_DELETED_MESSAGE.format("OLD.message_id")})
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt already finished; deleting its conversation clears its error message');
END;
"""

# T18 (DECISIONS D28): the unsent-link rule (D8 rules 4) and the no-lookup note. answer_flags is rebuilt so its
# kind accepts unsent_link; answer_checks gains the link count (NULL: not checked for links, as every check made
# before v15 and every recheck is); attempts gain whether the attempt sent the note (NULL: not recorded).
V15 = f"""
CREATE TABLE answer_flags_v15 (
    attempt_id TEXT NOT NULL REFERENCES answer_checks(attempt_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    span_start INTEGER NOT NULL CHECK (span_start >= 0),
    span_end INTEGER NOT NULL CHECK (span_end > span_start),
    kind TEXT NOT NULL CHECK (kind IN ('unsupported', 'uncited', 'unknown_citation', 'unsent_link')),
    detail TEXT,  -- NULL only once its conversation is deleted
    PRIMARY KEY (attempt_id, ordinal)
);
INSERT INTO answer_flags_v15 SELECT attempt_id, ordinal, span_start, span_end, kind, detail FROM answer_flags;
DROP TABLE answer_flags;
ALTER TABLE answer_flags_v15 RENAME TO answer_flags;

CREATE TRIGGER answer_flags_written_with_detail BEFORE INSERT ON answer_flags
WHEN NEW.detail IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a flag is written with its detail');
END;

CREATE TRIGGER answer_flags_written_once BEFORE UPDATE OF attempt_id, ordinal, span_start, span_end, kind ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once');
END;

CREATE TRIGGER answer_flags_cleared_on_delete BEFORE UPDATE OF detail ON answer_flags
WHEN NOT (NEW.detail IS NULL AND {_DELETED_ATTEMPT.format("OLD.attempt_id")})
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once; deleting their conversation clears their detail');
END;

CREATE TRIGGER answer_flags_kept BEFORE DELETE ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are kept');
END;

ALTER TABLE answer_checks ADD COLUMN unsent_links INTEGER CHECK (unsent_links >= 0);

ALTER TABLE attempts ADD COLUMN no_lookup_note INTEGER CHECK (no_lookup_note IN (0, 1));

DROP TRIGGER attempts_finished_are_final;
CREATE TRIGGER attempts_finished_are_final
BEFORE UPDATE OF id, turn_id, seq, status, started_at, finished_at, finish_reason, error_kind, http_status,
                 interrupted, delivered_chars, client_closed, remote_stopped, response_id, reported_model,
                 owner_host, owner_pid, input_tokens, input_tokens_method, input_tokens_exactness, output_tokens,
                 output_tokens_method, output_tokens_exactness, admitted_input_tokens, admitted_input_method,
                 admitted_input_exactness, context_exchanges, context_left_out, server_prompt_tokens,
                 server_cached_tokens, server_generated_tokens, model_file, model_build, model_template_sha256,
                 model_id, no_lookup_note ON attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished');
END;
"""

# T16 repair: record every source a turn stored, including sources with no ranked passage.
# Older stores can recover links through ranked passages only. Snapshots with no surviving
# link have no known live owner and keep only bookkeeping.
_UNUSED_TURN_SNAPSHOT = (
    "NOT EXISTS (SELECT 1 FROM turn_snapshots s JOIN turns t ON t.id = s.turn_id "
    "JOIN conversations c ON c.id = t.conversation_id WHERE s.evidence_id = {} AND c.deleted_at IS NULL)"
)

V16 = f"""
CREATE TRIGGER attempts_not_in_deleted BEFORE INSERT ON attempts
WHEN {_DELETED_TURN.format("NEW.turn_id")}
BEGIN
    SELECT RAISE(ABORT, 'the conversation was deleted');
END;

CREATE TABLE turn_snapshots (
    turn_id TEXT NOT NULL REFERENCES turns(id),
    evidence_id TEXT NOT NULL REFERENCES evidence(id),
    PRIMARY KEY (turn_id, evidence_id)
);
CREATE INDEX turn_snapshots_by_evidence ON turn_snapshots (evidence_id);

INSERT INTO turn_snapshots (turn_id, evidence_id)
SELECT DISTINCT te.turn_id, p.evidence_id
FROM turn_evidence te JOIN evidence_passages p ON p.id = te.passage_id;

CREATE TRIGGER turn_snapshots_written_once BEFORE UPDATE ON turn_snapshots
BEGIN
    SELECT RAISE(ABORT, 'turn_snapshots rows are written once');
END;

CREATE TRIGGER turn_snapshots_kept BEFORE DELETE ON turn_snapshots
BEGIN
    SELECT RAISE(ABORT, 'turn_snapshots rows are kept');
END;

DROP TRIGGER evidence_written_once;
CREATE TRIGGER evidence_written_once
BEFORE UPDATE OF id, kind, content_hash, truncated, first_fetched_at, created_at ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once');
END;

DROP TRIGGER evidence_cleared_when_unused;
CREATE TRIGGER evidence_cleared_when_unused BEFORE UPDATE OF url, title, published, modified ON evidence
WHEN NOT (NEW.url IS NULL AND NEW.title IS NULL AND NEW.published IS NULL AND NEW.modified IS NULL
          AND {_UNUSED_TURN_SNAPSHOT.format("OLD.id")})
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once; a snapshot is cleared only when no kept conversation uses it');
END;

DROP TRIGGER evidence_passages_cleared_when_unused;
CREATE TRIGGER evidence_passages_cleared_when_unused BEFORE UPDATE OF text ON evidence_passages
WHEN NOT (NEW.text IS NULL AND {_UNUSED_TURN_SNAPSHOT.format("OLD.evidence_id")})
BEGIN
    SELECT RAISE(ABORT, 'evidence_passages rows are written once; a passage is cleared only when no kept conversation uses its snapshot');
END;

UPDATE evidence SET url = NULL, title = NULL, published = NULL, modified = NULL
WHERE (url IS NOT NULL OR title IS NOT NULL OR published IS NOT NULL OR modified IS NOT NULL)
  AND {_UNUSED_TURN_SNAPSHOT.format("evidence.id")};
UPDATE evidence_passages SET text = NULL
WHERE text IS NOT NULL AND {_UNUSED_TURN_SNAPSHOT.format("evidence_passages.evidence_id")};
"""

# T19 Stage A (DECISIONS D9 trigger 2's data): each web turn's record carries which of the message's key
# terms its sent passages contain, as JSON (NULL: not recorded — every row from before v17, and a turn
# whose web work did not run). It holds the user's words, so delete clears it with the record's other text.
V17 = f"""
ALTER TABLE turn_web ADD COLUMN coverage TEXT;

DROP TRIGGER turn_web_cleared_on_delete;
CREATE TRIGGER turn_web_cleared_on_delete BEFORE UPDATE OF reason, query, search_error, no_source_reason,
                 coverage ON turn_web
WHEN NOT (NEW.reason IS NULL AND NEW.query IS NULL AND NEW.search_error IS NULL AND NEW.no_source_reason IS NULL
          AND NEW.coverage IS NULL AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'a turn''s web record is written once; deleting its conversation clears its text');
END;
"""

# Plan 2026-11-08 (approved by Angel, 2026-11-09): the allowed values of answer_flags.kind and evidence.kind
# move from CHECK constraints to the code that writes them (grounding.FLAG_KINDS, evidence.EVIDENCE_KINDS), so
# a new flag kind (plan step 4) or source kind (step 6) needs no table rebuild. Everything else is unchanged:
# the tables' other constraints and their triggers are recreated as they stood at v17.
V18 = f"""
CREATE TABLE answer_flags_v18 (
    attempt_id TEXT NOT NULL REFERENCES answer_checks(attempt_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    span_start INTEGER NOT NULL CHECK (span_start >= 0),
    span_end INTEGER NOT NULL CHECK (span_end > span_start),
    kind TEXT NOT NULL CHECK (kind != ''),  -- the allowed values: grounding.FLAG_KINDS
    detail TEXT,  -- NULL only once its conversation is deleted
    PRIMARY KEY (attempt_id, ordinal)
);
INSERT INTO answer_flags_v18 SELECT attempt_id, ordinal, span_start, span_end, kind, detail FROM answer_flags;
DROP TABLE answer_flags;
ALTER TABLE answer_flags_v18 RENAME TO answer_flags;

CREATE TRIGGER answer_flags_written_with_detail BEFORE INSERT ON answer_flags
WHEN NEW.detail IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a flag is written with its detail');
END;

CREATE TRIGGER answer_flags_written_once BEFORE UPDATE OF attempt_id, ordinal, span_start, span_end, kind ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once');
END;

CREATE TRIGGER answer_flags_cleared_on_delete BEFORE UPDATE OF detail ON answer_flags
WHEN NOT (NEW.detail IS NULL AND {_DELETED_ATTEMPT.format("OLD.attempt_id")})
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are written once; deleting their conversation clears their detail');
END;

CREATE TRIGGER answer_flags_kept BEFORE DELETE ON answer_flags
BEGIN
    SELECT RAISE(ABORT, 'answer_flags rows are kept');
END;

CREATE TABLE evidence_v18 (
    id TEXT PRIMARY KEY,
    url TEXT,  -- NULL only once no conversation that is not deleted uses the snapshot
    kind TEXT NOT NULL CHECK (kind != ''),  -- the allowed values: storage.evidence.EVIDENCE_KINDS
    content_hash TEXT NOT NULL,
    title TEXT,
    published TEXT,
    modified TEXT,
    truncated INTEGER NOT NULL CHECK (truncated IN (0, 1)),
    first_fetched_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (url, kind, content_hash),
    CHECK ((kind = 'snippet') = (first_fetched_at IS NULL))
);
INSERT INTO evidence_v18 SELECT id, url, kind, content_hash, title, published, modified, truncated, first_fetched_at,
    created_at FROM evidence;
DROP TABLE evidence;
ALTER TABLE evidence_v18 RENAME TO evidence;

CREATE TRIGGER evidence_written_with_url BEFORE INSERT ON evidence
WHEN NEW.url IS NULL
BEGIN
    SELECT RAISE(ABORT, 'a snapshot is written with its url');
END;

CREATE TRIGGER evidence_kept BEFORE DELETE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are kept');
END;

CREATE TRIGGER evidence_written_once
BEFORE UPDATE OF id, kind, content_hash, truncated, first_fetched_at, created_at ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once');
END;

CREATE TRIGGER evidence_cleared_when_unused BEFORE UPDATE OF url, title, published, modified ON evidence
WHEN NOT (NEW.url IS NULL AND NEW.title IS NULL AND NEW.published IS NULL AND NEW.modified IS NULL
          AND {_UNUSED_TURN_SNAPSHOT.format("OLD.id")})
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once; a snapshot is cleared only when no kept conversation uses it');
END;
"""

# T21 (DECISIONS D30; Angel, 2026-11-10: "on the schema, yes"): a local library file as a source. `evidence`
# gains what names the file's content beyond the passages a lookup returned; its kind "file" is listed in code
# (evidence.EVIDENCE_KINDS) since v18. `turn_library` is the lookup's record: `turn_web` cannot hold it, since
# its constraints tie sources to the web mode (mode "off" requires zero pages read, and `from_sources` is NULL
# unless a search ran or a URL was supplied). It holds counts and a status code, no text of the conversation,
# so deleting a conversation has nothing to clear in it.
V19 = """
ALTER TABLE evidence ADD COLUMN file_bytes INTEGER CHECK (file_bytes >= 0);
ALTER TABLE evidence ADD COLUMN file_sha256 TEXT;

DROP TRIGGER evidence_written_once;
CREATE TRIGGER evidence_written_once
BEFORE UPDATE OF id, kind, content_hash, truncated, first_fetched_at, created_at, file_bytes, file_sha256 ON evidence
BEGIN
    SELECT RAISE(ABORT, 'evidence rows are written once');
END;

CREATE TABLE turn_library (
    turn_id TEXT PRIMARY KEY REFERENCES turns(id),
    status TEXT NOT NULL CHECK (status != ''),  -- a key of pipeline.LIBRARY_STATUS
    hits INTEGER NOT NULL CHECK (hits >= 0),  -- passages the index returned
    files INTEGER NOT NULL CHECK (files >= 0),
    passages_sent INTEGER NOT NULL CHECK (passages_sent >= 0),  -- library passages among the turn's aliases
    from_sources INTEGER CHECK (from_sources IN (0, 1)),  -- the turn's D9 mark; NULL: the library was not searched
    index_built_at TEXT,
    CHECK (status = 'searched' OR (hits = 0 AND files = 0 AND passages_sent = 0 AND from_sources IS NULL)),
    CHECK ((status = 'searched') = (from_sources IS NOT NULL))
);

-- A turn's sent evidence needs a lookup behind it: web work, as before, or a library lookup.
DROP TRIGGER turn_evidence_needs_web_work;
CREATE TRIGGER turn_evidence_needs_web_work
BEFORE INSERT ON turn_evidence
WHEN NOT EXISTS (SELECT 1 FROM turn_web WHERE turn_id = NEW.turn_id AND (searched = 1 OR urls_supplied > 0))
 AND NOT EXISTS (SELECT 1 FROM turn_library WHERE turn_id = NEW.turn_id AND status = 'searched')
BEGIN
    SELECT RAISE(ABORT, 'evidence belongs to a turn that searched, fetched, or read the library');
END;

CREATE TRIGGER turn_library_written_once BEFORE UPDATE ON turn_library
BEGIN
    SELECT RAISE(ABORT, 'a turn''s library record is written once');
END;
"""

# T25 (plan 2026-11-08 step 7): who answered an attempt. NULL: the binding's model, as every attempt before
# v20. Otherwise "controller:<kind>" (computed.KINDS; the store lists the kinds, not the schema): the
# controller computed the answer and nothing was sent to a model.
V20 = """
ALTER TABLE attempts ADD COLUMN answered_by TEXT CHECK (answered_by != '');

DROP TRIGGER attempts_finished_are_final;
CREATE TRIGGER attempts_finished_are_final
BEFORE UPDATE OF id, turn_id, seq, status, started_at, finished_at, finish_reason, error_kind, http_status,
                 interrupted, delivered_chars, client_closed, remote_stopped, response_id, reported_model,
                 owner_host, owner_pid, input_tokens, input_tokens_method, input_tokens_exactness, output_tokens,
                 output_tokens_method, output_tokens_exactness, admitted_input_tokens, admitted_input_method,
                 admitted_input_exactness, context_exchanges, context_left_out, server_prompt_tokens,
                 server_cached_tokens, server_generated_tokens, model_file, model_build, model_template_sha256,
                 model_id, no_lookup_note, answered_by ON attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished');
END;
"""

# T27 (DECISIONS D34; Angel, 2026-11-12: "Yes, as recommended", the brief's item 5): the file attached to a
# turn's message. `turn_web` cannot hold it, for the reason it cannot hold a library lookup (v19): its
# constraints tie sources to a search or a supplied URL, and to the web mode. The file's name is the user's
# text and is cleared when the conversation is deleted; its size and hash stay, as `evidence` keeps them.
V21 = f"""
CREATE TABLE turn_attachments (
    turn_id TEXT PRIMARY KEY REFERENCES turns(id),
    name TEXT,  -- the file's name, without its folder; NULL only once its conversation is deleted
    bytes INTEGER NOT NULL CHECK (bytes >= 0),
    sha256 TEXT NOT NULL CHECK (sha256 != ''),
    passages INTEGER NOT NULL CHECK (passages >= 1),  -- passages the file was cut into
    passages_sent INTEGER NOT NULL CHECK (passages_sent >= 0),  -- of them, among the turn's aliases
    whole INTEGER NOT NULL CHECK (whole IN (0, 1)),  -- every passage was sent, in file order
    from_sources INTEGER NOT NULL CHECK (from_sources IN (0, 1)),  -- the turn's D9 mark
    CHECK (passages_sent <= passages),
    CHECK (whole = 0 OR passages_sent = passages)
);

CREATE TRIGGER turn_attachments_written_with_name BEFORE INSERT ON turn_attachments
WHEN NEW.name IS NULL OR NEW.name = ''
BEGIN
    SELECT RAISE(ABORT, 'a turn''s attachment is written with its name');
END;

CREATE TRIGGER turn_attachments_written_once
BEFORE UPDATE OF turn_id, bytes, sha256, passages, passages_sent, whole, from_sources ON turn_attachments
BEGIN
    SELECT RAISE(ABORT, 'a turn''s attachment is written once, when the turn is admitted');
END;

CREATE TRIGGER turn_attachments_cleared_on_delete BEFORE UPDATE OF name ON turn_attachments
WHEN NOT (NEW.name IS NULL AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'an attachment''s name is only cleared, when its conversation is deleted');
END;

CREATE TRIGGER turn_attachments_kept BEFORE DELETE ON turn_attachments
BEGIN
    SELECT RAISE(ABORT, 'a turn''s attachment record is kept');
END;

CREATE TRIGGER turn_attachments_not_in_deleted BEFORE INSERT ON turn_attachments
WHEN {_DELETED_TURN.format("NEW.turn_id")}
BEGIN
    SELECT RAISE(ABORT, 'a deleted conversation takes no attachment');
END;

-- A turn's sent evidence needs something behind it: web work, a library lookup, or an attached file.
DROP TRIGGER turn_evidence_needs_web_work;
CREATE TRIGGER turn_evidence_needs_web_work
BEFORE INSERT ON turn_evidence
WHEN NOT EXISTS (SELECT 1 FROM turn_web WHERE turn_id = NEW.turn_id AND (searched = 1 OR urls_supplied > 0))
 AND NOT EXISTS (SELECT 1 FROM turn_library WHERE turn_id = NEW.turn_id AND status = 'searched')
 AND NOT EXISTS (SELECT 1 FROM turn_attachments WHERE turn_id = NEW.turn_id)
BEGIN
    SELECT RAISE(ABORT, 'evidence belongs to a turn that searched, fetched, read the library, or had a file attached');
END;
"""

# Angel, 2026-11-13 ("Yes, with v22"): Mark good is refused for a mismatch, not for an information flag. The v10
# trigger refused any answer with a row in `answer_flags`, so once T22 and T24 added flags that only inform
# (`single_source`, `unsupported_entity`) and `feedback.py` stopped refusing them, the store still did, and the
# refusal surfaced as a store error. The rule now reads the check's own mismatch counts, which those two kinds
# never enter, so a later information kind needs no new trigger.
V22 = """
DROP TRIGGER memory_approval_unflagged;
CREATE TRIGGER memory_approval_unflagged BEFORE INSERT ON memory_items
WHEN NEW.outcome = 'approved' AND EXISTS (
    SELECT 1 FROM messages a JOIN answer_checks k ON k.attempt_id = a.attempt_id
    WHERE a.id = NEW.source_message_id
      AND k.unsupported + k.uncited + k.unknown_citations + COALESCE(k.unsent_links, 0) > 0
)
BEGIN
    SELECT RAISE(ABORT, 'an answer carrying D8 mismatch flags cannot be marked good');
END;
"""

# T44 (DECISIONS D47): pinned notes. One row per note ever pinned, pinned or not, with when that last changed;
# only the user's pin and unpin write it, and forgetting a note unpins it (a trigger, so in the same transaction). A turn's
# record says which of its notes went as pins; attempts from before v23 read as having none. The limit on
# pinned text is checked by the store in the write's transaction (storage/memory.py), not here.
V23 = """
CREATE TABLE memory_pins (
    memory_id TEXT PRIMARY KEY REFERENCES memory_items(id),
    pinned INTEGER NOT NULL CHECK (pinned IN (0, 1)),
    changed_at TEXT NOT NULL
);

ALTER TABLE attempt_memory ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1));

CREATE TRIGGER memory_pins_pinnable_insert BEFORE INSERT ON memory_pins
WHEN NEW.pinned = 1 AND NOT EXISTS (
    SELECT 1 FROM memory_items m WHERE m.id = NEW.memory_id AND m.status = 'active' AND m.kind != 'exemplar'
)
BEGIN
    SELECT RAISE(ABORT, 'only an active note that is not an example can be pinned');
END;

CREATE TRIGGER memory_pins_pinnable_update BEFORE UPDATE ON memory_pins
WHEN NEW.memory_id != OLD.memory_id OR (NEW.pinned = 1 AND NOT EXISTS (
    SELECT 1 FROM memory_items m WHERE m.id = NEW.memory_id AND m.status = 'active' AND m.kind != 'exemplar'
))
BEGIN
    SELECT RAISE(ABORT, 'only an active note that is not an example can be pinned');
END;

-- Forgetting a note unpins it, in the forget's own transaction.
CREATE TRIGGER memory_forget_unpins AFTER UPDATE OF status ON memory_items
WHEN NEW.status = 'deleted' AND OLD.status != 'deleted'
BEGIN
    UPDATE memory_pins SET pinned = 0, changed_at = COALESCE(NEW.deleted_at, NEW.updated_at)
    WHERE memory_id = NEW.id AND pinned = 1;
END;

CREATE TRIGGER memory_pins_kept BEFORE DELETE ON memory_pins
BEGIN
    SELECT RAISE(ABORT, 'a pin record is kept; unpinning sets it to not pinned');
END;

-- Checked when an attempt is dispatched, before anything is sent. The three attempt_memory triggers above
-- (current, in scope, destination) apply to a pinned row as to any other.
CREATE TRIGGER attempt_memory_pin_current BEFORE INSERT ON attempt_memory
WHEN NEW.pinned = 1 AND NOT EXISTS (SELECT 1 FROM memory_pins p WHERE p.memory_id = NEW.memory_id AND p.pinned = 1)
BEGIN
    SELECT RAISE(ABORT, 'a pin was removed after this message was packed; send it again');
END;
"""

# T48: historical rows keep unknown provenance. New verification keys include counting assets.
V24 = """
ALTER TABLE conversations ADD COLUMN cleanup_upload TEXT;
CREATE TRIGGER cleanup_upload_used AFTER UPDATE OF title, system_prompt, project, memory_enabled,
    web_mode, archived_at, updated_at ON conversations WHEN NEW.cleanup_upload IS NOT NULL
BEGIN
    UPDATE conversations SET cleanup_upload = NULL WHERE id = NEW.id;
END;
ALTER TABLE turns ADD COLUMN runtime TEXT;
ALTER TABLE turns ADD COLUMN mlx_folder TEXT;
ALTER TABLE attempts ADD COLUMN runtime TEXT;
ALTER TABLE count_verifications ADD COLUMN runtime TEXT;
ALTER TABLE count_verifications ADD COLUMN tokenizer_sha256 TEXT;

CREATE TRIGGER turns_runtime_fixed BEFORE UPDATE OF runtime, mlx_folder ON turns
BEGIN
    SELECT RAISE(ABORT, 'the admitted runtime and folder are fixed');
END;
CREATE TRIGGER verification_runtime_fixed BEFORE UPDATE OF runtime, tokenizer_sha256 ON count_verifications
BEGIN
    SELECT RAISE(ABORT, 'the verified runtime and tokenizer are fixed');
END;

DROP TRIGGER attempts_finished_are_final;
CREATE TRIGGER attempts_finished_are_final
BEFORE UPDATE OF id, turn_id, seq, status, started_at, finished_at, finish_reason, error_kind, http_status,
                 interrupted, delivered_chars, client_closed, remote_stopped, response_id, reported_model,
                 owner_host, owner_pid, input_tokens, input_tokens_method, input_tokens_exactness, output_tokens,
                 output_tokens_method, output_tokens_exactness, admitted_input_tokens, admitted_input_method,
                 admitted_input_exactness, context_exchanges, context_left_out, server_prompt_tokens,
                 server_cached_tokens, server_generated_tokens, model_file, model_build, model_template_sha256,
                 model_id, no_lookup_note, answered_by, runtime ON attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'attempt already finished');
END;
"""

V25 = f"""
ALTER TABLE turns ADD COLUMN max_continuations INTEGER NOT NULL DEFAULT 0 CHECK (max_continuations >= 0);
ALTER TABLE attempts ADD COLUMN continuation_parent_id TEXT REFERENCES attempts(id);
ALTER TABLE attempts ADD COLUMN base_messages_fingerprint TEXT;
ALTER TABLE attempts ADD COLUMN producing_gguf_fingerprint TEXT;

CREATE TRIGGER turns_continuation_limit_fixed BEFORE UPDATE OF max_continuations ON turns
BEGIN
    SELECT RAISE(ABORT, 'the admitted continuation limit is fixed');
END;
CREATE TRIGGER attempts_continuation_parent_fixed BEFORE UPDATE OF continuation_parent_id ON attempts
BEGIN
    SELECT RAISE(ABORT, 'the continuation parent is fixed');
END;
CREATE TRIGGER attempts_fingerprints_fixed BEFORE UPDATE OF base_messages_fingerprint, producing_gguf_fingerprint ON attempts
WHEN NOT (NEW.base_messages_fingerprint IS NULL AND NEW.producing_gguf_fingerprint IS NULL
          AND {_DELETED_TURN.format("OLD.turn_id")})
BEGIN
    SELECT RAISE(ABORT, 'dispatch fingerprints are fixed');
END;
CREATE TRIGGER attempts_continuation_parent_same_turn BEFORE INSERT ON attempts
WHEN NEW.continuation_parent_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM attempts p JOIN messages m ON m.attempt_id = p.id JOIN turns t ON t.answer_message_id = m.id
    WHERE p.id = NEW.continuation_parent_id AND p.turn_id = NEW.turn_id AND t.id = NEW.turn_id
          AND p.status = 'completed' AND p.finish_reason = 'length')
BEGIN
    SELECT RAISE(ABORT, 'continuation needs the kept cutoff of this turn');
END;
"""

V26 = """
CREATE TABLE document_jobs (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
    task TEXT, binding TEXT NOT NULL, launch TEXT, limits TEXT NOT NULL,
    ceiling INTEGER NOT NULL CHECK(ceiling > 0),
    state TEXT NOT NULL CHECK(state IN ('outline', 'writing', 'complete')),
    revision INTEGER NOT NULL DEFAULT 1,
    draft TEXT
);
CREATE TABLE document_parts (
    conversation_id TEXT NOT NULL REFERENCES document_jobs(conversation_id),
    position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 4),
    title TEXT, purpose TEXT,
    turn_id TEXT UNIQUE REFERENCES turns(id),
    accepted_id TEXT REFERENCES messages(id),
    PRIMARY KEY(conversation_id, position)
);
CREATE TRIGGER document_budget_fixed BEFORE UPDATE OF conversation_id, binding, limits, ceiling ON document_jobs
BEGIN SELECT RAISE(ABORT, 'document ownership and limits are frozen'); END;
CREATE TRIGGER document_identity_fixed BEFORE UPDATE OF task, launch ON document_jobs
WHEN NOT (NEW.task IS NULL AND NEW.launch IS NULL AND
          EXISTS (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'the document brief and launch are frozen'); END;
CREATE TRIGGER document_draft_frozen BEFORE UPDATE OF draft ON document_jobs
WHEN NOT ((OLD.state='outline' AND EXISTS (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NULL))
       OR (NEW.draft IS NULL AND EXISTS (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL)))
BEGIN SELECT RAISE(ABORT, 'the reviewed document outline is frozen'); END;
CREATE TRIGGER document_part_fixed BEFORE UPDATE OF conversation_id, position ON document_parts
BEGIN SELECT RAISE(ABORT, 'document section ownership is frozen'); END;
CREATE TRIGGER document_section_text_fixed BEFORE UPDATE OF title, purpose ON document_parts
WHEN NOT (NEW.title IS NULL AND NEW.purpose IS NULL AND
          EXISTS (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'approved document section titles and purposes are frozen'); END;
CREATE TRIGGER document_part_owns_turn BEFORE UPDATE OF turn_id ON document_parts
WHEN OLD.turn_id IS NOT NULL OR NOT EXISTS
    (SELECT 1 FROM turns t JOIN conversations c ON c.id=t.conversation_id WHERE t.id=NEW.turn_id
     AND c.id=NEW.conversation_id AND c.deleted_at IS NULL)
BEGIN SELECT RAISE(ABORT, 'each document part owns one turn from its conversation'); END;
CREATE TRIGGER document_part_accepts_own_answer BEFORE UPDATE OF accepted_id ON document_parts
WHEN OLD.accepted_id IS NOT NULL OR NOT EXISTS
    (SELECT 1 FROM turns t JOIN messages m ON m.id=t.answer_message_id JOIN attempts a ON a.id=m.attempt_id
     JOIN conversations c ON c.id=t.conversation_id WHERE t.id=NEW.turn_id AND m.id=NEW.accepted_id
     AND c.id=NEW.conversation_id AND c.deleted_at IS NULL AND a.status='completed' AND a.finish_reason='stop')
BEGIN SELECT RAISE(ABORT, 'a section can accept its own kept completed answer once'); END;
CREATE TRIGGER document_attempt_finished AFTER UPDATE OF status ON attempts
WHEN OLD.status='dispatched' AND NEW.status!='dispatched'
BEGIN
    UPDATE document_jobs SET revision=revision+1 WHERE conversation_id=
        (SELECT conversation_id FROM document_parts WHERE turn_id=NEW.turn_id);
END;
CREATE TRIGGER clear_document_on_delete AFTER UPDATE OF deleted_at ON conversations
WHEN OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL
BEGIN
    UPDATE document_jobs SET task=NULL, draft=NULL, launch=NULL, revision=revision+1
        WHERE conversation_id=NEW.id;
    UPDATE document_parts SET title=NULL, purpose=NULL WHERE conversation_id=NEW.id;
END;
"""

V27 = """
CREATE TABLE combined_files (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    name TEXT, body TEXT, sources TEXT,
    revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX combined_files_conversation ON combined_files(conversation_id);
CREATE TRIGGER combined_file_insert BEFORE INSERT ON combined_files
WHEN NEW.name IS NULL OR NEW.body IS NULL OR NEW.sources IS NULL OR NEW.revision != 1 OR NOT EXISTS
    (SELECT 1 FROM conversations WHERE id=NEW.conversation_id AND deleted_at IS NULL AND archived_at IS NULL)
BEGIN SELECT RAISE(ABORT, 'a file needs an active conversation'); END;
CREATE TRIGGER combined_file_owner_fixed BEFORE UPDATE OF id,conversation_id,created_at ON combined_files
BEGIN SELECT RAISE(ABORT, 'file ownership is fixed'); END;
CREATE TRIGGER combined_file_sources_fixed BEFORE UPDATE OF sources ON combined_files
WHEN NOT (NEW.sources IS NULL AND EXISTS
    (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'file provenance is fixed'); END;
CREATE TRIGGER combined_file_edit BEFORE UPDATE OF name,body,revision,updated_at ON combined_files
WHEN NEW.revision != OLD.revision+1 OR NOT (
    (NEW.name IS NOT NULL AND NEW.body IS NOT NULL AND EXISTS
        (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NULL AND archived_at IS NULL))
    OR (NEW.name IS NULL AND NEW.body IS NULL AND NEW.sources IS NULL AND EXISTS
        (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL)))
BEGIN SELECT RAISE(ABORT, 'file revision must advance in an active conversation'); END;
CREATE TRIGGER clear_combined_files_on_delete AFTER UPDATE OF deleted_at ON conversations
WHEN OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL
BEGIN
    UPDATE combined_files SET name=NULL,body=NULL,sources=NULL,revision=revision+1,updated_at=NEW.deleted_at
        WHERE conversation_id=NEW.id;
END;
"""

V28 = """CREATE TABLE combined_file_revisions (
    file_id TEXT NOT NULL REFERENCES combined_files(id),
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    revision INTEGER NOT NULL CHECK(revision > 0),
    name TEXT,
    body TEXT,
    edit_kind TEXT NOT NULL CHECK(edit_kind IN ('created', 'manual', 'ai_patch', 'ai_replace', 'restore')),
    turn_id TEXT REFERENCES turns(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (file_id, revision)
);
CREATE INDEX combined_file_revisions_conv ON combined_file_revisions(conversation_id, file_id);
CREATE TABLE conversation_workspace (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
    active_file_id TEXT REFERENCES combined_files(id),
    updated_at TEXT NOT NULL
);
INSERT INTO combined_file_revisions(file_id, conversation_id, revision, name, body, edit_kind, turn_id, created_at)
SELECT id, conversation_id, revision, name, body, 'created', NULL, updated_at
FROM combined_files;
CREATE TRIGGER combined_file_revisions_owner_fixed BEFORE UPDATE OF file_id, conversation_id, revision, edit_kind, turn_id, created_at ON combined_file_revisions
BEGIN SELECT RAISE(ABORT, 'file revision metadata is fixed'); END;
CREATE TRIGGER combined_file_revisions_clear_only BEFORE UPDATE OF name, body ON combined_file_revisions
WHEN NOT (NEW.name IS NULL AND NEW.body IS NULL AND EXISTS
    (SELECT 1 FROM conversations WHERE id=OLD.conversation_id AND deleted_at IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'file revisions are immutable except on conversation deletion'); END;
CREATE TRIGGER combined_file_revisions_kept BEFORE DELETE ON combined_file_revisions
BEGIN SELECT RAISE(ABORT, 'file revision rows are kept; clear on delete'); END;
CREATE TRIGGER clear_combined_file_revisions_on_delete AFTER UPDATE OF deleted_at ON conversations
WHEN OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL
BEGIN
    UPDATE combined_file_revisions SET name = NULL, body = NULL WHERE conversation_id = NEW.id;
    UPDATE conversation_workspace SET active_file_id = NULL, updated_at = NEW.deleted_at WHERE conversation_id = NEW.id;
END;
"""

V29 = f"""
-- T61: allow clearing extraction_attempts.invalid_reason and extraction_results.detail on conversation deletion (D27),
-- scrub already-deleted conversations, harden V26-V28 triggers, and persist turn workspace state for Retry/Continue.
DROP TRIGGER extraction_attempts_finished_are_final;
CREATE TRIGGER extraction_attempts_finished_are_final
BEFORE UPDATE OF id, job_id, message_id, seq, status, started_at, finished_at, finish_reason, error_kind,
                 http_status, admitted_input_tokens, admitted_input_method, admitted_input_exactness,
                 input_tokens, input_tokens_method, input_tokens_exactness, output_tokens, output_tokens_method,
                 output_tokens_exactness, model_file, model_build, model_template_sha256 ON extraction_attempts
WHEN OLD.status != 'dispatched'
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt already finished');
END;

CREATE TRIGGER extraction_attempts_invalid_reason_cleared_on_delete
BEFORE UPDATE OF invalid_reason ON extraction_attempts
WHEN OLD.status != 'dispatched' AND NOT (NEW.invalid_reason IS NULL AND {_DELETED_MESSAGE.format("OLD.message_id")})
BEGIN
    SELECT RAISE(ABORT, 'an extraction attempt already finished; deleting its conversation clears its invalid reason');
END;

DROP TRIGGER extraction_results_written_once;
CREATE TRIGGER extraction_results_written_once
BEFORE UPDATE OF job_id, message_id, outcome, stored, duplicate, suppressed, ungrounded, over_limit ON extraction_results
BEGIN
    SELECT RAISE(ABORT, 'extraction_results rows are written once');
END;

CREATE TRIGGER extraction_results_detail_cleared_on_delete BEFORE UPDATE OF detail ON extraction_results
WHEN NOT (NEW.detail IS NULL AND {_DELETED_MESSAGE.format("OLD.message_id")})
BEGIN
    SELECT RAISE(ABORT, 'extraction_results rows are written once; deleting its conversation clears its detail');
END;

UPDATE extraction_attempts SET invalid_reason = NULL
WHERE invalid_reason IS NOT NULL
  AND message_id IN (SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.deleted_at IS NOT NULL);
UPDATE extraction_results SET detail = NULL
WHERE detail IS NOT NULL
  AND message_id IN (SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.deleted_at IS NOT NULL);

CREATE TRIGGER document_jobs_kept BEFORE DELETE ON document_jobs
BEGIN SELECT RAISE(ABORT, 'document jobs are kept; clear on delete'); END;
CREATE TRIGGER document_parts_kept BEFORE DELETE ON document_parts
BEGIN SELECT RAISE(ABORT, 'document parts are kept; clear on delete'); END;
CREATE TRIGGER combined_files_kept BEFORE DELETE ON combined_files
BEGIN SELECT RAISE(ABORT, 'combined files are kept; clear on delete'); END;
CREATE TRIGGER conversation_workspace_kept BEFORE DELETE ON conversation_workspace
BEGIN SELECT RAISE(ABORT, 'conversation workspace rows are kept; clear on delete'); END;

CREATE TRIGGER document_jobs_state_monotonic BEFORE UPDATE OF state ON document_jobs
WHEN NOT (
    NEW.state = OLD.state
    OR (OLD.state = 'outline' AND NEW.state = 'writing')
    OR (OLD.state = 'writing' AND NEW.state = 'complete')
)
BEGIN
    SELECT RAISE(ABORT, 'document job state moves forward only');
END;

CREATE TRIGGER combined_file_revisions_insert BEFORE INSERT ON combined_file_revisions
WHEN NEW.name IS NULL OR NEW.body IS NULL OR NOT EXISTS (
    SELECT 1 FROM combined_files f JOIN conversations c ON c.id = f.conversation_id
    WHERE f.id = NEW.file_id AND f.conversation_id = NEW.conversation_id AND f.revision = NEW.revision
      AND c.deleted_at IS NULL AND c.archived_at IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'a file revision must match the current active file revision');
END;

CREATE TRIGGER conversation_workspace_insert BEFORE INSERT ON conversation_workspace
WHEN NOT EXISTS (
    SELECT 1 FROM conversations c WHERE c.id = NEW.conversation_id AND c.deleted_at IS NULL AND c.archived_at IS NULL
) OR (NEW.active_file_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM combined_files f WHERE f.id = NEW.active_file_id AND f.conversation_id = NEW.conversation_id AND f.name IS NOT NULL
))
BEGIN
    SELECT RAISE(ABORT, 'workspace must target an active conversation and its own file');
END;

CREATE TRIGGER conversation_workspace_owner_fixed BEFORE UPDATE OF conversation_id ON conversation_workspace
BEGIN
    SELECT RAISE(ABORT, 'workspace conversation is fixed');
END;

CREATE TRIGGER conversation_workspace_update BEFORE UPDATE OF active_file_id, updated_at ON conversation_workspace
WHEN NOT (
    (NEW.active_file_id IS NULL AND {_DELETED_CONVERSATION.format("OLD.conversation_id")})
    OR (
        EXISTS (SELECT 1 FROM conversations c WHERE c.id = OLD.conversation_id AND c.deleted_at IS NULL AND c.archived_at IS NULL)
        AND (NEW.active_file_id IS NULL OR EXISTS (
            SELECT 1 FROM combined_files f WHERE f.id = NEW.active_file_id AND f.conversation_id = OLD.conversation_id AND f.name IS NOT NULL
        ))
    )
)
BEGIN
    SELECT RAISE(ABORT, 'workspace can only point to a live file of this active conversation');
END;

ALTER TABLE turns ADD COLUMN workspace_file_id TEXT REFERENCES combined_files(id);
ALTER TABLE turns ADD COLUMN workspace_base_revision INTEGER CHECK (workspace_base_revision IS NULL OR workspace_base_revision > 0);
ALTER TABLE turns ADD COLUMN workspace_auto_capture INTEGER NOT NULL DEFAULT 0 CHECK (workspace_auto_capture IN (0, 1));

CREATE TRIGGER turns_workspace_fixed BEFORE UPDATE OF workspace_file_id, workspace_base_revision, workspace_auto_capture ON turns
WHEN NOT (
    NEW.workspace_file_id IS NULL AND NEW.workspace_base_revision IS NULL AND NEW.workspace_auto_capture = 0
    AND {_DELETED_CONVERSATION.format("OLD.conversation_id")}
)
BEGIN
    SELECT RAISE(ABORT, 'the turn workspace snapshot is fixed');
END;

CREATE TRIGGER clear_turn_workspace_on_delete AFTER UPDATE OF deleted_at ON conversations
WHEN OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL
BEGIN
    UPDATE turns SET workspace_file_id = NULL, workspace_base_revision = NULL, workspace_auto_capture = 0
    WHERE conversation_id = NEW.id
      AND (workspace_file_id IS NOT NULL OR workspace_base_revision IS NOT NULL OR workspace_auto_capture != 0);
END;
"""

MIGRATIONS: tuple[str, ...] = (V1, V2, V3, V4, V5, V6, V7, V8, V9, V10, V11, V12, V13, V14, V15, V16, V17, V18,
                               V19, V20, V21, V22, V23, V24, V25, V26, V27, V28, V29)
LATEST = len(MIGRATIONS)
_REBUILDS = frozenset({10, 14, 15, 18})  # versions that rebuild a table


def version(conn: sqlite3.Connection) -> int:
    """The schema version a database is at, without writing to it: 0 for a new database."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'").fetchone() is None:
        return 0
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Bring the database to LATEST. Returns the resulting version."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    if current > LATEST:
        raise StoreError(f"database schema v{current} is newer than this harness supports (v{LATEST})")
    for version in range(current + 1, LATEST + 1):
        if conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone() is not None:
            continue
        applied_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        record = f"\nINSERT INTO schema_migrations (version, applied_at) VALUES ({version}, '{applied_at}');\n"
        if version in _REBUILDS:
            try:
                _rebuild(conn, version, MIGRATIONS[version - 1] + record)
            except StoreError:
                if conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone() is not None:
                    continue
                raise
            continue
        script = "BEGIN IMMEDIATE;\n" + MIGRATIONS[version - 1] + record + "COMMIT;"
        try:
            conn.executescript(script)
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone() is not None:
                continue
            raise StoreError(f"migration v{version} failed: {exc}") from None
        if version == 16:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()  # v16 clears old snapshot text
    return LATEST


def _rebuild(conn: sqlite3.Connection, version: int, script: str) -> None:
    """Run a migration that rebuilds a table, as SQLite's procedure for other schema changes does: foreign
    keys off (they cannot be switched inside a transaction), the legacy rename (so triggers that name the
    rebuilt table keep naming it), and a foreign-key check before the commit."""
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    conn.execute("PRAGMA foreign_keys = OFF")
    # UNVERIFIED: that the legacy rename leaves other tables' triggers unchecked during the rename, so the
    # recreated triggers bind to the new table; exercised on SQLite 3.50.4 only (tests/test_exemplars.py).
    conn.execute("PRAGMA legacy_alter_table = ON")
    try:
        conn.executescript("BEGIN IMMEDIATE;\n" + script)  # left open for the check below
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise StoreError(f"migration v{version} failed: {len(broken)} foreign key(s) broken, first in "
                             f"table {broken[0][0]}")
        conn.execute("COMMIT")
    except BaseException as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(exc, StoreError):
            raise
        if isinstance(exc, sqlite3.Error):
            raise StoreError(f"migration v{version} failed: {exc}") from None
        raise
    finally:
        conn.execute("PRAGMA legacy_alter_table = OFF")
        conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
