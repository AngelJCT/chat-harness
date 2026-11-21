# Decisions amending the plan and blueprint

D1 — Development order is hosted-first.
  First adapter is OpenAI-shaped chat completions (covers OpenRouter, OpenAI,
  Ollama, and llama-server's /v1/chat/completions). llama-server-native
  features (/tokenize, /apply-template, cache counters, slot control) are an
  extension of that adapter, built after the shared path works.
  Claude Messages adapter comes after the memory loop; it is the seam test,
  not a Phase 1 dependency.

D2 — Three model bindings exist from day one, switchable by config:
  strong_hosted  — development convenience and evaluation judge
  small_hosted   — same family/size as the local target, served by a host;
                   a prompt-robustness check, not a Phase 0 substitute
  local          — llama-server on the Mac; the acceptance target
  Every model-facing smoke test runs against strong_hosted and small_hosted
  in CI-equivalent runs; against local when Angel runs it.

D3 — Deferred until a later phase (contracts may carry nullable fields; no
  behavior): spending ceilings and price accounting; hybrid_roles and
  local_other profiles; resource pools beyond one local semaphore; native
  model tool calling; reranker; helper model; React UI (until T09/T10 pass
  in the thin client).

D4 — Ticket ordering replaces plan §5 dependencies:
  T0  contract + OpenAI-shaped adapter + CLI streaming  (plan T01+T03, part of T05)
  T4  conversation store
  T6  context admission (estimate path), then exact path via llama-server native
  T2n llama-server native extension: exact counting, cache counters, slot reset
  T5  FastAPI + thin client
  T9  explicit memory  — may proceed in parallel with T7/T8
  T7, T8 search and evidence
  T10 maintenance worker
  T3c Claude Messages adapter (seam test)
  T11, T12 as in plan

D5 — Phase 0A artifact: measurements/<date>-phase0-<model>.md plus raw JSONL,
  header carrying model hash, quantization, runtime commit, fixture revision.
  This file is what permits blueprint v0.3. The agent reads it; never writes it.

D6 — Contract stability: a contract is "stable" once STATUS.md says so. Before
  that, T0 is expected to change the contract; afterwards changes require asking.

D7 — Scope of "any model size": configuration must not encode a size or
  hardware assumption. Qualification is per model+adapter+runtime version and
  requires an exercised path. Untested = unverified.

D8 — Deterministic grounding check on every evidence-using answer (T8).
  After the answer completes, with no extra generative call, the controller
  checks each cited sentence: every digit-bearing token (numbers, years,
  amounts, percentages), normalized, must appear in the passage(s) that
  sentence cites. A citation covers only the sentence it ends. Failing
  sentences render as "unsupported"; uncited sentences containing
  digit-bearing tokens render as "uncited". Nothing is regenerated.
  Passing means "no mismatched specifics", never "verified"; no UI labels
  it verified. Per-turn counts (checked / unsupported / uncited) are
  recorded. Names and month words are added only after D12 measures the
  digits-only false-flag rate.

D9 — The controller, not the model, decides evidence is insufficient (T7).
  Trigger 1, ships with T7: search failed or yielded no usable passage.
  Trigger 2, after D12: selected passages fail a lexical coverage check of
  the question's key terms; the threshold comes from D12 data, not chosen
  in advance. Either trigger swaps the answer instruction, inside the
  per-turn attachment (never the stable prefix), to: report what the
  sources say and state what was not found. The model may still answer
  from general knowledge; the controller then marks the answer
  "not from sources". The label is never left to the model.

D10 — Auto web mode leans toward search (T7). Accepted data-policy change.
  Deterministic Auto rules send factual-shaped requests to search: named
  entities, numbers, prices, dates, versions, who/when/where/how-many, and
  recency words, in English and Spanish. Rewriting supplied text, creative
  writing, arithmetic on supplied numbers, and questions about the
  conversation itself skip search. The planner is used only for ambiguous
  reference resolution, and its input excludes retrieved memory records.
  Search queries come only from the current user message and its resolved
  standalone question; memory content never enters a query. Primary
  routing metric: should-have-searched misses on the D12 set. More queries
  reach the search provider than under the blueprint default.

D11 — Exemplars as a memory kind; feedback stays exportable (T9, T12).
  New memory kind `exemplar`: request, rejected-answer reference, corrected
  or approved answer, scope, applicability. Created only by explicit user
  action: a correction, or marking an answer good. Marking good is refused
  for an answer carrying D8 flags. Exemplars carry how-to-answer behavior;
  a corrected fact becomes an ordinary memory item instead. An exemplar
  from explicit user action is active immediately, like an explicit
  preference. Retrieval requires scope and applicability match; at most
  two per turn, length-capped, inside the retrieved-memory allowance.
  Forget and memory-disabled semantics apply unchanged. T12 evaluates the
  mechanism as a whole on held-out cases.
  Feedback rows store references (message, evidence-snapshot, profile
  IDs), never copies of rendered prompts, so an export can rebuild a
  (prompt, rejected, chosen) record without bypassing forgetting. Rebuilt
  prompts reflect current records, not the exact prompt sent. No training.

D12 — Headline evaluation: harness versus bare model. Amends D4 ordering.
  Fixed question set with gold answers, English and Spanish: stable facts,
  time-sensitive facts with dated gold, and unanswerable or false-premise
  questions. Arms: bare (same model and sampling, no harness context),
  harness with Web Auto, harness with Web On. Metrics: accuracy, D8
  unsupported rate, correct abstention, confidently-wrong rate. Judge:
  strong_hosted plus Angel's spot checks. The agent drafts candidate
  questions with strong_hosted; Angel confirms every gold answer before
  use. The bare arm runs right after T0; the harness arms run once T7
  exists. Bindings follow D2. Variables are tested one at a time, never as
  a product: evidence size, restating the question after the evidence,
  answer temperature. Public-fact questions are not personal data; the
  synthetic-fixture rule still governs anything personal.

D13 — Runtime: bring your own llama-server through Phase 3.
  Angel starts llama-server with a documented command per profile. The
  harness connects, reads /props, and reports any mismatch against the
  profile's expected settings. Harness-managed start, health check, and
  restart is deferred under D3 rules until Phase 5. An LM Studio adapter
  with exact counting through its SDK is unverified and not planned.

D14 — D8 refinements from the measured false-flag rate (T8b). Amends D8.
  Angel, 2026-10-29. Angel labeled all 35 D8 flags in E2's three small_hosted
  runs as false flags, and chose these changes.
  Everywhere: a source mention outside a citation marker (`S4`, `t3:S2`) is
  not a number.
  In a cited sentence:
  - A number from the turn's user message or its current-time line counts
    as supported when the sentence contains a negation word (English or
    Spanish). Such a sentence states what a source lacks.
  - Today's date written as a date (day, month, and year, with English or
    Spanish month names, or ISO) counts as supported in any sentence.
  Month names are recognized here only to find today's date. Month words
  are still not checked as specifics.

D15 — Any local model (T13). Amends D3 and D13. Angel, 2026-10-31.
  - A llama-server binding may detect its model instead of naming it. Its
    capacity is the slot context the server reports. Its limits are the
    binding's execution profile, with the working limit cut to that capacity
    and never raised. This takes `local_other` out of D3, for llama-server
    only.
  - Exact counting for a detected model comes from an in-app verification
    record for that file, build, and chat template. measurements/ stays the
    home of Phase 0A results (D5). A binding pinned in config with a cited
    measurement keeps working as before.
  - The harness may start and stop llama-server, one model at a time, with
    a GGUF from folders listed in config, and the launch flags in config. It
    never stops a server it did not start. It reports a server that exits.
    Automatic restart stays deferred to Phase 5. Starting llama-server
    yourself (D13) stays supported.
  - D2's `local` binding keeps its name and role; it may detect.
  - No model is called qualified by being loadable (D7).

D16 — Headings and label lines are not D8 sentences. Amends D8 and D14.
  Angel, 2026-11-01 ("Yes, fix the check"), after Markdown answers showed
  "## Best Coding Harnesses of 2026" and "**Top 3 performers:**" flagged
  as uncited.
  - An uncited sentence on a Markdown heading line (one to six `#` and a
    space) is not counted or flagged.
  - Neither is an uncited sentence that ends its line with a colon, before
    any closing `*` or `_`. It introduces what follows.
  - A cited heading or label is checked as before.
  - D8 rules 3. Checks already stored keep the rules they were made under.

D17 — Evidence sufficiency and claim support: experimental local milestone.
  Angel, 2026-11-01, asked to proceed and test factual answers on local.
  E3 first compares explicit assessment and quote-linked claims against
  bare and frozen-evidence controls. Model assessments are not independent
  verification; a matching quote alone does not establish entailment.
  Default chat, D8 and D9 stay unchanged pending measured results. No
  lexical threshold is guessed. The existing approved public question set
  and saved E2 evidence can be reused locally; the existing factual judge
  still receives only its established question/reference/answer payload.
  This request authorizes the agent to run this local E3 pilot. It is not
  Phase 0 or a new model qualification. D3's deferrals remain in force.

D18 — Buffered claim review and controlled abstention (E4), experimental.
  Angel, 2026-11-01, said “proceed” to the next step after the E3 result:
  enforce abstention for missing essential evidence and check entity/event
  support. E4 may make a proposal and a separate review on the same local
  model, both counted under a new turn's frozen ceiling of two. It adds no
  helper binding and cannot extend old ceilings. Only reviewed claims are
  rendered; failed checks yield a fixed abstention, while invalid output
  and provider failures remain failures. Same-model review is fallible and
  correlated with the proposal; passing is not factual verification.
  The agent may run the predeclared held-out local paired pilot. D17's
  unchanged default chat, D8/D9 and external judge payload limits remain.
  D3 deferrals, Q4 acceptance and Angel's qualification spot checks remain.

D19 — Local completion control (E5), experimental. Angel, 2026-11-02,
  said “proceed” to fixing proposal/review completion before adding checks.
  The agent may test the existing local template's thinking-off control,
  consistently applied to generation and counting, under the unchanged
  E4 protocol, evidence and budgets. This is a local request-level option,
  not a server restart, model change, hosted payload change or general
  capability qualification. Default chat and previous results stay intact.
  Six synthetic compatibility canaries precede the declared regression/new
  cohort pilot. Native counts remain estimates for the new rendering policy.
  The existing factual judge payload, D3 deferrals, Q4 acceptance and human
  spot checks remain unchanged. No blank output counts as abstention.

D20 — Simplified evidence verdict (E6), experimental. Angel, 2026-11-02,
  said “proceed” after E5 to simplifying review and demonstrating rejection
  of false claims before another factual pilot. Replace the review protocol
  only with a single supported/contradicted/insufficient verdict; retain E4
  proposals and E5's local thinking-off/counting policy and budgets. The
  agent may run the predeclared synthetic controls, then the existing
  approved frozen-evidence pilot only if those controls pass. Count every
  dispatch; preserve failures and old results. No default rollout, new
  public-fact gold, external judge payload change or D3 exception. Q4 and
  Angel's qualification checks remain pending.

D21 — Complete-source and detail audit (E7), experimental. Angel, 2026-11-02,
  explicitly requested fixing unsupported details and conflict handling in
  longer evidence bundles and testing on local. E7 may replace only review
  with a source/claim audit, checking cited quote provenance and computing
  withholding from reported unsupported details and conflicts. A quote match
  is not entailment; no source authority weights or factual verification are
  implied. Report unresolved disagreement explicitly without deciding which
  source is true. Keep E4 proposals and the two-attempt ceiling, E5 inference
  policy, D17's external-payload limits and D3 deferrals. The agent may run a
  locked paired diagnostic suite and re-review unchanged E6 proposals locally;
  these reused cases are regressions, not fresh qualification. Default chat,
  Q4 acceptance and Angel's qualification checks remain unchanged.

D22 — Minimal-answer proposals with simple review (E8), experimental.
  Angel, 2026-11-02, agreed to reducing unnecessary answer details and
  simplifying review after E7's failed acceptance. E8 restores the existing
  E6 single-label reviewer and tests a flat, minimal-answer proposal against
  E4 proposals with that same reviewer. Only the proposal protocol varies
  between arms; D12's one-variable rule remains. The agent may run a locked
  synthetic/frozen-factual comparison locally and the existing reference
  judge with its unchanged public payload. Keep E5 inference policy, full
  evidence, persisted two-attempt ceilings, historical results and default
  behavior intact. No new public gold, source-policy change, D3 exception,
  Q4 qualification or automatic rollout is authorized by this experiment.

D23 — Source relevance and conflict review (E9), experimental.
  Angel, 2026-11-02, explicitly asked to fix citation relevance and conflict
  detection and test on local. Keep E8 minimal proposals; compare the E6
  whole-answer reviewer with a complete per-source support/conflict/other
  map. The harness may prune original citations and withhold conflicts or
  missing support, without rewriting claims or adding citations. This is
  the same model's fallible source assessment, not a new helper or reranker.
  D21's unresolved-disagreement rule remains, without source-authority
  weighting. The agent may run locked synthetic and E8 fixed-proposal
  comparisons plus a counted local two-stage smoke; the unchanged reference
  judge payload remains authorized. Preserve full evidence, E5 policy,
  two-attempt ceilings, historical code/results, default behavior and D3
  deferrals. Q4 qualification and human spot checks remain pending.

D24 — Focused evidence review (E10), experimental. Angel, 2026-11-02,
  explicitly requested fixing false conflicts and unsupported citations
  while preserving supported answers, and testing again on local. E10 may
  develop a review that requires short provenance-checked passages for its
  support/conflict judgments. Keep minimal proposals, full source records,
  two-attempt ceilings and existing external payloads. A bounded documented
  development phase precedes a separately frozen comparison; no tuning on
  final results, no historical rewrites, and no inferred truth guarantee
  from a quote match. Default behavior, D3 deferrals, Q4 and human
  qualification remain unchanged.

D25 — Span selection and scoped review (E11), experimental. Angel,
  2026-11-02, said “proceed” after E10's failed preservation/citation results.
  The review may select immutable spans from a lossless catalog, assess fact
  scope separately from agreement, and discard unusable reported support
  without discarding other valid original support. Invalid counterevidence
  or unknown/incomplete review structure must still block release. No span
  match is a truth guarantee. Permit documented bounded development followed
  by a frozen E9 comparison on synthetic and approved factual regressions.
  D24's historical/default isolation, E5 inference, two-attempt ceilings,
  existing public-only judge payload, D3 deferrals and Q4/human qualification
  limits remain. No data-policy, stable-contract or source-authority change.
  Within local E11 review, request-level JSON output constraints and bounded
  private fact-reading notes are permitted implementation choices. They do
  not change hosted payloads or establish semantic correctness; every
  dispatch still counts and unsupported runtime behavior must fail visibly.
  E11's final development revision may extract explicit fact scope/value
  fields instead of verdict booleans; canonical equality drives comparison.
  Extraction remains fallible and must be measured, not called verification.

D26 — Acceptance target is the local models Angel qualifies, not one
  quantization. Angel, 2026-11-06 ("q4 is not a strict instruction. i have
  different quantized models, so it shouldn't be just q4."). Amends
  AGENTS.md's former "~9B Q4" line.
  - The harness is accepted when it meets its exit conditions on the local
    models Angel runs it against, across the sizes and quantizations he has
    (on 2026-11-05: a ~9B Q6_K, a 27B at Q3_K_M and Q4_K_M, MiniMax-H3
    Q5_K_S). The set may grow; a new file is a new row, not a new target.
  - Qualification stays per model+adapter+runtime version and per exercised
    path (D7). No model is qualified by being loadable (D15).
  - A strong hosted model remains a development convenience and an eval
    judge; a result on it is never evidence of acceptance.
  - Earlier STATUS entries saying "Q4 unverified" or "Q4 qualification
    pending" read as "not verified on the acceptance set". They are not
    rewritten.

D27 — Conversations can be archived and deleted (T16). Angel, 2026-11-07
  ("Approve as-is" on docs/tickets/T16.md, which takes its proposed
  defaults).
  - Archive hides a conversation from the list and is undone by Unarchive.
  - Delete is permanent. It clears every piece of text the conversation
    produced from the store (messages, title, system prompt, search queries
    and results, notices, flag details, suggestions, and web snapshots no
    other conversation uses), and keeps only the non-content rows
    bookkeeping needs, as Forget does for a memory (T9).
  - Notes and examples learned from it stay unless the user asks to forget
    them too.
  - This is the only exception to the store's rule that rows are kept.

D28 — Guards against invented sources (T18). Amends D8, and narrows D17
  and D18's "default chat unchanged" for these items only. Angel,
  2026-11-08 ("Approve as-is" on docs/tickets/T18.md, which takes its
  proposed defaults).
  - A turn with no web block, in a conversation where an earlier answer
    cited a stored source, carries a fixed no-lookup note in its per-turn
    attachment. The note goes to whichever binding answers, hosted ones
    included, and carries no user data.
  - The history stub says passages are not in the request; it no longer
    says "retrieve".
  - D8 rules 4: a link in an answer that is in nothing the attempt sent is
    flagged "unsent link". Passing is still not verification.
  - Results measured before T18 describe the old default chat. Nothing
    claims the note reduces invented sources until a measured run on the
    acceptance set shows it.
  - D8 rules 5 (T19 item 8, approved 2026-11-08 with the brief's defaults):
    a citation range `[S2–S5]` or `[any of S2–S12]` names every alias from
    the first to the last, in the first's turn; a backwards, cross-turn or
    over-wide range (more than 50 aliases) is read as its two ends. Checks
    already stored keep the rules they were made under. D9 trigger 2's
    rule and the coverage trigger itself are D29 (T19 Stage B).

D29 — D9 trigger 2's rule and forms (T19 Stage B). Angel, 2026-11-08
  ("proceed with stage b", then, asked to choose: rule r1 and "Both, as two
  config variants"). Opens Stage B before the local-row gate the brief
  proposed; the hosted tables in
  measurements/2026-11-08-t19-coverage-hosted.md are the data it rests on
  (r1: 8/8 unanswerable items fire, 0/38 stable items, in three runs).
  - The rule is r1: at least one passage fit the evidence allowance and
    some anchor of the message (a quoted phrase, a name, a number) is in
    none of them, counted over the title, dates line and text the model
    would see. Zero passages stays trigger 1. The rule is lexical, runs
    inside admission, and makes no model call. It is a decision, not a
    setting.
  - The form is the `[web] coverage_trigger` setting. `no_passages`
    (default): the fitted passages are withheld and the D9 no-passage
    block names what none of them mentions ("none of the 12 passages read
    mentions 'Verlanda'"); the answer is marked "not from sources".
    `boundary`: the passages stay and the instruction opens by naming it;
    the last passage is dropped while the longer block does not fit; the
    answer is not marked "not from sources", since the passages were sent
    and may support it — the trigger is recorded and labeled instead.
    `off`: the passages go as fitted. Each turn records the rule, the
    form and the reason with its coverage; a retry sends the same form.
  - The reason is bounded like a D9 reason (REASON_LIMIT), so the T14
    pre-fit check is unchanged.
  - Evaluation and study callers pass nothing and get `off`; the
    controller passes the setting. Runs record it in their header under
    `web`.
  - Nothing claims the trigger helps until Angel's D12 Web Auto run with
    it on, on the T15 model rows, is compared with the T15 rows (one
    variable; one form per run). Any direction is a result.

D30 — Local files as sources (T21). Angel, 2026-11-10 ("library/ subfolder
  sounds right"; "only local"; "on the schema, yes"; a PDF dependency; then
  "Build T21" on docs/tickets/T21.md).
  - Files under `[web] local_roots` are sources for a local binding only.
    A hosted binding never receives their text; the controller enforces
    it and the turn's label says so. Default: no roots, and every request
    is what it was.
  - A file is named `library:<root folder name>/<path>`; where the root is
    on the machine is in no request, stored row or run header.
  - Web mode Off still reads the library: Off means no query leaves the
    machine. Whether a message calls for a lookup is D10's Auto rules.
    Online, the library and the web are both read when the web would be
    (this departs from plan 6.2, for D31's independent sources); the
    query that leaves the machine is unchanged.
  - `[web] enabled = false` is offline: no search and no page fetch,
    refused where the request would be made. It does not stop a hosted
    binding, which is itself a network destination.
  - Nothing is indexed during a turn. A retry resends the stored
    passages and reads no index.
  - Schema v19: `turn_library` (a status code and counts, no text) and
    two nullable `evidence` columns. New dependency: `pypdf`.
  - Whether a library improves answers is not claimed until a `library`
    arm, run by Angel on a required model, is compared with that model's
    bare arm.

D31 — Corroboration: independent sources (T22). Angel, 2026-11-10 ("instead
  of blocking sites, we should improve how the model evaluate the info it
  gets and never settle for one source of information"; then "Build T22
  first" on docs/tickets/T22.md).
  - Independence is counted by the controller, never judged by the model
    in a second pass (E4-E15 stay ruled out). Sources of one site are one
    origin: the host's registrable domain by a rule of thumb, so
    en.wikipedia.org and es.wikipedia.org are one. Passages whose text is
    near-identical are one origin whatever their sites.
  - Every turn that does web work records the origins of the passages it
    sent, in every form of the setting.
  - D8 rules 6, the single-source rule: in a cited sentence that passes
    the number rule, a number that passages of one origin alone carry is
    flagged `single_source`. It is information, not a mismatch, and it is
    not removed or rewritten. It compares digits, not statements: passing
    it is not corroboration of the claim, and two sites can repeat one
    error.
  - The form is the `[web] corroboration` setting. `off` (default): the
    record only. `check`: the rule runs; the request is unchanged.
    `instruct`: the check, and the block's instruction asks the model to
    name one-source statements and disagreements, and says so when every
    passage has one origin. `search` (Angel, 2026-11-10: "yes, send the
    query a second time"): all of that, and when every usable passage of
    a searched turn has one origin, the same query goes to the search
    provider once more with that origin's domains excluded. At most one
    extra search per turn; the query text is unchanged, so D10's rule on
    what a query may contain is unchanged; `max_pages` is not raised, so
    what the second search finds joins as pages only while the bound has
    room, and as search snippets otherwise. A failed second search leaves
    the first results. The turn records it.
  - No site is blocked, down-ranked or trusted by name (D23's "without
    source-authority weighting" stands).
  - Nothing claims a form improves answers until a row per form, on the
    required models, is compared with the baseline row. The default stays
    `off` until then.

D32 — Answers computed by the controller (T25). Angel, 2026-11-11 ("you
  can proceed with the functions", answering a list that named "answers
  the harness computes itself (plan step 7): arithmetic, date math and
  'what did I say about X' need no model call at all").
  - Built, and off: with no `[computed]` section every message goes to
    the model, as before. Turning a kind on is Angel's, per kind.
  - A message is computed only when the whole of it is one form of a
    listed kind. Anything that can be read two ways goes to the model.
  - A computed answer is an attempt: recorded with
    `attempts.answered_by = "controller:<kind>"` (schema v20), counted
    against the turn's frozen ceiling, and never sent to any model. A
    retry of the turn asks the model.
  - A computed turn searches, fetches and reads nothing.
  - Not decided: answering with no binding reachable; recall over the
    assistant's answers.

D33 — Functions built off, and switches on the page (T28–T31). Angel,
  2026-11-12 ("add the function for cache-friendly prompt order and
  releasing the model during web fetches for speed if not done already,
  and all the others that are not built").
  - Each new behaviour that changes what a model or the search provider
    is sent is built off: `[web] pronoun_subject`, `[context]
    history_window` and `history_digest`. `[web] release_model` changes
    no request and is off as well, until it has run on llama-server.
  - A pronoun's subject comes only from the previous turn's own searched
    message, so the query carries nothing the provider was not already
    sent. The message the model is sent is never rewritten.
  - The history digest is written by the controller from the user's
    stored messages. A model-written summary is not built.
  - The page may switch the listed `[web]`, `[context]` and `[computed]`
    values for the running process. The config file is never written by
    the app. Bounds, hosts, key names and folders are not switchable.
  - Not decided: attaching a file (T27, drafted); an import of the store
    export; thinking control (T26).

D34 — A file attached to a message (T27, schema v21). Angel, 2026-11-12
  ("Yes, as recommended", to the draft's six decisions).
  - An attached file's text goes to a local binding only, as the
    library's does (D30). A hosted binding refuses it before anything is
    sent.
  - The file is a supplied source: fitted to the evidence allowance,
    cited, stored with the turn, cleared by Delete. Sent whole when it
    fits, selected against the message otherwise.
  - A message with a file is searched only when it asks for a search or
    Web is On. Web Off still reads the file.
  - The file's folder is recorded nowhere. Its bytes are not written to
    disk; its passages wait in memory for at most ten minutes.
  - D29's coverage trigger does not act on a turn with an attached file
    (Angel, 2026-11-12: "Yes, exempt them"): the user chose the file, so
    a term of the message that the file does not mention withholds
    nothing. The exemption is the turn's, so pages found on such a turn
    are sent as fitted too. D29 is unchanged for every other turn.
  - Not decided: images and other file kinds; more than one file per
    message.

D35 — The library is read for how-to requests (T33). Angel, 2026-11-14
  ("Yes, as recommended", to the draft's five decisions). Amends D30's
  "Whether a message calls for a lookup is D10's Auto rules".
  - Built, and off: `[web] library_cue = "factual"` is D30 as it was, and
    every request is unchanged. `"procedural"` also reads the library for
    a how-to request: a cue list in English and Spanish ("how do I",
    "fix", "troubleshoot", "cómo puedo", "reparar"), whole words, a
    design choice like D10's lists.
  - Only the library. D10 and the web route are unchanged: no query and
    no page fetch is made for a how-to request.
  - D10's rule 1 (a message about its own text) and rule 2 (only a
    pronoun for a subject) are applied first. A hosted binding, no
    index, no evidence allowance, an attached file and a computed answer
    keep their own outcomes.
  - A passage is kept for such a lookup only when it holds two distinct
    content words of the message (one, when the message has one). Two is
    a policy value. A factual lookup keeps D30's any-word rule.
  - Nothing found is D9's block, unchanged: the answer is told the
    library had nothing and is marked "not from sources".
  - No schema change. `turn_library.status` allows one code for a lookup
    that ran, so the reason is stored with the turn's routing reason
    (`turn_web.reason`), where the label reads it.
  - The page may switch it for the running process (D33's pattern).
  - Not decided: the default; reading a matched document's neighboring
    sections; a how-to evaluation set.

D36 — A computed answer does not need the runtime (T34). Angel,
  2026-11-14 ("Yes, as recommended", to the draft's five decisions).
  Settles D32's "Not decided: answering with no binding reachable".
  - A turn whose answer the controller computes asks llama-server
    nothing, whether the server is up or down: no `/props`, no native
    count. It is admitted on what the process already knows: the model
    and limits named in the config, or the ones a detecting binding last
    read in this process. The turn's stored reason says "llama-server was
    not asked".
  - Its count is the UTF-8 byte estimate, stored as an estimate. It
    describes a request that was not sent.
  - A detecting binding that has read no model in this process is
    prepared as before; if the server does not answer, the turn is
    refused and the message says why. Storing a turn with no model
    (a marker value, or a nullable `turns.model_id`) is not built.
  - No setting: `[computed]` is already off by default and per kind. A
    binding with nothing to probe (a hosted one) is prepared as before.
  - A retry asks the model (D32), so it prepares and counts natively and
    is refused while the runtime is down.
  - A binding not yet prepared has no startup notes to show; the pages
    keep them for its first prepared turn.
  - Not decided: the fresh-start case above; `chat` starting with the
    runtime down; recall over the assistant's answers.

D37 — Code in a file keeps its lines (T35). Angel, 2026-11-14 ("Yes, as
  recommended", to the draft's seven decisions). Amends how D30 and D34
  files are read.
  - Built, and off: `[web] file_code = "flat"` reads every file as
    before. `"kept"`: a fenced block in a Markdown file and a `<pre>` in
    a local HTML file keep their lines and leading whitespace. Plain
    text, PDF, Markdown indented four spaces, tables and lists are read
    as before.
  - Library files and attached files only. A fetched web page is read as
    before whatever the setting.
  - In a passage every kept line is indented four spaces further, and a
    Markdown block keeps its fence lines, so a kept line never starts a
    line of the request at the margin. Nothing is added that the file
    does not hold.
  - A kept block that fits the passage cap is not split. A longer one is
    cut at line ends only. A line is never cut, and a fence line stays
    with the line beside it, so a passage may pass the cap by a long
    line or a closing fence.
  - A passage's first line is its heading path. Text with lines of its
    own and no heading path gets an empty first line.
  - The index records the form it was built in; `library index` rebuilds
    it when the setting differs. Until then lookups return what it
    holds, and the page says so. A stored turn keeps what it was sent.
  - Config only: no page switch.
  - Not decided: the default; web pages; tables and lists; source files
    (`.py`, `.yaml`) as library files.

D38 — A page that cannot be read gives its place (T36). Angel, 2026-11-14
  ("Yes, as recommended", to the draft's eight decisions).
  - Built, and off: `[web] unread_page = "snippet"` is the behavior
    before: a result whose page is not read keeps its place and is sent
    as its search snippet. `"next_result"`: its place goes to the next
    result not yet requested, in the provider's order, in one more round
    of fetches at most. A replacement that fails is not replaced.
  - Not read: the fetch failed or was refused, or the page was fetched
    and held no passage. An old copy kept after a failed recheck is read.
  - What `max_pages` bounds: with `"snippet"`, pages requested, as
    before. With `"next_result"`, pages read; requests are bounded by
    the supplied URLs plus the results the provider returned. D31's
    second search then has `max_pages` minus the pages read as its room.
  - A supplied page that is not read is reported as before. Its place is
    filled only in a searched turn; a turn that is not searched requests
    nothing more.
  - The unread result is still a snippet source. `max_passages` and the
    evidence allowance are unchanged.
  - Why a page was not read: each outcome that is not a clean read has a
    class from a fixed list (`search.fetch.REASONS`). An evaluation run
    record lists every page requested with its class; the report counts
    them by class and by host. The store is not changed: it keeps a
    count per turn (no schema change).
  - A page switch (T31) for the running process.
  - Not built, a decision first: the search provider as a fallback
    reader (Tavily Extract). If built, search-result URLs only; a URL
    the user supplied is never sent to the provider.
  - Not decided: the default; `max_results`; per-page outcomes in the
    store; remembering that a page failed; PDFs on the web.

D39 — A question about now reads pages checked now (T37). Angel,
  2026-11-14 ("Yes, as recommended", to the draft's seven decisions).
  - Built, and off: `[web] fresh_pages = "cached"` is the behavior
    before. `"recheck"`: in a turn routed as fresh (D10's recency
    words), each page copy within its lifetime is rechecked before it is
    used, as an expired copy is: a conditional request when the copy has
    an ETag or Last-Modified, otherwise a new fetch. A recheck that
    fails keeps the old copy, marked stale; under D38 it is read and not
    replaced. A turn that is not fresh is unchanged.
  - A copy confirmed unchanged keeps the time its text was received as
    its "Fetched" time. When it was confirmed is not shown or stored (no
    schema change).
  - Built, and off: `[web] result_dates = "off"` leaves the search
    request as it was. `"snippets"`: the request also sets
    `include_published_date`. The provider's date goes only on a snippet
    source, as "published <date> (per the search provider)". A page the
    harness read keeps only the dates it states; the provider's date is
    never shown as a page's own.
  - Those words are stored as part of the snippet's date, so a retry
    resends the same line. No schema change.
  - Page switches (T31) for both.
  - Not built: the news topic, publish-date windows and
    `max_age_hours` for a fresh message; news on an explicit cue. A
    fixed set of current and news questions comes first, as its own
    ticket.
  - Not decided: the defaults; which words make a message fresh; the
    provider's date on a read page that states none (it needs a stored
    field saying whose date it is).

D40 — A second question set, for current facts and news (T38). Angel,
  2026-11-14 ("Yes, as recommended", to the draft's eight decisions).
  Beside D12, which it does not change.
  - `evals/current/questions-2026-11.toml`: 30 questions, 15 English
    and 15 Spanish. D12's four categories stay. A `kind` says what a
    question is for: `recent_event` (10, stable), `current_value` (8,
    time_sensitive), `revised` (4, time_sensitive), `not_yet` (4,
    unanswerable), `false_recent` (4, false_premise).
  - As D12: the agent drafts each candidate from web sources, two pages
    named above it; Angel confirms every gold answer. Nothing runs
    before that. The agent's own knowledge is not a source.
  - Subjects: sports results, releases, awards, election results,
    economic figures, science announcements; for Spanish also Puerto
    Rico and Latin America. None about deaths, casualties or crime.
  - Stale gold: `recent_event` and `false_recent` do not expire.
    `current_value` and `revised` are run with `--max-gold-age-days 7`.
    `not_yet` carries `valid_until`; past it a question is not run, and
    the report lists it.
  - "Answer text sent": whether every `must_contain` string of a
    question (or else any gold string) is in the titles and passages a
    searched turn sent. From the run's database, read without changing
    it; no model call. Always labeled a lower bound.
  - `row --also-web KEY=VALUE`: one more Web Auto arm, trigger off, with
    that one `[web]` setting changed. One variable at a time, as D12.
  - Once a row has run on the file it is frozen, as D12's is; later
    questions go in a new file.
  - Not decided: which rows to run first; a news search on a cue (T37
    left it for after this set); questions of more than one message.

D41 — A passage that does not fit is passed over (T39). Angel, 2026-11-14
  ("Yes, as recommended", to the draft's seven decisions). Amends T7's
  rule "stop at the first passage that does not fit".
  - Built, and off: `[context] evidence_fit = "stop"` is T7's rule. With
    `"pass_over"`, a candidate that does not fit the evidence allowance
    is passed over and the next is tried, in rank order.
  - The passages sent keep their rank order and are numbered as sent. A
    passage can be sent while a higher-ranked one is not. The store
    already records each candidate's rank and names only the ones sent,
    so no schema change.
  - No limit on tries beyond `max_passages`: one count per candidate,
    the cost when every candidate fits.
  - The turn's label and the run record say how many were passed over.
  - "No source" is said only when no candidate fits.
  - Memory and example selection still stop at the first item that does
    not fit.
  - A page switch (T31).
  - Not built: a size ceiling for one passage (text without spaces, or
    one very long token, can make a passage far larger than the word
    cap allows for prose).
  - A row can compare it (Angel, 2026-11-14, "Yes, add it"):
    `row --also-context evidence_fit=pass_over` adds one Web Auto arm,
    trigger off, under that value. Every other arm runs under the
    `[context]` defaults, whatever the config says, as rows always have.
    A harness run's header records its `[context]` settings; a run from
    before that counts as the defaults.
  - Not decided: the default.

D42 — The thin page is removed. Angel, 2026-11-15 ("Remove /thin"), after
  an audit listed what depends on it. Amends D3's "until T09/T10 pass in
  the thin client" and T11's "the thin client stays, frozen, at `/thin`".
  - `/thin`, its page (`web/index.html`), its own content-security policy
    and their tests are gone. `/`, the React interface from the committed
    bundle, is the only page. `chat` is unchanged.
  - With the bundle missing, `/` answers 503 and says how to restore it.
    There is no fallback page.
  - No API route, stored row, request to a model, default or setting
    changes. The page as it was is in the repository's history.

D43 — Replay evaluation: a recorded web (T42). Angel, 2026-11-17 ("Approve
  as proposed", to Stage A and the draft's seven decisions).
  - `row --record`: the baseline arm saves each search and page response
    it receives, beside its run file. Request headers are not written, so
    the provider key is in no file. `row --replay <recording>`: every
    harness arm reads that recording and nothing else. A request it does
    not hold is sent nowhere; that question is left out of every column
    and counted.
  - A recording lives under `evals/runs/` and is ignored by git: it is
    copies of other sites' pages.
  - For the settings that act after the requests (`selection`,
    `min_passage_words`, `entity_check`, `evidence_fit`, `corroboration`
    `check` and `instruct`, the `coverage_trigger` forms), a row on a
    recording counts as the row D29, D31 and D41 ask for before a default
    changes. For any setting that changes what is requested, and for the
    T15 baseline row, a row is still a live row.
  - Under replay the turn's time, each page's fetched time, the gold's
    age and `valid_until` are the recording's. So D40's
    `--max-gold-age-days` is measured to the recording's day on a
    replayed row.
  - Making a recording is a live run. Angel runs it, as rows.
  - No change to `chat`, `serve`, a default, a setting or the schema. A
    live run's header is unchanged: no `web_source` field means live.
  - Not built: Stage B (what each setting would send, with no
    generation), after Stage A's first rows.
  - Not decided: a judge self-test (its own brief); replaying turns of
    the personal store (its own brief: by reference, local models, exact
    checks only).

D44 — The coverage trigger's rule is r5 (T43). Angel, 2026-11-17 ("Approve
  as proposed", to the draft's five decisions). Amends D29's "The rule is
  r1". The draft called the rule r2; T19's candidate table already uses
  r2 to r4 for other rules.
  - An anchor is missing when no passage that fit mentions it, as before.
    What changes is when a passage mentions a name:
    - a name of several words: when the passage holds the whole name, or
      every one of the name's own words;
    - a sentence's first word that is only capitalized is not required of
      a name, and alone it is not an anchor;
    - an acronym: when the passage writes it with or without its dots
      ("US", "U.S.").
  - Unchanged: numbers, quoted phrases, one-word names, the three forms,
    the default (`no_passages`), the block's text and the reason's
    wording. The rule is still a decision, not a setting.
  - A stored turn keeps the rule it was decided under, and a retry
    decides nothing again. A run header records the rule; a row does not
    reuse a trigger arm made under another rule. A header without the
    field is r1.
  - It rests on the recording of 2026-11-17 (two firings, both on
    questions the baseline answered correctly from the same pages) and on
    a count over the stored runs (r1: 7 of 8 D12 unanswerable turns and 15
    other turns; r5 without the acronym part: the same 7, and 2). The
    built rule's own table replaces that count.
  - Nothing claims r5 improves answers until the `no_passages` arm is run
    again on the recording, on both models (D43).
  - Not decided: the default; the answer's language when passages are
    withheld; a name the pages abbreviate; T38's unanswerable questions.

D45 — Thinking is measured at launch, on the recording (T26 Stage A).
  Angel, 2026-11-17 ("approve as proposed", to the refreshed draft's six
  decisions).
  - `row --extra-args` adds launch flags for one command. The config is
    not edited. With it the row refuses a llama-server it did not start.
    A run header records the launch arguments, and a run made under other
    extra arguments is never reused; a header without the field was made
    with none.
  - `row --arms baseline`: the probe, the baseline and its repeats only.
  - First rows: `--reasoning off`, three runs, on the recording, the 8B
    then the 27B. A budget row only if off costs accuracy.
  - The bar, for a launch choice that is Angel's: over three runs on the
    recording, never more than one good answer below the unrestricted
    runs' lowest, and never more confidently wrong answers than their
    highest. On the 8B that is at least 26 of 30 and at most 3.
  - The server's own timings are recorded per item when the stream
    carries them and no request changes.
  - Thinking off is a launch choice, not a harness default. No default,
    setting or request changes. Stage B (per request) waits on the rows.
  - Corrected the same day: the config's launch already carries
    `--reasoning-budget 4096`, so the runs called "unrestricted" above
    were made under that budget. The bar is measured against them as they
    are.

D46 — Rows run with thinking off on both models. Angel, 2026-11-19 ("do
  both with thinking off").
  - Both models' rows run with `--extra-args "--reasoning off"`.
  - The 8B met D45's bar: 27, 27, 28 good of 30 against 27, 27, 27, and
    2, 3, 1 confidently wrong against 1, 3, 3.
  - The 27B missed it by one confidently wrong answer in one run (2, 3,
    2 against 2, 1, 1), all of it es-notyet-01; good answers 27, 27, 27
    against 27, 27, 28. Angel chose thinking off for it knowing this. A
    27B arm takes about 26 minutes instead of 100 to 120.
  - This is how rows are launched. It is not a harness default, it edits
    no config, and it changes no request. Stage B stays unbuilt.
  - Not decided: the agent's suggestion to confirm a setting with one
    27B row under the config launch before it is accepted.
  - Corrected the same day: this entry first said "8B only", from an
    answer ("not both") that Angel then said was a misreading.
  - Rows and reading: `docs/tickets/T26.md`, "Rows".

D47 — Pinned notes (T44). Angel, 2026-11-19 ("approve T44 as proposed":
  the proposed answer to each of the brief's nine decisions).
  - Stage A is built: a saved note can be pinned, by Angel only, and a
    pinned note is sent with every turn of every conversation in its
    scope.
  - Any saved note can be pinned except an example.
  - The limits are 1,000 characters of pinned text for General and 1,000
    per project. A pin or an edit that would pass one is refused.
  - Pins are required content: counted before evidence, notes and
    history are fitted, outside `memory_limit_tokens`. A message whose
    pins cannot fit is refused.
  - The block goes in the attachment after the message, after any web
    block and before the saved notes, in the brief's wording.
  - Memory off for a conversation sends no pin. A hosted binding is sent
    pins only from a synthetic store, as notes are.
  - Schema v23: a pin table, and `attempt_memory.pinned`.
  - Stage B (whether a model follows a pin, exact checks, no judge) is
    built with Stage A. Angel runs it; nothing is claimed before.
  - With nothing pinned, every request is what it was. No default or
    setting changes.

D48 — A pin beside web results is measured on the recording (T45).
  Angel, 2026-11-19 ("Approve as proposed": the proposed answer to each
  of the brief's six decisions).
  - `evaluation pins --replay <recording>` is built: Stage B's two
    instructions, pinned, on the recording's own questions, the web
    answered from the recording.
  - All 30 questions of the recording's set.
  - The control arm is `none`: memory on, nothing saved.
  - The sentence rule removes `[S<n>]` source markers before it counts.
    The two Stage B runs of 2026-11-19 hold no marker; their counts
    stand.
  - No judge, and no claim about answer quality.
  - One repeat by default, `--repeat` as before.
  - Nothing chat sends changes. No default, setting or schema changes.
    Angel runs it; nothing is claimed before.

D49 — The sentence rule skips full stops that end no sentence, and
  removes a list of markers whole (T45). Angel, 2026-11-20 ("Yes, fix
  and recount", answering "Fix the sentence rule's abbreviation handling
  and recount both runs from their records?").
  - In mid-text an initial ("M."), a dotted abbreviation ("U.S.",
    "EE.UU.", "p.m.") and "No." or "Nos." before a number end no
    sentence. "No." alone still does.
  - A list of source markers ("[S4], [S5] and [S2]") is removed with its
    separators. This was not in the question asked: the recount showed
    the abbreviation fix alone would have turned one verdict wrong.
  - A stored report's counts are under the rule its header states. The
    recount is in `docs/tickets/T45.md`; no run file was rewritten.
  - Nothing chat sends changes. No default, setting or schema changes.

D50 — Four reading fixes before text is sent (T46). Angel, 2026-11-20
  ("Approve as proposed": the proposed answer to each of the five
  decisions in `docs/tickets/T46.md`).
  - A citation range written for an earlier turn keeps that turn in
    history, left as the model wrote it (`[t1:S2–S5]`). A `<pre>` after
    an empty table row keeps its lines. A line that opens with three
    backticks and holds another backtick after them opens no fence, for
    the answer check, the page and a local Markdown file.
  - The D8 rules version moves from 9 to 10. A check stored under 9
    keeps its number, and a run is rechecked before it is compared with
    one checked under 10. `row` reuses a harness-arm run only under the
    rules in force, so a row begun under 9 and resumed now runs those
    steps again.
  - A date question that states both directions, or a tense against its
    direction, is not computed in either language; it goes to the model
    (D32). A recall topic is quoted as it was written.
  - No rebuild of the library index is forced: a file gives its new
    passages when `library index` is next run.
  - These four only; what was left out is listed in the brief. No
    schema change, no new setting, no default or prompt wording changed.
