# chat-harness

A local-first chat, factual-research, and interactive code-workspace harness
built around small local models. It treats hosted OpenAI-compatible models as
development conveniences and evaluation judges, not as the acceptance target.

The project is designed for models running through:

- GGUF on `llama-server`;
- NariQ/Trellis GGUFs on the separate NariQ `llama-server` executable;
- standard MLX folders on `mlx_lm.server`;
- packed LookAtMyQuant folders on `lamq serve`;
- hosted OpenAI-compatible chat-completions endpoints when configured.

It does not require native model tool calling. Web search, source fitting,
memory, workspace editing, preview isolation, counting, and evaluation are
harness responsibilities. The model is shown explicit, bounded input and its
output is checked, stored, and, where appropriate, applied through controlled
local mechanisms.

Read these documents in order before changing the project:

1. [AGENTS.md](AGENTS.md) — operating rules for coding agents.
2. [STATUS.md](STATUS.md) — the current live status sheet.
3. [docs/DECISIONS.md](docs/DECISIONS.md) — decisions and amendments; start
   with its **Current Effective Rules & Supersession Index**.
4. [docs/README.md](docs/README.md) — map of active, frozen, archived, and
   superseded documents.
5. The ticket brief assigned for the change.

## What it does

### Grounded web research, local library, and file attachments

Web Auto decides whether a message has a factual cue. Explicit search requests
still search. D10's generic number cue masks standalone `2D`, `3D`, and `4D`,
so a creative coding request using those words is not searched merely because
it contains a digit.

When search runs, Tavily supplies results and pages are fetched from their own
hosts. Passages are fitted to the turn's evidence allowance. Coverage rule r6
can withhold passages when a key term appears in none of them; the answer is
then explicitly marked as not from sources. Retrieval labels distinguish a
fetched page from independently verified truth. Stale copies and failed
refreshes are labeled rather than silently presented as current facts.

A local library can be indexed from configured roots and used as source
material for local bindings. A file can also be attached to the next message.
PDF reading is deliberately bounded by page count, extracted characters,
stream size, and parser work.

### Scoped memory, pins, feedback, and maintenance

Memory is scoped and privacy-preserving. Saved notes are sent only to local
bindings unless the store was explicitly created as synthetic. Hosted bindings
never receive real personal memory.

Users can correct or mark answers good, accept or reject suggested memory
candidates, pin instructions to scopes, and inspect memory in the web UI.
Background maintenance canonicalizes notes and extracts candidates under its
own input, output, deadline, retry, and cross-job caps. Suggested notes do not
become memory until accepted.

### Code workspace and interactive preview

The harness can turn HTML answer blocks into persistent workspace files and
then edit them iteratively. The active file is injected into later requests as
counted input. The preferred edit form is compact exact `SEARCH/REPLACE`;
when needed, the workspace can apply a complete replacement HTML document.
Failed patches never overwrite the file.

The workspace UI includes:

- Combine into file;
- a split-pane File tab with code and revision history;
- expandable View diff output;
- 1-click Undo/Restore;
- Fix in chat;
- Retry as full file;
- persistent per-turn file-revision badges;
- optional New document jobs.

Static HTML preview is the default when preview is configured. Interactive
preview is explicit and opt-in. It runs in an opaque-origin sandboxed iframe
with scripts allowed only inside the preview, a strict CSP, pre-run scanning
for egress constructs, loopback isolation, exact source-line error reporting,
pause/resume support, and server-side revocation when the file, conversation,
or runtime state changes.

The offline runtime libraries are vendored and SHA-256-verified:

- Three.js r180 plus 75 addons;
- Chart.js 4.4.7;
- Mermaid 11.4.1;
- KaTeX 0.16.21, including fonts;
- p5.js 1.11.3.

D59 exact same-runtime Continue remains available only for qualified
llama-server cutoff continuations. T63/D69 adds separate cross-runtime
**Continue code** turns for truncated code blocks. These continuation turns
skip web search, pack exact cutoff context, stitch repeated overlap without
restarting, preserve incomplete revisions, and activate the workspace file
only when the stitched document is complete.

### Local model management and runtime switching

The Models panel can discover and load local models without manually editing
the binding for every file:

- GGUF models through `[local_models]` and `llama-server`;
- NariQ/Trellis GGUFs through the optional `nari_executable`;
- MLX folders through `[mlx_models]` and `mlx_lm.server`;
- packed Inkling/LookAtMyQuant folders through `[lamq_models]` and `lamq`.

The app runs one managed model at a time. It can unload the app-started
runtime, switch models in place, inspect runtime capabilities, and verify
counting for the loaded model. Per-load thinking controls are offered where
the runtime supports them.

`Load` never silently stops a server Angel started outside the app. When the
listener can be verified as a single user-owned loopback runtime with the
exact expected command, Models may offer **Stop server** only after explicit
confirmation naming the runtime, PID, and model. Foreign-owned, unrelated, or
ambiguous processes are refused.

### Privacy, persistence, and honest token budgets

The store is local SQLite, currently schema v29. Upgrades make a pre-upgrade
copy. Deleting a conversation scrubs message text, source material, workspace
file bodies, revisions, extraction data, and other derived content while
preserving write-once accounting required by the design.

Every turn carries its admitted budget. Retries and continuations count
generative dispatches against frozen ceilings. Token counts are typed as exact
or estimate. An estimate must never be displayed as exact. Native counting is
qualified per runtime, model, build/template, and counting basis.

## Architecture and codebase map

| Path | Role |
|---|---|
| `src/chat_harness/controller.py` | Coordinates turns, claims, runtimes, workspace application, retries, continuations, deletion, and runtime state. |
| `src/chat_harness/api.py` | FastAPI surface used by the web UI and CLI-facing browser application. |
| `src/chat_harness/context.py` | Packs system, user, web, memory, pins, examples, history, workspace files, and continuation context into bounded model input. |
| `src/chat_harness/code_edit.py` | HTML detection, workspace edit instructions, patch parsing/application, truncation continuation helpers, stitching, and diffs. |
| `src/chat_harness/preview.py` | Static HTML preview policy and serving. |
| `src/chat_harness/interactive_preview.py` | Hardened interactive preview sessions, sandbox rewriting, scanning, revocation, and vendor library routing. |
| `src/chat_harness/providers/` | OpenAI-compatible transport plus llama-server, MLX, `lamq`, counting, and runtime-specific adapters. |
| `src/chat_harness/search/` | Routing, Tavily, fetch, coverage, passages, PDF extraction, local library indexing, and search pipeline. |
| `src/chat_harness/storage/` | SQLite schema, migrations, turns, memory, evidence, feedback, maintenance, documents, and combined workspace files. |
| `src/chat_harness/evaluation/` | Factual evaluation runner, recording/replay, judging, diagnostics, coverage reports, pin diagnostics, and row generation. |
| `src/chat_harness/web/app/` | Committed production browser bundle generated from `frontend/`. |
| `src/chat_harness/web/vendor/` | Offline vendor libraries used by the interactive preview. |
| `frontend/src/` | React/TypeScript source for the web UI. |
| `tools/` | Phase 0, preview Step 0, runtime probe, migration, and diagnostic tools. |
| `docs/` | Decisions, tickets, reviews, historical records, and document index. |
| `evals/` | Frozen factual questions, current-facts set, run records, reviews, and archived evaluation material. |
| `measurements/` | Measurement records. Angel runs benchmark and model-quality rows; agents write tool-generated probes only when explicitly instructed. |

## Setup

### Requirements

- Python managed through `uv` as defined by the repository;
- Node.js 22 or newer and `pnpm` for frontend work;
- local model runtimes only if using local models:
  - `llama-server` for GGUF;
  - optional NariQ `llama-server` build for NariQ/Trellis GGUFs;
  - `mlx_lm.server` for MLX folders;
  - `lamq` for packed LookAtMyQuant folders;
- optional API keys in the environment for hosted models and Tavily.

Install Python dependencies:

```bash
uv sync
```

Create a local configuration:

```bash
cp config.example.toml config.local.toml
```

`config.local.toml` is gitignored and is the file to edit. Do not put secrets
in either TOML file. API keys are named indirectly through `api_key_env`.

Common environment variables:

```bash
export OPENROUTER_API_KEY=...
export TAVILY_API_KEY=...
```

### Bindings

`config.example.toml` contains annotated examples. The important shapes are:

- `default_binding`: which binding new chats use unless overridden;
- `[bindings.<name>.connection]`: base URL, environment-variable key name,
  and timeouts;
- `[bindings.<name>.model]`: model id or detection mode, usage exactness,
  context capacity, and the source of that capacity claim;
- `[bindings.<name>.execution]`: frozen attempt ceiling, output reserve,
  deadline, working/soft input limits, safety margin, memory allowance, and
  evidence allowance;
- runtime-specific tables such as `llama_server` or `mlx`.

A hosted binding normally uses an OpenAI-compatible endpoint and
`usage_exactness = "estimate"` unless provider behavior has been qualified.
A detecting llama.cpp binding can read the loaded model, build, template, and
slot context from `/props`.

### GGUF through `[local_models]`

The `[local_models]` example configures discovery folders, the executable,
host/port arguments, startup and stop deadlines, and optional NariQ runtime
selection. The binding must use the same loopback host and port as the managed
runtime arguments. Use `detect = true` when the app should read the loaded
GGUF and slot context from llama-server.

### MLX through `[mlx_models]`

An MLX binding names the model folder and uses the `mlx` runtime shape. The
`[mlx_models]` section configures discovery folders, `mlx_lm.server`, loopback
arguments, and deadlines. Folder counting is qualified separately for the
folder, template, tokenizer files, and runtime behavior.

### Packed models through `[lamq_models]`

The Inkling/LookAtMyQuant example uses a binding whose `mlx` table selects
`runtime = "lamq"` and a matching `[lamq_models]` section with the `lamq`
executable. `lamq` provides native counting for supported packed folders;
each managed load is qualified separately.

### Preview configuration

Static and interactive preview are absent unless `[preview]` is configured.
`step0_record` must name the completed real-browser Step 0 record on which
the preview design rests. Static preview remains the default; interactive
preview is shown only as an explicit action.

### Web, computed, context, and maintenance

`[web]` enables Tavily-backed search and controls evidence selection,
coverage behavior, local roots, caching, staleness, corroboration, and other
experimental switches.

`[computed]` can enable arithmetic, date, and recall answers computed by the
harness rather than a model.

`[context]` controls history fitting, stepped windows, history digests, and
evidence pass-over behavior.

`[maintenance]` selects the local binding and budgets used for background
note canonicalization and candidate extraction. `[maintenance.extraction]`
enables suggested-note extraction.

## Running chat and the web UI

### CLI

Common commands:

```bash
uv run python -m chat_harness chat --config config.local.toml
uv run python -m chat_harness serve --config config.local.toml
uv run python -m chat_harness conversations
uv run python -m chat_harness library index --config config.local.toml
uv run python -m chat_harness verify-counting --config config.local.toml
uv run python -m chat_harness maintain --config config.local.toml
uv run python -m chat_harness export --out <folder>
```

Use `--help` on any command for exact current flags. `serve` binds to the
loopback interface and serves both the API and the committed browser bundle.

### Web UI layout

The browser UI is organized around:

- a left rail for conversations and navigation;
- the thread containing stored and live turns;
- the composer, including attachment controls, model/binding chips, the
  Switch model action, and the active workspace-file chip;
- a resizable inspector with Turn, Memory, Suggestions, Models, Maintenance,
  Settings, and, when a workspace file exists, File;
- the Command Palette for navigation and actions;
- Proof view for sources and evidence;
- notices for runtime, workspace, preview, and maintenance events.

The File tab shows the active workspace file, code, revisions, static preview
state, and interactive preview actions. Combined Files can also open files
that are not currently active.

### Important API routes

The UI uses the local API rather than direct database access. Important
routes include:

- conversations and messages:
  - `GET/POST /api/conversations`;
  - `GET/PATCH/DELETE /api/conversations/{id}`;
  - `POST /api/conversations/{id}/messages`;
  - `POST /api/conversations/{id}/retry`;
  - `POST /api/conversations/{id}/continue`;
  - `POST /api/conversations/{id}/continue-code`;
- runtime management:
  - `GET /api/local-models`;
  - `POST /api/local-models/load`;
  - `POST /api/local-models/unload`;
  - `POST /api/local-models/stop`;
  - `POST /api/local-models/stop-external`;
  - `POST /api/bindings/{name}/verify-counting`;
- workspace files:
  - `GET/POST /api/conversations/{cid}/files`;
  - `GET/PUT /api/conversations/{cid}/files/{fid}`;
  - `POST /api/conversations/{cid}/files/from-block`;
  - `PUT /api/conversations/{cid}/active-file`;
  - `GET /api/conversations/{cid}/files/{fid}/revisions`;
  - `POST /api/conversations/{cid}/files/{fid}/restore`;
- preview:
  - `GET /api/turns/{turn}/answers/{answer}/blocks/{n}/preview`;
  - `GET /api/conversations/{cid}/files/{fid}/revisions/{rev}/preview`;
  - `POST /api/interactive-preview/sessions`;
  - `DELETE /api/interactive-preview/sessions/{token}`;
- documents, attachments, memory, feedback, pins, candidates, maintenance,
  grants, diagnostics, and export routes under the same `/api` prefix.

## Evaluation and diagnostics

The evaluation module is invoked as:

```bash
uv run python -m chat_harness.evaluation --help
```

Important subcommands:

- `row`: one model's complete row;
- `run`: one arm on confirmed questions;
- `judge`: label a run's answers with a judge binding;
- `report`: write a Markdown summary;
- `compare`: compare judged runs or rows;
- `flags`: write D8 flag labels and review files;
- `recheck`: rerun current D8 rules on stored answers;
- `coverage-report`: inspect coverage behavior;
- `diagnose`: controlled local diagnostics;
- `pins`: saved/pinned-instruction diagnostics;
- `probe` and `probe-report`: history-packing measurements without generation.

Rows can record web responses with `--record` and replay identical pages with
`--replay`, permitting controlled comparisons without refetching the web.
Model-quality rows are run by Angel. Agents may build and fix the runner but
must not fabricate or invent rows.

The E3-E15 evaluation series is archived. Its implementation is preserved at
the git tag `pre-archive-e-series`, with reports and records retained in the
repository for historical comparison; it is not the current active evaluation
program.

## Testing and frontend development

### Python tests

The strict Python gate is:

```bash
uv run pytest -q -p no:cacheprovider -W error
```

Provider-facing tests must run against fixture transports by default. Live
binding checks are opt-in, for example with `--binding=<name>`. Live web
checks are also opt-in with `--web-live`. Never make a live external service a
silent requirement of the default suite.

Phase 0 tooling has its own unittest coverage; see `tools/phase0/README.md`.
Phase 0 benchmark results themselves are produced by Angel.

### Frontend

From `frontend/`:

```bash
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

`pnpm build` writes the committed bundle into `src/chat_harness/web/app/`.
`tests/test_ui_serving.py` compares the bundle metadata with current frontend
sources and fails if an intentional frontend change has not been rebuilt.

After an intentional API shape change, regenerate UI fixtures with:

```bash
uv run pytest tests/test_ui_fixtures.py --update-ui-fixtures
```

### Browser Step 0 tools

Static preview verification:

```bash
uv run python tools/preview_step0/run.py
uv run python tools/preview_step0/run.py --record
```

Interactive preview verification:

```bash
uv run python tools/preview_interactive_step0/run.py --out measurements/<new-record>.json
```

Both use synthetic stores and fixture model responses. They do not use a
personal database, a real model process, or third-party preview content.
Agents write measurement records only when Angel explicitly instructs them to
run the probe.

## Documentation discipline

`docs/DECISIONS.md` is the normative amendment record. Its early entries are
historical unless the top index says they remain effective. `STATUS.md` is the
short live status sheet. `docs/status-history.md` is the append-only session
log. `docs/local-chat-harness-blueprint.md` is frozen v0.2 and must not be
edited or treated as a current execution plan.

When changing behavior, follow the ticket-brief rules in [AGENTS.md](AGENTS.md).
When finishing a session, add a top entry to `docs/status-history.md`, update
`STATUS.md` only when a status row moved, report exact verification output,
and preserve unknowns as unknowns.
