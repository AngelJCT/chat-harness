# T2n — llama-server native extension

**Status:** DRAFTED and implemented by the agent on 2026-10-25, at Angel's
request ("proceed with next step"; D4 orders T2n after T6). Angel may amend it.

D1 makes this an extension of the OpenAI-shaped adapter, not a second
adapter. D4 gives it exact counting, cache counters, and slot reset, and D13
adds reading `/props` and reporting mismatches. Read before starting:
blueprint §10 (the exact-counting paragraph under "Capacity is separate from
working budget", and "Exact prefix reuse and architecture limits"),
tools/phase0/README.md ("Token accounting" and the field table), D1, D4, and D13.

llama.cpp is not installed yet (P5), so every endpoint and field below comes
from the llama.cpp server documentation and the Phase 0 runner. None of it
has been exercised against a real server. Everything here is shown on
fixtures; live qualification is Angel's, on the Mac.

## Goal

On a llama-server binding, admission counts with the server's own tokenizer
and chat template, and the harness checks that count against what the server
reports processing. A count is labeled `exact` only when Angel has qualified
it, and only until the server contradicts it.

## In scope

1. **Config:** an optional `[bindings.<name>.llama_server]` section enables
   the extension.
   - `base_url` is the native root, for example `http://127.0.0.1:8080`.
   - `input_counting` is `estimate` (the default) or `exact`. `exact` needs an
     `input_counting_source` naming the qualification measurement.
2. **Startup check (D13):** read `/props`.
   - Refuse to start if the server is unreachable, or if its slot context is
     smaller than `model.context_limit_tokens`.
   - Report the build, the slot count, and the slot context. Warn when there
     is more than one slot, or when the slot context is not reported.
   - Probe native counting once. If it is unavailable, use the `utf8_bytes`
     estimate for the session and say why.
3. **Native counting:** POST the request's messages to `/apply-template`,
   then send the returned prompt to `/tokenize` with `add_special=true` and
   `parse_special=true`. The count is the number of tokens returned.
   - Method: `llama_server_tokenize`. Exactness comes from config.
   - A counting failure during a session makes the count `unavailable`, so
     that message is refused, not admitted on a guess.
4. **Reconciliation, on both adapters:** the request carries the count it
   was admitted with. When an attempt completes, the adapter compares it with
   the input total the server reported:
   - llama-server: `timings.prompt_n + timings.cache_n`, or else
     `usage.prompt_tokens`;
   - OpenAI-shaped: `usage.prompt_tokens`.

   If an `exact` count differs from the reported total, a warning is shown
   and later counts this session are labeled `estimate`. If an `estimate` is
   below the reported total, a warning says the estimate undercounted. The
   CLI prints each attempt's warnings.
5. **Cache counters:** migration v3 stores, per attempt, the server-reported
   newly processed prompt tokens (`prompt_n`), reused prefix tokens
   (`cache_n`), and generated tokens (`predicted_n`). A missing counter stays
   NULL. The CLI summary shows them when present.
6. **Slot reset:** the CLI command `/reset-cache` erases each slot
   (`POST /slots/<id>?action=erase`) and reports what the server said. It
   also says that this does not clear a RAM prompt cache (`--cache-ram`). It
   is not a generative attempt.

## Decisions made in this brief

- **`exact` is a qualification claim, not a default.** The blueprint says
  apply-template plus tokenize is a fallback whose parity with
  `/v1/chat/completions` must be verified on the pinned build. Until Angel
  records that in measurements/ and sets `input_counting = "exact"`, these
  counts are labeled `estimate`. They are still much closer than
  `utf8_bytes`.
- **The server's report outranks the claim.** A contradicted exact count is
  downgraded for the rest of the session, not just flagged.
- **No `/v1/chat/completions/input_tokens` probe yet.** The blueprint prefers
  that endpoint where a build offers it. Its response shape is unknown without
  a live build, and guessing it would invent an API.
- **Unreachable server at startup refuses the chat** (D13: bring your own
  server), with a message to start it.

## Out of scope

- Numeric-token `/completion` dispatch (the Phase 0 runner's path).
- Thinking or template kwargs, which have no implementation yet, so they are
  not sent to either endpoint.
- A managed llama-server (D13, Phase 5), and multimodal counting.
- Purging auxiliary prompt snapshots, which `/reset-cache` does not do.
- A counting cache, or a binary search over history lengths.

## Exit condition

On a fixture llama-server:
- admission uses the server's count with its method and configured exactness,
  and a count is never labeled `exact` without a configured source;
- an exact count the server contradicts is flagged, and later counts are
  labeled `estimate`;
- startup refuses an unreachable server or one with too small a slot context,
  and falls back to the `utf8_bytes` estimate, visibly, when native counting
  is unavailable;
- server cache counters are stored per attempt, and missing ones stay NULL;
- `/reset-cache` erases the slots and reports the server's answer.

Live qualification against Angel's llama-server is pending, not part of this
exit.

## Report format

Same as T0's.
