# Local harness — Phase 0 measurement starter

This package measures a small set of prompt-cache and latency behaviors on an **already-running llama-server**. It does not install a model, launch a server, search the web, build the application, or claim that a model is fast enough for your Mac.

Python 3.10 or later is sufficient. Only the Python standard library is used.

## What it measures

| Sequence | Work after an identical warmup | Purpose |
| --- | --- | --- |
| `chat` | Seed chat → follow-up | Append-oriented control |
| `interleaved` | Same seed → short unrelated planner → same follow-up | Effect of an intervening generation, including its own latency |
| `tail_edit` | Same seed → follow-up → changed evidence tail | Check behavior when a long matching prefix must be reused from an earlier position |

The warmup and seed use `cache_prompt: false`. When the server reports `timings.cache_n`, the runner requires it to be zero for these calls. Missing telemetry remains unverified; nonzero reuse rejects the baseline. **Zero prompt reuse is not a cold model or a cold operating-system cache.**

All generations have the same fixed 96-token cap by default. The supplied prefix is repeated synthetic text, with 64 repetitions as an initial setting. Its actual size depends on the model tokenizer: it is not claimed to be exactly 12K tokens. Inspect first and tune repetitions toward approximately 8K or 12K serialized input. An under-8K prefix may not exercise a particular recurrent checkpoint policy.

The fixture is deliberately artificial. It is useful for controlled cache measurements, not for measuring factual quality or how a real 12K document behaves. Follow-up histories contain the fixed assistant text `READY`, irrespective of the seed's actual output. That keeps inputs reproducible but is not a live conversation replay.

## Before running

1. Start your already-installed model/server yourself, using its documented options. Keep the model, quantization, chat template, thinking behavior, and output cap fixed for the initial comparison.
2. Configure one generation slot. Record the runtime context capacity and actual K/V cache types. Use FP16 K/V for the initial compatibility baseline. For the auxiliary RAM prompt cache, start with an explicit limit of zero; a later bounded-cache comparison is a separate experiment.
3. Ensure no other application is sending requests to this server. A localhost URL does not establish exclusive access.
4. Copy `config.example.json` to `config.local.json` and `manifest.example.json` to `manifest.local.json`. Fill in the model/runtime/hardware fields you know. Unknown fields should remain `null`.

The baseline flag names documented by current llama.cpp include `--parallel 1`, `--ctx-size 32768`, `--cache-type-k f16`, `--cache-type-v f16`, and `--cache-ram 0`. Verify support and effective settings against your pinned build and startup log. This package does not execute those flags for you.

The example requests `chat_template_kwargs.enable_thinking=false`. Whether that setting is supported is model/template-dependent. Inspect the rendered prompt and output. A server option that merely hides or parses reasoning is not proof that reasoning generation was disabled.

If authentication is configured, set `api_key_env` to the name of an existing environment variable containing the key. Do not put the key in a URL, config, manifest, case file, or command-line argument. The runner does not log Authorization headers or echo server error bodies. It does not follow redirects, use environment proxy settings, or retry requests automatically.

## Inspect without generating

From this directory:

```bash
python3 bench.py inspect --config config.local.json --manifest manifest.local.json --sequence interleaved --output runs/inspect-01
```

Only the configured server URL is contacted. The runner reads `/props`, renders each selected message fixture through `/apply-template`, and tokenizes it through `/tokenize`. It writes exact rendered text and token IDs to `*.input.json` files. The common warmup is inspected too, but is not generated in this mode.

If the actual input is too small or large, change `prefix_repetitions` in the config, or override it explicitly:

```bash
python3 bench.py inspect --config config.local.json --manifest manifest.local.json --prefix-repetitions 48 --sequence interleaved --output runs/inspect-02
```

There is no automatic expansion loop. Counts are model-specific. Keep the chosen repetitions identical across compared runs. Each input must fit `input + output cap + margin <= hard_total_tokens`, and also the observed slot context capacity when `/props` supplies it. An over-budget case is saved for inspection and rejected before any generation starts.

The starter's cap of 96 tokens keeps the probes short. It does **not** validate the blueprint's longer production answer reserve. This runner does not override server context capacity.

## Run the two core sequences

For the cleanest independent comparison, restart your server manually with the same settings before each command. Wait for it to be ready. The commands use new output directories and refuse to overwrite existing ones.

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence chat --reset-label operator_restarted --output runs/chat-01
```

Restart the server yourself again, then:

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence interleaved --reset-label operator_restarted --output runs/interleaved-01
```

The optional tail replacement probe is:

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence tail_edit --reset-label operator_restarted --output runs/tail-edit-01
```

Use `--reset-label not_verified` if you have not reset the runtime. A reset label is an operator declaration; `reset_verified` always remains false. Erasing a live slot is not equivalent to purging auxiliary prompt snapshots. The runner neither erases slots nor restarts processes. See the runtime's slot-management documentation if you choose to clear a slot yourself; report that with `operator_erased_live_slot`.

The default per-request deadline is 90 seconds and the whole-run deadline is 300 seconds. These are limits, not speed predictions. On timeout/interruption, the connection closes and an incomplete report is saved when possible. Whether the server stops inference after disconnect must be checked on your build; do not start another comparison while an abandoned request is still running.

After a successful first pair, repeat only enough to assess observed variability. Do not infer p95 from one sample. Change one setting at a time if a concrete remaining question justifies another comparison.

## Read the results

Each output directory contains:

- `manifest.json`: effective configuration, declared model/hardware notes, observed server build/slot/template metadata, input hashes, reset limitations, and the combined generation-phase comparison.
- `*.input.json`: template request, rendered prompt, exact submitted token IDs, token counts/hashes, and admission arithmetic.
- `observations.jsonl`: output text/token IDs, available timing/cache fields, errors, and exact common-prefix counts between submitted inputs.
- `report.md`: a readable table and limitations.

Unavailable metrics remain JSON `null` and appear as `unavailable` in the report. The runner never estimates missing server cache-hit or throughput counters from wall-clock time.

| Field | Interpretation |
| --- | --- |
| `first_sse_data_ms` | First parsed data event; may be empty/progress metadata, **not** TTFT |
| `first_token_id_ms` | First delivered nonempty token-ID event; an observable TTFT proxy, not a GPU timestamp |
| `first_nonempty_content_ms` | First delivered nonempty generated string, possibly whitespace or reasoning text |
| `first_nonwhitespace_content_ms` | First generated string containing a nonwhitespace character |
| `total_ms` | Generation HTTP request through the native terminal event and connection cleanup |
| `timings.cache_n` | Server-reported reused prompt prefix |
| `timings.prompt_n` | Server-reported newly processed prompt tokens |
| `timings.predicted_n` | Server-reported generated tokens |
| `native_tokens_cached_raw` | Raw native counter; **not** interpreted as reused-prefix count |
| `common_prefix_with_previous_input` | Exact equality of input token prefixes; it excludes previously generated output and does not prove cached state exists |

For `interleaved`, the report sums planner and follow-up durations, and separately sums planner duration plus the follow-up's first-content wait. Comparing only the follow-up row would hide the cost of planning. All generation timings exclude preparatory template/token HTTP calls. The manifest's timestamps span the wider run, but do not isolate a realistic user-turn latency.

Warmup, seed setup, and target responses are recorded separately. An exact matching prompt can still require a token to be reevaluated. Recurrent/hybrid checkpoint availability, auxiliary-cache eviction, and chat serialization can affect reuse even with a long matching prefix.

Memory pressure and swap are **not automatically measured**. Record them on the Mac alongside the run, with other applications held reasonably constant. No synthetic measurement is substituted for these observations.

## Why this uses numeric `/completion` inputs

The runner follows this exact path:

1. `/apply-template` renders the supplied text messages and template options.
2. `/tokenize` uses `add_special=true`, `parse_special=true`, and `with_pieces=false`.
3. The returned numeric IDs are sent unchanged as the `prompt` of native `/completion`.

Numeric prompts avoid a second implicit string-tokenization step. Exact admission and overlap accounting are therefore for **this rendered-token path**. The runner also compares the submitted count with `timings.prompt_n + timings.cache_n` when both are available, and flags disagreement.

This does not prove parity with `/v1/chat/completions`, including its template/BOS handling, tools, reasoning parser, or option defaults. A production chat adapter should separately use the current build's `/v1/chat/completions/input_tokens` capability where available, then check its actual submitted template/options and returned usage. This starter intentionally does not implement a second inference path.

## Bring your own case set

Copy `cases.json`. Keep a `warmup` request, add text-only requests with distinct IDs, and define a sequence of at most eight requests. `{{prefix}}` expands the configured repeated fixture. `prefix_fixture` is resolved relative to the case-set file. `turn_phases` names the ordered subset whose generation wait should be combined in the report; if omitted, all selected non-warmup phases are combined.

Each request can contain `messages`, `template_options`, and allowlisted native `generation` settings. The global output cap cannot be overridden by a case. Tools, images, automatic URL retrieval, arbitrary endpoints, and model launch commands are intentionally unsupported. Use `--cases /absolute/path/my-cases.json` to select the file.

Outputs preserve prompt text, token IDs, and generated text. Use synthetic or appropriate private material and review files before sharing them.

## Verify the runner without a model

```bash
python3 -m unittest discover -s tests -v
```

The tests start a temporary local mock HTTP server. They cover numeric prompt submission, admission rejection, separate stream timings, SSE comments/empty events/multiline Unicode, incomplete/error streams, absent metadata, absolute deadlines despite heartbeats, refusal to follow redirects, and the zero-reuse gate. Passing them validates these code paths; it supplies no real model or Mac performance result.

## Primary references

API behavior was checked against official llama.cpp sources on 2026-10-21 (America/Puerto_Rico). Pin your actual runtime; mutable `master` documentation can change.

- [Server endpoints, numeric prompts, template application, tokenization, slots, and timing fields](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [Server context and prompt-cache implementation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/server-context.cpp)
- [Native/chat response serialization and streaming](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/server-task.cpp)
- [Route registration, including chat input-token counting](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/server.cpp)
- [Host-memory prompt caching design](https://github.com/ggml-org/llama.cpp/pull/16391)
