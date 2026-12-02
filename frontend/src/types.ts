// Response shapes of the harness API, as tests/test_ui_fixtures.py records them.
// The interface shows the labels these carry; it never derives a count or a label itself.

export type Exactness = "exact" | "estimate";

/** A token count as the API types it: the label always carries the method and exactness. */
export interface Count {
  value: number;
  method: string;
  exactness: Exactness;
  label: string;
}

export interface Ref {
  id: string;
  revision: number;
  label: string;
  kind: string; // a note's kind, or exemplar
}

export type WebMode = "off" | "auto" | "on";

export interface BindingContext {
  capacity: number | null;
  working: number;
  soft: number | null;
  margin: number;
  output_reserve: number;
  input_allowance: number;
  // A detecting binding (T13a): where the capacity came from, and the profile the limits were cut from.
  capacity_source?: string;
  capacity_read_at?: string;
  profile_working?: number;
  profile_soft?: number | null;
  cut?: boolean;
}

/** What a detecting llama-server binding found loaded (T13a), as /props reported it. */
export interface LoadedModel {
  file: string;
  path: string;
  size_bytes: number | null;
  modified: string | null;
  build: string | null;
  template_sha256: string | null;
  request_model: string;
  capacity: number;
  slots: number | null;
  read_at: string;
}

export interface Binding {
  documents_enabled?: boolean;
  name: string;
  model_id: string | null;
  ready: boolean;
  problem: string | null;
  destination: string | null;
  input_counting: string | null;
  context: BindingContext | null;
  notes: string[] | null;
  endpoint?: string;
  detects: boolean;
  model: LoadedModel | null;
  counting_basis: string | null;
  // T47a: "mlx" for an MLX model folder on mlx_lm.server, "llama-server" with a [llama_server] section, else null.
  runtime?: string | null;
}

/** A detected model as a turn or attempt stored it (T13a). */
export interface ModelOnRecord {
  file: string;
  build: string | null;
  template_sha256: string | null;
}

export interface Probe {
  native: number;
  prompt_n: number;
  cache_n: number;
  matches: boolean;
}

export interface Verification {
  id: string;
  binding_name: string;
  model_path: string;
  model_file: string;
  file_size: number | null;
  file_mtime: string | null;
  build: string | null;
  template_sha256: string | null;
  outcome: "exact" | "mismatch" | "contradicted";
  dispatches: number;
  verified_at: string;
  contradicted_at: string | null;
  contradicted_turn_id: string | null;
  contradicted_attempt_id: string | null;
  basis: string;
  // T47b: "mlx" when the record's binding is an MLX binding (its prompt_n is computed, not reported).
  runtime?: "mlx" | "lamq" | "llama-server" | "unknown";
  probes: Probe[];
}

export interface VerifyResult {
  verification: Verification;
  binding: Binding;
}

/** What the serving process runs under (`GET /api/settings`): read-only; the settings are in the config file. */
export interface HarnessSettings {
  web: {
    online: boolean; // false: offline, no search and no page fetch leave the machine (T21)
    library: {
      roots: string[]; indexed: boolean; built_at: string | null; files: number; passages: number;
      file_code: string | null; // T35: how the index read code blocks (flat | kept); null: no index
      file_code_wanted: string; // what [web] file_code asks for; they differ until `library index` is run
    } | null;
    coverage_trigger: string;
    corroboration: string;
    query_form: string;
    selection: string;
    min_passage_words: number;
    entity_check: boolean;
    pronoun_subject: boolean; // T30
    release_model: boolean; // T28
    library_cue: string; // T33: factual | procedural
    unread_page: string; // T36: snippet | next_result
    fresh_pages: string; // T37: cached | recheck
    result_dates: string; // T37: off | snippets
  } | null; // null: no [web] section
  computed: string[]; // the kinds the harness answers itself (T25)
  context: { history_window: string; history_step: number; history_digest: boolean; evidence_fit: string }; // T29, T39
  changed: string[]; // T31: the values changed since the process started, e.g. "web.corroboration", "computed"
  started?: unknown; // what the process started with; shown nowhere yet
  preview?: { offered: boolean }; // T51a: true when config names the Step 0 record that allows the preview
}

/** What a turn with web work is doing before the model is called (T17c): `stage` events, before `turn`. */
export interface StageEvent {
  stage: "library" | "searching" | "searching_again" | "reading" | "waiting" | "fitting" | string;
  host?: string;
  pages?: number;
}

export interface Bindings {
  default: string | null;
  bindings: Binding[];
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  updated_at: string;
  project: string | null;
  memory_enabled: boolean;
  web_mode: WebMode;
  turns: number;
  answered: number;
  archived_at: string | null; // T16: set while it is archived
}

export interface ConversationPage {
  conversations: ConversationSummary[];
  next_cursor: string | null;
}

export interface Grant {
  host: string;
  granted_by: string;
  granted_at: string;
  revoked_at: string | null;
}

export interface SourceView {
  aliases: string[];
  url: string;
  title: string | null;
  snippet: boolean;
  stale: boolean;
  fetched_at: string | null;
  published: string | null;
  modified: string | null;
  dates: string;
}

export interface Passage {
  alias: string;
  text: string;
  truncated: boolean;
  supplied: boolean;
}

export interface SourceWithPassages extends SourceView {
  passages: Passage[];
}

export interface Flag {
  start: number;
  end: number;
  kind: string;
  detail: string;
}

export interface Check {
  checked: number;
  unsupported: number;
  uncited: number;
  unknown_citations: number;
  unsent_links: number | null; // null: not checked for links (a check stored before T18)
  single_source?: number; // cited sentences with a number one site alone carries (T22); absent before it
  unsupported_entities?: number; // names in cited sentences that are in nothing sent (T24); absent before it
  label: string;
  flags: Flag[];
}

export interface Citation {
  start: number;
  end: number;
  turn: number;
  alias: string;
  status: string; // current | earlier | unknown
  url: string | null;
  title: string | null;
}

/** One sentence of an answer, as the check cuts it, and what it cites (the proof view). Offsets are code points.
 * "cited": it names a source that was sent. "label": a heading or a line ending in a colon. "plain": neither.
 * It says what a sentence cites, never that the sentence is true. */
export interface Sentence {
  start: number;
  end: number;
  support: "cited" | "plain" | "label";
  cites: { turn: number; alias: string }[];
}

/** Which of the message's key terms the sent passages contain (T19); null: not recorded. */
export interface Coverage {
  passages: number;
  terms: { text: string; kind: string; hits: number; in: string[] }[];
  /** D9 trigger 2 fired on this turn (T19 Stage B, D29); absent when it did not or was off. */
  trigger?: { rule: string; form: "no_passages" | "boundary"; reason: string } | null;
  /** The origins of the passages sent: one name per site (T22); absent on turns stored before it. */
  sites?: string[] | null;
}

export interface WebRecord {
  mode: WebMode;
  searched: boolean;
  reason: string;
  query: string | null;
  provider_host: string | null;
  search_status: string;
  search_error: string | null;
  results: number | null;
  urls_supplied: number;
  pages_read: number;
  passages_sent: number;
  from_sources: boolean | null;
  no_source_reason: string | null;
  as_of_utc: string;
  coverage?: Coverage | null; // turns stored before v17 have none
  /** The local library's part of the turn (T21); null or absent when no library is configured. */
  library?: LibraryRecord | null;
  attachment?: AttachmentRecord | null; // T27
}

/** The file a turn's message was sent with (T27). `name` is null once its conversation is deleted. */
export interface AttachmentRecord {
  name: string | null;
  bytes: number;
  sha256: string;
  passages: number; // passages the file was cut into
  passages_sent: number;
  whole: boolean; // every passage was sent, in file order
  from_sources: boolean;
}

/** A file read and waiting for the conversation's next message (T27). Its text is not here. */
export interface PendingAttachment {
  name: string;
  bytes: number;
  sha256: string;
  passages: number;
  waits_s: number; // how long the server keeps it waiting
}

/** A turn's local-library lookup (T21): a status code and counts. */
export interface LibraryRecord {
  status: string; // searched | hosted | no_index | no_cue | no_allowance
  hits: number;
  files: number;
  passages_sent?: number;
  from_sources?: boolean | null;
  index_built_at?: string | null;
  built_at?: string | null;
  label?: string;
}

export type TurnFileRevision = { file_id: string; name: string; revision: number; edit_kind: string };

export interface Turn {
  id: string;
  seq: number;
  binding: string;
  model_id: string;
  notices: string[]; // e.g. a change of loaded model (T13a)
  destination: string | null;
  user_text: string;
  answer_text: string | null;
  answer_message_id: string | null;
  attempts_used: number;
  max_attempts: number;
  last_attempt_status: string | null;
  answered_by?: string | null; // T25: "controller:<kind>" when the harness computed the answer; null: a model
  continued?: number;
  can_continue?: boolean;
  answer_attempt_id?: string | null;
  answer_finish_reason?: string | null; // T51a: how the attempt that wrote the kept answer ended; "length": cut off
  max_output_tokens?: number; // T51a: the output cap frozen with the turn, a configured limit (not a count)
  memory_used: Ref[]; // notes and exemplars, told apart by kind
  pinned_used?: Ref[]; // T44: notes sent as pins; absent in views recorded before T44
  feedback: AnswerFeedback | null; // null: no stored answer
  web: WebRecord | null;
  sources: SourceView[];
  check: Check | null;
  citations: Citation[];
  sentences?: Sentence[]; // absent in views recorded before the proof view
  file_revision?: TurnFileRevision;
}

export type DocumentAction = "resume" | "retry" | "continue";
export interface DocumentJob {
  id: string;
  task: string;
  state: "outline" | "writing" | "complete";
  revision: number;
  draft: string;
  sections: { position: number; title: string; purpose: string; body: string | null }[];
  markdown: string;
  used: number;
  ceiling: number;
  position: number | null;
  actions: DocumentAction[];
  pending: string | null;
  running: boolean;
  blocked: string | null;
  last_outcome: string | null;
  problem: string | null;
}

export interface ActiveFileSummary { id: string; name: string; revision: number; updated_at: string }
export type WorkspaceUpdate =
  | { status: "applied"; mode: "patch" | "replace" | "continue"; file: ActiveFileSummary; previous_revision: number; blocks_applied: number; lines_added: number; lines_removed: number; diff?: string; complete?: boolean }
  | { status: "created"; file: ActiveFileSummary; mode?: "continue"; complete?: boolean; lines_added?: number }
  | { status: "failed"; error: string; file_id?: string; name?: string; revision?: number }

export interface Conversation {
  document?: DocumentJob;
  id: string;
  title: string | null;
  system_prompt: string | null;
  created_at: string;
  updated_at: string;
  project: string | null;
  memory_enabled: boolean;
  web_mode: WebMode;
  grants: Grant[];
  turns: Turn[];
  archived_at?: string | null; // T16
  active_file?: ActiveFileSummary | null;
  attachment?: PendingAttachment | null; // T27: the file waiting for the next message
  deleted_at?: string | null; // T16: a deleted conversation answers 410, so this is null on every one shown
  lines?: string[];
}

/** What deleting a conversation would leave in memory, and where its turns went (T16). */
export interface DeletionPreview {
  turns: number;
  notes: number;
  examples: number;
  hosts: string[]; // hosted destinations that received a turn; empty when every turn stayed local
  combined_files?: number;
}

/** DELETE /api/conversations/{id}, as the server did it (T16). */
export interface DeletionResult {
  deleted: string;
  turns: number;
  messages_cleared: number;
  snapshots_cleared: number;
  snapshots_kept: number;
  notes_kept: number;
  examples_kept: number;
  forgotten: number;
  server_cache_erased: boolean;
  lines: string[];
}

/** Correct or Mark good (T12a), as stored: references only, never text. */
export interface Feedback {
  id: string;
  feedback_type: "correction" | "approval";
  saved_as: "note" | "exemplar";
  memory_id: string;
  message_id: string;
  turn_id: string;
  attempt_id: string;
  conversation_id: string;
  binding_name: string;
  model_id: string;
  created_at: string;
}

/** A stored answer's feedback, and the API's reason each action would be refused now (null: offered). */
export interface AnswerFeedback {
  given: Feedback[];
  correct_refused: string | null;
  mark_good_refused: string | null;
}

export interface FeedbackSaved {
  feedback: Feedback;
  memory: MemoryItem;
}

export interface MemoryItem {
  id: string;
  short_id: string;
  kind: string;
  project: string | null;
  scope: string;
  original_text: string | null;
  original_language: string | null;
  canonical_text_en: string | null;
  aliases: string[];
  provenance: string;
  source_conversation_id: string | null;
  source_deleted: boolean; // T16: its source conversation was deleted
  status: string;
  revision: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  canonical_derived: boolean;
  aliases_derived: boolean;
  written_by_job: string | null;
  undoable: boolean;
  // An exemplar's (T12a); null on a note. original_text is its answer.
  request_text: string | null;
  applicability: string | null;
  source_message_id: string | null;
  outcome: "corrected" | "approved" | null;
  feedback: Feedback | null; // the feedback that saved it
  pinned?: boolean; // T44: sent with every turn in its scope; absent before T44
  pin_usage?: PinUsage; // T44: on a pin or unpin response, the note's scope after it
  lines?: string[];
}

/** T44: a scope's pinned text, in characters of the notes' own text (never tokens), and its limit. */
export interface PinUsage {
  project: string | null;
  scope: string;
  used: number;
  limit: number;
  pinned: number;
  unit: "characters";
}

export interface PinUsageList {
  scopes: PinUsage[];
}

export interface Revision {
  revision: number;
  reason: string;
  payload: Record<string, unknown> | null;
  created_at: string;
  job_id: string | null;
  restores: number | null;
  source: string; // user | maintenance | undo
}

export interface MemoryDetail extends MemoryItem {
  revisions: Revision[];
}

export interface MemoryList {
  synthetic: boolean;
  memory: MemoryItem[];
}

export interface Candidate {
  id: string;
  short_id: string;
  scope: string;
  project: string | null;
  conversation_id: string;
  kind: string;
  text: string | null;
  status: string;
  memory_id: string | null;
  created_at: string;
  decided_at: string | null;
  source_text: string | null;
  model_id: string;
  label: string;
}

export interface ApiError {
  code: string;
  message: string;
  host?: string;
  exit_status?: number | null; // a failed start (T13b)
  log?: string[];
}

/** A GGUF file in a configured folder (T13b). */
export type LocalRuntime = "llama-server" | "mlx" | "lamq";
export type ThinkingMode = "default" | "off" | "on" | "budget" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";
export interface ThinkingChoice { mode: ThinkingMode; tokens?: number }

export interface LocalModel {
  thinking_modes?: ThinkingMode[];
  backend?: "nari"; // a separate executable using the llama-server protocol
  compatibility?: {
    status: "recognized" | "blocked" | "unknown";
    architecture: string | null;
    message: string;
  };
  runtime?: LocalRuntime;
  path: string;
  name: string;
  folder: string;
  size_bytes: number;
  parts: number | null;
  parts_found: number | null;
  loaded: boolean;
}

/** What answers on the managed binding's port, and who started it. */
export interface ServerState {
  thinking?: ThinkingChoice;
  backend?: "nari";
  started_by: "app" | "earlier" | "other" | "you" | null;
  stoppable_external?: boolean;
  answering: boolean;
  serving: string | null;
  serving_file: string | null;
  pid: number | null;
  started_at: string | null;
  command: string[] | null;
  log: string;
}

export interface ServerExit {
  pid: number;
  model: string;
  status: number;
  at: string;
  log: string[];
  note: string;
}

export interface ManagedServer {
  runtime?: LocalRuntime;
  binding: string | null;
  server: ServerState | null;
  exited: ServerExit | null;
}

export interface LocalModels extends ManagedServer {
  servers?: ManagedServer[];
  configured: boolean;
  folders: string[];
  problems: string[];
  loading: string | null;
  models: LocalModel[];
}

export interface ModelLoaded {
  loaded: string;
  lines: string[];
  binding: Binding;
  local_models: LocalModels;
}

export interface ServerStopped {
  lines: string[];
  local_models: LocalModels;
}

export interface Job {
  id: string;
  kind: string;
  scope_key: string;
  after_event: number;
  through_event: number;
  status: string;
  finished_at: string | null;
  error: string | null;
}

export interface ScopeBacklog {
  scope_key: string;
  pending_events: number;
  pending_notes: number;
  oldest_pending_at: string | null;
  waiting_for_change: boolean;
}

export interface DeriveResult {
  memory_id: string;
  outcome: string;
  detail: string | null;
}

export interface ExtractResult {
  message_id: string;
  outcome: string;
  stored: number;
  duplicate: number;
  suppressed: number;
  ungrounded: number;
  over_limit: number;
  detail: string | null;
}

export interface Maintenance {
  configured: boolean;
  binding: string | null;
  destination: string | null;
  problem: string | null;
  paused: boolean;
  state: string;
  running: { kind: string; job: Job; notes: number; notes_done: number } | null;
  pending_events: number;
  oldest_pending_age_s: number | null;
  scopes: ScopeBacklog[];
  last_committed: Job | null;
  last_failed: Job | null;
  last_error: string | null;
  last_results: DeriveResult[];
  extraction: {
    configured: boolean;
    problem: string | null;
    max_candidates_per_message: number | null;
    pending_messages: number;
    pending_candidates: number;
    oldest_pending_age_s: number | null;
    scopes: ScopeBacklog[];
    last_committed: Job | null;
    last_failed: Job | null;
    last_results: ExtractResult[];
  };
}

export interface ServerCounts {
  prompt: number | null;
  cached: number | null;
  generated: number | null;
  label: string;
}

export interface AttemptDiagnostics {
  id: string;
  seq: number;
  status: string;
  finish_reason: string | null;
  interrupted: boolean | null;
  error_kind: string | null;
  error_message: string | null;
  http_status: number | null;
  reported_model: string | null;
  delivered_chars: number | null;
  started_at: string | null;
  finished_at: string | null;
  wall_s: number | null;
  admitted_input: Count | null;
  input: Count | null;
  output: Count | null;
  context_exchanges: number | null;
  context_left_out: number | null;
  server: ServerCounts | null;
  memory_sent: Ref[];
  pinned_sent?: Ref[]; // T44
  model: ModelOnRecord | null;
  no_lookup_note: boolean | null; // T18; null: not recorded (an attempt stored before v15)
  answered_by?: string | null; // T25: null when a model answered
}

export interface Diagnostics {
  turn_id: string;
  conversation_id: string;
  seq: number;
  binding: string;
  model_id: string;
  model: ModelOnRecord | null;
  notices: string[];
  destination: string | null;
  budget: { max_continuations?: number; max_attempts: number; max_output_tokens: number; attempt_deadline_s: number };
  context: {
    working: number;
    soft: number | null;
    margin: number;
    output_reserve: number;
    input_allowance: number;
    memory_limit: number | null;
    exemplar_limit: number | null;
    evidence_limit: number | null;
  } | null;
  wall_time: string;
  attempts: AttemptDiagnostics[];
}

// --- the turn stream (server-sent events) ---

export interface WebPack {
  mode: WebMode;
  searched: boolean;
  reason: string;
  query: string | null;
  provider_host: string | null;
  search_status: string;
  search_error: string | null;
  results: number | null;
  sources: SourceView[];
  from_sources: boolean | null;
  no_source_reason: string | null;
  coverage?: Coverage | null;
  library?: LibraryRecord | null; // T21
  attachment?: AttachmentRecord | null; // T27
  label: string;
  lines: string[];
  note: string | null;
}

export interface TurnEvent {
  conversation_id: string;
  turn_id: string;
  attempt_id: string;
  attempt: number;
  max_attempts: number;
  binding: string;
  model_id: string;
  model: ModelOnRecord | null;
  notices: string[];
  destination: string;
  answered_by?: string | null; // T25: the harness computes this attempt; no model is called
  context: string | null;
  input: Count | null;
  memory: { used: Ref[]; label: string; exemplars: Ref[]; exemplar_label: string } | null;
  // T44: the pinned notes sent, what the block added, or why none went; label null: the scope has none.
  pinned?: { sent: Ref[]; label: string | null; tokens: Count | null } | null;
  web: WebPack | null;
  notes: string[];
}

export interface UsageEvent {
  input: Count | null;
  output: Count | null;
}

export interface EndEvent {
  status: string;
  summary: string;
  warnings: string[];
  finish_reason: string | null;
  interrupted: boolean;
  /** False on a completed attempt with no text (T14): the turn stays unanswered and Retry may answer it. */
  answer?: boolean;
  error: { kind: string; message: string } | null;
  check?: Check | null;
  citations?: Citation[];
  sentences?: Sentence[];
  workspace_update?: WorkspaceUpdate;
}

export type StreamEvent =
  | { event: "turn"; data: TurnEvent }
  | { event: "stage"; data: StageEvent } // T17c: before `turn`, only on a turn with web work
  | { event: "refused"; data: { status: number; error: ApiError } } // T17c: refused after its first stage
  | { event: "started"; data: { attempt_id: string } }
  | { event: "text_delta"; data: { text: string } }
  | { event: "usage"; data: UsageEvent }
  | { event: "progress"; data: { reasoning_chars: number } } // T17b: the model is thinking; a count, never the text
  | { event: "completed" | "failed" | "cancelled"; data: EndEvent }
  | { event: "error"; data: { message: string } };
