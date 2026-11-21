# A practical next stage for the local chat harness

2026-11-16, America/Puerto_Rico. Requested by Angel: inspect the current
direction, research Prime Intellect, Hermes Agent, Pi and DeepSeek Harness,
and develop improvements feasible in this project. Analysis and proposal
only; this document does not authorize implementation or amend DECISIONS.

My recommendation is to develop a local assistant that can retain the state
of a problem, gather the evidence needed to resolve it, and reuse successful
procedures. The first implementation should be explicit pinned project
context. Bounded research workflows should follow. Evaluation must accompany
each addition so that the system's useful behavior, rather than its feature
count, improves on Angel's actual local models.

There is already planned work. T37 needs actual HTTP revalidation checks and
generated answers when refresh fails or returns unchanged content. T39 needs
broader comparisons under the configured evidence allowance and coverage
policy. The current/news question set needs date-valid gold and repeated
comparisons. Those checks can proceed separately from new capability work;
their settings should remain off until the evidence supports a change.
[Current status](../../STATUS.md) and
[validation guide](../t37-t39-local-validation.md).

T41 is a reasonable stopping point for this wording iteration. Its final
focused coverage answers followed the substantive requirements on both
models, with minor TwIL phrasing issues. That result does not qualify all
search behavior. Further broad capability work should not become another
round of polishing these same synthetic sentences.
[T41 review](../t41-followup-review-2026-11-15.md).

The research below uses primary documentation and repositories checked on
2026-11-16. These projects are moving targets. I did not install or benchmark
them, and their documented capabilities do not establish that their methods
will work on TwIL-8B Q8_0 or Qwen3.8-27B IQ3_XXS. The proposed adaptations
are engineering judgments to test here.

| Source | Documented mechanism worth studying | Adaptation for this project |
| --- | --- | --- |
| [Prime Agent](https://github.com/PrimeIntellect-ai/prime-agent) | Persistent Python execution, context held as variables, and durable supplemental harness state. Refinement has recorded snapshots and leaves its base system prompt immutable. | Keep working data and reusable procedures outside the prompt; load a bounded selection and version proposed improvements. The first implementation needs neither a Python execution agent nor recursive subagents. |
| [Hermes memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory) and [skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills) | Bounded persistent memory, searchable past sessions, and procedures loaded on demand. Skill updates can be staged for review. | Separate preferences that should apply consistently, facts retrieved for a particular question, and procedures for doing a task. Begin with explicit user selection and reviewed updates. |
| [Pi sessions](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/sessions.md), [compaction](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/compaction.md) and [skills](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md) | Saved sessions, branches, structured compaction and selective instruction loading. Its current repository is reached by the former `badlogic/pi-mono` address. | Treat the conversation transcript and the context sent to the model as different things. Retain retrievable records while keeping the active request small. Start with explicit state instead of an additional model-generated summary. |
| [DeepSeek Harness architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) and [sessions](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/session.md) | Replaceable components, typed events and a session log from which model messages are derived. | Keep research, context selection, model dispatch and persistence separable. Extend the existing Python boundaries; a Cordis rewrite is unnecessary. Stored content must still obey this project's Delete and Forget rules. |
| [Prime Verifiers](https://github.com/PrimeIntellect-ai/verifiers) and its [current release notes](https://github.com/PrimeIntellect-ai/verifiers/releases) | Reusable tasks, execution traces and evaluation across harnesses. | Extend the existing synthetic diagnostic infrastructure into task-based acceptance checks. No RL platform or new evaluation dependency is required for that first step. |

The common lesson I would apply is to make useful state durable and selective,
and give each workflow an observable outcome. This is a proposed synthesis of
those designs, not a claim that all four implement the same architecture.

The current code already provides much of the foundation:

| Existing behavior inspected | Remaining opportunity |
| --- | --- |
| Projects scope conversations and memories; a conversation can have a system prompt. | A shared, editable project brief with current constraints and decisions is missing. This would extend existing projects, not introduce project labels again. [API](../../src/chat_harness/api.py), [interface](../../frontend/src/components/Chrome.tsx). |
| Active memories, including preferences, must share a content word with the message. | An important language or environment preference can be omitted for an unrelated question. Explicit pins should have a separate inclusion rule. [Retrieval](../../src/chat_harness/storage/memory.py), [destination and memory gates](../../src/chat_harness/controller.py). |
| The optional history digest lists openings of omitted user messages. | It cannot reliably represent the latest agreed decision or the result of a completed investigation. [Context](../../src/chat_harness/context.py). |
| Search has an initial query and an optional same-query search excluding one origin. Tavily parameters remain basic/general. | Research does not deliberately fill missing comparison criteria or choose a temporal strategy for each task. [Pipeline](../../src/chat_harness/search/pipeline.py), [Tavily adapter](../../src/chat_harness/search/tavily.py). |
| The local library retrieves matching passages using FTS5 and BM25, with file metadata and ordinals. | An isolated match may omit prerequisites, caveats or adjacent steps. Existing ordinals offer a starting point for bounded section retrieval. [Library](../../src/chat_harness/search/library.py). |
| Approved/corrected examples, memory revisions, forgetting and synthetic evaluations already exist. | There is no demonstrated workflow for promoting a reusable procedure because it helped on new tasks. [Memory](../../src/chat_harness/memory.py), [diagnostics](../../src/chat_harness/evaluation/diagnostics.py). |
| Whole-store export creates SQLite and JSONL copies. | It does not package the original library, application dependencies, runtime and model files into an offline recovery system. [Export](../../src/chat_harness/export.py). |

**1. First implementation: pinned project context.**

Give each project a small, visible brief: its current objective, constraints,
decisions and unresolved questions. Allow the user to pin existing relevant
memories rather than making a second uncontrolled copy of every note.
The initial version should be manually maintained. A new conversation in
that project should use the same approved context even when its question
shares no words with the pinned items.

For example, a project could say: responses in Spanish; use the existing
Python stack; operate offline where possible; SQLite is the chosen store;
the unresolved issue is recovery after an interrupted import. The next
question should not need to restate these constraints. Project context must
remain distinct from externally supported facts and from a model's tentative
suggestions.

Use a counted allocation within the existing context limits. Show which
revisions were included and when a required pin cannot fit. Do not silently
drop a supposedly mandatory constraint. Ordinary notes and examples remain
retrieved within the remaining allocation. Changes should not continuously
rewrite the immutable portion of the prompt merely to imitate another
harness's memory design.

The first slice needs no additional generative call. It must respect project
scope, memory-disabled behavior, existing local/hosted destination rules,
edits and forgetting. Pinned private context must never become input to a
web query. Define retry behavior for updated or forgotten revisions in the
ticket: reproducibility cannot restore content that the user has forgotten.
Schema/pin metadata and model-input changes need a new brief before coding.

Likely implementation boundaries: `storage/memory.py`, `controller._memory_for`
and `_pack`, `context.pack_context`, API/view contracts, and the existing
project/memory UI. SQLite and the existing Python stack are sufficient for
the proposed initial mechanism; no embedding service is needed.

Acceptance should include an unrelated question after history is omitted,
a new conversation in the same project, an explicitly different project,
reopening the store, editing/unpinning/forgetting, memory disabled, the hosted
destination gate, and an over-budget brief. Check actual admitted and sent
requests and search payloads. Then evaluate whether both local models follow
the constraints on frozen synthetic tasks, with matched baselines and repeated
runs. Inclusion in the request and compliance in the answer are separate
results. All lifecycle/privacy/budget invariants are mandatory; semantic
acceptance cases and repetition rules should be fixed before the live run.

**2. Next: bounded research workflows.**

Start with two explicit choices: compare specified options, and investigate
a recent change. A small form or user-edited plan supplies the objects,
criteria, relevant date and region. The controller can prepare searches and
assemble evidence without asking the model to invent a tool-call sequence.
Ambiguous requests should remain ordinary chat or ask for the missing field.

For a comparison of two programs, the app should seek evidence for each
program's requested license, platform support and offline behavior. If one
criterion has no candidate evidence, allow a bounded follow-up targeted to
that gap. Share its search allowance with the existing corroboration pass
rather than letting independent features stack extra searches. Queries must
use authorized current-request fields, not private project memories.

An evidence table should make the work inspectable: requested criterion,
candidate excerpts, source/version/date, and whether text was actually sent
to the model. A lexical match is only a retrieval hint. It cannot certify
that a criterion is answered, that a document is irrelevant, or that two
sources corroborate a claim. Empty cells remain unknown; T41's distinctions
between failed retrieval, missing matches and budget exclusion still apply.

For recent changes, retain separate publication, modification, retrieval and
validation provenance. Select news or date filters only for appropriate
questions. Tavily documents these controls, but this harness has not
qualified their behavior; a date window may exclude a useful continuously
updated page. Keep Tavily and test the payload changes as their own variable.
[Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search).

Keep one answer generation in the normal path, leaving the existing second
attempt for retry. All searches, page reads, counted inputs and elapsed time
must be recorded separately. A future model-assisted planner would consume
an attempt too; it cannot be hidden as free preparation.

Acceptance tasks should include one-sided results, missing criteria,
different units or regions, versions whose facts differ, repeated/syndicated
sources, conflicting evidence, failed refresh and an oversized early passage.
Check evidence found, read, admitted and used separately. Success means more
requested criteria answered correctly with appropriate qualifications under
declared costs, not simply more pages or more citations.

**3. Make the local library more useful and easier to preserve.**

Retrieve a bounded section around a hit: the relevant heading, prerequisite,
procedure and qualification, while deduplicating overlapping windows. Keep
code, tables and units structured where supported. First qualify the already
built T33 procedural lookup and T35 code preservation so new work does not
duplicate them. Before expanding PDF use, address the existing lack of page,
extracted-text and processing bounds in `_pdf_page`; a file-byte limit alone
does not bound the extraction work.

Let a project explicitly retain selected research sources as a local
collection, with provenance and version information. This is a curated
knowledge collection, not automatic permanent retention of everything ever
fetched. Its ownership, removal and interaction with Delete must be explicit.
The existing library and source snapshots are starting points; searchable
saved research and portable collections are new behavior.

The practical goal is to answer a useful question from a saved manual after
the internet disappears, including the caution adjacent to the matching
paragraph. Evaluate stale revisions, changed files, removed roots, incomplete
procedures and a network-disabled run. Local citations should still identify
what was actually provided. Scanned PDFs/OCR and semantic reranking can wait
for a demonstrated gap and a separate dependency/decision review.

**4. Add reusable, tested procedures.**

Build on explicit corrections and approved examples. Let the user save a
successful method with applicability, prerequisites, steps, pitfalls, expected
output and a way to check the result. Start with one explicitly selected
procedure per task; a later matcher must earn its place through evaluation.
Procedure text is guidance. It is not executable authority or proof that the
task succeeded.

Examples include comparing two versioned manuals, troubleshooting a service
from supplied logs, or reconciling a small table whose units are declared.
The procedure should preserve the method rather than the original answer.
A fact that changes next month belongs in a dated source, not embedded as a
timeless instruction.

The proposed learning cycle is:

```mermaid
flowchart LR
    A[Successful task or user correction] --> B[Candidate procedure]
    B --> C[Tests on held-out tasks]
    C --> D[Review and approve a version]
    D --> E[Use on later tasks]
    E --> F[Record outcomes and failures]
    F --> B
```

Candidate extraction, if a model is used, is an explicit counted operation.
Initial procedures can be user-authored. Nothing should silently promote its
own answer into trusted memory. Preserve failed variants and support rollback,
while forgetting clears protected source text and derived copies according
to the agreed ownership policy.

This can improve system behavior around fixed weights. Demonstrated transfer
requires success on new tasks, no damage on unrelated tasks, and useful
cost/latency tradeoffs. It is not weight training or evidence of unrestricted
recursive improvement. E16 remains deferred; a tested procedure library and
task evaluations would give a later experiment something concrete to improve.

**5. Make qualification and offline recovery part of the product.**

Extend the existing diagnostic runner with small task suites for persistent
constraints, document procedures, comparison completeness and recovery.
Use exact checks for properties that have exact answers: an expected fixture
value, a preserved file hash, a successful restart, a valid citation target,
or a bounded request count. Use human review for semantic support. Passing a
string check or a second opinion from the same model is not truth verification.
The earlier E4–E11 tradeoffs remain a reason not to add mandatory self-review.
[Previous direction review](../harness-direction-2026-11-02.md).

Keep development and held-out cases distinct, test one behavioral change at
a time, and record failures as well as successes. Compare the same evidence
and runtime when isolating model behavior. Report quality, constraint
violations, time to first visible text, total duration, generative attempts,
actual HTTP requests and typed token/cache counts. No universal score should
hide a regression in a critical category. Profile recommendations should
follow measured model/build/template behavior and the pending thinking-control
work, not inferred capabilities from parameter count.

Separately, exercise a clean offline restore: application build, dependencies,
configuration without secrets, existing database backup, chosen library files
and a manifest identifying the runtime/model files. Large models need not be
duplicated automatically. Prove what can be restored without a network on the
target platform. Desktop packaging can continue to wait; this capability is
useful with the existing local web application.

I would sequence the work as pinned project context, bounded comparisons,
section-aware local knowledge, then tested procedure reuse. Qualification runs
alongside each slice. PDF bounds and the remaining T37/T39 checks are a small
separate reliability track. Model-driven code execution, recursive subagents,
a plugin marketplace and autonomous modifications to the harness remain later
decisions; D3 deferrals and the two-attempt ceiling still apply.

The architectural changes should be incremental. The controller already
coordinates searching, reading, fitting, computing and generation. A workflow
can be ordinary Python around those capabilities. Add explicit state only
where the workflow must survive interruption; keep cancellation, deletion,
attempt accounting and destination policy in the existing central path.
Do not fork a second answer engine for the research UI.

This session changed only this proposal and its status-history entry. No
application/configuration/default changes, new dependencies, model generations,
live Tavily calls, pytest runs, benchmark measurements or evaluation row IDs.
The preceding 1289-test result belongs to T41, not this research session.
External harness behavior was inspected through documentation, not exercised
locally. Proposed benefits and small-model compatibility remain unverified.
