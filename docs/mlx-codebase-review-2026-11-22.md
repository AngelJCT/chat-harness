# MLX and shared chat code review

Three issues can lose conversation data or dispatch a request beyond its input budget. I would fix those first. The review covers the current working tree, including the uncommitted MLX adapter, counter, controller and UI changes. T47a attaches to an independently started server. T47b verifies counts. Loading MLX folders from the Models panel is the planned T47c.

## P1 — A refused attachment can delete a conversation that has since been used

From the empty view, select file A, then B. In a component fixture, B succeeded and appeared as the pending file. When A returned a refusal, its callback still issued an ordinary conversation DELETE. The cleanup decides whether the conversation is empty from the initiating tab's copy of its turn list. The server accepts the same DELETE after another client has finished a turn. A separate synthetic API check deleted both messages of a completed turn.

Make empty-conversation cleanup an atomic conditional server operation. Require the conversation still to be unused and the failed upload still to own the cleanup. A late failure should leave a newer attachment alone. Test both overlapping uploads and a completed turn from a second client. [Upload failure callback](../frontend/src/App.tsx) · [Deletion endpoint](../src/chat_harness/api.py)

## P1 — A saved tokenizer truncation limit can defeat context admission

A synthetic tokenizer with a saved limit of 128 passed both verification probes at 20 and 32 tokens. On a longer request the harness then returned **128, exact**. The Transformers tokenizer installed with mlx-lm counted **5,006** for the same rendered text. The controller also admitted the long message at 128 under a 4,096-token working limit. The raw tokenizer honors its serialized truncation setting. Transformers clears it for its ordinary untruncated encode. The three MLX folders in the existing local probe records currently have truncation disabled.

Clear saved truncation and padding on the counting tokenizer to match the server's encode. Add a tokenizer fixture with a truncation limit above the two probes and below the long admission input. Verify the reference count and refusal before dispatch. The existing fake server also loads the raw tokenizer, so a comparison solely against that fake can pass on both sides. [Counting encoder](../src/chat_harness/providers/mlx_counting.py) · [Fixture counter](../tests/test_mlx_server.py)

## P1 — Retry can exceed the replacement MLX binding's capacity

I admitted a turn on folder A, then reopened the same synthetic store with the same binding name and display model ID pointing to folder B. The replacement had a configured capacity of 160 tokens and an input allowance of 64. Retry dispatched **246 input tokens** to B. The attempts recorded different folders. The retry guard compares the display ID, and only a detecting llama-server binding gets the capacity check against the turn's frozen limits.

Check the effective MLX folder identity and capacity before retry. Refuse an incompatible retry without consuming the remaining attempt. Cover a folder change behind an unchanged alias and a capacity reduction on the same folder. A persistent identity needs to distinguish same-named folders at different paths. [Retry admission](../src/chat_harness/controller.py) · [Persisted model identity](../src/chat_harness/storage/store.py)

## P2 — A healthy replacement server bypasses the startup folder check

Initial preparation refuses a server started with a different MLX folder. Once the adapter is prepared, refresh asks only for health and rereads local files. After the fixture server switched its startup folder from A to B on the same endpoint, the next turn completed and requested A. The installed mlx-lm 0.32.2 can load the path named by a request, so this can replace the model another local client selected.

Revalidate the startup folder before admitting a turn after a server replacement. This version has no established process identity in its health response, so checking the model listing before dispatch is a straightforward option. Test a healthy restart with B and require zero chat dispatches. [Refresh and startup identity check](../src/chat_harness/providers/mlx_server.py)

## P2 — Verification accepts the wrong answering model or a missing fingerprint

Two probes that echoed a different folder produced an exact verification record when their token totals matched. After an earlier pass, two probes that omitted the fingerprint also produced an exact record. Each probe reads the adapter's last known fingerprint. A model mismatch adds a warning, and a later ordinary turn can still be labeled exact for the expected folder.

Collect the answering model and fingerprint per probe. Both probes must identify the expected folder and agree on the build before saving a pass. For ordinary turns, demote confidence on a conflicting identity. Add cases for missing, mismatched and changing identity independently of the reported token total. [Probe completion and stream identity](../src/chat_harness/providers/mlx_server.py)

## P2 — Replacing a tokenizer can leave its old verification valid

Folder identity combines aggregate byte size, newest modification time rounded to seconds, and the chat template hash. It does not fingerprint the tokenizer contents. I replaced a synthetic tokenizer with an equal-length file and left a weight shard as the newest member. The counter stayed loaded and the verification key stayed identical. The old counter returned **13, exact** for text the replacement tokenizer counted as **7**.

Fingerprint the small files that affect counting, including tokenizer configuration and special tokens. Use that identity for both reload and persisted verification lookup. Weight files only need their existing metadata for this change. Cover a process refresh and a fresh process encountering an old record. [Folder fingerprint and counting identity](../src/chat_harness/providers/mlx_server.py)

## P2 — A slower upload can replace the user's newer file

Two synthetic uploads to one conversation finished B then A. The UI first displayed B and then reverted to A. Independently, I delayed A's request body on the real ASGI route, uploaded B, and then let A finish. The next model request contained A. The page tracks the latest selection while waiting, but either completion can publish an attachment, and the API stores whichever extraction finishes last.

Order attachment operations for each conversation. A superseded upload must be unable to replace the pending file, resurrect it after removal or update the chip. Test the actual file in the model request when completion order reverses. [Upload result](../frontend/src/App.tsx) · [Attachment storage](../src/chat_harness/controller.py)

## P2 — Deletion can imply that an MLX prompt cache was cleared

After a synthetic MLX turn, deletion with only an MLX binding said there was nothing to erase. With an additional llama-server binding, successful erasure of its unrelated slot produced `server_cache_erased=true`. The MLX server received no erase request. The current MLX server retains a prompt cache and exposes no equivalent slot-clear endpoint.

Report the outcome per runtime and identify the MLX cache as uncleared. Make the aggregate result reflect that limitation when an MLX attempt was involved. A user-managed server should stay under the user's control. [Deletion result and cache handling](../src/chat_harness/controller.py) · [Recorded MLX capabilities](tickets/T47.md)

## P2 — Historical diagnostics can relabel MLX results as llama-server

Both stored attempt counters and verification records are labeled from the current binding configuration. Remove the binding and the API identifies its previously recorded MLX counters as llama-server counters. The existing tests explicitly assert this behavior. Reusing a binding name for another runtime also changes how its earlier history is presented.

Use recorded runtime provenance when displaying an attempt or verification. For older records whose origin cannot be established, use an unknown or runtime-neutral label. Test removing and repointing the binding after a turn. [Diagnostics and verification serialization](../src/chat_harness/api.py) · [Existing assertions](../tests/test_mlx_server.py)

## P2 — Missing cache telemetry is reported as zero during verification

With a valid reported input total and no cache breakdown on either probe, the stored results said 20 newly processed and 0 reused, then 32 newly processed and 0 reused. Only the totals were observed. Ordinary MLX attempts already preserve an absent cached count.

Retain an unknown cache breakdown, or report the verification as incomplete if the current record format requires it. The total is sufficient to compare the model input counts. Add a fixture that omits the cached field, distinct from one explicitly reporting zero. [Verification probe accounting](../src/chat_harness/providers/mlx_server.py)

## Verification and next step

The complete Python suite passed with loopback enabled for fixture servers (1,683 tests). The frontend suite passed (250 tests), as did TypeScript type checking. Additional scratch checks used temporary stores, in-process fixture transports, the installed Transformers tokenizer, and two component scenarios with deliberately reversed upload completion. No model inference was needed.

After the P1 fixes, I would rerun the existing live counting check with a long evidence-bearing turn on a 9B MLX folder. It exercises the interaction between attachment packing and admission. For the 27B, the existing ticket records GPU memory exhaustion at 5,624 input tokens on a fresh server and at 1,136 after earlier requests. Those observations do not establish a safe universal context limit. [Prior live observations](tickets/T47.md)
