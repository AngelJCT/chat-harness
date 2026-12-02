# Operating rules for coding agents

## Read order, every session
1. This file.  2. STATUS.md.  3. docs/DECISIONS.md.  4. The single ticket brief
you were assigned. `docs/DECISIONS.md` opens with a **Current Effective Rules &
Supersession Index**: read that first so an early superseded entry does not mislead
you. `docs/README.md` maps active guides to historical, frozen, archived, and
superseded records. Open blueprint/plan sections only when the brief cites them.

## Precedence when documents disagree
DECISIONS.md > ticket brief > dev-plan (ordering) > blueprint (semantics).
Blueprint v0.2 is frozen. Do not edit it or propose edits to it.

## Non-negotiable
- The acceptance target is the local models Angel runs across his local runtimes
  (`llama-server`, NariQ `llama-server`, `mlx_lm.server`, and `lamq serve`),
  across their sizes and quantizations (DECISIONS D26, D53, D54, T56). A strong
  hosted model is a development convenience and an eval judge. Anything that
  works only on the strong model is a bug, not a result; cross-runtime features
  must keep local models first-class.
- Never fabricate measurements. No mock timings, guessed context limits,
  invented token counts, or "typical" numbers. Unknown is unknown.
- Exact vs estimate is a typed field on every token count. Never display an
  estimate as exact.
- Angel runs Phase 0A benchmarks and local model-quality evaluation rows on his
  Mac. Coding agents never fabricate measurements or produce model-quality rows.
  Agents run tool-generated Step 0 browser/diagnostic probes into `measurements/`
  only on Angel's explicit instruction (D5, D57, D58, D63, D64).
- No secrets in the repo. Credentials via environment variables only.
- Fixtures are synthetic. Never load real personal memory while a hosted
  provider is the active binding.
- Every turn's generative attempts are counted against the frozen ceiling,
  including retries. Disable SDK auto-retry or count each dispatch.

## Scope discipline
- Implement the ticket's in-scope list. Nothing else, even if adjacent and easy.
- Items in the **Currently Deferred** list at the top of `docs/DECISIONS.md` may
  have nullable fields in contracts but no behavior, no tests, no scaffolding.
- If the exit condition is unachievable as written, stop and report why.
  Do not redefine the exit condition.
- A ticket brief is required when a change touches (a) what the model is
  sent, (b) data policy or external payloads, (c) a contract marked stable,
  or (d) a default. Anything else needs a paragraph in the commit message
  and a history entry, no brief (plan 2026-11-08, step 0.4).

## Decide vs ask
Decide alone: module layout within the brief's locations, naming, test
structure, library choice among those already in pyproject.
Ask first: new dependencies, schema changes outside the ticket, anything
touching data policy / external payloads, any change to contracts marked
stable in STATUS.md.

## Tests
Test lifecycle, persistence, counting, and provider compatibility risks.
Do not test that a dataclass holds the values assigned to it.
Every provider-facing test runs against a fixture transport AND is runnable
against a live binding via `--binding=<name>`. Live runs are opt-in.
Open SQLite as `closing(sqlite3.connect(...))`. A bare connection's `with`
commits but never closes, and the leak fails an unrelated test under the
suite's command: `uv run pytest -q -p no:cacheprovider -W error`.

### Frontend & UI bundle
`frontend/` uses `pnpm` (Node >= 22, `pnpm-lock.yaml`) with `pnpm typecheck`,
`pnpm test`, and `pnpm build`. `pnpm build` writes the committed bundle to
`src/chat_harness/web/app/`; `tests/test_ui_serving.py` fails when
`build-info.json` is older than `frontend/src/`. After intentional API shape
changes, regenerate fixtures with
`uv run pytest tests/test_ui_fixtures.py --update-ui-fixtures`.

## Ending a session
1. Add an entry at the top of docs/status-history.md: what moved, the test
   count, any row ids. Edit STATUS.md only when a row in it moves.
2. Report using the format in the ticket brief.
3. List anything you deferred, guessed, or could not verify. Guesses must be
   marked in code with `# UNVERIFIED:` comments.
