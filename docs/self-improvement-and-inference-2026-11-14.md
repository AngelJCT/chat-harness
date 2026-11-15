# Harness Self-Improvement & Laptop Inference Optimization

2026-11-14. Design and systems analysis only — no application behavior, model request, schema, policy, dependency, default, or `STATUS.md` row was changed. No speedup or quality numbers are fabricated; every throughput, latency, or quality hypothesis below describes a physical or control-plane mechanism to evaluate via `tools/phase0` and `D12` rows on Angel's Mac.

> **Reviewed 2026-11-14** against the code, `docs/DECISIONS.md` and the installed
> `llama-server` (build 11669). Several claims below are wrong for that build or
> contradict standing decisions. Read [Review (2026-11-14)](#review-2026-11-14)
> at the end before acting on any item. The text above it is unchanged.

---

## Core Framing

Local AI on a laptop operates under two hard physical constraints:

1. **Frozen weights**: Model parameters do not update during use, so capability and accuracy gains over time must come from **closed-loop state, retrieval priors, and deterministic control** inside the harness.
2. **Fixed soldered memory bandwidth**: On unified-memory laptop GPUs (such as Apple Silicon running Metal via `llama-server`), token generation is governed by memory bandwidth, while time-to-first-token (prefill) and model switching are governed by KV-cache reuse, IPC round-trips, and OS virtual-memory residency. Faster execution requires **reading fewer bytes per token, emitting multiple tokens per weight read, or avoiding wasted tokens and redundant prefills altogether**.

---

## Part 1: Harness Self-Improvement & Efficiency (Evolving Control Plane)

Today, `chat-harness` improves with use through two explicit mechanisms:

1. **Scoped notes + maintenance (`T9`, `T10a`, `T10b`)**: FTS5 lexical notes with machine-derived English translations and aliases ([src/chat_harness/memory.py](../src/chat_harness/memory.py), [src/chat_harness/maintenance.py](../src/chat_harness/maintenance.py), [src/chat_harness/extraction.py](../src/chat_harness/extraction.py)).
2. **Exemplars (`T12a`, `D11`)**: Approved or corrected `(request, answer, applicability)` pairs ([src/chat_harness/memory.py](../src/chat_harness/memory.py) lines 22–30), injected only when *every* content word of `applicability` appears in the new message (at most 2 per turn).

Meanwhile, the SQLite store ([src/chat_harness/storage/migrations.py](../src/chat_harness/storage/migrations.py)) already records rich ground-truth operational telemetry (`attempts.finish_reason`, `server_prompt_tokens`, `server_cached_tokens`, `answer_checks`, `answer_flags`, `turn_web`, `turn_evidence`, `feedback`) that nothing reads back yet.

### 1. Contrastive "Mistake Ledger" (Token-Efficient Guardrails vs. Full Exemplars)
- **Limitation today**: When an answer is corrected in [src/chat_harness/storage/feedback.py](../src/chat_harness/storage/feedback.py), the store saves the corrected full answer as an exemplar (often hundreds of tokens), discarding *what the model got wrong*. In addition, `T10a` maintenance skips exemplars (`memory.py:28`), so an exemplar with `applicability = "docker compose networking"` never matches `"container DNS"` or a Spanish prompt.
- **New mechanic**:
  - Store compact **contrastive pitfall rules** derived from `(bad_attempt -> user_correction)` or `(flagged_attempt_1 -> clean_retry_2)` — e.g., *when matching `<terms>`, avoid `<specific mistake>`*. Injecting a short guardrail constraint consumes a fraction of the context budget of two full exemplar Q&A pairs, leaving more room for evidence and history while directly steering small models away from known repeat errors.
  - Extend `T10a` maintenance to derive bilingual aliases for `exemplar.applicability` (kept revisioned and undoable, matching note aliases) so saved examples generalize across phrasing and English/Spanish.

### 2. Closed-Loop Source & Query Learning from Stored Turn Telemetry
- **Limitation today**: Every search in [src/chat_harness/search/pipeline.py](../src/chat_harness/search/pipeline.py) treats all domains and query phrasings statelessly, even after hundreds of turns.
- **New mechanic**:
  - **Empirical Domain Utility Priors**: Join `turn_evidence` + `evidence` + `answer_checks` + `feedback` locally in SQLite. Origins whose fetched pages repeatedly fail extraction (`0` usable passages), hit timeouts, or correlate with `stale` / mismatch flags get ranked behind historically high-yield, clean-extracting domains when choosing `max_pages = 4`, avoiding wasted `fetch_timeout_s` waits on JS-shell or paywalled sites.
  - **Failed-Query -> Successful-Reformulation Memory**: When Turn $k$ triggers D9 (`coverage_trigger`: missing anchor terms, 0 usable passages) and Turn $k+1$ in the same conversation reformulates the question and retrieves cited passages, propose a `terminology` candidate mapping the failed phrasing or acronym to the terms that matched in the library or web.

### 3. "Crystallizing" Repeated Reasoning into Zero-Token Deterministic Skills
- **Limitation today**: [src/chat_harness/computed.py](../src/chat_harness/computed.py) (`T25`) bypasses the model only for built-in `arithmetic`, `dates`, and `recall`.
- **New mechanic**: The largest efficiency gain a harness can achieve is **not calling the model at all** on recurring structured tasks. When a class of requests recurs (unit/base conversions, cron/timestamp parsing, log/CSV/JSON extraction, recurring project checks), allow promoting a **tested deterministic Python/CLI recipe** gated by an explicit unit test and strict unambiguous input matching (`D32`). Matching turns run in milliseconds at zero token cost (`answered_by = "skill:<name>"`), while `Retry` still routes to the model on demand.

### 4. Telemetry-Driven Adaptive Budgets (Preventing Wasted Tokens Before Generation)
- **Limitation today**: `evidence_limit_tokens` and `max_output_tokens` are static per binding, even though SQLite records `finish_reason`, `admitted_input_tokens`, and which `S1..Sn` aliases each model actually cited.
- **New mechanic**:
  - **Adaptive Passage Cap**: Where stored turn history shows that on narrow single-entity lookups a given GGUF cites only `S1`–`S3` while `S4`–`S12` inflate prefill tokens without reducing `unsupported` flags, apply a tighter soft passage cap on narrow anchor queries while preserving the full allowance for broad synthesis/comparison prompts.
  - **Task-Conditioned Thinking Control (`T26`)**: Combine per-model `attempts.finish_reason == "length"` history with prompt cues to disable or cap `<think>` tokens on simple lookups and maintenance jobs while reserving deep reasoning budgets for math, code, and multi-constraint turns. Avoiding unnecessary `<think>` tokens directly reduces decode wall time.

### 5. Idle-Time Verified Checkpoints for Long Threads
- **Limitation today**: Once history exceeds `soft_limit_tokens`, older turns drop off (`T29`'s `history_digest` keeps only the opening 160 characters of dropped *user* messages, losing answers and established decisions).
- **New mechanic**: Have the idle `Maintenance` worker pre-compute a **D8-checked structured checkpoint** of aged-out exchange blocks aligned to `history_step` boundaries (`T29`). Checking every number and link in the checkpoint against the turns it summarizes provides bounded $O(1)$ prompt size and stable KV-cache prefixes across long threads without silent hallucinated drift.

---

## Part 2: Laptop GPU, KV-Cache & Model-Load Optimization (Thinking Outside the Box)

On a laptop GPU:
- **Token generation (decode)** is **memory-bandwidth-bound**: each generated token reads active model weights plus KV cache across unified memory. Faster decode requires **emitting multiple tokens per weight read** or **streaming fewer bytes per token**.
- **Prefill (TTFT) and model loading** are **compute-bound and I/O / virtual-memory-bound**: governed by KV-cache prefix hits, pre-turn HTTP round-trips, and `mmap` / NVMe page residency.

### 1. Unlock Persistent Per-Conversation KV Slot Saving (`--slot-save-path` Is Already Configured, Never Called)
- **Current state**: [config.example.toml](../config.example.toml) (lines 262–264) already launches `llama-server` with `--slot-save-path ~/.cache/chat-harness/slots` and `--parallel 1`, yet [src/chat_harness/providers/llama_server.py](../src/chat_harness/providers/llama_server.py) only ever calls `/slots/{id}?action=erase` — never `action=save` or `action=restore`.
- **Why it hurts today**: Under `--parallel 1`, *every time* background `Maintenance` runs a note/extraction job, `Verify counting` runs, or the user switches from Conversation A (e.g. 12K tokens) to Conversation B and back, Slot 0's KV state is overwritten and `llama-server` must recompute Conversation A's entire 12K-token prefill on the GPU.
- **Design**: Before `Maintenance` borrows `LocalPool`, or before switching `conversation_id`, call `POST /slots/0?action=save` (`conv_<id>_<model_hash>.bin`), and call `action=restore` when returning to that conversation (unlinking `conv_<id>_*.bin` inside `delete_conversation` so `D27` deletion guarantees hold). Restoring serialized KV state from an NVMe SSD avoids full-context GPU re-prefill.

### 2. Zero-Draft-Model Speculative Decoding: Prompt-Lookup / N-Gram Speculation (`--draft-max` + `--lookup-cache-*`)
- Standard speculative decoding requires loading and managing a second draft GGUF. `llama-server` also supports **model-free Prompt Lookup / N-gram speculation** (`--lookup-cache-dynamic`, `--lookup-cache-static`, `--draft-max`).
- **Why `chat-harness` fits this unusually well**: Grounded web/library answers (`[S1]`), attached-file Q&A (`T27`), and code answers frequently emit multi-token spans (names, dates, URLs, identifiers, quoted phrases, file paths) that *already appear in the prompt or earlier turns*.
- Proposing candidate n-gram continuations on CPU takes microseconds, and the GPU verifies all accepted tokens in **one single forward pass** — trading idle GPU ALU capacity during decode for scarce memory bandwidth.

### 3. Overlap Conversation History Prefill With Web Search & Page Fetching
- **Current timeline on a searched turn**:
  1. User sends message -> search provider query + fetching up to 4 web pages takes seconds of network I/O while the local GPU sits idle.
  2. Only after HTML extraction finishes does `llama-server` start prefilling `[system + history + web sources]`.
- **Parallel prefill hiding**: When a searched turn starts (with `release_model = false` and `LocalPool` free), issue a background zero-generation (`n_predict = 0`, `cache_prompt = true`) prefill of `[system, ...fitted_history]` into Slot 0 **concurrently with network search and page fetches**. When web passages finish fitting, the conversation history is already resident in Slot 0's KV cache, leaving only the tail `[Web sources]` block to prefill before the first token streams.

### 4. Collapse Sequential `/tokenize` HTTP Round-Trips in `pack_context`
- **Current state**: As documented in [docs/context-cache-2026-11-05.md](context-cache-2026-11-05.md), a cold turn with history, 12 candidate passages, and memory in [src/chat_harness/context.py](../src/chat_harness/context.py) can issue up to ~17 sequential `/apply-template` + `/tokenize` HTTP calls before dispatch.
- **Two-phase exact packing**: Estimate candidate deltas locally in Python in `<1 ms` (or cache per-passage token lengths) to choose the candidate cut, then perform **1–2 full-prompt native `/apply-template` + `/tokenize` calls** (stepping ±1 item only if template glue tokens cross `hard_input_allowance`) before `require_fit`. Admission remains 100% native-exact while removing ~90% of pre-turn serialization and loopback HTTP overhead.

### 5. Prefix-Stable Prompt Ordering for Multi-Turn Document Q&A (`T27` / `T21`)
- Today, attached-file and library passages sit inside the latest user turn at the tail of the prompt. Asking multiple follow-up questions against the same reference document shifts or re-attaches text after changing history.
- Placing conversation-pinned reference material immediately after `system` (ahead of growing `user`/`assistant` turns) keeps `[system + reference document + turns 1..k]` prefix-identical across follow-up turns, turning repeated document prefills into `cache_n` prefix hits.

### 6. `llama-server` Kernel, Quantization & Laptop Residency Levers (Testable via `tools/phase0`)
- **Flash Attention + Quantized KV (`--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0`)**: [config.example.toml](../config.example.toml) (lines 262–264) currently specifies `f16` K/V without `--flash-attn`. Enabling Flash Attention on Metal fuses attention in fast on-chip memory and unlocks `q8_0` K/V caches, halving KV cache footprint and attention memory traffic during long-context decode (to be compared directly against `f16` via `tools/phase0` and a `D12` row).
- **Sparse MoE & Hybrid-Attention GGUFs on Unified Memory**: Unified-memory laptops have high total RAM relative to memory bandwidth. Sparse MoE models (e.g. ~30B total / ~3B active parameters per token) or hybrid linear/recurrent-attention architectures keep high total capacity in RAM while streaming only a small active fraction of weights per generated token.
- **Sequential Page-Cache Prefetch & Wired-Memory Headroom on Model Switch**: When [src/chat_harness/local_models.py](../src/chat_harness/local_models.py) loads a new GGUF, issuing sequential read-ahead (`posix_fadvise` / macOS `F_RDADVISE`) warms the OS page cache at full NVMe sequential throughput rather than faulting pages incrementally during tensor setup, while verifying that `model_bytes + kv_bytes` stays comfortably below macOS `sysctl iogpu.wired_limit_mb` prevents sudden Metal swap cliffs.

---

## Recommended Starting Pair

1. **Inference & latency**: Wire `/slots/0?action=save` and `restore` around `Maintenance` and conversation switches (using the existing `--slot-save-path`), reduce `pack_context` to 1–2 final exact `/tokenize` checks, and benchmark `--flash-attn on`, `q8_0` KV, and `--lookup-cache-dynamic` in `tools/phase0`.
2. **Self-improvement & token efficiency**: Build the **Contrastive Mistake Ledger + Exemplar Alias Expansion** on top of `feedback` / `T10a`, alongside **Domain Utility Priors** computed from the existing `turn_evidence` and `answer_checks` tables.

---

## Review (2026-11-14)

A second agent's review of the text above, requested by Angel. Checked
against the code on branch `plan-2026-11-08`, `docs/DECISIONS.md`, and
`llama-server --help` on the installed build (11669, commit 620d2225c).
Nothing here was run on a model: no throughput, latency or quality claim
is confirmed or refuted. The doc is an idea list, not a plan.

### Wrong or outdated

- **2.2, speculation flags**: `--draft-max` has been removed in build
  11669 (its help text says to use `--spec-draft-n-max` or
  `--spec-ngram-mod-n-max`). Model-free speculation is selected with
  `--spec-type ngram-simple|ngram-map-k|ngram-map-k4v|ngram-mod|ngram-cache`
  and tuned with `--spec-ngram-*`. `--lookup-cache-static` and
  `--lookup-cache-dynamic` still exist.
- **2.6, flash attention**: `--flash-attn` defaults to `auto` in build
  11669, so a launch line without it does not mean it is off. Only the
  `q8_0` K/V part is a change to test. Not verified: what `auto` resolves
  to on Metal for Angel's models (the server log says).
- **2.1, slot saving**: true that the harness only calls `action=erase`.
  Missing: llama-server already keeps idle slots in a RAM prompt cache
  and restores them (`--cache-ram`, default 8192 MiB;
  `--cache-idle-slots`, default on). The documented launch flags set
  `--cache-ram 0`, the Phase 0 baseline, which turns that off. Testing
  that flag comes before any save/restore code. The README already notes
  that `/reset-cache` does not clear a RAM prompt cache.
- **2.4, "~90%"**: an invented number. The 17 requests are one synthetic
  cold case from `docs/context-cache-2026-11-05.md`; the identical repeat
  made 0, because a count cache already exists
  (`_COUNT_CACHE_ENTRIES` in `providers/llama_server.py`). "<1 ms" in the
  same item is also unmeasured.
- **1.1, "discarding what the model got wrong"**: false. An exemplar keeps
  a reference to the answer it corrects (`source_message_id`; D11:
  "rejected-answer reference").
- **2.5, re-attached documents**: the premise is wrong. Under D34 and T27
  a file is sent once; follow-up turns do not resend it and carry only the
  source's stub. Nothing is re-prefilled today.

### Contradicts a decision without saying so

- **1.5, idle-time checkpoints**: D33 says a model-written history summary
  is not built. "D8-checked" oversells it: D8 checks digits and links
  only, and passing is not verification.
- **1.1, mistake ledger**: D11 says exemplars are created only by Angel's
  explicit action. Rules derived from "flagged attempt, then clean retry"
  would learn from noise, since an unflagged retry is not a verified one.
- **1.3, deterministic skills**: D32 allows built-in kinds, each switched
  on by Angel. A recipe a model writes and the harness then runs is
  model-directed code execution, which D3 defers. A recipe added by a
  ticket is one more computed kind and fits D32.
- **1.4, adaptive budgets**: defaults that change themselves from stored
  correlations, against the rule that a row justifies a default first.
  Citing a source is also not the same as using it. The thinking-control
  part is T26, which is drafted and waits on Angel.
- **2.5, a document pinned after the system prompt**: a new feature that
  changes what every later turn is sent and how much room it has.

### Weaker than presented

- **2.3, prefill during web fetch**: the history is normally already in
  the slot from the previous turn (`cache_prompt`). The gain exists only
  after something overwrote the slot, the case 2.1 addresses. It needs a
  ruling on whether a zero-token dispatch counts against the frozen
  ceiling, and it only works with `history_window = "stepped"`: under
  `"fit"` the history sent depends on the evidence size.
- **2.1, slot files on disk**: conversation content in a second place
  outside SQLite. Delete (D27), forget and export would all have to cover
  them. A data-policy change; file sizes are unknown.
- **2.4, two-phase packing**: it can choose different passages than
  today's packing, so it changes what the model is sent. Needs a brief.
- **1.2, domain priors**: one user's store gives small, confounded
  samples, and the priors change which pages are fetched.
- **1.2, reformulation memory**: a suggestion must be grounded in the
  user's own message today (`extraction.grounded`); this needs a new rule.
- **2.6, read-ahead on model load**: speculative until a load-time
  measurement shows a problem. macOS has `F_RDADVISE` only, not
  `posix_fadvise`.

### What to keep

1. **Measure first, build nothing** (Angel, Phase 0): `--cache-ram` on
   against 0 for the switch-back case; `--spec-type ngram-mod` on grounded
   answers; `q8_0` K/V. Flag changes only; the runner may need a case for
   each. This replaces "Recommended Starting Pair" item 1.
2. **Exemplar alias expansion through T10a (1.1)**: the soundest build in
   Part 1. It reuses the machine-derived marks and Undo that notes have.
   It loosens D11's matching, so it needs a brief.
3. **More computed kinds, one ticket each (1.3)**: unit conversions and
   timestamp parsing fit D32 as it stands.
