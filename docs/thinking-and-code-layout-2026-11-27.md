# Thinking choices and split-code diagnosis — 2026-11-27

[T57](tickets/T57.md) implements the authorized Models controls and the diagnosed answer overflow. Broader model evaluations remain paused. No model generation was run against Angel's live bindings for this change; the running personal-store Inkling session was preserved.

## Controls

Open **Runtime → Models**. Every row starts with **Runtime default**. Choose another setting and click **Load**; an already loaded model offers **Reload** when the choice changes. The confirmation names the model and requested thinking setting. Returning to Runtime default and reloading restores the configured arguments. Choices apply to this load only and are recorded with the managed process, not in config or a per-model preference.

The installed standard and Nari executables advertise Off, On, Custom budget, Minimal, Low, Medium, High, Extra high and Max. Lamq advertises Off (`none`) and the native effort levels. MLX uses its existing Off/On template argument path. These options describe runtime capabilities; templates may ignore hints, and no model-specific quality or speed claim follows.

For llama-server, Off uses `--reasoning off --reasoning-budget 0`. On uses `--reasoning on --reasoning-budget -1`; Custom budget replaces `-1` with the entered positive integer. Explicit effort uses `--reasoning-effort <level>`, with reasoning on and no separate thinking cap. The harness's existing total output ceiling is unchanged. Unrelated flags, including the configured budget-exhaustion message, are preserved. Native effort hints are not converted into guessed token budgets.

Capability inspection is bounded and cached by the selected executable's file identity. A missing/unknown capability keeps Runtime default available. Unsupported, invalid or changed selections are refused before stopping the current model. Unknown llama.cpp environment or model-preset overrides also refuse explicit choices. The existing busy and ownership guards remain.

Every managed reload replaces the adapter and native counting caches. Explicit GGUF overrides use a separate verification identity derived from the actual launch arguments and reported template; baseline exact-count qualification is not inherited. Contradictions invalidate the matching verification only. Actual saved model identity remains unchanged. Continue still checks the launch arguments and requires a matching qualification. MLX sends the same template arguments to its counter and generation request; lamq's native counting follows its launched defaults and requires verification for the current child.

## The pond conversation

The requested personal conversation was inspected read-only, including the actual browser layout and static preview. No personal content was copied into test fixtures or changed in the store.

- The first answer finished with `length`, and the UI reported the 8,192-token output ceiling. Its HTML block was unfinished, with an unclosed Markdown fence and an open code comment at the seam.
- The request to continue created a new chat turn. Its answer finished with `stop` and put the remainder in a `js` block, including the closing HTML tags. These are two source fragments, not two independent runnable files.
- Before the CSS fix, the second answer's grid column was 1,084 pixels inside an 800-pixel turn. The thread's scroll width was 1,359 pixels against a 1,234-pixel visible width. The grid track's automatic minimum width allowed the code to expand the answer.
- The preview reported **Removed: 2 scripts**. Current preview intentionally sanitizes scripts and external assets and uses an empty iframe sandbox. Three.js needs JavaScript; this particular output also imports dependencies from a CDN. Completing the file alone therefore cannot make it run in the current static preview.

The layout fix gives the log and turn explicit shrinking grid tracks and bounds the assistant/code wrappers. Code retains its own horizontal scrollbar. A real Chrome check with the actual Answer renderer and synthetic unfinished HTML, a follow-up JS block, long prose and a wide table passed at thread widths **1,234 / 400 / 320 pixels**. In each case the thread's scroll width equaled its visible width, both code blocks scrolled locally, and tables remained bounded.

## Consolidation and preview: proposed next work

An explicit **Combine into file** action should let the user select source blocks in order, choose the final filename/language, review the joining seam and save one editable artifact. Preserve references to the source messages and revisions. Show duplicate overlap, incomplete fences/tags and syntax problems before preview. This pond needs the unfinished comment resolved at the join and Markdown/prose stripped; concatenating whole answers would be incorrect. A future continuation should append to that artifact's revision instead of producing disconnected downloads. Existing T51b Continue can consolidate qualified same-turn continuations, but it is off and the current Inkling launch is not qualified; it does not retroactively merge a separate follow-up turn.

Interactive Three.js preview needs a separate, explicitly script-capable sandbox with no access to app data or cookies, a stop/reset control and a defined dependency/network policy. Bundled local dependencies would allow offline examples; the current CDN imports would require internet. Keep the existing static preview and make its limitations prominent. Do not simply enable scripts in the current preview. Artifact consolidation, JavaScript execution and their required contracts/data policy are deferred to their own briefs.

## Reproduce the synthetic checks

- Backend: `UV_CACHE_DIR=/tmp/chat-harness-uv-cache uv run pytest -q -p no:cacheprovider -W error tests/test_thinking_models.py`.
- Frontend: from `frontend`, `npm test -- src/test/thinkingModels.test.tsx`.
- Real layout: from `frontend`, `npm exec vite -- --host 127.0.0.1 --port 5179 --strictPort`, then open `http://127.0.0.1:5179/src/test/layout.html`. The page reports measured bounds and an aggregate `passed` value; it uses no chat store or model.
- Optional, not run here: `T57_MODEL=/absolute/model/path uv run pytest -q -p no:cacheprovider -W error tests/test_thinking_models.py::test_controlled_load_count_and_chat_roundtrip --binding=<managed-binding>`. This requires idle runtime ports and uses a fresh synthetic store, starts/stops only its own children, verifies counts and sends one synthetic message per choice. It is not a broad quality evaluation.

Restart the app server and reload its page to use the rebuilt UI and new endpoint fields together. The implementation did not restart the user's current session.

## Validation result

Strict full Python suite: **2,106 passed**. The final targeted T57 suite: **27 passed**, including one additional context-notice regression added after full-suite collection. Frontend: **385 passed**. TypeScript/build and whitespace checks passed; the existing large-bundle warning remains. An initial full-run model-change notice regression was fixed and rechecked. No broader evaluation or live generation was run.
