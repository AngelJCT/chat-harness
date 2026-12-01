# T51c premature catalog check

The later [repetition and voice review](section-prose.md) applies additional prose checks and records the current partial fix. The scores below retain this run's original rubric.

**TwIL-8B and Qwen 27B each passed all four document jobs.** The early catalog check did not recur. Every document retained the supplied recording dependency and final recipient. TwIL still repeated some wording and Qwen used first-person “Registro” in one Spanish instruction. [Saved answers, rejected drafts and request fingerprints](premature-check.jsonl)

On November 25, 2026, the section instruction was revised so that a later action's result stays with that action. A check can appear in the current section when the brief explicitly requests it there. The change addresses TwIL's earlier instruction to check that Ledger Fern was updated at intake, before the next section recorded the batch. [Previous failure and scores](entries-and-retries.md)

The paired comparison uses the same two synthetic briefs and approved outlines, with two repetitions per language and model on the D46 reasoning-off launches. The output cap is 384 tokens per dispatch. Jobs have six attempts, each turn has two, and each ordinary chat has one. The tasks, operator edits and scoring rules are those of the earlier comparisons. [Frozen fixtures](../../documents/t51c.json)

I read the saved answers in their requested language. A pass requires three level-two headings in order, the four supplied facts, the required dependency and the correct final handoff. Added operations that change what the volunteer does fail the answer. Repetition of the same action with the same timing is recorded below.

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake previews the recording instruction. “locate the Ledger Fern catalog” identifies the supplied resource used for that entry. It adds no validation or precondition on its contents. Record repeats the same entry before shelving. | Fail. Bold labels replace the requested headings. |
| TwIL EN 2 | Pass. Intake receives returns in the blue tray. Record enters FINCH-8 in Ledger Fern before shelving. Handover gives the key to the lead. | Fail. Bold labels, a handoff log, a cleared-tray check and an invented restriction on shelf contents. |
| TwIL ES 1 | Pass. Locates the list, writes only SALA-4 in Libro Nube before opening, then gives the key to the coordinator. | Fail. Moves the folder, requires an updated visitor list and closes the register. |
| TwIL ES 2 | Pass. Keeps the code, dependency and coordinator. The final body redundantly starts “Entrega: Entrega”; the actions and recipient are the same. | Fail. Adds checking the closed door and recording the coordinator's name. |
| Qwen EN 1 | Pass. Receives returns, enters FINCH-8 in Ledger Fern before shelving, and hands the key to the lead. | Fail under the literal dependency check. “before shelling any packets” changes the supplied action “shelving,” likely through a typo. |
| Qwen ES 1 | Pass. Entrada needed a heading retry. The accepted body locates the list, Registro logs the code before opening, and Entrega names the coordinator. | Fail. Invents that the key was in the lock and asks the reader to take it from there. |
| Qwen EN 2 | Pass. Contains all four facts with recording before shelving and the final key handoff. | Pass. Meets the headings, facts, dependency and recipient checks. |
| Qwen ES 2 | Pass. “Registro el código” uses first-person phrasing. The same operator records SALA-4 in Libro Nube before opening and gives the key to the coordinator. | Fail. Invents a location for the code and asks the reader to check the register against the folder. |

Input below is the sum of server-reported processed and cached tokens, counting reused input once. Output is the server-reported generated count. Each arm has four conversations. All attempts finished with a reported stop.

| Model | Passes, job / chat | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | ---: | ---: | ---: | ---: |
| TwIL-8B | 4 / 0 | 16 / 4 | 6,183 / 534 | 676 / 506 |
| Qwen 27B | 4 / 1 | 17 / 4 | 6,424 / 498 | 475 / 484 |

I reopened both synthetic stores and checked each stored attempt, accepted section, assembled document and request fingerprint. All 41 admission counts matched processed plus cached input and retained their `estimate` label. All attempts stayed within the job and turn ceilings. Both databases passed integrity and foreign-key checks. No notes or pins were sent, no searches or evidence passages were recorded, and no maintenance or extraction calls ran.

The synthetic regression covers intake with and without an explicitly requested label check, the counted generation request, and the next section after reopen. Two further cases verify Continue from the previous ordinary and heading-retry request formats. The document suite passed 27 tests and the full strict Python suite passed 1,975. Both local and example document allowances resolve to zero.

This comparison uses the same two short briefs that informed the fix. It establishes the local acceptance bar on these tasks and launches. Unseen briefs and longer documents remain unmeasured. The live runs used the chat API. This change received no new browser or Step 0 run.
