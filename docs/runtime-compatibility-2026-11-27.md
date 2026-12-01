# Runtime update and GGUF compatibility preflight — 2026-11-27

Angel authorized updating llama.cpp, checking Inkling and returning to the current GGUF with a synthetic store, and implementing compatibility diagnostics. Broader evaluations remain paused. No prompt, external service payload, application default, schema or Python dependency changes; this reliability change needs no ticket brief under AGENTS.md. The implementation rationale is that listing a downloaded GGUF must not imply that the configured runtime supports its architecture or custom weight format, and a known incompatibility must be refused before stopping the current model.

## Runtime and live smoke

Homebrew updated llama.cpp from 0.7.0 / `b11669-620d2225c` to **1.1.0 / `b12774-171527522`**, with its required ggml, libomp and CA certificate updates. Cleanup was disabled during the update. The retained old llama.cpp installation is not an independently usable rollback: its old ggml dylib paths need restoring too.

The running app's Models API performed both switches with the existing launch arguments. A separate controller and API backed by a newly created synthetic SQLite store sent the two chat messages. No real conversation, saved memory or library was used for the messages. The smoke used Web Off and memory disabled only on its synthetic conversations; the running app's settings were not changed.

| Model | Load | Saved answer | Attempts | Reported build |
|---|---|---|---|---|
| Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf | HTTP 200, ready | `Hello!` | 1 completed | b12774-171527522 |
| Qwen3.8-27B-UD-IQ3_XXS.gguf (return) | HTTP 200, ready | `Hello.` | 1 completed | b12774-171527522 |

Both received: `This is a synthetic connectivity check. Reply with one short sentence saying hello.`

The original Qwen file is running again under the user's existing app. There were **two generative dispatches**, no retries, and twelve observed HTTP requests from the synthetic chat controller. Native admission counts matched each response's server input totals (30 for Inkling, 67 for Qwen), but remain explicitly **estimates**: Verify counting was not run. Both responses stopped normally. Reopening the store found two conversations, two turns, two attempts, four messages, zero attempt-memory records and zero document jobs; SQLite integrity was `ok` and the foreign-key check returned no rows.

The configuration SHA-256 before and after is `a2ebf93d0400d187ed72daad7e236fe817bdc133c5558bbb2f3829e336363acd`. Tavily, the web/evidence switches and document/continuation defaults remain unchanged. Existing Continue qualifications and historical quality results still name the older build; this smoke does not qualify them on the new build.

[Recorded identities, answers, attempt IDs and store audit](local-runtime-smoke-2026-11-27.json). The raw report and synthetic database are retained in `/tmp/chat-harness-runtime-smoke-2026-11-27/`; that temporary directory is not durable storage.

## Implemented behavior

- Read a bounded GGUF metadata header, skipping vocabulary values and all tensor data. Determine architecture and NariQ/Trellis markers from contents, including after a file is renamed. Header byte, key, string and item limits prevent unbounded inspection.
- Resolve the configured executable and its linked llama/ggml libraries on macOS. Query the native architecture registry in a separate Python child without loading a model or initializing an inference backend. NariQ v1 detection checks the exported format validator, rather than a binary name or a guessed version threshold.
- Expose three states: architecture recognized, known incompatibility, and unknown. Recognition is explicitly not a successful load or a chat qualification. Missing interfaces, wrappers, static executables, non-macOS platforms, dynamic-library overrides and unreadable headers remain unknown instead of being guessed compatible.
- Show an incompatibility explanation and disable Load in the Models panel. The server repeats the check before unloading either a GGUF or MLX peer, so a direct API request cannot bypass the check. Selection and executable identity are checked again after asynchronous inspection. File, executable and linked-library identities invalidate inspection caches. Status reads the serving model after inspection so a switch during the scan cannot mix an old model name with a new process.
- Actual installed-file inspection recognizes Inkling on build 12774 and blocks NariQ with the standard runtime. NariQ installation and per-model runtime routing were not added. The standard executable remains configured for all GGUFs.

The architecture probe uses a private llama.cpp native interface and therefore runs out of process. A future interface change yields unknown. These checks do not validate tensor integrity, GPU operation, available memory, every custom format, or answer quality. Unknown selections retain the existing load behavior and can still fail during startup.

The live switches used the already running app, whose Python code predates this change. The new preflight was exercised against the installed files/runtime and through the synthetic API regressions. Restarting the app server and reloading the page activates the new guard in that running instance.

## Verification

- 22 new synthetic Python regressions: unsupported and future architectures, renamed custom files, supported/unknown distinction, bounded malformed metadata, skipped arrays, replacement/symlink/cache invalidation, refusal preserving GGUF and MLX peers, direct API refusal, changed files between listing and load, mutation during inspection, and a switch completing during a status scan.
- Three new frontend cases: blocked loads never dispatch; unknown and recognized results remain distinct from a loaded model.
- The final strict Python suite passed **2,070 tests**. The frontend suite passed **377 tests**; TypeScript and the production bundle build passed, retaining the existing large-chunk warning. New Python modules/tests pass Ruff; the launcher retains three pre-existing findings.
- The initial full Python run had 2,068 passing tests and one API-fixture shape failure caused by the new field. Only the two affected model fixtures were refreshed; their consistency check then passed. No failed live generations or reruns were discarded.

## Primary compatibility references

- [Inkling publisher: requires llama.cpp b12611 or newer](https://huggingface.co/ISTA-DASLab/Inkling-2-Mini-GSQ-RCO-GGUF).
- [llama.cpp b12774 native architecture registry](https://github.com/ggml-org/llama.cpp/blob/b12774/src/llama-arch.cpp).
- [NariQ v1 format specification](https://github.com/nari-labs/nari-llama.cpp/blob/nariq/b12431/nariq/FORMAT.md) and [exported GGML format helpers](https://github.com/nari-labs/nari-llama.cpp/blob/nariq/b12431/ggml/include/ggml.h).
- [Nari's experimental Apple Silicon support and limits](https://github.com/nari-labs/nari-llama.cpp/blob/nariq/b12431/nariq/README-metal.md).
