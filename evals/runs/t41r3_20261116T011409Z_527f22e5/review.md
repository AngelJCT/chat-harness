# T41 follow-up candidate 2 — rejected early

The TwIL budget-stop initial answer correctly restates budget exclusion,
then invents a relevance-score filter as a possible reason for it. The
pass-over retry also adds an unsupported conclusion about the checked
passages containing no torque specification within the allowance. The
frozen criteria prohibit invented retrieval/filtering details, so this
candidate was stopped before spending more calls on a rejected prompt.

[Raw answers](twil/answers.log), [completed-case requests](twil/requests.jsonl),
[termination and copied-store audit](termination.json).

Three lifecycle cases completed with six answers, all reviewed. A seventh
attempt was dispatched and still in progress when the owned driver was
interrupted. It remains unfinalized in its original synthetic store; it
has not been relabeled successful, retried or erased. The driver stopped
its pytest child and its own llama-server. Qwen was not started. There is
no completed-run pytest result or normal end snapshot for this candidate.

The completion hook captures only completed pytest call phases, so its
generation-request total covers six completed attempts. The separate
termination audit records all seven unique attempt rows. SQLite was read
from copies with WAL files preserved; original database files were not
changed. Pytest's `current` symlinks are excluded from the store totals.

Source/config hashes were unchanged at termination. The next candidate
must retain separate retrieval/input status while limiting the explanation
to the recorded facts, instead of inviting an additional account of how
the lookup worked. This failed candidate remains preserved.
