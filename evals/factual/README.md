# Factual question sets (DECISIONS D12)

`questions.toml` is the D12 set: 40 entries, all confirmed by Angel
(2026-10-25 and 2026-10-26). It is **frozen for comparability**. Every run
records the file's sha256 in its header, and `compare` refuses runs whose
sets differ, so changing one character makes earlier rows incomparable
with later ones.

- A new question goes into a **new file** (for example
  `questions-2026-12.toml`), never into this one. Run it as its own set
  with `--set`.
- A gold answer found wrong is not edited here. Record the finding in
  docs/status-history.md and in the new set; the frozen file stays as the
  rows measured against it saw it.
- The sha256 of the frozen file, as of 2026-11-09:
  `9852050cc42172321f3651886f4a20caa78dbc5147381d27d6ebc1ffb0886c3f`.

`evidence-pilot.toml`, `claim-gate-pilot.toml` and `completion-pilot.toml`
are the declared manifests of the E3–E5 experiments, whose code is archived
at the tag `pre-archive-e-series`. They are kept as the record of what those
runs used.
