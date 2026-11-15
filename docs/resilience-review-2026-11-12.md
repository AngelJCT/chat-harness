# Codebase review and a path to a self-improving local assistant

2026-11-12. Requested by Angel. Analysis and proposals only. Reviewed the
working tree at `92eeb48` with the existing uncommitted additions included.
This is not a new implementation brief or an amendment to DECISIONS.md.

> **Reviewed 2026-11-14** against the code as it is two days later. Two of
> the six reproduced weaknesses are now partly fixed, and the schema and test
> counts have moved. See [Review (2026-11-14)](#review-2026-11-14) at the end.
> The text above it is unchanged.

The objective considered here is continued useful problem solving when
frontier AI access disappears. Loss of search APIs, intermittent internet,
complete disconnection and loss of the local inference process are additional
failure cases. They need different fallbacks.

## Assessment

The harness has a substantial foundation for a local assistant. Its strongest
property is control over what happens around generation: admission, counting,
attempt accounting, persistence, source provenance, scoped memory, deletion,
and visible failure. The shared controller and fixture transports make that
foundation worth extending.

Its current competence is primarily answering a message with selected context.
It does not yet have a durable problem-solving workflow, a general tool
execution boundary, or a mechanism that promotes demonstrated solutions into
reusable, tested skills. Its memory improves access to saved text and examples;
it does not establish that the assistant gets better at solving new problems.

My proposed objective is a small local model supported by a dependable library,
tools, a persistent task notebook and a collection of tested procedures. The
model can propose what to do next; observations and tests determine what
worked. There is no basis to promise competence in every field or inevitable
improvement with a fixed model. Competence must have an observable boundary.

## What exists now

| Area | Implementation inspected | Practical boundary |
|---|---|---|
| Model operation | Shared CLI/API controller, managed llama-server loading, runtime identity, verified native counting, typed estimates, frozen attempts and limits | Qualification remains per file/runtime/path. Several recent features have only fixtures. |
| Research | Tavily, bounded public-page fetching, extraction, BM25 passage selection, duplicate reduction, stored snapshots, citations and optional corroboration | Mainly one query and answer. The optional second query excludes an origin; it is not a general investigative loop. |
| Local information | FTS5 library, PDF/text/HTML/Markdown readers, local-only attachments, whole-file admission when a file fits | Lexical retrieval, cue-dependent lookup, lossy document structure, no scanned-PDF text extraction. |
| Working context | Complete exchanges, binary-search packing, optional stepped window and a digest of earlier user-message openings | No explicit durable representation of goals, constraints, verified results, failed hypotheses or remaining work. |
| Memory | Scoped notes, revisions, forgetting, candidate approval, translation/aliases, approved and corrected exemplars | Notes match words; exemplars require applicability words. No success-driven skill promotion or demonstrated transfer. |
| Exact operations | Opt-in arithmetic, date calculations and quotation of earlier user messages | Narrow whole-message forms; no general tool executor. Even these currently depend on binding preparation. |
| Workbench | Bundled UI and fonts, streaming stages, source previews, copy, drafts, settings, older conversations, export | A usable research interface. More visual redesign is not the next capability bottleneck for this objective. |
| Durability | SQLite v21, migration backups, deletion rules, SQLite backup plus JSONL export | The database copy can be opened directly. The export does not preserve the runtime, models, configuration, original library files or installation dependencies. |
| Evaluation | Frozen bilingual factual questions, bare/harness comparison, per-model row runner, improved counting/timing metrics | Does not measure multi-step tasks, long conversations, tool success, learning transfer, outage recovery or independent offline evaluation. |

The core paths inspected include
[controller.py](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/controller.py),
[context.py](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/context.py),
[turn.py](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/turn.py),
[search](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/pipeline.py),
[memory retrieval](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/storage/memory.py:296),
[feedback](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/storage/feedback.py),
[evaluation](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/evaluation/run.py),
and the API and frontend source. This was a broad code-path review, not a claim
of exhaustive line-by-line verification of the repository.

## Evidence checked in this session

- Strict Python fixture suite: **1,066 passed** with
  `uv run pytest -q -p no:cacheprovider -W error` and offline dependency
  resolution. The first sandboxed run could not bind fixture sockets; the
  full rerun with loopback permission passed.
- Frontend: **168 tests passed**, across 19 files. TypeScript checking passed.
- Additional scratch probes used temporary synthetic stores, synthetic files
  and fixture transports. They are described below and did not become new
  committed regression tests.
- No live model, live search provider, personal store, new judge run or
  Phase 0 benchmark was used. No new model qualification or performance result
  was produced. The redesigned page was read and tested, not visually
  re-exercised in a browser during this review.

The existing
[9B comparison](/Users/angelcarrion/Documents/chat-harness/evals/runs/2026-11-11-local-compare-b555a5e9-863ab710.md)
is useful but narrow. One run per arm, judged by a hosted model without the
pending human spot checks, reports:

| Measure | Bare | Web Auto |
|---|---:|---:|
| Answerable questions correct | 18/26 | 25/26 |
| Correct abstention on scored unanswerable questions | 0/8 | 2/6 |
| False premises rejected | 3/6 | 3/6 |
| Confidently wrong among scored items | 19/40 | 3/38 |
| Median time to first visible text | 14.796 s | 71.176 s |

Two Web Auto unanswerable results were `unclear`, hence the different
denominators. This is not a comparison of all current settings: the coverage
trigger was off and the run used earlier D8 rules. The timing starts with
generation and excludes admission/search, as
[_generate](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/evaluation/run.py:144)
implements it. It includes the model reading its prompt and any separate
reasoning before answer text. These results motivate better retrieval and
completion control; they do not prove which part caused the extra wait.

The earlier same-model review experiments also matter. Their recorded
preservation/conflict tradeoffs are a reason to avoid reinstating a mandatory
self-review stage as a truth check. See the existing
[direction review](/Users/angelcarrion/Documents/chat-harness/docs/harness-direction-2026-11-02.md).

## Reproduced weaknesses

### 1. Procedural questions can bypass an available local manual

With web disabled, a synthetic indexed manual, a synthetic store and a fixture
local binding, the following messages each produced a direct index hit:

- `How do I fix a leaking tap?`
- `Help me troubleshoot a failing water pump.`

Both actual controller turns recorded library status `no_cue` and sent zero
sources. `Search for a leaking tap.` searched the same index and sent one
source. The cause is
[_library_for](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/controller.py:659),
which gates local lookup with the web factual-cue rules. General how-to and
troubleshooting requests are not reliably covered by those rules.

This follows the present D10/D30 policy, so it is a design limitation to amend
explicitly. For the proposed assistant it is a high-priority capability gap:
owning a useful manual helps only when the system actually consults it.

### 2. Removing a configured library root does not immediately exclude its text

Indexed a synthetic file under `manuals`, then constructed a library using
the same index but configured only `other-manuals`. A lookup still returned
`library:manuals/maintenance.md`, marked stale.

[lookup](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/library.py:346)
queries the whole index.
[_changed](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/library.py:334)
treats an unconfigured root as changed, but its result only adds a stale mark.
It does not exclude that source. Reindexing removes it; changing roots alone
does not.

This is a concrete configuration-boundary defect. Bind index validity to its
root configuration and enforce configured-source membership at lookup. A
folder with the same basename at a different location must also be handled.
Keep the ability to use an intentionally retained stale source separate from
permission to consult a removed collection.

### 3. Computed answers are unavailable when the local runtime is down

Enabled arithmetic and sent `2 + 2` through a synthetic API harness whose
fixture `/props` raised a connection error. The result was HTTP 503
`runtime_unavailable`; the only request was `GET /props`.

[new_turn](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/controller.py:476)
checks and prepares the binding before selecting a computed answer. D32
explicitly leaves no-binding computation undecided. For resilience, basic
calculation, library search and document reading should remain useful when
generation cannot run. This needs a deliberate model-independent admission
path, with its own recorded resource limits and clear retry semantics.

### 4. Document ingestion loses executable code structure

A synthetic Markdown fenced Python function containing a newline and indented
`return` became `def twice(x): return x * 2`. The reader removes fence lines,
strips indentation and joins paragraph whitespace in
[_markdown_page](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/library.py:144).
Plain-text and subsequent passage chunking also normalize whitespace.

The example demonstrates structural loss, not a measured model failure. More
complex Python, shell sequences, YAML and tables depend on that structure.
Technical manuals need preserved code blocks and stable source ranges through
extraction, chunking, storage and rendering. The new answer syntax highlighting
does not restore structure lost before generation.

### 5. Attachment expiry prevents reuse but does not bound retention time

After advancing the controller's synthetic clock past 600 seconds, the expired
attachment remained in `_attachments`. Calling `attachment(conversation_id)`
then removed it and returned `None`.

[Expiry](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/controller.py:439)
is lazy, per conversation. Unvisited conversations can retain their extracted
text for the process lifetime. Add active cleanup and a total retained-byte
budget. This probe establishes retained Python objects, not an observed memory
exhaustion event or secure erasure of process memory.

Static inspection also found that PDF processing has an input-file cap but no
separate extracted-text, page, processing-time or worker-memory limit. That
deserves bounded adversarial fixtures before treating arbitrary large manuals
as reliable inputs; no PDF exhaustion test was run here.

### 6. Grounding checks cannot establish the relation a sentence asserts

The source `Fixture A contains 42 units. Fixture B contains 7 units.` and answer
`Fixture B contains 42 units [S1].` produced one checked sentence and no flags.
The digits occur in the cited source, even though the answer assigns them to
the wrong subject.

This is the documented boundary of
[the number check](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/grounding.py:317),
not a regression. Names present somewhere in the input and counts of separate
sites do not solve this relation problem either. Future skill promotion and
task completion must never treat an unflagged answer as independent proof.

## Proposed capability direction

### A. Make independence an exercised property

Introduce explicit operating modes with observable network boundaries:

| Condition | Required behavior |
|---|---|
| Frontier APIs unavailable, internet works | Local inference and ordinary research keep working. A hosted judge or planner is never required to complete a user task. |
| Search provider unavailable | Supplied URLs and the local corpus remain usable. A search-adapter boundary permits an independently configured alternative. No silent destination change. |
| Internet disconnected | No external dispatches, including model preparation, maintenance and evaluation. Sources carry their saved dates and limits. |
| Local model unavailable | Reading, search, saved task state, export and deterministic tools still work. |
| Machine or installation lost | Restore the application and its knowledge from the recovery bundle on a supported machine without downloading dependencies. |

The current `[web] enabled = false` intentionally stops search and page
fetching only. It is not a global network-denial control. Test any new strict
offline mode at transport boundaries and with actual network denial.

Build a recovery bundle containing approved model files and their checksums,
tokenizer/templates, a known working runtime and build instructions, Python
and dependency artifacts, the application and bundled UI, configuration,
original corpus files and their manifest, store backup, and recovery steps.
Record licensing and platform requirements. Keep redundant copies and test a
restore using a clean profile without relying on development caches. A JSONL
import is unnecessary for the first restore drill: the existing SQLite copy
already opens as a store.

### B. Build a library that can support unfamiliar tasks

Start with a small, curated set of documents matched to actual tasks: technical
documentation, equipment manuals, foundational textbooks, worked examples and
the user's own approved procedures. Preserve originals, versions, provenance,
dates and the conditions under which a source applies.

Separate local lookup policy from external query policy. Retrieve for
procedural requests and allow follow-up reading of a document's neighboring
sections. Preserve code, tables, negation and units. Assess retrieval recall on
English and Spanish paraphrases and unfamiliar terminology before adding a
local embedding model or reranker; an added model must earn its memory,
latency and operational cost.

Add deliberate promotion of useful researched material into the corpus, with
ownership and deletion semantics. Today's per-turn snapshots are valuable
provenance, but they are not a searchable general knowledge archive.

For broad offline references, evaluate an adapter to an existing archive
format. [Kiwix Server](https://get.kiwix.org/en/solutions/applications/kiwix-server/)
already serves and searches ZIM collections locally. This is a candidate
integration, not installed or tested here. Use an explicit local-source
adapter; do not weaken the public-only web fetcher's address restrictions to
reach a local archive.

### C. Add a bounded problem-solving controller

A task should persist its goal, constraints, available resources, observations,
open questions, proposed next step and completion test. Every important
statement should identify whether it is a user constraint, source-backed fact,
tool result or untested hypothesis.

The loop would be:

1. Establish what successful completion looks like.
2. Retrieve the relevant instructions and prior tested procedures.
3. Propose one small action or one missing observation.
4. Validate the action and execute it within its permissions and limits.
5. Compare the result with the completion test; update the task record.
6. Continue when useful new evidence is available, otherwise explain the
   unresolved issue or ask for the specific observation needed.

Begin with narrow typed actions: library search, source-range reading,
calculation, units, structured-file inspection, and tests in a disposable
workspace. Add general code execution only behind an OS-enforced isolation
boundary with file/network/resource limits. A Python subprocess with a
timeout alone is not an isolation boundary. Reading a document cannot grant
permission to run its commands.

Native function calling is not a prerequisite for a narrow action protocol.
A small validated output contract can work if the particular local model
demonstrates it. Parsing failures and retries still consume the recorded
budget; a grammar guarantees structure, not a correct action.

This is a new task mode, not permission to silently exceed today's two-attempt
turn ceiling. A future brief must define a frozen task-wide budget covering
all model dispatches, retries and substeps, plus tool actions, elapsed time
and resource use. Restarting the task must not reset its budget or repeat a
side effect. Reuse the current store and attempt machinery where appropriate.

### D. Turn experience into tested, reusable procedures

Keep four kinds of information distinct:

| Kind | What gives it authority |
|---|---|
| Preferences | The user's explicit choice |
| Knowledge | A named source, version, date and applicability |
| Experience | A record of actions, actual observations, outcome and uncertainty |
| Skills | A procedure with preconditions, inputs, tools, checks, failure cases and qualification evidence |

Extend the existing examples rather than build an unrelated second memory
system. A proposed skill might say how to inspect a CSV before summarizing it,
or how to diagnose a service from its logs. It should store the tested method,
not merely the answer that happened to look good.

Use a promotion lifecycle: candidate, tested on its originating case, tested on
held-out variations, active within its qualified scope, retired or rolled back
when contradicted. Keep failed attempts as evidence against repeating a bad
procedure under the same conditions. Do not promote the model's own praise of
its answer or an unflagged D8 result as success.

For mechanically checkable tasks, promotion can eventually be automatic under
an approved policy. Subjective outcomes and facts without independent support
need human confirmation or remain provisional. Evaluators and holdout cases
must not be editable by the candidate they are judging.

There is research precedent for external experience improving behavior
without weight updates. [Voyager](https://arxiv.org/abs/2305.16291) accumulates
executable skills using environmental feedback in Minecraft and uses GPT-4.
[Reflexion](https://arxiv.org/abs/2303.11366) retains feedback in episodic text
memory. These motivate an experiment; neither establishes this harness's
small-model performance or cross-domain reliability. Research on
[intrinsic self-correction](https://arxiv.org/abs/2310.01798) also found failures
and degradation in the reasoning settings it studied. The practical proposal
here therefore ties learning to external outcomes.

### E. Use frontier access now to prepare assets that survive its loss

Use available strong models to help draft task curricula, compact worked
examples, candidate procedures, test cases and document explanations. Verify
these artifacts with execution, original sources and human review. Exercise
every retained procedure with the actual local model, without the teacher
present. Personal memory stays under the existing destination policy.

The useful inheritance is a validated corpus, skill collection and evaluation
set. Large piles of generated text, unreviewed summaries or teacher-only
successes would not establish independence.

Weight adaptation is a later experiment. If retrieval and tested procedures
plateau on a repeated skill, consider a small adapter trained from approved,
externally checked examples. Preserve the original weights, run unrelated
retention tests and holdouts, and keep rollback available. No claim is made
that fine-tuning will help this model. Do not create a loop that trains on
uncorroborated model answers and then uses those answers as its evaluation.

### F. Measure useful capability and the cost of getting it

Keep D12 for historical comparison, and create separate task suites. Initial
families should cover document research, calculations and data handling,
software repair in synthetic repositories, manual-based troubleshooting,
multi-turn constraints, and learning transfer. Include unknown answers,
conflicting sources, stale instructions, misleading retrieved text, missing
tools, unavailable networks and interrupted processes.

Use a task-appropriate success test: executable tests, a validated output
file, calculation invariants, source traceability, or a human rubric for a
procedure that cannot be safely executed in the environment. A local model's
judgment can assist review but should not supply the sole success signal.

Compare bare model, current harness and candidate on the same model/runtime
and task inputs. For learning, compare memory disabled, existing examples,
and candidate skills on unseen variants, then check unrelated tasks for
regression. Keep learning data and final assessment separate.

Track completion, incorrect claims of success, appropriate stopping,
unnecessary abstention, human interventions, retrieval misses, action errors,
generation attempts, total tokens, end-to-end time, and peak resource use.
Measure energy where the hardware supports it; unknown remains unknown.
Optimize the cost per successfully completed task as well as answer latency.

Use per-model profiles only after measured comparisons of reasoning control,
sampling, context/evidence size and the cache window. The current code already
has bounded caches and efficient history-count search. Releasing the model
during fetch improves sharing between conversations; it is not by itself a
single-answer speedup. Preserve a fast direct-answer path for simple tasks.

## Work order and observable exits

| Order | Deliverable | Exit evidence |
|---|---|---|
| 1 | Current-code qualification and reproduced defect fixes | Root exclusion, attachment retention and document structure have regressions. Current settings have model-specific results, with default-trigger behavior separately measured. |
| 2 | First independent vertical slice | With external network denied, consult a synthetic local manual for a procedural request, use a deterministic tool, produce a checkable result, restart and recover the task. |
| 3 | Recoverable installation and corpus | Restore on a clean supported environment with no downloads. Model-down mode still reads/searches/calculates. Missing components fail visibly. |
| 4 | Bounded tools and durable tasks | Tool errors, interruption, repeated actions and budget exhaustion have explicit outcomes. Tests show that retrieved instructions cannot widen permissions. |
| 5 | Skill learning pilot | A fixed local model improves on unseen variations of a task after a validated experience, without losing performance on the retention set. Record failures as well as gains. |
| 6 | Broader curriculum and optimization | Expand only the task families that pass. Tune cost per successful outcome and qualify each supported model profile. |

The first learning demonstration should be small and falsifiable: complete a
synthetic file-processing task, encounter a planted edge case, use an external
test to diagnose it, preserve the corrected procedure, restart, and succeed
on a differently worded case with different data. The held-out test checks
the artifact and source data. A repeated answer to the same question is not
evidence of transfer.

## Boundaries and remaining uncertainty

These proposals require scoped decisions before implementation where they
change model requests, defaults, external payloads, schema or D3 deferrals.
This review does not change those rules, the frozen blueprint or the
application. It adds no dependencies or model calls and enables no settings.

No inference is made about the current contents of Angel's real store or
library. The real schema upgrade, actual corpus quality, hardware/power
requirements, local-tool reliability, recent feature performance on llama-server,
and the amount of transferable learning remain unverified. No restore drill,
live browser walkthrough, new benchmark row, or automatic self-modification
was performed. No new timing, token or hardware measurement is invented.

Operational trust would come from repeated demonstrations that the system can
recover, consult its references, use tools, detect failed attempts and retain
validated procedures under the intended resource limits. It would remain a
user-controlled assistant whose capabilities and limits are visible.

---

## Review (2026-11-14)

A second agent's review of the text above, requested by Angel. Checked
against the working tree on branch `plan-2026-11-08` (schema v22; 1119
Python and 204 page tests). The probes below used the doc's own examples
on synthetic inputs. Nothing ran on a model, a live provider or Angel's
store. The doc's facts hold; its proposals are sound in direction but
describe a multi-phase programme, not a next ticket.

### The six reproduced weaknesses, today

| # | Weakness | Status on 2026-11-14 |
|---|---|---|
| 1 | Procedural questions bypass a local manual | Still true. `route()` under Auto returns no search for both example messages and a search for "Search for a leaking tap."; `_library_for` still follows it. |
| 2 | A removed library root is still searched | Fixed 2026-11-13: `lookup` drops rows whose root is not configured (`test_a_folder_taken_out_of_the_roots_is_no_longer_searched`). Remaining gap: the filter compares the folder's name, so a different folder with the same basename still matches the old index (its files come back marked stale). |
| 3 | Computed answers need the runtime | Still true. `new_turn` calls `prepare` before `_computed`. D32 leaves no-binding computation undecided. |
| 4 | Markdown code loses its structure | Still true. `_markdown_page` on the doc's example gives `def twice(x): return x * 2`. |
| 5 | Expired attachments stay in memory | Mostly fixed 2026-11-13: `_sweep_attachments` drops every expired file whenever any file is attached or looked up. Still open: no timer, no total retained-byte budget, and no page or text ceiling for PDFs (a known defect in STATUS.md). |
| 6 | The number check does not establish the relation asserted | Still true, by design. The doc's example gives one checked sentence and no flags. |

### Other facts

- **Eval table**: every figure matches
  `evals/runs/2026-11-11-local-compare-b555a5e9-863ab710.md`. The caveats
  are right: one run per arm, trigger off, earlier D8 rules, and the
  first-text timing starts at generation (admission is a separate row).
- **Offline**: correct. `[web] enabled = false` stops search and page
  fetches only; hosted bindings, maintenance and the eval judge can still
  dispatch.
- **Stale since it was written**: SQLite v21 is now v22; the test counts
  (1,066 and 168) are now 1119 and 204; work-order item 1 is partly done
  (rows 2 and 5 above).
- **Not checked**: the Kiwix Server description and the three paper
  citations. They match what the reviewer knows; none was fetched.

### Where the proposals need more

- **Size**: sections C and D (task controller, tools, skill promotion)
  reverse D3 deferrals and need a new task-wide attempt budget. The doc
  says so, but the work order reads as six sequential deliverables; each
  is several briefs.
- **Time per task**: every step of the task loop is a generation. The one
  measured Web Auto run had a 71.176 s median to first visible text, so
  the duration of a multi-step task is unmeasured and may be the binding
  constraint. Section F tracks cost; section C does not design for it.
- **Skill learning**: nothing yet shows that a small fixed model
  transfers a stored procedure to a new case. The doc is honest about
  this. Run the cheapest possible experiment before building any
  promotion machinery.
- **Recovery bundle**: it lists "configuration". The local config and
  `.env` carry API keys, so the bundle needs a rule for secrets
  (AGENTS.md: credentials via environment variables only).

### What to take first

Three small changes that together nearly make the doc's "first
independent vertical slice" (work order 2). Each needs a brief.

1. **Library lookup for procedural requests** (weakness 1). The
   highest-value item. Amends D10/D30 and changes what the model is sent.
2. **Computed answers with no runtime** (weakness 3). A decision D32 left
   open.
3. **Code-preserving ingestion** (weakness 4). Changes passage text and
   needs a reindex.

The task controller and skill learning wait until that slice has run on
llama-server.
