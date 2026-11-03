# Harness direction after E11

Status: planning proposal, 2026-11-02. Angel requested a pause in further test
and evaluation implementation to reconsider how to improve the harness around
a fixed-weight local model. This document authorizes no application changes,
new model runs, source-policy changes, dependencies or D3 exceptions.
E11 remains completed experimentally with failed acceptance.

## Recommendation

Make each model request easier before asking the model to produce an answer.
Invest first in selecting and presenting useful evidence. Keep the answer
contract small. Use programmatic checks for properties the program can
actually establish. A second opinion from the same model is fallible and must
not become a truth oracle simply because it is emitted as structured JSON.

The objective is useful, supported answers with visible limits. Infrastructure
integrity, output validity, citation provenance and factual correctness are
separate properties. More passing infrastructure tests do not establish a
better answering system.

## What the existing work tells us

- E8's minimal answers eliminated unnecessary details, preserved the requested
  answers and kept 17/18 reference outcomes in its paired run. Its reviewer
  changed no factual answers. Citation and disagreement problems remained.
- E11 improved clean supported synthetic controls from 1/12 to 10/12 against
  its fresh E9 baseline, but genuine conflict-source detection fell from 7/8
  to 1/8. Factual preservation fell from 12/12 to 5/12. A combined control
  score hid an unacceptable tradeoff between different failure types.
- Several losses came from our interface: requiring an exact question phrase,
  comparing generated names as strings, and confusing an answer year with an
  observation period. Valid evidence was present. These were not all failures
  of the model's underlying factual knowledge.
- The recent comparisons deliberately kept the evidence fixed. That isolated
  reviewer behavior but left retrieval and evidence presentation largely
  outside the improvement loop. Those results do not measure an improved
  retrieval pipeline or establish that smaller evidence packs will help.

These are findings from the existing reports, not new measurements. E8 and
E11 used different experimental comparisons; their scores are not a controlled
head-to-head ranking. E8's minimal proposal is a useful design starting point,
not a qualified production replacement.

## Concrete opportunities in the current implementation

The app already has fetching, HTML extraction, BM25 passage selection,
near-duplicate removal, source snapshots, context admission and scoped memory.
The plan should improve those components rather than add a parallel framework.

| Component | Observed behavior | Proposed direction |
|---|---|---|
| Passage selection | BM25 tokenizes passage text; the page title is not part of scoring. Selection then rotates across sources. | Account for titles and section context, and examine whether source diversity is admitting weak passages. A title can establish a fact, but a topic title alone cannot. |
| Extraction | Known HTML navigation elements are dropped, but unrelated lists inside ordinary content can survive. | Preserve coherent paragraph/section windows and distinguish page content from repeated site material. Keep headings, dates, negation, units and transcript context. |
| Evidence packing | Candidates are admitted in order until the allowance is reached. | Improve which excerpts reach the pack before increasing budgets. Do not choose an arbitrary universal source count or token target. |
| Answer contract | Minimal proposals worked better than more elaborate generated fact maps in the observed tasks. | Start with the requested answer, necessary qualification and selected source IDs. Avoid asking the model to regenerate question identities and canonical fact keys. |
| Verification | E11 executes decisions correctly from sometimes incorrect model extractions. | Distinguish mechanical validity from semantic judgment. Unknown equivalence must not be labeled a contradiction merely because two strings differ. |

Relevant implementation boundaries are
[passage selection](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/passages.py:122),
[HTML extraction](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/search/extract.py:63),
[context admission](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/context.py:141),
and the [minimal proposal](/Users/angelcarrion/Documents/chat-harness/src/chat_harness/evaluation/minimal_protocol.py:10).
This is a map for design discussion, not a request to change all four at once.

## Proposed answering workflow

```mermaid
flowchart LR
    Q[User question] --> R[Existing task routing]
    R --> E[Retrieve and prepare evidence]
    E --> P[Focused source excerpts with provenance]
    P --> A[Minimal answer]
    A --> C[Mechanical checks and citation rendering]
    C --> O[Answer with limits or evidence gap]
```

1. Keep the user's question in its original language. Preserve its relevant
   constraints without forcing a generated English paraphrase to match it
   character for character.
2. Prepare evidence before a proposed answer exists. Selection should depend
   on the question and source records, not on agreement with a draft answer.
   Preserve complete fetched records and selection provenance locally. Keep
   nearby qualifying text; do not silently filter known counterevidence to
   manufacture agreement. Compact context creates an omission risk that must
   be made visible and checked later.
3. Ask for a concise answer from that evidence. For a year, give the year;
   for a cause, require evidence of a cause. A longer requested explanation
   can use more supported claims without speculative background. Do not fill
   missing information with a convenient nearby number or event.
4. Let code establish source-ID validity, source ownership, original text
   offsets, known numeric representations, explicit unit conversions and
   structural completeness where applicable. These checks do not establish
   name identity, event identity, contradiction or truth. Formatting
   normalization must not silently merge different people or entities.
5. Keep support found, explicit disagreement and inability to assess support
   conceptually distinct. A parsing problem is not evidence of a factual
   conflict. A fallback must not automatically release an unchecked answer;
   displaying attributable source excerpts or explaining the evidence gap is
   preferable when a reliable answer cannot be established.

The proposed common path uses one answer generation. A second call should
have a specific information-producing purpose before it is introduced, such
as answering after an allowed additional lookup. Merely repeating a judgment
against unchanged evidence has not earned a mandatory role. All generative
stages, including any future planner or repair, share the frozen ceiling.
A ceiling is a maximum, not a target to spend on every turn.

The simpler path and fallback policy are design proposals. Existing D8/D9 and
the experimental release rules remain unchanged until a scoped decision and
implementation brief explicitly address them.

## Source disagreement needs a product decision

The present experimental rule treats an unresolved disagreement as a reason
to withhold the answer. The Cervantes example shows the tension between that
rule and answering a public factual question: an alternative attribution
asserted as personal belief can block direct conventional authorship evidence.

Recommended direction for discussion: consider directness, source provenance,
scope, date and whether a passage asserts a fact, quotes someone else, poses a
question or expresses an opinion. A domain name, recency or a majority of
duplicated pages is not proof. Credible counterevidence must remain visible.
When evidence quality is established by an explicit policy, the system could
give the supported answer and describe a material unresolved disagreement.
It should withhold claims that remain genuinely unresolved.

This requires an explicit decision about D21/D23/D25 before implementation.
It cannot be smuggled into retrieval by suppressing inconvenient sources or
delegated to another unvalidated model confidence score. The current plan
does not amend those decisions or declare any source infallible.

## Work order

| Step | Deliverable | Boundary |
|---|---|---|
| Now: consolidate design | Use saved cases to trace question → selected excerpt → answer → failed decision. Include correct, missing-support and contradictory cases. | Documentation and existing artifacts only; no new tests or model runs. |
| First implementation proposal | A small evidence-preparation change, starting with title/section-aware selection and coherent excerpts. Show concrete before/after evidence packs. | Keep the generation protocol and model fixed while assessing that change. Preserve counterevidence and full source snapshots. No learned reranker or new dependency. |
| Then simplify the answer path | Define which mechanical failures block output, how uncertainty is presented and whether a second generation adds useful information. | Separate this from the retrieval change. Any changes to existing release rules need a new explicit decision/brief. |
| Later: tools and feedback | For supported task types, delegate exact calculations to controlled code; use existing explicitly approved, scoped examples to guide presentation. | Controller-driven tools need their own scope. Native model tool calling, helper models and rerankers remain deferred under D3. D11 forgetting, consent and scope rules remain. |
| Separately: model/runtime fit | Review the exact model, chat template, reasoning mode and supported behaviors as independent variables. | No model swap or runtime experiment now. Do not attribute failures to quantization or model modification without evidence. Q4 qualification remains separate. |

The immediate milestone should be a reviewable design and representative
evidence packs. Do not start another large reviewer experiment from this
document. After agreeing on a change, reuse existing evaluation infrastructure
and compare one variable at a time. Track correct useful answers, unsupported
answers, missed conflicts, unnecessary abstentions and latency separately.
Do not promote a candidate because its aggregate score improved while a
critical failure category worsened. Old experimental results and acceptance
targets remain immutable; future criteria belong in a new brief.

For feedback, the existing D11 exemplar mechanism is the appropriate starting
point: explicit user-approved corrections or examples with bounded scope.
Do not learn facts automatically from the model's own replies or load
evaluation answers into memory. Preferences and task procedures are not
independent factual evidence.

## Why this direction is plausible, and what remains unknown

Research on long-context QA found that evidence position and context length
can affect how well models use relevant information. It motivates examining
our evidence layout; it does not establish an optimal size or placement for
this local model. [Liu et al., TACL 2024](https://aclanthology.org/2024.tacl-1.9/).

Research on intrinsic self-correction found unreliable improvements without
external feedback on the reasoning tasks studied. That is a reason to demand
evidence of a reviewer's benefit, not a claim that every form of review fails.
Our source-backed reviews differ from those experiments and have their own
recorded failures. [Huang et al., ICLR 2024](https://arxiv.org/abs/2310.01798).

Improvement from the proposed evidence preparation, one-call workflow,
capability-specific tools or feedback is unmeasured here. The best evidence
size, source policy, handling of aliases and trustworthy task envelope for
the current model remain open. A model-agnostic harness can improve task
conditions; it cannot guarantee equal factual reliability for arbitrary
models. The loaded Q6_K results do not qualify the approximately 9B Q4 target.

## Session outcome

Planning only. No application, test, evaluation runner, dependency, runtime
setting, source policy or frozen result changed. No new model calls or
measurements were produced. STATUS records the requested pause in further
implementation/evaluation work and this proposal; no qualification or
implementation item moves columns. DECISIONS and the frozen blueprint are
unchanged.
