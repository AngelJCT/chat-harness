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
