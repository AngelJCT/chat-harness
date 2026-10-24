# Chat Harness — Development Execution Plan

**Prepared for:** Angel Carrion  
**Date:** 2026-10-22 (America/Puerto_Rico)  
**Plan version:** 0.1  
**Architecture baseline:** local-chat-harness-blueprint.md, v0.2 with the 2026-10-22 scope clarification.  
**Status:** Implementation plan. The local Phase 0 measurement starter exists and its mock tests passed; no real Mac/model benchmark or hosted-provider qualification is claimed.

## 1. Decision and product scope

Start Phase 0 now and use this execution plan to guide the first implementation. Keep the architecture blueprint as the design reference. Add detail immediately before implementing a milestone rather than specifying every later extension up front.

Build a chat harness that works with compatible text-generating models through qualified local, remote-runtime, and hosted API adapters. Optimize its first local profile for the M4 Pro with 24 GB unified memory. A model's parameter count must not control the application workflow.

The same user-owned conversations, web evidence, memory, corrections, and procedures must remain available when switching models. Context assembly and execution settings adapt to the selected target. A larger model does not automatically receive more context, more calls, or permission to send additional data elsewhere.

**First usable internal build:** dependable local/API chat plus sourced web answers, through the thin client.  
**First personal release:** add persistent memory, correction/forget controls, and transparent maintenance.  
**Evaluated procedural learning:** follows once the memory loop works and there are cases against which to assess improvement.

### Scope boundaries

The initial release supports text chat, shared web research, and scoped persistent memory. Native model tool calling is optional because the controller can run search and supply evidence itself. Vision, arbitrary computer control, recursive agents, weight training, and every proprietary provider feature are later capabilities.

“Any model size” means no application-wide parameter-count or hardware assumption. A usable model still needs a supported inference runtime/API, a matching adapter, adequate context for its selected task, and acceptable measured behavior. Do not claim an untested protocol or checkpoint is supported.

## 2. Separate the configuration concerns

These are contracts and configuration records inside one application, not separate services to build.

| Concern | Responsibilities | Examples |
| --- | --- | --- |
| Backend connection and adapter | Protocol, endpoint, credential reference, serialization, streaming, errors, cancellation semantics | llama-server connection; one hosted provider connection |
| Model/capability profile | Exact identity and known limits; supported, unsupported, or unverified capabilities | Context/output limits, token-count method, structured output, reasoning controls |
| Execution profile | What a turn may spend and send | Working context, output reserve, calls, deadlines, data scope, cost limits |
| Runtime/resource pool | Admission to constrained resources | One Mac generation pool; independent API rate/concurrency allowance |

Keep role bindings explicit: answer, planner, and maintenance can reference different model/execution profiles. Start with one model binding for local work. Add another only when configured or justified by measurements.

### Initial operating profiles

| Profile | Initial policy | What it does not imply |
| --- | --- | --- |
| local_mac_small | Existing 32K-capacity candidate, 12–16K normal total budget, two foreground attempts, one constrained local generation pool | All models or installations must use these numbers |
| local_other | User-configured runtime with verified limits and measured resource admission | Larger parameter count requires an autonomous tool loop or a larger prompt |
| hosted_standard | Configured API model, explicit working/call/output/time limits, external-data policy, optional spending ceiling | Provider maximum context is a target to fill, or native local cache controls exist |
| hybrid_roles | Configured role-specific local/API bindings with their own limits | Local chat automatically permits cloud extraction or planning |

The first shipped profiles can retain a two-attempt standard workflow. More permissive research profiles are explicit settings, not an automatic consequence of choosing a stronger model.

Capabilities belong to a **model + adapter + relevant runtime/template version**. Support advertised by a provider is a starting claim; exercised behavior determines qualification. Unknown capabilities remain unverified.

## 3. Phase 0 has two focused tracks

### 0A — Qualify the initial local profile

Use the existing local-harness-phase0 package with one model, quantization, pinned runtime, and initial configuration.

1. Inspect serialization and input size.
2. Run direct follow-up and planner-interleaved probes.
3. Use the evidence-tail replacement probe to assess the actual attachment policy.
4. Record exact inputs, available cache counters, first delivered output, total waits, and failures.
5. Record memory pressure/swap on the Mac and judge a few representative answers.
6. Change a setting only to resolve an observed limitation.

The numeric-token benchmark qualifies its own request path. Check the production chat adapter separately. Keep FP16 fixed initially. Reranking, a tiny helper model, every runtime, and all cache precisions are not prerequisites.

**Deliverable:** a recorded local profile and limitations, with observations tied to the model/runtime/fixture versions.

**Gate:** usable operation within declared budgets, acceptable responsiveness and answers, and no unresolved counting or cache interpretation error. If the profile is too slow, reduce the working budget or choose another candidate; record the outcome.

### 0B — Prove provider portability

Build the thin adapter contract and exercise one intended local chat path and one real hosted provider path. Prefer a provider the user already has configured. If choosing a new hosted target, a distinct native protocol is a useful check against accidental coupling to one server's JSON shape.

Use a small common suite: an ordinary answer, a follow-up, a bounded structured task where supported, cancellation, and failure handling. Use fixtures for destructive/expensive boundary cases; do not deliberately send oversized paid requests.

**Deliverable:** two adapter implementations or small production-bound spikes, a normalized result contract, and a capability report.

**Gate:** the same caller works through both targets, with normalized streaming/lifecycle/usage and enforced execution budgets. A mocked hosted response does not pass the live hosted gate. Without credentials, keep that result pending and continue independent implementation.

0A and 0B can proceed alongside each other. API-only development must not require a local model process or successful Mac qualification. A provider is marked qualified only after its actual path is exercised.

### Stop conditions for discovery

Stop broad comparison once a usable initial profile and a working portability seam are established. Do not build a ranking of every model. The next useful work is completing chat, search, and memory through the shared path.

## 4. Minimum application contracts

### Canonical request

A request carries stable conversation/turn/attempt IDs, the selected role and profiles, canonical messages and selected supporting data, an expected response shape, and a resolved execution budget.

Resolve and freeze the target, policy, and attempt limits at turn admission. A settings change applies to a subsequent turn. No model response, memory entry, or web passage can raise these limits.

The adapter renders provider-specific messages from these records. Provider request objects must not become the database's conversation format.

### Adapter operations

- Generate a text stream or a clearly labeled buffered response.
- Count the fully assembled input, returning the count, method, and whether it is exact, estimated, or unavailable.
- Report capabilities and relevant limits.
- Normalize usage, finish reason, errors, and observed cancellation outcome.

Optional capabilities include schema-constrained output, reasoning controls, native tools, and provider-specific caching. Unsupported options use a declared bounded fallback or an actionable capability error. They are not silently assumed effective.

For local chat, use the pinned runtime's validated counting path. For APIs, use the provider's supported count/estimate strategy and conservative admission. Enforce any separate input, output, and combined-context limits that the target actually defines. Unknown capacity must be resolved through a configured/documented limit; it is not infinity. An estimate must never be displayed as an exact count.

### Normalized events and lifecycle

Expose application events such as started, text_delta, usage, completed, failed, and cancelled. Preserve provider-specific diagnostic details separately.

Distinguish a completed answer from interrupted partial text. Late events cannot revive a cancelled attempt. A client disconnect does not prove remote computation or billing stopped. A retry has a new attempt ID and counts against the same turn's ceiling; disable SDK retries or account for every dispatch. Do not concatenate a restarted answer onto an earlier partial answer as though it were one stream.

Record reported usage separately from estimates. Missing usage is unknown, not zero. If a spending limit is enabled, use an explicit price/version basis and reserve allowances across concurrent work; do not claim a hard monetary bound when required pricing/accounting is unavailable.

### Model and provider switching

Persist original user messages, canonical assistant output, source mappings, and memory revisions. Provider response IDs and serialized prompts are optional execution metadata.

When switching, select permitted records again, render for the destination, and recount with that target's method. Do not reuse another tokenizer's count or another runtime's cache. Do not replay private reasoning or vendor control blocks as ordinary conversation.

Memory stays scoped to the user/project, independent of model identity. Explicit preferences remain portable; model-specific procedures retain applicability and evaluation requirements. Extraction watermarks and forgetting exclusions survive a provider change. Future embedding indexes have their own model/version identity.

### Scheduling and external data

Keep the constrained Mac pool separate from API admission. A long local maintenance call must not block an eligible independent API conversation. Separate local processes on the same Mac still share a physical resource budget.

Preserve ordering for conflicting turns within a conversation. Apply the configured data policy to every final external payload, including planner/maintenance jobs created before a policy change. Search queries have their own external destination. Configured authorization should avoid repeated approval prompts for routine permitted requests.

## 5. Implementation tickets and dependencies

Use small deliverables that can be reviewed independently. The file locations below are proposed repository locations, not existing application code.

| Ticket | Work and proposed location | Dependencies | Exit condition |
| --- | --- | --- | --- |
| T01 — Contracts and profiles | Define canonical request/events, typed model/capability/execution settings, and resource-pool IDs in src/chat_harness/domain.py and config.py | This plan | The Mac profile is data; a hosted-only configuration validates without local cache/hardware fields |
| T02 — Local chat adapter | Implement providers/llama_cpp.py, validated token accounting, streaming normalization, and explicit capability results | T01; use 0A observations as available | Intended chat path works; native Phase 0 results are not misrepresented as chat-API parity |
| T03 — Hosted adapter | Implement one chosen protocol adapter, credential references, bounded requests, usage/error/cancel normalization | T01 | Same common smoke caller works live; unsupported capabilities and unknown usage remain explicit |
| T04 — Conversation store | Add SQLite migrations for conversations/messages and minimal attempt metadata; keep provider-neutral records | T01 | Restart restores conversation; partial/failed attempts cannot replace completed history |
| T05 — Shared controller and thin client | Add FastAPI routes, streaming/stop, profile selection, state transitions, and per-resource admission; use a CLI or minimal page | T02–T04; mocked contracts allow independent progress | API-only chat starts without llama.cpp; one conversation can continue local → API → local under configured data policy |
| T06 — Context admission | Build context packing, count/recount, output reserve, margins, stable instructions, and honest overflow handling | T01–T05 | Per-profile limits hold; changing tokenizer/model causes repacking; the current request is not silently truncated |
| T07 — Shared search pipeline | Implement Web Off/Auto/On, optional combined planner, query/page cache checks, bounded fetch/extract, lexical selection | T05–T06 | Both adapters receive the same selected evidence fixtures; failures do not create invented sources |
| T08 — Evidence and citations | Add evidence/passages migrations, immutable snapshots, turn-scoped aliases, archived stubs, and source rendering | T07 | Every rendered citation resolves; snippets/stale sources are labeled; missing passage text is not treated as support |
| T09 — Explicit memory | Add scoped remember/edit/forget, revisions, exclusions, FTS retrieval, original/canonical/alias representation | T04, T06, T08 | Save → restart → recall → correct → recall works across model/provider changes |
| T10 — Maintenance worker | Add scoped coalesced watermarks, candidate validation, backlog UI, idempotent commits, local/API role binding | T09 | Interrupted jobs do not skip events; old jobs cannot undo corrections or restore forgotten content |
| T11 — Full interface | Add React/TypeScript chat, source cards, memory inspector, correction/forget controls, and diagnostics over the proven API | T05–T10 working through thin client | UI exposes actual committed state and limits; no duplicate orchestration logic |
| T12 — Procedural evaluation | Add allowlisted validators, held-out cases, promotion/rollback, model applicability | T09–T10 | A proposed procedure improves target cases without breaking relevant regression checks |

### Work that may proceed in parallel

After T01, local and hosted adapters can be implemented independently, and the conversation store can proceed separately. Use contract fixtures to develop the controller while live qualification is pending. Do not mark the overall provider gate passed from those fixtures alone.

Keep the first schema small. Add evidence tables with search, memory/revision/job tables with memory, and persistent evaluation tables when they are needed. Avoid repository scaffolding for unimplemented extensions.

### Phase gates

- **Phase 1:** T01–T06 plus the 0B evidence needed to qualify the shipped providers.
- **Phase 2:** T07–T08, with shared grounded-answer cases through both qualified adapters.
- **Phase 3:** T09–T10, then T11 once the memory loop works in the thin client.
- **Phase 4:** T12.
- **Phase 5:** Additional providers, embeddings, documents, multimodal input, or other extensions justified by usage.

A missing credential or unavailable machine blocks its qualification claim, not all unrelated development. Keep pending gates visible.

## 6. Focused acceptance suite

These are planned application acceptance tests, separate from the existing eight tests of the local benchmark runner.

| Case | Required result | First relevant gate |
| --- | --- | --- |
| API-only startup | Chat starts with no local runtime and no Apple-specific requirement | Phase 1 |
| Same caller, two providers | Normal answer and follow-up use the same application contract; only adapters translate protocol | 0B / Phase 1 |
| Profile budgets | The Mac preset stops at its configured attempt/context limits; another explicit profile follows its own; changing model alone does not increase allowances | Phase 1 |
| Tokenizer/model switch | Same conversation survives, input is repacked/recounted, and current constraints remain intact | Phase 1 |
| Unsupported controls | Schema/thinking/tool options use declared fallback or clear error; no silent ineffective flags | 0B / Phase 1 |
| Error and cancellation | Pre-stream failure, partial stream, timeout, and cancellation preserve honest state; retries count and late events cannot commit | Phase 1 |
| Scheduling | Independent API work is not blocked by local maintenance; same-conversation writes remain ordered | Phase 1 / Phase 3 |
| Shared web grounding | Local and hosted answers use valid source IDs from fixed evidence; source validity and factual support are assessed separately | Phase 2 |
| Cross-provider memory | Save locally, recall through API, correct, and recall locally again using the same memory identity and current revision | Phase 3 |
| Forget and policy change | Old jobs, cached prompts, and provider continuation handles do not reintroduce excluded material; final payload respects current policy | Phase 3 |

Use deterministic fixtures for lifecycle and boundary behavior; use a small real local/API smoke suite for compatibility. Assess usefulness on representative English/Spanish questions separately from protocol success. A valid JSON response does not establish good planning, extraction, or reasoning.

A configured larger local model uses the same suite when hardware is available. Configuration tests can demonstrate the absence of a hardcoded size limit; they cannot qualify a model that has never been run.

## 7. What to measure, and what may change

Keep four classes of evidence distinct:

| Evidence | Answers |
| --- | --- |
| Local runtime observations | What fits, how quickly it responds, and how state reuse behaves on this machine |
| Adapter compatibility | Whether the selected model/protocol path correctly serializes, streams, counts, and handles failures |
| Workflow quality | Whether search selects useful evidence and the answer follows constraints and citations |
| Memory/procedure evaluation | Whether persistence, correction, retrieval, and accepted lessons improve later outcomes |

Phase 0 may change local working budgets, the initial model, cache settings, or the frequency of planning. It should not determine database ownership, force every provider through a local semaphore, or make the frontend depend on one tokenizer.

Do not assign numeric API context limits or prices from memory. Configure and verify the chosen model's current limits at implementation. Keep measurements attached to exact artifact/build/profile revisions.

## 8. Coding-agent handoff

Read this plan and the architecture blueprint together. This plan owns execution order and the clarified scope; the blueprint owns the detailed memory/evidence semantics. The Phase 0 package is a local diagnostic tool, not the production provider abstraction.

Begin with T01 and the existing 0A measurement task. Implement T02/T03/T04 with narrow contracts, then complete the first shared chat flow. Keep a short record of what is implemented, qualified, pending, and intentionally deferred.

For each ticket: state the intended behavior, implement it, verify the relevant exit condition, and report observed results. Preserve user-authored work. Add tests for meaningful lifecycle, persistence, counting, and compatibility risks; avoid tests that merely repeat data declarations.

Advance when evidence satisfies the gate. When hardware or credentials are unavailable, continue independent work and retain the missing qualification as pending. Do not replace missing live results with mock timings, guessed capabilities, or an automatic cloud fallback.

Stop optional architectural expansion once the next implementation ticket is concrete.

## 9. Primary references for adapter decisions

Checked on 2026-10-22. These sources establish protocol behavior, not benchmark results or the proposed task ordering.

- [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) — local endpoints, template/token counting, streaming, and runtime controls.
- [Ollama API compatibility documentation](https://docs.ollama.com/api/openai-compatibility) — explicitly documents compatibility as a subset, reinforcing capability checks rather than assuming uniform behavior.
- [Claude streaming documentation](https://platform.claude.com/docs/en/build-with-claude/streaming) — an example of provider-specific text/tool/thinking events that an adapter must normalize.

All profile defaults, module boundaries, ticket dependencies, and gates in this plan are design decisions. No additional model, API account, credential, or paid request has been configured or used by creating this document.
