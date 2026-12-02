# Current facts and news (T38, DECISIONS D40)

`questions-2026-11.toml` is a second question set, beside D12's in
`evals/factual/`. D12's set is frozen and is not changed by this one.

The agent drafted the 30 entries on 2026-11-14 from web search results,
with two source pages above each. It read the search summaries; it did
not open every page. Angel confirms each gold answer, as D12 requires.
As of 2026-11-14 all 30 are set to confirmed, and the 12 time-sensitive
ones carry `gold_as_of = 2026-11-14`. Rows have run on this file, beginning with the first TwIL-8B row on 2026-11-15; the file itself is frozen for comparability.

## Running it

After entries are confirmed:

```bash
uv run python -m chat_harness.evaluation row --models <model> --set evals/current/questions-2026-11.toml --max-gold-age-days 7
```

- `--max-gold-age-days 7` refuses to start when the oldest `gold_as_of`
  is more than seven days old. Check the `current_value` and `revised`
  answers again, set the date, and run.
- A question past its `valid_until` (the `not_yet` kind) is not run and
  is listed in the report.
- `--also-web KEY=VALUE` adds one Web Auto arm with one `[web]` setting
  changed, for example `--also-web result_dates=snippets`.
- `--also-context evidence_fit=pass_over` adds one Web Auto arm under
  that `[context]` value (T39). The other arms run under the `[context]`
  defaults.
- `--repeat N` runs the baseline arm (Web Auto, trigger off) until it
  has N runs under the same settings, and the row file shows how far
  they differ. Read an extra arm against that spread: on the first row
  (TwIL-8B, 2026-11-15) two Web Auto runs differed on 7 of the 28
  questions the trigger did not fire on. Runs already made are reused
  only while this file's sha256 is the same, so make the repeats before
  you set new `gold_as_of` dates.

## Changing it

Once a row has run on this file, treat it as frozen, like D12's: every
run records the file's sha256, and `compare` refuses runs whose sets
differ. Confirming an entry, or setting `gold_as_of`, changes the sha256.
So confirm everything you mean to use before the first row, and put
later questions in a new file (`questions-2026-12.toml`).

## What the report adds for this set

- Outcomes by kind.
- "Answer text in the passages sent": whether the answer's text was in
  what each searched turn sent. A lower bound, from the run's database,
  with no model call.
