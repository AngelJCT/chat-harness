# T56 — Nari runtime support, 2026-11-27

Implemented [T56](tickets/T56.md) on Angel's request. Models can now load the downloaded `Qwen3.8-27B-NariQ-3.0bpw.gguf`. The ordinary GGUF runtime remains Homebrew llama.cpp. Broader evaluations remain paused.

## Implementation and configuration

- Optional `local_models.nari_executable`, absent by default. Actual `trellis.*` GGUF metadata selects it; filenames do not. All ordinary GGUFs use the existing `executable`.
- The selected executable gets its own architecture/format preflight. Missing or known-incompatible executables refuse before stopping either a GGUF or MLX peer. Changed files during asynchronous inspection refuse without stopping the current model. Startup failure cleans up the failed process and releases the switch lock.
- Models labels the selection **GGUF · Nari** and identifies **Nari llama.cpp** in the running-server line and switch confirmation. Both executables share the existing binding, arguments, port, ownership rules and provider adapter. Attempts remain in the `llama-server` protocol family and save the actual model/build/template identity. Process records include the selected executable and optional backend label, while older records still load.
- No Python dependency, database migration, prompt, data policy, default flag or model download. CMake 4.5.1 was installed as the external native build tool. The frontend bundle was rebuilt.

Only this optional setting was added to `config.local.toml`:

```toml
[local_models]
nari_executable = "~/.local/share/chat-harness-runtimes/nari-llama.cpp/build-metal/bin/llama-server"
```

This is an addition to the existing section, not a replacement for it. Parsed TOML comparison confirmed every pre-existing value is identical, including the standard executable, launch flags, limits, Tavily and feature defaults. Start/restart the harness server and reload the page to use the rebuilt Models panel.

## Installed runtime

Built the publisher's [Nari fork](https://github.com/nari-labs/nari-llama.cpp/tree/2644f7de461c27675eef373faa1776f20b393004) in `~/.local/share/chat-harness-runtimes/nari-llama.cpp`, separate from Homebrew:

- Branch: `nariq/b12431`; exact source revision: `2644f7de461c27675eef373faa1776f20b393004`.
- Reported executable version: `1.0.0-dev (build 1, commit 2644f7d)`, AppleClang `16.0.0.16000026`, Darwin arm64. The shallow source build reports build 1; the branch name is not its reported build number.
- Metal enabled; CUDA, system GGML, application/UI, prebuilt UI and OpenSSL disabled. Built the `llama-server` and `test-trellis` targets. Nari uses its own bundled GGML libraries; the standard runtime was not replaced.
- `test-trellis MTL0` exited 0: TRL1–6 CPU embeddings/bands and backend products/transforms/permutations/batches passed. This was a synthetic kernel correctness test, not a model quality or speed evaluation.
- Bounded inspection recognizes the downloaded file's `qwen35` architecture and Trellis v1 metadata in the installed Nari runtime.

## Live smoke

The normal Models API first loaded the original ordinary GGUF, switched to Nari, sent a short chat, returned to the original GGUF and sent another short chat. The synthetic controller used the real local configuration and unchanged launch arguments. Each message used a separate synthetic conversation with Web Off and memory disabled. No personal store or library was opened.

| Model | Observed build | Answer to “Say hello in one short sentence.” |
| --- | --- | --- |
| `Qwen3.8-27B-NariQ-3.0bpw.gguf` | `b1-2644f7d` | `Hello!` |
| `Qwen3.8-27B-UD-IQ3_XXS.gguf` | `b12774-171527522` | `Hello!` |

Exactly **two generative dispatches**, one completed attempt each, no retries. Load responses reported the selected file, successful rebinding and the proper backend. The previous owned process exited before its replacement. Both answers and attempt identities matched after reopening the store.

The store is marked synthetic and has two conversations, two turns, two attempts, zero attempt-memory rows and zero document jobs. Integrity check is `ok`; no foreign-key violations. Each admitted input was 59 tokens by native counting and each server reported 59 prompt tokens with zero cached tokens. These counts **remain estimates**; no Verify counting or Continue qualification ran. OpenAI-style usage fields remain null under the unchanged binding's stream settings; native prompt/cache/generated counters were recorded.

The [retained smoke record](nari-runtime-smoke-2026-11-27.json) contains exact conversation/turn/attempt IDs, answers, launch commands, model/build/template identities, typed counts, executable SHA-256 and the store audit. No evaluation row IDs were created. The synthetic SQLite store remains at `/private/tmp/chat-harness-t56-live/test_nari_load_chat_and_return0/nari-synthetic.db`.

No runtime was listening on port 8080 and no app was listening on 8765 before this smoke. Test-owned processes were stopped after the successful return chat; port 8080 is free again.

## Regression checks

- Ten new Python regressions cover metadata routing despite renaming, ordinary executable preservation, opt-in behavior, mixed-list inspection, missing/wrong Nari runtime preserving both GGUF and MLX peers, metadata changes during inspection in both directions, failure cleanup/recovery, and a saved load/chat/return lifecycle.
- Two frontend regressions check Nari labels and confirmations in both directions. Existing load/busy/refusal behavior is retained.
- Focused Nari and compatibility tests: **32 passed**. Frontend suite: **379 passed**. TypeScript and production build passed, retaining the existing large-bundle warning. The new Python test module passes Ruff; two pre-existing config and three pre-existing launcher findings remain.
- Full strict fixture suite (`pytest -q -p no:cacheprovider -W error`): **2,080 passed**. The separate opt-in local roundtrip: **1 passed**. No live quality evaluation ran. The first focused run exposed an overly strict usage assertion in the new test: this binding records native counters while its OpenAI usage fields are null. The assertion now checks the actual native counters; the final fixture and live runs pass.

The roundtrip is runnable with fixture transports by default, or explicitly against the installed runtimes:

```sh
T56_GGUF="$HOME/.cache/lm-studio/models/unsloth/Qwen3.8-27B-GGUF/Qwen3.8-27B-UD-IQ3_XXS.gguf" \
T56_NARI_GGUF="$HOME/.cache/lm-studio/models/nari-labs/Qwen3.8-27B-NariQ-GGUF/Qwen3.8-27B-NariQ-3.0bpw.gguf" \
T56_REPORT=/tmp/nari-smoke.json \
uv run pytest -q -p no:cacheprovider -W error \
  tests/test_nari_models.py::test_nari_load_chat_and_return \
  --binding=local --harness-config=config.local.toml
```

The live opt-in needs port 8080 free; it refuses a server it did not start. It creates a synthetic store and stops its owned processes. Routine fixture tests run without `--binding`.

## Limits

[Nari documents Metal as experimental](https://github.com/nari-labs/nari-llama.cpp/blob/2644f7de461c27675eef373faa1776f20b393004/nariq/README-metal.md). This verifies the installed 3.0bpw file's loading, a short text response and switching on this Mac. It does not qualify long-context behavior, other Nari quantizations, vision, general answer quality, performance, exact counting or Continue/document jobs. The native capability probe still reports unknown when its registry cannot be inspected. No broader evaluations or default promotions were performed.
