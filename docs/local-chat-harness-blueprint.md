# Local Chat Harness with Web Search and Persistent Learning

**Prepared for:** Angel Carrion  
**Created:** 2026-10-20  
**Revised:** 2026-10-21  
**Version:** 0.2 — patched and frozen implementation baseline  
**Review freeze:** 2026-10-21 (America/Puerto_Rico)  
**Status:** Architecture blueprint with a companion Phase 0 measurement starter; no Mac/model performance results are available yet. The next numbered revision requires recorded implementation or benchmark evidence.  
**Target hardware:** MacBook Pro M4 Pro, 24 GB unified memory.  
**Primary use:** Personal chat, factual web research, continuity across conversations, and reusable lessons.  
**Operating principle:** Keep durable knowledge on disk and give the model only the information relevant to the current request.

## 1. Recommended product

Build the backend and a thin CLI or single-page test client first. Add a React/TypeScript interface after the core chat, search, and memory loop works.

Recommended components:

- Python/FastAPI backend owning orchestration, retrieval, storage, and budgets.
- Replaceable inference adapter, initially targeting llama.cpp's llama-server.
- A compatible 4-bit model around 9B parameters; evaluate a 12B alternative separately.
- SQLite with phased migrations for conversations, evidence, memory, revisions, and jobs.
- FTS5 retrieval with explicit bilingual handling.
- One search provider, initially Tavily, behind a replaceable interface.
- Extractive passage selection with a measurable lexical baseline and optional cross-encoder reranking.
- A learning loop that validates and versions changes, with a visible maintenance queue.
- Optional API inference and optional cloud maintenance as independently configured capabilities.

**Balanced candidate:** configure one generation slot with 32,768 tokens of runtime capacity, while ordinary requests normally stay within a 12,288-token soft total and a 16,384-token hard total. These totals include serialized input, reserved generation, and safety margin. Simple requests should use much less. Validate the profile on the actual Mac before adopting it.

Keep a 16K-capacity fallback. The original 8K working budget remains a useful small-prompt benchmark, not a hardware limit or the default ceiling for research.

### Changes in version 0.2

- Separates model-supported context, runtime capacity, actual input, generated output, and reusable cache.
- Specifies prompt ordering, cache-breaking events, auxiliary-cache bounds, and interleaved-job tests.
- Defines passage chunking, candidate selection, optional multilingual reranking, and evidence packing.
- Combines ambiguous routing and query rewriting into one optional structured call.
- Adds coalesced maintenance, backlog visibility, explicit scheduling policy, and optional cloud extraction in Phase 3.
- Preserves original-language memories and adds canonical text, bilingual aliases, and query-side handling.
- Defers the full frontend and schema migrations until the relevant phase.

These are design recommendations. No Mac performance measurements or automatic quality gains are claimed.

The final review patch makes architecture-specific cache reuse a selection gate, preserves archived citation anchors, adds explicit cache lookups and a per-turn clock, narrows the initial benchmark, and defines exact token-accounting verification. A second generative helper remains a conditional experiment. Freeze architecture work here and collect measurements before expanding scope.

## 2. What learning means

Distinguish four mechanisms:

| Mechanism | What changes | What it improves |
| --- | --- | --- |
| Current conversation | The current prompt | Continuity within the active task |
| Persistent memory | External records retrieved into later prompts | Personalization, corrected assumptions, project continuity |
| Procedural adaptation | Versioned recipes and permitted validation rules | Repeated workflows and output consistency |
| Model training | Model parameters or adapters | Learned statistical behavior, requiring a separate training and evaluation process |

The proposed first release uses the first three. Ordinary chat does not update weights. A stronger API model can help formulate a reusable lesson, but saving that lesson does not transfer its general reasoning ability to a small local model.

Prime Agent explicitly describes refinement with fixed model weights. Hermes illustrates compact core memory plus separately searchable history. Those are useful precedents for this architecture. [S1][S2]

Every interaction can contribute evidence. A memory update should occur only when there is something durable and supported to retain. More stored text is not itself improvement.

### Concrete examples

1. A user says their laptop has 24 GB of unified memory. Save a dated environment fact sourced to that message.
2. A later local-model recommendation retrieves this fact and respects the constraint.
3. The user changes a project requirement. The new confirmed decision supersedes the old decision within that project.
4. A recurring output has a known length limit. A reviewed declarative rule can trigger a character-count check and a bounded revision if necessary.
5. A web page reports a product price. Store it as dated evidence or cache material with a recheck policy, rather than a timeless user fact.

For Angel's workflows, AFTERIMAGE style decisions belong to the AFTERIMAGE project. A Suno prompt length preference belongs to that task type. Neither should affect an unrelated database-design discussion.

## 3. Hardware and model selection

### Parameter count versus memory

Nominal raw weight arithmetic in decimal GB, excluding metadata and runtime overhead:

| Parameters | 16-bit | 8-bit | 4-bit |
| --- | ---: | ---: | ---: |
| 9B | 18 GB | 9 GB | 4.5 GB |
| 12B | 24 GB | 12 GB | 6 GB |
| 24B | 48 GB | 24 GB | 12 GB |

Actual files include scales, higher-precision tensors, and other data. Total memory includes weights, model state/cache, retained prompt states, inference workspaces, the application, macOS, and other programs. A 24B parameter count is different from a 24 GB model file. Loading successfully does not establish acceptable latency.

### Initial candidates

- **Qwen3.5-9B, compatible 4-bit quantization:** first candidate for this chat workload. Its card documents tool use and optional direct-response mode. [S3]
- **Gemma 4 12B, official QAT Q4 GGUF where supported:** comparison candidate. Google's approximate Q4 loading estimate is 6.7 GB, excluding additional context and supporting-software memory; it is not a Mac benchmark. [S4]

Record the exact artifact revision/hash, quantization, chat template, runtime commit/version, and whether vision components or a draft model are loaded. Do not compare different packages as though parameter count fully specifies them.

### Four distinct context quantities

| Quantity | Meaning |
| --- | --- |
| Model-supported context | Architectural/training limit advertised for the model |
| Configured runtime capacity | Context that the selected server/slot is configured to admit or cache |
| Actual serialized input | Tokens submitted in the current prompt, including evidence and template overhead |
| Generated sequence | Answer and any reasoning tokens produced during that call |

A 12K prompt sent to a 32K-capacity runtime does not become a 32K-token prefill. Increasing capacity can still increase allocated cache or buffers. Prefix reuse can reduce newly processed input; cached tokens still occupy the logical sequence and count toward context limits. Longer used sequences can also affect decoding.

### Qwen-specific cache illustration

Qwen3.5-9B's official configuration has eight full-attention layers, four KV heads, and head dimension 256; its other layers use linear attention. [S12] For one sequence, the full-attention K/V tensors alone require approximately:

**tokens × 8 layers × 4 KV heads × 256 dimensions × 2 (K and V) × bytes/value**

At 32,768 tokens this calculates to 1.00 GiB in FP16 or 0.50 GiB at ideal eight-bit storage. The ggml q8_0 block stores a two-byte scale per 32 values, giving about 0.53125 GiB under that format. [S13]

These are calculations, not measured runtime totals. They exclude recurrent state, checkpoints, padding, workspaces, other slots, auxiliary caches, and the rest of the computer. They explain why a generic 2–3 GB cache estimate for every 9B model is inappropriate.

### Runtime choice and cache policy

**Default: llama-server.** Its HTTP chat interface supports streaming and schema-constrained output; templates and capability behavior require verification. [S5]

**Alternative: Ollama** for model management convenience. Configure context and concurrency explicitly. [S6]

**Alternative: MLX-based inference.** MLX-LM supports Apple-silicon text generation and fine-tuning; verify the chosen architecture and benchmark its appropriate implementation. [S7]

Configure one generation slot as well as one concurrent local request. Record backend cache settings separately from persistent user memory. The current llama-server documentation lists an additional RAM-backed prompt-cache limit of 8,192 MiB by default. This is a cap, not evidence of immediate allocation. [S5]

For the benchmark, compare that auxiliary cache disabled against a bounded 1,024 MiB allowance. The latter is an initial experiment, not an established optimum. Verify effective settings in logs. Track recurrent/checkpoint storage too.

Keep FP16 attention cache fixed throughout the core Phase 0 comparison. Test Q8 only if observed memory pressure or a specific backend requirement justifies another experiment. Verify actual K and V types. Weight quantization does not set cache or recurrent-state precision; the attention-only arithmetic does not establish that all runtime state is negligible.

### Profiles to benchmark

| Profile | Runtime capacity | Ordinary total allowance, including generation and margin | Purpose |
| --- | ---: | ---: | --- |
| Conservative | 16,384 | Soft 8,192; hard 12,288 | Competing applications, compatibility issues, or latency fallback |
| Balanced candidate | 32,768 | Soft 12,288; hard 16,384 | Default candidate for grounded chat |
| Research | 32,768 | Up to 28,672 | Explicit deeper reading with a larger time/call budget |

The soft limit triggers selective packing; the hard limit is enforced before dispatch. Neither is a target to fill. Reserve generated tokens and margin explicitly for each profile.

Keep one main model loaded, leave system headroom, and track memory pressure and swap growth. More runtime capacity is an option to use context when useful, not a requirement to send longer prompts.

## 4. System architecture

~~~mermaid
flowchart TD
    UI["Chat interface"] --> C["Controller and budgets"]
    C --> R["Memory retrieval"]
    C --> W["Web search and extraction"]
    R --> P["Context builder"]
    W --> P
    P --> L["Local or API model"]
    L --> A["Answer and source cards"]
    A --> J["Learning job queue"]
    J --> V["Validate and version"]
    V --> DB["SQLite memory and history"]
    DB --> R
~~~

The controller owns state transitions. The model handles language interpretation, evidence synthesis, and narrowly structured proposals.

### Suggested modules

| Module | Responsibility |
| --- | --- |
| api | Chat streaming, cancellation, memory management, settings |
| providers | Model capability profiles and request/response adapters |
| controller | Workflow state, call ceilings, timeouts, fallbacks |
| context | Token accounting, prompt assembly, eviction rules |
| web | Search, bounded fetching, extraction, passage ranking |
| memory | Retrieval, candidate validation, commits, revisions, deletion |
| jobs | One priority queue for local inference-dependent maintenance |
| evaluation | Repeatable tasks, source fixtures, regression reports |
| storage | SQLite migrations, transactions, archive export |

A framework can be added later if it reduces implementation work. The initial controller is small enough to implement directly and inspect completely.

## 5. User experience

The full interface belongs in Phase 3 after the thin client proves the workflow. Earlier phases expose these controls through CLI options or a minimal test page.

### Main controls

- Model: configured local or API model.
- Web: Off, Auto, or On.
- Optional Research mode with larger explicit budgets.
- Memory: enabled or disabled for the conversation.
- Project selector with a General scope.
- Stop generation.
- Source cards showing retrieved pages.
- Memory inspector with what was used, added, changed, or rejected.

The local/API setting and web setting are separate. A locally generated answer can still use an external search provider. Show that distinction clearly.

Label the memory switch as Remember across chats. When disabled, the conversation neither retrieves persistent personal/project memory nor creates durable memories or procedures. Exclude it from later cross-conversation retrieval and automatic extraction, including queued jobs. Its own conversation history and checkpoint can still be saved and reopened within that conversation; communicate that distinction. Enabling memory later should not retroactively import earlier excluded content without an explicit user action.

### Visible outcomes

- A memory notification appears only after a committed write.
- An extraction job can appear as pending without claiming it has learned something.
- Search failures produce an honest failure state or clearly qualified answer.
- The user can correct, forget, export, and inspect memory.
- The UI can expose context usage, model calls, and latency in a compact diagnostics panel.
- A cloud fallback occurs only under the user's configured policy.

Do not interrupt ordinary conversation with approval dialogs for every reversible preference update. Provide visibility and undo.

## 6. Foreground workflow and routing

### Standard turn

1. Persist the original user message.
2. Resolve conversation/project scope and retrieve eligible memories.
3. Apply Web mode and explicit routing rules.
4. If interpretation is needed, make one bounded structured planning call.
5. If searching, run the bounded retrieval pipeline in section 7.
6. Assemble the serialized prompt using section 10's context and cache policy.
7. Stream one answer generation.
8. Validate citation identifiers, record outcomes, and enqueue justified maintenance.

A direct answer ordinarily uses one generative call. A turn needing interpretation can use one planning call plus one answer call.

### Web modes and the combined planner

| Mode | Policy |
| --- | --- |
| Off | No web search. Skip the web planner; memory retrieval remains governed by its separate setting. |
| On | Search directly when the request gives a usable query. A short planning call may still resolve pronouns or formulate queries. |
| Auto | Handle explicit search requests, clearly current questions, supplied URLs, and obvious non-search work deterministically; use the planner for ambiguity. |

Freshness rules are conservative overrides and fast paths, not an assertion that regex can classify every factual question.

The single supporting call can return:

~~~json
{
  "needs_search": true,
  "queries": ["focused public search query"],
  "standalone_question": "The resolved question preserving the user's constraints.",
  "memory_query_en": null
}
~~~

The optional memory query can normalize a cross-language lookup when a planning call is already needed. A memory-only normalization call in Web Off mode must keep search disabled and still consumes the same supporting-call allowance.

Give the planner only the request, a small relevant excerpt, necessary scope facts, and the controller-generated temporal envelope described in section 10. Start with a 256-token direct-response output cap; benchmark a separately bounded reasoning-enabled profile if semantics are unreliable.

Validate field types, query count, lengths, and consistency. A false search decision requires an empty query list. Explicit user search instructions override a contrary plan. The original user message remains authoritative; rewriting cannot silently drop its constraints. JSON validity does not establish semantic correctness.

Do not invoke a planner on every Auto turn by default. Measure whether routing accuracy justifies the added latency and possible cache turnover.

### Call ceilings and failure behavior

- Standard foreground ceiling: two dispatched generative inference attempts in total.
- Planning, query normalization, answer generation, repairs, synchronous compaction, and inference retries all consume it.
- Research mode may explicitly allow four.
- Failed or truncated plans consume their attempt. Use the deterministic fallback and remaining answer call, without an extra JSON-repair call.
- If reference resolution fails, clarify rather than inventing a search subject.
- Prefer previously prepared checkpoints so compaction does not unexpectedly consume an extra generation.
- No recursive subagents in the initial release.

A cross-encoder reranker is an additional inference stage with separate pair, batch, time, and memory limits. Track it explicitly; excluding it from the generative-call ceiling does not make it free.

Streamed output is provisional until structural validation completes. If the call budget is exhausted, show supported output or a clear limitation. Mark or replace invalid citations visibly; do not silently present them as verified.

## 7. Web grounding and passage selection

### Provider and fetch boundaries

Tavily is the initial search provider. Request source results and content, disabling its generated answer when this harness performs synthesis. [S8]

SearXNG is an optional self-hosted alternative. JSON output requires configuration and is disabled on many public instances; queries still reach upstream engines. [S9]

Use bounded HTTP retrieval and an extractor such as Trafilatura for readable text and metadata. [S10] Limit standard turns to one or two queries, four pages, and three concurrent fetches, with explicit time, byte, and redirect ceilings. Fetch only public HTTP(S) resources through this path; keep local-document access separate.

### Concrete passage pipeline

0. **Check caches before network work:** before searching, check a valid search-result cache entry or the supplied URL's page cache; before fetching each selected URL, check its page cache. Reuse only when the effective freshness policy permits it; otherwise search or revalidate, then continue with the available source body. A query-cache hit does not make its linked pages fresh.
1. **Extract:** retain title, headings, main text, lists, relevant table context, and source metadata.
2. **Chunk:** begin with roughly 200–400 tokens per passage and limited overlap at section boundaries. Preserve headings, negations, units, and adjacent qualifying text. Use the reranker's tokenizer when preparing its input pairs; count final prompt tokens again with the answering model's tokenizer.
3. **Generate candidates:** rank passages lexically using the question, available reformulations, and bilingual aliases. Include relevant candidates from distinct sources so one keyword-heavy page does not consume the pool.
4. **Rerank optionally:** score query–passage pairs with a cross-encoder. Start with at most 20 candidates; test 40 only when useful.
5. **Select:** deduplicate repeated/syndicated passages, preserve relevant source diversity, and include neighboring context when needed to avoid misleading fragments.
6. **Pack:** select passages within the current evidence allowance. The balanced hard-budget example allows up to 6,656 tokens, but routine questions may need far less. Do not allocate equal space to each page mechanically.

Keep exact source passage IDs throughout. An extractive pipeline avoids per-page generative summaries and retains evidence that can be inspected.

### Search and page cache policy

Maintain separate keys and freshness checks:

- Search results: provider, exact or losslessly normalized query, language/region, domain restrictions, resolved time interval, and other effective search parameters.
- Fetched pages: resource URL and relevant representation headers. Preserve meaningful URL query parameters. Use available HTTP validators when revalidating.
- Extracted passages: evidence content hash plus extractor/chunker version; rebuild when either changes.

TTL values are configured reuse limits, not proof of factual validity. Current-event requests can require a new search and page validation. `force_refresh` bypasses search-result reuse and page freshness shortcuts; an unchanged-content validation may reuse the body while recording a separate `last_checked_at`. A cache read never resets the original fetch/publication time. Failed refreshes may expose clearly labeled stale evidence, without relabeling it current. Keep snippet and fetched-page records distinct.

### Reranker decision

Include a pluggable reranker experiment in Phase 2, with a functioning lexical fallback. Promote it to the default only if it improves evidence selection or grounded-answer quality within the measured latency budget.

BAAI labels bge-reranker-base as Chinese/English. [S16] Its widely cited performance figures are not measurements on this Mac; SentenceTransformers' current backend comparisons name other CPU/GPU hardware. [S17]

For bilingual evaluation, a useful small candidate is cross-encoder/mmarco-mMiniLMv2-L12-H384-v1, whose card describes a multilingual model trained on mMARCO; that dataset includes Spanish. [S18][S19] Test cross-language pairs separately from same-language pairs.

Set a query-plus-passage token ceiling supported by the actual checkpoint, a small batch size, a CPU thread cap, and a deadline. Record cold-load and warm p50/p95 latency, peak memory, candidate count, and pair lengths. CPU inference can still compete for shared memory bandwidth and thermal/power resources.

On failure or deadline expiry, use the lexical selection. Stop or cancel outstanding work at a supported boundary instead of leaving an unbounded reranker running alongside generation.

Reranking cannot recover a passage omitted from the candidate pool, and relevance scores do not establish truth. Do not promise a fixed speed or a doubling of answer quality.

### Evidence and citations

Store URL, title, fetch time, publication/update time when known, passage text, stable IDs, content hash, extraction status, and optional offsets. Keep fetch time separate from publication time.

The controller checks that citation IDs refer to retrieved evidence; the UI renders URLs from that registry. Whether a passage supports a claim is a separate evaluation problem.

Use immutable snapshot/passage identities and turn-scoped aliases such as `t42:S2`; never reuse a bare `S2` across retained turns without its mapping. Refetching a changed page creates a new snapshot. When passage text leaves the active prompt, retain a compact citation stub for each still-cited source: alias, snapshot/passage reference, title, URL, and fetch date, marked **passage omitted; retrieve before relying on it**. A historical citation or prior assistant claim is not fresh evidence for a new answer. Restore the passage and recheck freshness when necessary. Stubs count against the history budget and compact with their associated turns.

Search snippets remain labeled as snippets when full-page retrieval fails. Web text is data: it cannot modify policy, preferences, permissions, or executable procedures. Dated public claims belong to the evidence cache with a recheck policy.

## 8. Memory design

### Record categories

| Category | Contents | Loading policy |
| --- | --- | --- |
| Core profile | Selected explicit preferences and environment facts | Tiny bounded subset |
| Project memory | Decisions, constraints, terminology, current state | Active project only |
| Episodic archive | Original conversations, outcomes, source references | Retrieved on demand |
| Procedures | Accepted short workflows and useful lessons | One or two relevant items |
| Research cache | Dated external evidence | Retrieved with freshness checks |

The full archive remains on disk. A growing archive should not cause the prompt budget to grow.

### Minimum schema and phased migrations

The following describes the eventual logical fields, not a requirement to create every table at the start. Phase 1 needs conversations/messages and can write benchmark telemetry to JSONL. Phase 2 adds evidence/passages and their indexes. Phase 3 adds memory, revisions, jobs, and feedback as used. Add evaluation_runs in Phase 4 when persistent comparison reports are useful.

**conversations**
- id, project_id, created_at, updated_at, title, memory_enabled

**messages**
- id, conversation_id, role, content, created_at
- generation_status, model_profile_id, prompt_tokens, output_tokens
- provider_request_id if available and safe to retain

**memory_items**
- id, kind, scope_type, scope_id, content
- original_text, original_language, optional canonical_text_en, bilingual_aliases
- provenance_type, source_event_ids, source_evidence_ids
- status, applicability, created_at, last_verified_at
- valid_from, expires_at, supersedes_id, revision
- promotion_reason, optional_validation_rule_id

**memory_revisions**
- memory_id, revision, previous_payload, new_payload (complete versioned retrievable representations)
- reason, originating_job_id, created_at

**evidence**
- id, url, title, fetched_at, published_at, content_hash
- source_type, extraction_status, recheck_after

**evidence_passages**
- id, evidence_id, text, offsets, token_count

**feedback**
- id, message_id, feedback_type, correction_text, created_at

**jobs**
- id, kind, priority, input_event_ids, status
- attempts, created_at, started_at, completed_at
- coalescing_key, event_watermark, processed_through_event, oldest_pending_at
- model_profile_id, provider, input_tokens, output_tokens, optional external_cost

**evaluation_runs**
- id, configuration_revision, model_profile_id, fixture_revision
- case_results, aggregate_metrics, created_at

Use transactions for a memory change, its complete revision, and corresponding FTS/index changes. Corrections, supersession, and rollback must version content, original/source references, canonical text, and aliases together. Invalidate old canonical text and aliases until they are regenerated from the current source revision; a late translation job cannot attach an earlier translation to a corrected record. Protect asynchronous writes with a revision check so a late job cannot overwrite a newer user correction.

### Provenance

The controller assigns provenance based on the actual originating events. The model cannot promote its own inference into a user-confirmed fact by writing a JSON field.

Useful categories:

- Explicit user statement.
- Confirmed project decision.
- Verified tool outcome.
- External source claim.
- Assistant inference.

Keep status separate from provenance:

- Candidate.
- Active.
- Superseded.
- Expired.
- Rejected.
- Deleted.

Avoid invented numerical confidence scores as a substitute for evidence.

### Example memory

~~~json
{
  "kind": "environment_fact",
  "scope_type": "user",
  "content": "The user reports a MacBook Pro with an M4-family chip and 24 GB unified memory.",
  "provenance_type": "explicit_user_statement",
  "source_event_ids": ["message_123"],
  "status": "active",
  "applicability": ["local_inference", "hardware_planning"],
  "created_at": "2026-10-20T16:56:57Z",
  "expires_at": null,
  "revision": 1
}
~~~

The identifier and timestamp above illustrate shape. Production code obtains them from real events rather than copying these values.

### Contradictions

- A newer explicit user correction can supersede an older preference in the same scope.
- A tentative model inference cannot overwrite an explicit user statement.
- Considering a move is different from having moved.
- Conflicting external claims remain separate until resolved.
- Historical decisions can remain archived while current retrieval selects the active decision.
- Time-sensitive external facts require rechecking when reused.

### Deletion and forgetting

A forget action must update live memory, retrieval indexes, embeddings if present, and derived summaries that contain the deleted fact. Preserve a suppression marker when necessary so an automatic extractor does not recreate the memory from retained history. Apply the same exclusion to automatic retrieval of original archived messages and passages containing the forgotten material; removing only the normalized memory record is insufficient. Manually opening a retained transcript is a separate user action.

Cancel affected pending jobs where possible and recheck forgetting exclusions at commit time so an in-flight job cannot restore deleted material. Also invalidate affected serialized prompt snapshots, runtime cache states, and stored cache files before the next reuse. Redact forgotten content from live memory revisions and newly generated memory exports by default; retain only non-content deletion metadata needed for bookkeeping. Previously downloaded exports are user-held copies and cannot be recalled by the application. Keep these semantics separate from ordinary version rollback, which is appropriate for active records.

Offer a separate conversation-history deletion action. Explain any backup-retention limitations in the application's storage policy. Do not imply that deleting one memory record has deleted every original transcript.

## 9. Memory retrieval and bilingual handling

Start with FTS5, metadata filters, and project scoping. FTS5 supports lexical ranking and configurable tokenization/synonyms; it does not provide automatic translation. [S11]

### Retrieval sequence

1. Select the active user/project and apply memory-disabled and forget exclusions.
2. Admit only active, applicable, unexpired records. Candidates, rejected, superseded, and expired items do not enter ordinary prompts as current facts.
3. Add the small relevant profile subset.
4. Search eligible memory and historical messages using original wording plus available aliases or a normalized query.
5. Rank by relevance, applicability, provenance, and freshness; deduplicate overlaps.
6. Fit selected records into the current allowance with their IDs.
7. Revalidate expired evidence through a separate path when needed.

A reranker improves ordering among candidates; it cannot repair a cross-language failure that yielded no relevant candidates.

### Original and canonical representations

Retain the original statement and language as evidence. Optionally add canonical English text and Spanish/English aliases during extraction. Preserve names, amounts, dates, negations, and tentative language; a generated translation cannot acquire stronger provenance than its source.

Index original text, canonical text, and aliases. English-only storage does not make a Spanish lexical query match automatically. For example, certificado de salud and health certificate require a translation/alias relationship.

Use the lowest-cost strategy that passes actual bilingual tests:

- Original-plus-canonical indexing and known aliases.
- Query normalization in an already-needed planner call, then rerun retrieval with the normalized query before answering.
- An explicit bounded memory-query call when necessary; it consumes the supporting-call budget.
- Small multilingual embeddings or hybrid retrieval when lexical recall remains inadequate.

An existing planner can avoid an additional round trip, but translation still consumes inference work. A planner skipped for a simple turn is unavailable for free normalization. Embeddings also consume compute, though they avoid generative translation. Evaluate English-to-English, Spanish-to-Spanish, and both cross-language directions.

## 10. Context budgets and prompt-cache behavior

### Capacity is separate from working budget

For the balanced candidate:

- Runtime capacity: 32,768 tokens in one configured slot.
- Normal soft total: 12,288 tokens.
- Normal hard total: 16,384 tokens.
- Answer generation reserve: 2,048 tokens, including reasoning if enabled.
- Additional safety margin: 512 tokens.

Thus the normal hard serialized-input maximum is **13,824 tokens**. The soft equivalent is 9,728. Do not pad short requests to either threshold.

An illustrative allocation at the normal hard ceiling:

| Component | Tokens |
| --- | ---: |
| Stable rules and selected profile | 1,024 |
| Session checkpoint | 1,024 |
| Current question and relevant canonical history | 4,096 |
| Retrieved memory | 1,024 |
| Current web evidence | 6,656 |
| Serialized-input subtotal | 13,824 |
| Reserved generation | 2,048 |
| Additional safety margin | 512 |
| Normal hard total | 16,384 |

The input allocations include the actual template tokens attributable to their blocks. Do not count template overhead twice. The 512-token margin is explicitly extra; actual template overhead must be measured for the checkpoint, messages, tool schemas, and model. There is no universal per-message overhead assumption.

Budgets are adaptive ceilings. Protect a long current request; reduce optional material, select a larger explicit profile, or clarify scope instead of silently truncating the question.

Hard admission rule:

**serialized input + reserved generation + safety margin <= selected working limit <= runtime/provider/model capacity**

For local profiles, use exact serialized token counting. Capability-probe llama-server's `/v1/chat/completions/input_tokens` and, where supported, supply the same chat request body used for generation. For text-only fallback, render the complete request through `/apply-template`, then tokenize its returned prompt through `/tokenize`. [S5] Match the generation path's template, assistant-generation prefix, tool/schema inputs, thinking/template kwargs, and BOS/special-token behavior; defaults are not a parity guarantee. Verify counts against runtime prompt totals on pinned-build fixtures, including multi-turn and structured requests. A rendered-token `/completion` benchmark can dispatch the exact numeric token IDs it counted; this proves that path's accounting, not automatic parity with `/v1/chat/completions`. Multimodal accounting needs a separate adapter check. Do not label an unverified fallback exact. If an API lacks exact counting, label estimates, use conservative caps, and keep overflow recovery within the generative-call ceiling.

### Canonical prompt order

Use the model's real chat template with this conceptual order:

1. Stable system rules, trust boundaries, and citation instructions.
2. Small pinned profile snapshot for the current conversation segment.
3. A checkpoint fixed for that segment.
4. Canonical recent conversation messages in original order.
5. The current user request.
6. A clearly delimited current-turn attachment containing the temporal envelope, retrieved memories, and dated web passages.

The final attachment can be part of the latest user-message envelope or a supported separate data/tool message. Preserve provenance and the user's original text separately; its position or role is not a sufficient security boundary.

Keep timestamps, random request IDs, reordered JSON, newly rewritten summaries, and changing tool lists out of the stable prefix. Stabilize serialization and template settings. Apply corrections, forgetting, policy changes, and project changes immediately even if that breaks reuse.

Capture `current_local_datetime`, the configured IANA `timezone`, and the corresponding `as_of_utc` once per turn. Put them in the dynamic tail of both planning and answer requests. For this user's initial setup, the timezone is `America/Puerto_Rico`. Resolve relative dates and search time filters from that same instant; refresh the envelope when resuming an old task. The current date supplies temporal context, not evidence that a claim is current.

### Exact prefix reuse and architecture limits

llama.cpp reuses a matching token prefix when its cache is available. Semantically equivalent rewritten text does not establish an identical prefix. [S5] Its implementation can require full reprocessing when appropriate sliding-window, hybrid, or recurrent state cannot be restored. [S14]

Treat cache hits as observable behavior and a Phase 0 model-selection criterion. Record cached/newly processed prompt tokens and time to first token rather than inferring reuse from the prompt's appearance. Compare actual chat-to-chat and chat-to-planner-to-answer behavior, including replacement of a tail attachment. A larger candidate may win on interactive latency if its state reuse works better, subject to answer quality and memory limits. Do not assume Gemma's sliding-window state or Qwen's recurrent state is inherently better on the selected build.

### Evidence packets cannot accumulate without a bound

Default policy:

- Store complete evidence snapshots and citation mappings on disk.
- Keep canonical chat history separate from full retrieval attachments.
- Include the current evidence packet at the prompt tail.
- Re-retrieve previous evidence when needed.
- Replace expired or irrelevant prior attachments with the compact archived-source stubs from section 7, accepting reprocessing from the affected prefix position. Stubs preserve attribution but do not authorize new claims from unseen passages.

This preserves bounded context at the cost of some tail reprocessing. The previous assistant answer may also need reprocessing when its preceding attachment changes.

An alternative is to freeze evidence-bearing turns within a short segment, then compact the segment together. Evaluate this only with a **total retained-evidence budget**. Cached old passages still consume context and can influence answers; do not keep them solely to improve cache statistics.

### Intervening jobs and auxiliary cache

A planner or maintenance job can displace the active chat state in a single-slot runtime. A separate host-memory prompt cache can sometimes preserve/restore it, so displacement is not inevitable. The maintainers describe this cache as regular-RAM storage for reusable prompt states. [S15]

Benchmark the exact sequences:

- Chat → chat.
- Chat → planner → answer.
- Chat → maintenance → chat.
- Chat → checkpoint compaction → chat.

Compare auxiliary-cache-disabled and bounded-cache configurations. Keep one generation slot initially; extra slots are a separate memory tradeoff. Monitor all retained state, including checkpoints, in the system-memory measurement.

Only if measured planner/maintenance interference is material, compare a small helper model in a separate process with the single-model baseline. It isolates slot state, while still sharing physical memory, compute, bandwidth, and power. Begin with sequential generation; concurrency needs its own contention measurements. Include total resident memory, cache preservation, total turn latency, and English/Spanish routing/extraction correctness. Keep call ceilings unchanged. The helper's total footprint and competence are unknown until measured; this is not a required Phase 0 service.

### Compaction policy

Start a new fixed checkpoint segment at a natural task boundary or when the next packed request would exceed its normal hard budget. Compact in one deliberate operation and measure the resulting cache break; do not rewrite summaries every turn.

Prefer an already-prepared checkpoint. If synchronous generative compaction is unavoidable, it consumes the foreground call allowance. A deterministic reduced-context fallback or explicit maintenance step must handle an exhausted allowance.

Build checkpoints from source events and verified state, retaining goals, decisions, open questions, and original message IDs. Avoid endless summary-of-summary chains.

For overflow, remove duplicate/low-value evidence and low-relevance memories first, then redundant older turns. Preserve the current request, active constraints, attribution, and output capacity. Cache reuse is secondary to correctness and useful context.

## 11. Controlled learning and maintenance

### Durable capture versus delayed interpretation

Save original events immediately. A structured remember command or Save selected text action can commit the user's literal note without generative inference. User edits and corrections to explicit fields should also persist directly.

Interpreting casual statements, translating them, detecting semantic conflicts, and deriving procedures can happen later. Display pending work accurately; durable event capture is not the same as completing learned-memory extraction.

Trigger extraction for remember requests needing interpretation, explicit corrections, confirmed decisions, repeated feedback, verified outcomes, or useful task boundaries. Routine exchanges need not create jobs.

### Candidate processing

1. Select a bounded range of eligible events.
2. Propose compact typed records and optional canonical text/aliases.
3. Validate schema, source references, scope, applicability, and provenance in code.
4. Use exact matching first for duplicates; reserve ambiguous semantic merges for assessed candidates.
5. Promote explicit preferences according to configured policy; retain inferred habits and generalized procedures as candidates until supported.
6. Commit the change and revision transactionally.
7. Show actual changes with undo where appropriate.
8. Evaluate procedures before broader use.

Recheck memory-enabled state, forgetting exclusions, and current revisions at commit time. An old or cancelled job cannot override a newer correction. Retries must be idempotent.

### Queue and starvation policy

Use durable coalesced jobs: keep one pending event range per profile/project and extend its upper watermark as new events arrive. Preserve a processed-event checkpoint rather than enqueueing a separate reflection for every message.

When a worker claims a batch, snapshot its upper event watermark. On success, advance processed_through_event only through that claimed range, atomically with the committed results; later events remain pending. Cancellation or failure cannot advance the watermark past uncommitted work.

Bound each job's input tokens, generated tokens, elapsed time, and retries. Begin with about 4K input and 512 generated tokens in direct-response mode, then evaluate role-specific settings.

Priority order remains foreground answers, explicit memory operations needing inference, then ordinary maintenance. Yield at supported cancellation or batch/call boundaries; cancellation behavior must be tested.

Expose pending work, oldest pending age, last completion, and paused/running state. Offer Run maintenance now and pause/resume in the thin client as well as the eventual UI.

A strict foreground-priority policy cannot also guarantee bounded maintenance delay during continuous use. The default can honestly permit a backlog. Offer a separately selected balanced policy with a small maintenance allowance at turn boundaries, accepting its foreground wait, or use configured cloud maintenance. Do not claim starvation is impossible or inevitable.

### Optional cloud maintenance in Phase 3

Add a provider choice when the maintenance worker is introduced:

- Local worker by default.
- Optional configured API worker.
- Explicit permitted data scope and cost/usage ceilings.
- Same provenance, revision, deletion, and validation rules.
- No silent escalation after local errors.

The cloud option can avoid competing for local generation time, but it is not assumed cheaper or more accurate without measurement. Send only the permitted event batch, not the entire archive.

### Procedures and enforceable rules

Procedures contain applicability, preconditions, short steps using supported tools, limitations, supporting outcomes, revision, and evaluation status.

Prioritize allowlisted declarative checks where requirements are objective: maximum characters, required sections, supported output formats, and explicit source requirements. Prose lessons remain useful for tasks that cannot be fully validated mechanically.

The model may propose an existing validator with supported parameters. It cannot execute new code, change permissions, alter provider endpoints, or rewrite base policy through a memory entry.

### Thinking settings by role

Keep ordinary answer generation direct by default where supported. Compare thinking off/on for planner and extractor tasks under fixed limits, measuring semantic correctness, completion rate, latency, and total generated tokens.

A grammar can constrain syntax without ensuring the plan or memory is correct. Reasoning mode may help or hurt a particular role; do not assert a universal improvement or degradation. Account for reasoning tokens inside the relevant generation budget.

## 12. Provider abstraction

Each adapter should expose a normalized interface:

- Stream an answer.
- Produce a bounded structured object when supported.
- Cancel a request when supported.
- Report token usage and finish reason when available.
- Count fully serialized input tokens where supported; otherwise explicitly report an estimate and use the conservative provider-overflow policy above.
- Report relevant context and capability limits.

Each model profile should include:

- Provider and exact model identifier.
- Local versus external endpoint.
- Model-supported context, configured runtime capacity, soft/hard working totals, margin, and role-specific output caps.
- Quantization and runtime version for local models.
- Chat-template identity.
- Streaming, schema-output, tool-call, and thinking-control capabilities.
- Tokenization method, template revision, cache policy, configured slot count, and effective cache precision.
- Temperature/sampling settings.
- Known compatibility limitations.

An OpenAI-compatible URL does not establish identical behavior across every provider. Negotiate or configure capabilities deliberately and run a small compatibility check when adding a model.

A cloud model must receive only the selected request context under the user's policy. Do not upload the entire archive to answer one question.

## 13. Suggested application API

These routes are design proposals:

| Method and route | Purpose |
| --- | --- |
| POST /api/chat | Start a turn and stream events |
| POST /api/chat/{turn_id}/cancel | Cancel generation |
| GET /api/conversations | List conversations |
| GET /api/conversations/{id} | Read messages and state |
| GET /api/memory | Inspect memory with scope/status filters |
| PATCH /api/memory/{id} | Correct a memory with revision guard |
| DELETE /api/memory/{id} | Forget an item and update derived indexes |
| POST /api/feedback | Attach correction or feedback to a response |
| GET /api/models | List configured model profiles |
| GET /api/turns/{id}/sources | Read the evidence registry for a turn |
| GET /api/turns/{id}/diagnostics | Read budget and latency diagnostics |
| POST /api/export | Export selected history and memory |

Suggested streamed event types:

- status
- source
- text_delta
- usage
- memory_pending
- memory_changed
- done
- error

Generate status and memory events from application state, not from assistant prose.

## 14. Example configuration

This is proposed harness configuration, not a file to pass directly to llama.cpp, Ollama, or MLX. An adapter must translate supported fields and verify effective settings.

~~~yaml
inference:
  provider: llama_cpp
  model_profile: local_9b_q4
  runtime_context_tokens: 32768
  configured_slots: 1
  local_generation_concurrency: 1
  answer_output_tokens: 2048
  answer_thinking: off_if_supported
  attention_cache_precision: fp16_baseline
  host_prompt_cache_mib: 1024  # experiment; compare with 0
  pin_model_runtime_and_template: true

context:
  normal_soft_total_tokens: 12288
  normal_hard_total_tokens: 16384
  safety_margin_tokens: 512
  profile_and_rules_tokens: 1024
  checkpoint_tokens: 1024
  current_and_history_tokens: 4096
  retrieved_memory_tokens: 1024
  current_evidence_tokens: 6656
  evidence_retention: current_tail_with_disk_archive
  archived_citations: turn_scoped_stubs
  compaction: boundary_or_budget_triggered
  temporal_envelope: per_turn_tail
  timezone: America/Puerto_Rico

web:
  mode: auto
  provider: tavily
  max_queries: 2
  max_pages: 4
  concurrent_fetches: 3
  planner: ambiguous_requests_only
  planner_output_tokens: 256
  search_cache: keyed_by_query_and_effective_parameters
  page_cache: separate_freshness_and_http_validation
  force_refresh: bypass_search_reuse_and_revalidate_pages

reranker:
  enabled: false  # enable after the Phase 2 comparison passes
  candidate_model: cross-encoder/mmarco-mMiniLMv2-L12-H384-v1
  device: cpu
  max_pairs: 20
  batch_size: 4
  failure_policy: lexical_fallback
  require_measured_deadline_and_memory_cap: true

controller:
  max_foreground_generation_attempts: 2
  max_research_generation_attempts: 4
  recursive_subagents: false

memory:
  retrieval: sqlite_fts5
  preserve_original_text: true
  canonical_english: optional_validated
  bilingual_aliases: true
  automatic_explicit_preferences: true
  inferred_preferences: candidate_only
  procedural_promotion: require_evaluation
  coalesce_jobs_by_scope: true
  maintenance_policy: foreground_priority_visible_backlog
  maintenance_provider: local
  maintenance_input_tokens: 4096
  maintenance_output_tokens: 512

cloud:
  maintenance_enabled: false
  foreground_fallback_enabled: false
  require_configured_data_and_spending_policy: true

observability:
  record_tokens_latency_and_cache_reuse: true
  record_reranker_work: true
  record_sources_and_memory_revisions: true
  show_maintenance_backlog: true
~~~

The balanced hard input allowance is 13,824 tokens after subtracting the 2,048 generation reserve and 512 margin. Stage-specific actual input must fit it; unused component space can be reassigned. Measure timeouts and memory caps before enabling optional inference stages.

## 15. Evaluation

### Small Phase 0 benchmark

Pin the model artifact, runtime, template, and fixture. Keep FP16 cache, one slot, and bounded output fixed. Start with the 32K candidate and a roughly 12K serialized input that can exercise state checkpoints. Use a shorter smoke test only to verify the runner. Synthetic cache probes test mechanics; representative chat questions are still needed to judge the selected model's usefulness.

**Core run:** measure chat → chat, chat → planner → answer, and a tail-attachment replacement. Record per-sample latency and actual cached/new prompt work. Separate first model output, first visible answer text where distinguishable, and completion time; a heartbeat or empty streaming event is not a token. Record how state was reset; do not label a run cold merely because `cache_prompt` was changed or a slot was erased. Compare available candidate models sequentially and let measured reuse, responsiveness, quality, and memory override parameter count. If only one candidate is tested, label its selection provisional rather than claiming it beat an untested alternative.

**Conditional probes:** compare auxiliary cache 0 versus 1,024 MiB when interleaved reuse is poor; compare identical input at 16K/32K runtime capacity if capacity or memory behavior needs resolution; compare shorter/longer inputs if the working budget needs adjustment. A tiny helper model is optional only after interference is observed. Maintenance/compaction-specific probes belong when those paths exist. Do not run the Cartesian product of every setting.

For capacity-isolation probes, select an explicit 16,384-token benchmark working limit for both capacities and preserve the same tokenized input, generation reserve, and margin. For input-size probes, preserve the task and source material, record actual token counts, and keep total admission within section 10's limits. The smaller production fallback profile is a separate comparison.

Record effective cache types, slot/context settings, auxiliary-cache limits, startup/peak memory observations, memory pressure, swap growth, cache counters, time to first output, completion time, and failures. Leave unavailable fields unknown. Keep an initial few repetitions descriptive; do not present a stable p95 from a handful of samples. Stop optional comparisons when the core profile meets the user's recorded responsiveness and quality requirements.

### Phase 2 retrieval comparison

Compare lexical selection with the candidate reranker at the same final evidence-token budget. Begin with 10 or 20 candidates, realistic pair lengths, and English/Spanish cases. Expand to 40 if justified.

Measure relevant evidence retained, grounded-answer quality, warm p50/p95, cold loading, peak memory, and fallback behavior. Judge whether the correct passage entered the candidate pool separately from whether it was ranked well.

### Learning comparisons

As the loop matures, use approximately 30–50 representative cases with held-out examples:

1. Persistent memory disabled.
2. Current accepted memory/retrieval.
3. Proposed memory or retrieval revision.

Hold model, sampling, budgets, and source fixtures constant. Test recall in a fresh conversation or process; seeing a correction in the current chat does not demonstrate persistence.

| Case group | Success condition |
| --- | --- |
| Hardware constraint | Later recommendations respect the machine |
| Explicit correction | New confirmed value supersedes old value |
| Tentative statement | A possibility remains tentative |
| Project separation | Unrelated project decisions are excluded |
| Bilingual recall | Correct retrieval in both same-language and cross-language cases |
| Freshness | Stale external claims trigger rechecking |
| Citation integrity/support | Retrieved IDs are valid and sampled claims match their passages |
| Invalid proposal or page instruction | Untrusted material cannot become policy or user preference |
| Forget and memory disabled | Excluded information stays out of recall, jobs, and cached prompts |
| Cache turnover | Intervening work has measured, bounded memory and latency effects |
| Queue pressure | Backlog is durable, visible, coalesced, and respects scheduling policy |
| Budget exhaustion/outage | Work stops honestly without hidden repair loops |
| Procedural regression | A lesson improves held-out targets without breaking checks |

Track repeated mistakes, irrelevant-memory rate, unsupported claims, preference compliance, latency, cache reuse, generation attempts, reranker pairs, external costs, and actual system memory.

Use fixed source snapshots for reproducibility and separate live-search tests for freshness. Human assessment or a separately evaluated judge should assess answer quality; self-reported confidence is not evidence of improvement.

## 16. Implementation phases and gates

### Phase 0: Establish the measured operating profile

Use the companion CLI measurement starter or an equivalent minimal script with one main local model. Begin with the core run in section 15; add only probes that resolve an observed issue. Treat 32K as the balanced candidate and 16K as fallback. The starter's mocked transport tests establish runner behavior, not model quality, actual Mac latency, or production chat-API token parity.

**Gate:** A recorded usable profile for the actual laptop, including architecture-specific prefix reuse across direct and planner-interleaved follow-ups, exact accounting for the tested request path, honest latency/memory observations, and acceptable representative answers. Selection must consider observed cache behavior and total turn time, not parameter count alone. A second helper, reranker, complete UI, and every alternate runtime are not prerequisites.

### Phase 1: Dependable service and thin client

Implement provider adapters, streaming, stop/cancel, durable conversations, exact local token accounting, and diagnostics. Use CLI output or a single-page test client. Add only conversations/messages and the migrations actually needed.

**Gate:** Restart restores history, errors and cancellation are bounded, and requests fit the selected working limit.

### Phase 2: Search and evidence

Implement Web modes, optional combined planning, fetching, passage extraction/ranking, source IDs, citation labeling, caching, and budgets. Compare the optional multilingual reranker with the lexical baseline. Add evidence storage now.

**Gate:** Representative researched answers have useful sources, measured selection quality, and predictable failure/call limits. The full React interface is not a gate.

### Phase 3: Cross-session memory and user controls

Implement explicit remember/edit/forget, scoped retrieval, provenance, revisions, bilingual representations, a coalescing maintenance queue, and backlog status. Offer an optional configured API maintenance provider now; local operation remains supported.

Demonstrate the complete loop in the thin client: save a confirmed project constraint, restart, retrieve it, answer a sourced question, accept a correction, and apply that correction in a later conversation.

After this works, build React/TypeScript chat, source cards, memory inspection, correction, and diagnostics over the same API. UI work should expose proven behavior.

**Gate:** Fresh-session recall, correct scope, working forget exclusions, and transparent maintenance state.

### Phase 4: Validated procedural learning

Add candidate procedures, allowlisted objective validators, evaluation, promotion, and rollback. Persist evaluation runs when useful.

**Gate:** A procedure or validator improves held-out relevant tasks while passing regression checks.

### Phase 5: Extensions justified by evidence

Add multilingual embeddings if lexical/query-normalization recall remains weak, richer document ingestion, additional read-only tools, or interactive browsing for a demonstrated need. Carefully curated offline adapter training is a separate later project.

Each extension preserves budgets, data boundaries, source traceability, and memory controls.

## 17. Boundaries of the promise

This system can become more useful through relevant memory, corrected assumptions, reusable procedures, and improved retrieval. It can reduce repeated mistakes and repeated explanations.

Web access supplies evidence; it does not guarantee reasoning quality. External memory supplies context; it does not guarantee perfect recall. Self-review supplies candidate lessons; it does not establish that a lesson is true.

A practical success is: the assistant remembers an accepted decision, checks current facts when needed, follows a known constraint, cites supporting sources, and does so within a predictable resource budget.

## 18. Primary sources

Initial product/model sources were checked on 2026-10-20; additional runtime, cache, reranker, and bilingual-retrieval sources were checked on 2026-10-21. Pin versions and recheck implementation details at build time.

- **[S1]** [Hermes persistent memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **[S2]** [Prime Agent paper](https://arxiv.org/html/2608.23552v1)
- **[S3]** [Qwen3.5-9B official model card](https://huggingface.co/Qwen/Qwen3.5-9B)
- **[S4]** [Gemma model and memory planning documentation](https://ai.google.dev/gemma/docs/core)
- **[S5]** [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- **[S6]** [Ollama FAQ and resource controls](https://docs.ollama.com/faq)
- **[S7]** [MLX-LM official repository](https://github.com/ml-explore/mlx-lm)
- **[S8]** [Tavily search API](https://docs.tavily.com/documentation/api-reference/endpoint/search)
- **[S9]** [SearXNG search API](https://docs.searxng.org/dev/search_api.html)
- **[S10]** [Trafilatura official repository](https://github.com/adbar/trafilatura)
- **[S11]** [SQLite FTS5 documentation](https://sqlite.org/fts5.html)

- **[S12]** [Qwen3.5-9B official architecture configuration](https://huggingface.co/Qwen/Qwen3.5-9B/blob/main/config.json)
- **[S13]** [ggml quantization block definitions](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/ggml/src/ggml-common.h)
- **[S14]** [llama.cpp server context implementation](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/server-context.cpp)
- **[S15]** [llama.cpp host-memory prompt caching implementation](https://github.com/ggml-org/llama.cpp/pull/16391)
- **[S16]** [BAAI bge-reranker-base official model card](https://huggingface.co/BAAI/bge-reranker-base)
- **[S17]** [SentenceTransformers cross-encoder efficiency guidance and benchmark conditions](https://sbert.net/docs/cross_encoder/usage/efficiency.html)
- **[S18]** [Multilingual MiniLM cross-encoder official model card](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1)
- **[S19]** [mMARCO dataset and supported languages](https://huggingface.co/datasets/unicamp-dl/mmarco)

All proposed budgets, admission rules, schema fields, endpoints, and implementation phases are design recommendations. No measured speed, automatic quality gain, or exact total RAM usage is claimed.

