# Everyday reliability pass — 2026-11-27

Angel paused repeated model quality evaluations and selected chat, model
switching and saved documents as the next focus. The remaining T55 prose
limitations do not block this work. No model or judge was called here.

## Fixed

- **A delayed model-status read could undo a completed load in the UI.**
  `ModelsPanel` invalidates status reads started before or during a load
  or stop. `App` also accepts only the latest binding/settings refresh,
  so an old startup response cannot replace the newly selected model.
- **Chat became available before the binding handoff finished.** Loads,
  stops and failed replacements now await the binding refresh before
  releasing the UI's busy state. No additional request is introduced.
- **Canceling a new document could still open it and begin an outline.**
  The form now ignores creation responses after Cancel or unmount. A job
  already created on the server may remain as an unstarted draft; this
  patch does not delete it or automatically dispatch its outline.
- **A pending PDF print could follow a replacement answer.** The print
  action is bound to the selected answer ID. If a retry replaces that
  answer before printing starts, the queued print is canceled. Printing
  the replacement requires another explicit action. Word and Markdown
  save semantics are unchanged.
- **Library status counted files from inactive folders.** Before the
  focus selection arrived, a small reporting fix was completed:
  `Library.counts()` now applies lookup's existing root-name and resolved-
  identity eligibility checks. Removing roots, switching same-named
  folders, retargeting a symlink or changing its alias no longer inflates
  the displayed counts. The index and lookup behavior are unchanged.

The reason for this batch is stale asynchronous UI results: completed
work could be displayed with older state, or a canceled action could
continue later. These fixes guard the relevant request/action identity
and preserve existing server-side lifecycle checks. No model instruction,
data policy, dependency, schema or default changed; a new prompt or
policy ticket was not needed. Schema remains v26.

## Verification

- Four new synthetic Python cases first reproduced the wrong library
  counts through `/api/settings`. They also check zero provider traffic
  and a byte-identical index after the read. Library suites: **48 passed**.
- Eight new frontend cases use synthetic responses, delayed promises and
  controlled timers. The stale-response, cancellation, print and busy-
  handoff cases failed before their fixes. Both pre-load and during-load
  refreshes, successful/failed replacement handoffs, cancellation and
  unmount are covered. Full frontend suite: **374 passed** in 31 files.
- TypeScript checking and production build passed; the committed web
  bundle was regenerated. The existing large-chunk warning remains.
- UI serving and source-digest checks: **9 passed**. Python checks used
  `-p no:cacheprovider -W error`. Changed files pass whitespace checks.
- React lifecycle review used the React best-practices skill: request
  ordering, effect cleanup, transient refs, explicit event actions and
  callback typing. No dependency or design-system change was needed.

Commands:

```sh
uv run pytest -q -p no:cacheprovider -W error tests/test_library.py tests/test_library_cue.py tests/test_ui_serving.py
cd frontend
npm test
npm run build
```

No new evaluation row IDs. The full Python suite was not rerun for this
batch; 57 relevant Python tests passed. Browser lifecycle regressions ran
in jsdom, not a real print dialog or live runtime switch. No personal
store/library was read. Model answer quality, live-model compatibility,
and physical PDF output were not requalified. Existing tests and prior
live results are retained; no new quality claim follows from this pass.

Tavily remains the provider. `fresh_pages="cached"`, `result_dates="off"`,
`evidence_fit="stop"`, document-job defaults and all other defaults remain
unchanged. Restart an already running app server to load the rebuilt
frontend, then reload its browser tab.
