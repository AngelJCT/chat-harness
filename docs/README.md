# Documentation map

This index separates the documents a coding agent should follow now from the
records preserved for history. It does not replace the required read order in
[../AGENTS.md](../AGENTS.md).

## Active normative docs

- [../AGENTS.md](../AGENTS.md) — operating rules for coding agents.
- [../STATUS.md](../STATUS.md) — concise live status sheet.
- [DECISIONS.md](DECISIONS.md) — normative amendments. Read its **Current
  Effective Rules & Supersession Index** first; early entries are historical
  where later entries amend them.
- The single ticket brief assigned for the current change under
  [tickets/](tickets/).

## Active guides & tools

- [../README.md](../README.md) — project overview, setup, runtime
  configuration, UI, API, evaluation, and testing guide.
- [../config.example.toml](../config.example.toml) — annotated configuration
  shapes; copy to gitignored `config.local.toml` and edit locally.
- [status-history.md](status-history.md) — append-only session log, newest
  first.
- [runtime-compatibility-2026-11-27.md](runtime-compatibility-2026-11-27.md) —
  recorded GGUF runtime smoke and compatibility facts.
- [nari-runtime-2026-11-27.md](nari-runtime-2026-11-27.md) — NariQ runtime
  implementation and smoke record.
- [t59-review-2026-11-28.md](t59-review-2026-11-28.md) — review context for
  the hardened interactive preview line that led to D64.
- Tool READMEs under `tools/`, especially `tools/preview_step0/README.md` and
  `tools/preview_interactive_step0/README.md` for browser verification.

## Historical / frozen / superseded records

- [local-chat-harness-blueprint.md](local-chat-harness-blueprint.md) — frozen
  blueprint v0.2. Do not edit it, propose edits to it, or use it to override
  later decisions.
- [plan-2026-11-08-optimization.md](plan-2026-11-08-optimization.md) —
  completed/superseded November 2026 execution plan, preserved for history.
- [problem-ledger.md](problem-ledger.md) — frozen 2026-11-17 draft ledger;
  later work is in `STATUS.md`, `DECISIONS.md`, and `status-history.md`.
- [local-runs-checklist.md](local-runs-checklist.md) — early-phase Oct-Nov
  2026 checklist, before current managed runtimes and preview/workspace work.
- `docs/t59a-*` and `tools/preview_cpu/` — T59a Linux CPU VM preview spike,
  shelved and superseded by D64's hardened in-browser interactive preview.
- `docs/tickets/E*.md` — archived E-series evaluation tickets. E3-E15 are not
  the active evaluation program; E16 remains a deferred plan.
- `*-pilot-*` files and dated reviews/proposals — evidence and design records
  for their dates. Consult them when a ticket cites them, not as current
  operating instructions.
- `docs/chat-harness-development-plan.md` and early proposal/review files —
  historical planning context superseded by the decision record.

When a historical document and a current document disagree, the precedence in
[../AGENTS.md](../AGENTS.md) governs: `DECISIONS.md`, then the assigned ticket
brief, then the development plan for ordering, then the frozen blueprint for
semantics it still accurately describes.
