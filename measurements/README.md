# Measurements

Recorded results only. Angel writes these files; coding agents read them and
never create, edit, or summarize results into them (AGENTS.md, DECISIONS D5).

## Phase 0A artifact (D5)

- `measurements/<date>-phase0-<model>.md`: the report.
- Raw JSONL from `tools/phase0` runs, alongside it with the same stem.

The report header carries the model file hash, quantization, runtime commit or
version, and fixture revision. Unknown fields stay unknown; they are not
filled with typical values.

This artifact is what permits blueprint v0.3.

## Rows (plan 2026-11-08, step 2)

- `measurements/<date>-row-<model file stem>.md`: one model's row, written
  by `python -m chat_harness.evaluation row` when Angel runs it, from the
  run records it lists (in `evals/runs/`). The **Spot checks** section is
  Angel's to fill. Agents still create no result here: the command writes
  the row, and only Angel runs it on his models.
- `measurements/<date>-all-rows.md`: `compare --all-rows`, one table across
  the latest row of each model file, listing the row files it read.

Rows recorded so far: none.
