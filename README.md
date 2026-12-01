# chat-harness

A chat harness for small local models. It aims to make a ~9B model reliable
through grounded web answers, scoped memory, and honest budgets. Start with
[AGENTS.md](AGENTS.md), [STATUS.md](STATUS.md), and
[docs/DECISIONS.md](docs/DECISIONS.md).

So far:
- one streaming chat caller over an OpenAI-shaped adapter (T0);
- conversations stored in SQLite so they survive a restart (T4);
- context admission that packs history within each binding's limits (T6);
- a llama-server extension that counts with the server's own tokenizer (T2n);
- a local web page and HTTP API on the same controller as the CLI, with a
  data policy for moving a conversation between local and hosted models (T5);
- explicit memory: notes you save, correct, and forget, found by full-text
  search and sent with later messages on local models (T9);
- web search: Off, Auto, or On per conversation, with dated passages from
  public pages and an honest "not from sources" mark when nothing usable
  was found (T7);
- stored evidence and checked citations: every source a turn used is kept,
  citations resolve to it, and numbers in cited sentences are checked
  against the cited passages (T8). The check ignores source names like
  `S4`, does not split sentences at "a.m." or "U.S.", and accepts numbers a
  negated sentence repeats from the question or the current time, and
  today's date written out (T8b, DECISIONS D14). An uncited Markdown heading,
  or an uncited label line ending with a colon ("Top 3 picks:"), is not
  flagged (D16);
- a factual evaluation of the bare model (E1) and of the harness with Web
  Auto and Web On (E2), with a judge, D8 flag labels, and a side-by-side
  comparison;
- background maintenance: a model fills a saved note's missing English text
  and aliases later, marked machine-derived and undoable, through a queue
  that loses no change and never undoes a correction (T10a);
- suggested notes: a model proposes notes from your own messages, and you
  accept, edit, or reject each one; nothing is saved until you accept it
  (T10b);
- a React interface over the same API, with source passages and per-turn
  diagnostics; every count shows how it was counted and whether it is exact
  (T11);
- feedback on answers: Correct saves your correction as a note or as an
  example, and Mark good saves an answer as an example; an example is sent
  with later requests that contain every word of its phrase (T12a);
- any local model: a llama-server binding can read which model is loaded
  instead of naming it, takes its context from the server, and labels counts
  exact only after Verify counting passes on that file (T13a);
- load a model you pick: `serve` lists the GGUF files in folders you name and
  starts llama-server with the one you choose, one at a time (T13b).

## Setup

```bash
uv sync
cp config.example.toml config.local.toml
```

Edit `config.local.toml`: set each `model_id` you will use and keep limits you
have not verified absent. Keys come only from the environment variable named
by `api_key_env`. For the default hosted bindings:

```bash
export OPENROUTER_API_KEY=...
```

For the `local` binding, start llama-server yourself first (DECISIONS D13;
baseline flags in [tools/phase0/README.md](tools/phase0/README.md)). The
example's `context_limit_tokens = 32768` is only true if you launch with
`--ctx-size 32768 --parallel 1`. Pass `--port 8080` (llama.cpp b11669
defaults to 9931), `--alias` set to the binding's `model_id`, and
`--slot-save-path` so `/reset-cache` works. For example, with Homebrew's
llama.cpp, create a slot directory, then start the server:

```bash
mkdir -p ~/.cache/chat-harness/slots
```

```bash
llama-server -m /path/to/model.gguf --alias qwen3.8-27b-abliterated-q3_k_m --host 127.0.0.1 --port 8080 --parallel 1 --ctx-size 32768 --cache-type-k f16 --cache-type-v f16 --cache-ram 0 --slot-save-path ~/.cache/chat-harness/slots --no-mmproj --no-webui
```

Chat also needs context limits on the binding: `model.context_limit_tokens`
(the capacity, with a source note), plus `execution.working_limit_tokens` and
`execution.safety_margin_tokens`; `execution.soft_limit_tokens` is optional.
The hosted bindings in the example already use the blueprint §10 limits
(working 16384, soft 12288, margin 512). Their capacity stays commented until
you pick a model and look up its context length, and chat refuses those
bindings until you set it.

The workspace's managed `config.local.toml` now uses `--ctx-size 24576`
with one slot (T14). Its working/soft limits remain 22528/18432, with the
full 8192 output reserve and 512 margin. This changes allocation on the next
managed model load; it does not restart an existing server. The 32768 launch
above remains the Phase 0 baseline. Always keep the server's per-slot capacity
at least as large as the intended working limit; reducing that limit would
also reduce the evidence/history available to answers.
Its launch flags also include `--reasoning-budget 4096` (2026-11-06): a
thinking model's thinking stops at 4096 tokens, leaving the rest of the 8192
output reserve for the answer. `--reasoning-budget-message` adds an
early-stop sentence before `</think>`, so the model writes its answer instead
of continuing to reason. The flags also set sampling to the Qwen3.5 model
card's thinking-mode values (`--temp 1.0 --top-k 20 --top-p 0.95 --min-p 0
--presence-penalty 1.5`, the last against repetition loops) for every model
the app loads, since the harness sends no sampling fields. All take effect on
the next managed load.

## Chat

```bash
uv run python -m chat_harness chat --binding small_hosted
```

Inside the chat:
- **Ctrl-C** stops the streaming answer. Partial text is shown but never kept
  as the answer.
- **`/retry`** starts a new attempt for the same turn. It counts against the
  binding's `max_attempts_per_turn`.
- **`/remember`, `/memory`, `/edit`, `/forget`, `/pin`, `/unpin`** manage
  saved notes (see [Memory](#memory)).
- **`/suggest`, `/candidates`, `/accept`, `/reject`, `/erase`** handle
  suggested notes (see [Suggested notes](#suggested-notes)).
- **`/web`** shows the web mode; **`/web off|auto|on`** sets it (see
  [Web search](#web-search)).
- **`/quit`** exits.

### Context

Before a message is sent, the harness counts the request and checks
`input + max_output_tokens + safety margin <= working limit`. On this path
the count is an estimate (`utf8_bytes`), and it is always labeled as one.
Older exchanges are left out first, whole, and the summary line says how many.
History is packed to the soft limit when one is set. A message that cannot
fit even with no history is refused, not truncated, and nothing is stored or
sent. Each turn keeps the limits it was admitted with, so a `/retry` after a
config change still uses the original ones.

### llama-server

A binding with a `[bindings.<name>.llama_server]` section (the example's
`local` has one) also uses llama-server's native endpoints:
- **At start,** chat reads `/props`. It refuses to start if the server is
  unreachable, or if its slot context is smaller than the configured capacity.
  It shows the build, slots, and slot context.
- **Counting** goes through `/apply-template` and `/tokenize`. The count is
  labeled `estimate` until you qualify it. If native counting is unavailable,
  the session falls back to `utf8_bytes` and says so.
  Identified models reuse up to 256 tokenization counts keyed by the runtime
  and the full rendered prompt. Only digests and integer lengths are cached;
  every request still uses the server's current template rendering. Preparing
  or changing the runtime, a native counting failure, a contradicted count,
  and Reset cache invalidate these entries. Verification queries the tokenizer
  afresh. Unknown identities use the uncached path. A cached length receives
  the current exact/estimate label; it never becomes exact merely by reuse.
- **Each answer** shows the server's prompt tokens: newly processed plus reused
  from cache. A count the server contradicts is flagged in a warning line.
- **`/reset-cache`** erases the slot cache. It does not clear a RAM prompt
  cache (`--cache-ram`). llama-server refuses slot actions unless it was
  started with `--slot-save-path`.

The count depends on the model's chat template, which a GGUF file carries
inside it, so a different model file needs its own qualification. To qualify
exact counting on your build and model:

```bash
uv run pytest tests/test_llama_compat.py --binding=local
```

If it passes, record the result in measurements/, then set
`input_counting = "exact"` and `input_counting_source` to that file.

#### Any local model: `detect = true` (T13a)

Instead of naming one model, a llama-server binding can read what is loaded:
set `detect = true` under `[bindings.<name>.model]`, and leave out
`model_id`, `context_limit_tokens`, and `input_counting = "exact"`.
- **Before every turn** and every maintenance call, the harness reads
  `/props`: the model file, the build, and the chat template's SHA-256. The
  capacity is the slot context, labeled as read from the server, with the
  time.
- **Limits:** the binding's working and soft limits are cut to that capacity
  when it is smaller, and never raised. The output reserve, margin, and
  shares stay as configured. A model whose context cannot hold the reserve
  and margin with room for input is refused, with the reason.
- **A swap** (llama-server restarted with another file) is noticed before
  the next dispatch. The next answer starts with a line like `llama-server
  now serves B.gguf (was A.gguf)`, kept with the turn and shown in its
  diagnostics. Turns name the model by its `--alias`, or by its file name
  when llama-server was started without one. A retry runs on whatever is
  loaded, unless the turn's frozen working limit no longer fits. A
  maintenance job that sees a swap stops with nothing applied; the next pass
  runs on the new model.
- **Counts are estimates** until you run Verify counting on the loaded model.
  It sends T2n's two fixed synthetic requests (under the binding's own output
  cap and deadline) and compares the server's own count with what it
  reports processing. A pass labels counts on that file, build, and template
  exact; a mismatch keeps them estimate. A later contradiction during use
  marks the record, so the model needs verifying again. Records stay in the
  conversation database; they are not Phase 0A measurements.

```bash
uv run python -m chat_harness verify-counting --binding local
```

In the page: **Verify counting** next to the picker. API:
`POST /api/bindings/{name}/verify-counting`. It holds the local generation
pool, so it is refused while an answer or a maintenance call runs.
Evaluation runs (E1, E2) refuse a detecting binding: a run must name its
model.

#### Load a model you pick: `[local_models]` (T13b)

With a `[local_models]` section (commented out in `config.example.toml`),
`serve` starts and stops llama-server itself. The section names the
detecting binding, the folders to scan, the `llama-server` executable, the
launch flags (without `-m` or `--alias`), and two deadlines. The binding's
two `base_url` values must use the flags' `--host` and `--port`, and the
host must be a loopback address.
- **The Models panel** lists every `.gguf` file under the folders, with its
  size in bytes. A split model is listed once, by its first part, and vision
  projectors (`mmproj`) are left out. A link that points outside the
  folders is not listed.
- **Load** asks first, naming the model it unloads. It stops the server the
  app started, starts `llama-server -m <file> <flags>` (no shell), and waits
  until `/props` reports the file, within `startup_deadline_s`. The result
  shows only then; the picker and the next answer follow, as with any swap.
- **Thinking** starts at **Runtime default**, preserving configured flags and
  template arguments. Choose a supported setting, then **Load** or **Reload**;
  it applies to this load only and does not write a model preference or config.
  Standard/Nari llama-server offers Off, On, Custom budget and advertised native
  effort levels; MLX offers Off/On; lamq offers Off and its advertised efforts.
  On and explicit GGUF effort remove the separate thinking cap; the overall
  output limit still applies. Custom budget sets a positive thinking token cap.
  Effort levels are template hints, not measured or guaranteed reasoning quality.
  An explicit GGUF override needs its own **Verify counting** qualification;
  returning to Runtime default restores the baseline qualification. MLX counts
  use the same template arguments as generation; lamq qualifies each managed load.
  [Implementation and split-code/preview limits](docs/thinking-and-code-layout-2026-11-27.md).
- **Refused:** while an answer, a maintenance call, Verify counting, or
  another load runs; while a llama-server the app did not start answers on
  the port (stop it yourself first); for a file not in the list.
- **A failed start** (it exits, or the deadline passes) shows its exit
  status and the last lines of its log, and the binding is not ready. A
  server that exits later is reported the same way. Nothing restarts it;
  Load again.
- **Stopping `serve`** stops the server it started: SIGTERM, then SIGKILL
  after `stop_deadline_s`. The process is recorded in `llama-server.json`
  next to the database. If `serve` ended without stopping it, the next
  `serve` shows that server with **Stop**, and loads nothing until it is
  stopped.
- **Its log** is `llama-server.log` next to the database (readable only by
  you), rewritten at each load.

API: `GET /api/local-models`, `POST /api/local-models/load` with
`{"path": ...}` as the list gives it, and `POST /api/local-models/stop` for a
server left by an earlier run. Only `serve` loads models; `chat` uses
whatever llama-server serves. Starting llama-server yourself still works:
leave out `[local_models]`, or leave it in and load nothing.

For NariQ GGUFs, optionally set `local_models.nari_executable` to a separately
installed [Nari llama.cpp server](https://github.com/nari-labs/nari-llama.cpp/tree/nariq/b12431).
The app selects it from the file's Trellis metadata, including renamed files.
Ordinary GGUFs keep using `executable`. Both share the existing launch arguments,
binding and port; only one runs at a time. Models labels Nari selections and
confirms switches in either direction. Missing or known-incompatible executables
are refused before stopping the current model. Unavailable capability inspection
stays unknown, and a successful load does not qualify token counting or Continue.
Nari's Metal backend is experimental; see [T56](docs/tickets/T56.md) for scope.

### MLX models (T47, D53)

A binding with a `[bindings.<name>.mlx]` section reaches an installed MLX
model through `mlx_lm.server`. To load models from the page, configure the
binding and the optional `[mlx_models]` launcher shown in `config.example.toml`.
Point `folders` at your installed models and `executable` at your
`mlx_lm.server`. Use a dedicated loopback port matching the binding.

Restart `serve`, open **Runtime → Models**, and click **Load** beside a folder
labeled **MLX**. The confirmation names the model being unloaded. The app
starts the selected folder offline, waits for both health and model identity,
then selects the ready binding in chat. To switch back, load a GGUF in the
same panel. The current conversation stays open. The MLX child writes
`mlx-server.log` next to the database and stops when `serve` exits.
Reopen **Runtime → Models** after a download to rescan the configured folders.
For **Inkling LookAtMyQuant**, enable the example's `[bindings.inkling]` and
`[lamq_models]` sections and point the executable at your local `lamq`.
The workspace configuration uses port 8082 and a 4,096-token context. Choose
**Load** next to the **LookAtMyQuant** entry to switch in the same conversation.
The app scans the local pack, starts `lamq serve` offline, and checks the folder
ID and enforced context at startup and before chat. Admission counts the rendered
prompt with lamq’s native tokenizer. Select **Verify counting** after loading the
pack to qualify exact counts for that running instance. A reload requires a new
check. Servers without the tokenizer endpoints use a labeled UTF-8 byte estimate.
Attempt details show the server's reported input, output and cached tokens. The runtime writes `lamq-server.log` next
to the database.

For a new Mac, the tested standalone tool can be installed with
`uv tool install --python 3.13 git+https://github.com/ShinMegamiBoson/lookatmyquant.git@10929fcf768df01f4ce93b420bae7461b2bc3d24`.
[Publisher's runtime guide](https://github.com/ShinMegamiBoson/lookatmyquant#install-and-use-the-apple-silicon-runtime)

If you started a model server yourself on a managed port, stop it before
using **Load**. You can also use the binding in attach-only mode by starting
the configured folder yourself:

    HF_HUB_OFFLINE=1 mlx_lm.server --model <folder> --host 127.0.0.1 --port 8081

- **Refused, with the reason:** a folder without `config.json`,
  `tokenizer.json` or a chat template; a server that does not answer; a
  server that was started with another folder. The server is checked again
  before every turn, so a stopped server costs no attempt.
- **Memory is yours to watch.** The server enforces no limit. On the
  24 GB Mac the 27B folder ran out of GPU memory at 5,624 input tokens
  on a fresh server, and at 1,136 after ten short requests (two
  readings, default flags). Generation then stops for good while the
  process stays: `/health` answers 503 and the next message is refused,
  saying to stop the server and start it again. For a large folder set
  `working_limit_tokens` well below the example's; the server's
  `--prompt-cache-bytes` and `--kv-bits` flags were not tried.
- **The model** is identified by its local folder. Loading another folder
  changes the running binding and its tokenizer for this session.
- **Capacity** is `context_limit_tokens` from config. The server reports
  none and enforces none.
- **Counts** (T47b) come from the folder's own `tokenizer.json` and chat
  template, rendered with the binding's template arguments
  (`mlx_folder_tokenizer`). They are labeled `estimate` until **Verify
  counting** passes. A pass applies to that folder, its tokenizer and
  counting configuration, its template and arguments, and the observed
  server version. Replacing a counting file invalidates the pass when
  its contents change. A conflicting answer identity or input count
  demotes confidence in later counts.
  - **Verify counting** (the page's button, or `verify-counting
    --binding <name>`) sends the two fixed probes and compares each own
    count with the input the server reports. Each probe must identify
    the expected folder and the same build, and report both total and
    reused input tokens. A missing breakdown leaves the check incomplete.
  - In a new process the first turn's count is labeled `estimate`: the
    server's version is known only after its first answer.
  - If the folder's files cannot count, the session falls back to
    `utf8_bytes` and says why.
  - Each answer stores the input, output and reused tokens the server
    reports.
- **Thinking** is on unless the binding asks it off:
  `chat_template_args = { enable_thinking = false }` is sent with every
  request and used for counting. Some templates add their own
  instruction while thinking is on. Set template arguments on the
  binding, not with the server's `--chat-template-args` flag: the
  harness cannot see that flag. With the flag set and no arguments on
  the binding, Verify counting reported a mismatch (26 against 28).
- **Retry** checks the resolved folder recorded at admission and whether
  the configured capacity still supports the turn's frozen working limit.
  An incompatible retry leaves the remaining attempt available.
- Each turn also records the chat template's hash and the server version
  once an answer has reported it. The next answer shows a notice if the
  folder, version, or responding model changed.
- **Deletion** reports any MLX prompt cache used by the conversation as
  uncleared. The server has no cache-erasure endpoint.
- MLX evaluation rows and `/reset-cache` remain outside T47.

Seen on mlx-lm 0.32.2 with three folders:
`measurements/2026-11-22-mlx-probe-*.json`, written by `tools/mlx_probe.py`.
Verify counting passed on all three on 2026-11-22
(`docs/tickets/T47.md`, "T47b live check"); a pass is stored per store,
so run it once in yours. After upgrading a pre-v24 store, verify each
MLX binding again. Older passes lack the tokenizer fingerprint.

### Conversations

Conversations are personal data, so the database lives outside the repository:
`$XDG_DATA_HOME/chat-harness/chat.db`, or `~/.local/share/chat-harness/chat.db`
when `XDG_DATA_HOME` is unset. Use `--db <path>` to choose another file. The
database files are readable only by you (0600).

**Upgrades are copied first.** When a new version of the harness opens an
older store, it first copies the whole store next to it, as
`chat.db.backup-v<old schema>-<UTC time>.db` (0600), and only then upgrades
it. If the copy cannot be made, the store is not upgraded and the command
stops. `chat`, `serve` and the other commands print the copy's path. The copy
is kept until you delete it: deleting a conversation later does not reach it,
and neither does a migration that clears old text.

```bash
uv run python -m chat_harness conversations
uv run python -m chat_harness chat --binding small_hosted --resume last
```

`--resume` takes a conversation ID or `last`. Only answered turns go back to
the model; failed, cancelled, and partial attempts are kept as metadata (the
partial text itself is not stored). A resumed `/retry` continues the last
turn's attempt count. If a session ended mid-answer (a crash or `kill -9`), its
attempt is marked abandoned the next time the store opens. It still counts
against the turn's attempts, and on resume the chat tells you whether `/retry`
can run the turn again.

**Archive and delete** (T16, DECISIONS D27), in the web page's sidebar: each
row's **⋯** menu, or **Select** for several at once.
- **Archive** hides a conversation from the list; **Archived** shows those, and
  **Unarchive** brings one back. An archived conversation still opens and
  answers.
- **Delete** is permanent. It clears every piece of text the conversation
  produced: title, system prompt, messages and answers, error messages,
  notices, search queries and reasons, check details, and the text of web
  pages no other conversation used. The rows stay, with their counts, times
  and statuses, so the store's history and attempt accounting are unchanged.
  Pending suggested notes are withdrawn and rejected ones erased. Then the
  database file is checkpointed and the local llama-server slot cache erased,
  so the text is not left in the WAL or the server's cache.
- Notes and examples learned from it stay unless you tick **Forget them too**;
  each example keeps a copy of one answer. The confirmation shows the real
  counts, and names a hosted model that received a turn: copies outside the
  app (backups, exports, a hosted provider) are not affected.
- Delete is refused (409) while any answer is generating or a suggestions or
  maintenance job runs; try again when it ends. A deleted conversation
  answers 410 on every route and is never listed.

### Data policy: local and hosted

A binding is **local** when its URLs use a literal loopback host
(`127.0.0.1`, `localhost`, `::1`). Every other binding is **external**,
including a llama-server elsewhere on your network. A local turn is always
allowed. An external turn sends the conversation's history to that host, so:
- **New conversation:** its first turn on a hosted binding grants that host
  for the conversation.
- **Switching to a hosted binding:** sending a conversation with earlier
  turns to a host it has no grant for asks first. The CLI asks y/N on
  `--resume`, and the web page asks before sending. The grant is stored with
  the conversation.
- **Revoking:** a revoked host is refused again, retries included.

Each turn records where it went (`local` or the host).

### Memory

A note is text you ask the harness to remember. It is saved exactly as you
typed it, with no model call. It is found again by full-text search when a
later message shares a word with it, and is then sent after that message in
a marked "Saved notes" block, with its id.

```text
/remember The dog's health certificate expires in March
/memory
/edit mem_1a2b3c4d The dog's health certificate expires in April
/forget mem_1a2b3c4d
/pin mem_1a2b3c4d
/unpin mem_1a2b3c4d
/memory off
```

- **Scope:** a note belongs to General, or to one project. A conversation
  started with `--project home` finds General notes and `home` notes; its
  `/remember` saves to `home`.
- **Remember across chats:** each conversation has this switch, on by
  default. `--no-memory` starts a conversation with it off, and
  `/memory on|off` changes it. With it off, the conversation finds no notes
  and cannot save any, but its own history is still kept.
- **Corrections** keep the note's id and add a revision. An edit from a
  revision that is no longer current is refused. Changing the text clears
  the note's English text and aliases, unless the same edit gives new ones.
- **Spanish and English:** search only matches words that are there. A
  Spanish message finds an English note only through its aliases or English
  text. You can supply them (the web page has fields for them), or
  maintenance can fill them later (below).
- **Forgetting** removes the note's text from the note, every revision, and
  the search index. Freed space in the database files is overwritten. It
  also erases the slots of your local llama-server bindings. Messages you
  typed in conversations are not changed. Copies outside the database, such
  as backups, are out of reach.
- **Hosted models never get your notes.** Their turns say the memory stayed
  on this machine. The exception is a database created with `--synthetic`:
  it is marked as holding fixtures only, and its notes may go to hosted
  bindings for testing. Only a new, empty database can be marked, and the
  mark is permanent.
- **Allowance:** each binding's `execution.memory_limit_tokens` caps how many
  tokens the notes may add. Without it, that binding gets no notes. Notes go
  in best match first, and the first one that does not fit ends the list.
  Each answer's summary line names the notes it sent (id and revision), or
  why it sent none.
- **Pinned notes (T44, D47):** a note you pin is sent with every turn of
  every conversation in its scope, whatever the message says. Use it for a
  standing instruction, such as the language to answer in.
  - Only you pin: `/pin <id>` and `/unpin <id>`, or the Pin button on a
    note in the page's Memory panel. Nothing else pins a note.
  - Any saved note can be pinned except an example.
  - Each scope has a limit: 1,000 characters of pinned text for General and
    1,000 for each project. `/memory` and the Memory panel show used and
    limit. A pin, or an edit of a pinned note, that would pass the limit is
    refused with the numbers.
  - Pinned notes go in their own block after the message, before the saved
    notes. They take no room from the notes' or the sources' allowance. A
    message that cannot fit with its pins is refused, and the refusal says
    what the pins add.
  - The same rules as notes decide whether they are sent: not with Remember
    across chats off, not to a hosted binding (unless the database is
    `--synthetic`), and not to a binding without
    `execution.memory_limit_tokens`. The summary line says which.
  - Forgetting a pinned note unpins it. A pin never goes into a search
    query.
  - Measured once per row model with web off (2026-11-19): each followed
    a pin in 16 of 16 answers. Beside web results, once per row model
    (`evaluation pins --replay`, below): a language pin was followed in
    29 of 30 answers on each; a two-sentence pin in 19 of 30 on the 8B
    and 30 of 30 on the 27B, by the sentence rule of 2026-11-20 and read
    by eye (the stored reports, under the rule before, say 18 and 26).
    Whether those answers are still right is not measured.

### Feedback: Correct and Mark good

Each stored answer can be corrected or marked good, in a conversation with
Remember across chats on. Each action saves one memory item at once, at
revision 1, with no review step.

```text
/correct note The greenhouse faces east
/correct example Water, rain jacket, snacks, map.
/good packing list
/applies mem_1a2b3c4d packing list
```

- **Correct** acts on the last stored answer. You choose each time:
  - **note:** a fact, saved like `/remember` (on the page you pick its kind);
  - **example:** how you want requests like this one answered. It keeps
    the request, your text as the answer, and a phrase.
- **Mark good** saves the stored answer, unchanged, as an example. It is
  refused for an answer with D8 flags (unsupported, uncited, or an unknown
  citation): correct that answer instead. An answer can be marked good once.
- **The phrase** decides when an example is sent. It defaults to the
  request. An example is a candidate only when every content word of its
  phrase is in the new message, compared without case or accents. `/good`
  takes the phrase directly; `/applies` changes it later. On the page, the
  Correct and Mark good forms show the request and phrase to edit. No model
  call decides this, so a phrase matches in its own language only.
- **Sending:** examples follow the notes in their own "Saved examples"
  block, at most two per turn. More phrase words rank first, then the most
  recently changed. The binding's `execution.exemplar_limit_tokens` caps
  what examples add, inside `memory_limit_tokens`. Without it, the binding
  sends no examples. Each answer's summary line names the examples it sent,
  or why it sent none.
- **Memory off refuses both** actions; the page does not offer them.
- **Editing and forgetting** work as for notes. An approved answer's text
  cannot be changed; correct the answer instead. Forgetting an example
  removes its request, answer, and phrase. Examples are never in the
  search index.
- **What is stored about the feedback:** ids only (the answer, turn,
  attempt, conversation, binding, model, and memory item), never text. The
  text lives only in the memory item, so forgetting it reaches every copy.
- **Hosted bindings** get examples only from a `--synthetic` database, as
  with notes.
- Maintenance does not read or fill examples.

### Maintenance

With a `[maintenance]` section in the config (see `config.example.toml`),
`serve` runs a background worker. For each saved note that has no aliases,
or no English text while it is not in English, it asks the maintenance
binding for them in one call per note. The note goes alone, with no
conversation history.

```bash
uv run python -m chat_harness maintain            # one pass, then the backlog
uv run python -m chat_harness maintain --status   # the backlog only
uv run python -m chat_harness maintain --pause    # or --resume
```

- **Your text stays yours.** Maintenance only fills fields that are empty.
  What it fills is marked: "English (machine translation)" and "Aliases
  (machine-made)" in `/memory` and on the page. Saved-notes blocks label its
  English as a machine translation.
- **Undo:** `/undo <id>`, or Undo maintenance on the page, restores the
  revision before the job's. A later edit of the note may be filled again.
- **Corrections and forgetting win.** A job applies nothing to a note that
  changed or was forgotten after it read it. Forgetting a note stops its
  call in this process and waits for it to end before erasing the slots.
- **Nothing is lost.** Every change you make to a note is numbered. Each
  General or project scope remembers the last change it has finished. A job
  that fails, is paused, or is cut off by a crash or a restart moves
  nothing, and the next job takes the same changes.
- **Bounded:** each call has the configured input and output caps and
  deadline. Each note gets `max_attempts_per_note` dispatches at most,
  retries of invalid replies included, and an invalid reply after the last
  one is recorded. After a failed call, the worker leaves that scope alone
  until the scope changes again or you press Run now.
- **Answers come first.** With a local maintenance binding, an answer that
  arrives during a maintenance call waits for that call only. Maintenance
  starts no call while an answer holds the local pool or waits for it.
- **Pause** is stored and survives a restart. Pausing lets the current call
  finish and cancels the rest of that job. Run now and `maintain` run one
  pass even while paused.
- **Hosted bindings** get notes only from a `--synthetic` database, as with
  memory.
- Jobs store each note's outcome and each attempt's counts, never the note
  text, the reply, or a provider's error message.

### Suggested notes

With `[maintenance.extraction]` in the config as well, the same worker
reads your messages and suggests notes from them. Nothing becomes a note
until you accept it.

```text
/suggest
/candidates
/accept cnd_1a2b3c4d Keep answers short
/reject cnd_5e6f7a8b
/erase cnd_5e6f7a8b
```

- **What is read:** only your own messages, one at a time, with nothing
  else: no answer, no history, no memory. A message is queued when it
  matches a cue phrase in English or Spanish ("remember", "from now on",
  "I prefer", "my … is", "actually", "we decided", "recuerda", "prefiero",
  and so on), or when you press Suggest notes (`/suggest`) for the
  conversation. Each message is read at most once.
- **Memory off means not read.** A message written while Remember across
  chats was off is never read, nor is one whose conversation has it off
  now. Switching it off withdraws that conversation's pending suggestions
  and stops its extraction call. Switching it back on queues nothing again.
- **Accept** saves the suggestion, or your edit of its text, kind, or
  project, as your note, exactly as `/remember` would. Maintenance then
  fills its English text and aliases as for any note.
- **Reject** keeps the text so the same text is not suggested again in that
  scope. **Erase** removes a rejected suggestion's text; the same text may
  then be suggested again from a new message.
- **Checks:** a suggestion with a number that is not in your message is
  dropped. So is one that matches a saved note or a pending suggestion
  exactly. Each message gives at most `max_candidates_per_message`
  suggestions; the rest are counted and dropped.
- **Forgetting** a note that came from a suggestion leaves only ids behind,
  and its message is not read again.
- **Bounds, Pause, Run now, and the data policy** are those of
  maintenance above, per message. The worker takes whichever job, note
  text or suggestions, has waited longest.
- Jobs store each message's outcome and counts, never the message or the
  reply.

### Web search

Search needs the `[web]` section (in `config.example.toml`) and a Tavily key
in the environment variable it names:

```bash
export TAVILY_API_KEY=...
```

The harness reads only the environment, not `.env` files. A key kept in a
`.env` file at the repo root (gitignored) can be loaded into the shell
first:

```bash
set -a; . ./.env; set +a
```

Without the key, nothing is searched, and each turn that would have been
says so. Each conversation has a web mode. New conversations start in **Auto**;
`--web off|auto|on` picks another for a new conversation, and `/web` changes
it later. Conversations stored before search existed start **Off**.
- **Off:** nothing is searched or fetched.
- **Auto:** factual-looking messages are searched: names, numbers, prices,
  dates, versions, who/when/where/how-many questions, recency words, and
  explicit requests ("search", "busca"), in English and Spanish. Rewriting
  or translating text you supply, creative writing, arithmetic, and
  questions about the conversation are not. A follow-up whose subject is
  only a pronoun ("when was it released?") is not searched either; name the
  subject, or use On.
- **On:** every message is searched as written.

URLs in a message are fetched in Auto and On. The query is your message
without its URLs: saved notes and history never go to the search provider.

In-process web caches use LRU eviction with `[web]` retention limits:
`page_cache_max_entries = 128`, `page_cache_max_bytes = 33554432` (32 MiB),
`search_cache_max_entries = 128`, and `search_cache_max_bytes = 4194304`
(4 MiB). These defaults also apply to older configs. Bytes count retained
page data and UTF-8 metadata/search text, not total Python/process memory;
the entry limits additionally bound object overhead. Set either limit to
zero to disable that cache. Results too large to retain still serve the
current turn in full, within the existing fetch limit.

Expired search results are removed. Retained pages still use their validators
and can provide a labeled stale copy after a failed recheck. Evicted pages
must be fetched again and cannot supply that in-memory fallback. A refetch
may return updated content or fail; stored turn snapshots and retries keep
their original evidence, regardless of cache eviction. Recency queries still
bypass search-cache reuse. No cache limit changes passage ranking, prompt
formatting, or per-turn evidence allowances.

What happens on a searched turn:
- **Queries** go to the search provider; **pages** are fetched from their own
  hosts, at most four per turn.
- **Public pages only:** a page whose host resolves to your machine, your
  network, or another non-public address is refused before connecting,
  redirects included.
- **Passages** are chosen by shared words, from several sources, and sent
  after your message with ids (`[S1]`), URLs, fetch times (UTC), and any
  publication date the page states. A page that could not be read
  contributes only the search provider's snippet, labeled as one.
- **Not from sources:** when the search failed, found nothing, or nothing fit
  the binding's `execution.evidence_limit_tokens`, the model is told so and
  the answer is marked "not from sources". A binding without that allowance
  is never searched.
- **Coverage trigger (D9 trigger 2, DECISIONS D29):** when passages did fit
  but a key term of your message — a quoted phrase, a name, a number — is in
  none of them, the controller acts before the model answers. With
  `coverage_trigger = "no_passages"` (the default) the passages are withheld
  and the model is told "none of the 12 passages read mentions 'Verlanda'";
  the answer is marked "not from sources". With `"boundary"` the passages
  stay and the instruction opens with that sentence; the answer is not so
  marked, since the sources were sent. `"off"` sends the passages as fitted.
  Since 2026-11-17 the rule is r5 (D44): a name of several words counts as
  mentioned by a passage that holds the whole name or all of its words; a
  sentence's first word is not taken as part of a name; and an acronym
  matches with or without its dots ("US", "U.S."). A retry resends what
  its turn was sent and decides nothing again.
  `evaluation rule-table` counts r1 and r5 side by side over the stored
  runs, with no model call.
  The rule is lexical and fixed; the setting chooses the form. The Turn tab
  names a fired trigger above the coverage lines. Nothing claims yet that it
  improves answers: that is the Stage B run in `docs/local-runs-checklist.md`
  step 12.

Each turn's summary line says whether it searched and why, and lists the
sources it sent, once per source, with the ids of its passages.

**Stored evidence:**
- Every page a searched turn read is kept in the conversation database,
  with every passage the extractor cut from it, plus any search snippet the
  turn used. Raw HTML is not stored.
- An unchanged page is stored once, and a changed page is stored again as a
  new copy.
- `/retry` resends the passages the turn was admitted with, under the same
  ids and with no new search, even after a restart.
- In later turns' history, an earlier answer's `[S1]` becomes `[t3:S1]`
  (turn 3's source 1), followed by a short note: the source's title, URL,
  and fetch time, under "Sources cited above: id, title and link only.
  Their passages are not in this request." (T18; it used to say "retrieve
  before relying on it", which the model cannot do). The model is not shown
  that passage again, so a citation to it is not evidence for a new answer.
- **No-lookup note (T18, DECISIONS D28).** When a turn has no web lookup
  (Web Off, or Auto did not search) and an earlier answer in the
  conversation cited a stored source, the message carries a fixed note
  after it and before any memory: no lookup ran, earlier sources are only
  ids, titles and links, and the model should not write a source id, link
  or fetch date the conversation does not show. It is counted like the rest
  of the message; a message that cannot fit it is refused. It carries no
  user data and goes to whichever binding answers. Whether each attempt
  sent it is in the Turn tab. Nothing shows yet that it reduces invented
  sources; that needs a measured run on your local models.

**Number check (DECISIONS D8).** After an answer that used sources, with no
extra model call:
- every number in a cited sentence must appear in the passages that
  sentence cites (title, stated dates, or text);
- a sentence that fails is marked **unsupported**, and a sentence with a
  number and no citation is marked **uncited**;
- a citation to an id that was not sent is shown as **unknown**;
- a range such as `[S2–S5]` or `[any of S2–S12]` names every id from the
  first to the last (rules 5, T19); its unknown ids make one mark on the
  range, and the page links the range to its first id.

**Key-term coverage (T19).** Every turn that did web work records which of
the message's key terms — quoted phrases, names, numbers — the passages
that fit contain, counted over what the model would see. The Turn tab
shows one line per term, fewest hits first ("'Verlanda' in 0 of 12
passages"), and the CLI prints the same. When the coverage trigger fired
(above), the record says which form the attachment took and why.
`evaluation coverage-report` tabulates coverage over a run (below).

**Link check (T18, rules 4).** The harness checks bare URLs and Markdown
links in default chat, including answers with no passages or citations.
It compares each link with the whole request, including the system
prompt, history with its source notes, the current message, sources and
memory. The scheme and host may differ in case, and trailing punctuation
is ignored. The rest must match exactly. An **unsent link** mark means
the URL was absent from the request. Even a real URL the model knows
from training gets marked if it was absent.

Numbers match across English and Spanish separators (1,009 and 1.009).
Passing means no mismatched numbers or links, not that the answer is
verified. Each answer's counts are recorded. The CLI prints them with each
flagged sentence; the page marks the flagged sentences and links (a marked
Markdown link still opens), and under the answer shows "check: N flagged"
or "check: nothing flagged (numbers and links only)". A check stored
before T18 did not look at links: it says "(numbers only)", and a recheck
(`evaluation recheck`) does not run the link rule either, since the full
request is not stored.

## Web page and API

```bash
uv run python -m chat_harness serve
```

This opens nothing by itself; browse to <http://127.0.0.1:8765/>. Use
`--port` to choose another port, and `--config` and `--db` as with `chat`.
`serve` needs no Node: the interface is built ahead of time and ships with
the package.
`serve` reads the page when it starts, so the page it serves is always the
one built with the code it runs. After a pull or a `pnpm build`, restart
`serve` to get the new page.

`/` is the interface (T11). It does everything listed below, and also:
- a **Turn** tab for the turn in focus (T17): its sources with the passage
  text each one supplied, the memory it sent, the number check and its
  flags, and its diagnostics: each attempt's outcome, wall time between its
  stored start and finish, admitted and reported counts, llama-server's own
  counters, whether it sent the no-lookup note ("not recorded" before
  T18), next to the limits frozen for the turn and the binding's limits
  now. Time to first token is not recorded;
- **Correct** and **Mark good** under each stored answer, and examples in
  the Memory panel (with a kind filter and a link to the answer each came
  from). API: `POST /api/feedback`, and `GET /api/memory?kind=exemplar`;
- **Pin** and **Unpin** on each note in the Memory panel, with each
  scope's pinned characters against its limit, and a "Pinned" section in
  the turn panel naming the pinned notes a turn sent, or why none went
  (T44). API: `POST /api/memory/{id}/pin`, `POST /api/memory/{id}/unpin`,
  `GET /api/memory/pins`;
- for a detecting llama-server binding (T13a), the picker reads
  `local · <model file>`, the top bar shows the capacity and when it was read,
  the limits (and what they were cut from), and how counts are labeled, with
  **Verify counting**. Diagnostics name the model each attempt ran on;
- a **Models** panel, with `[local_models]` (T13b): the GGUF files you can
  load, which one llama-server serves and who started it, and Load. While a
  detecting binding has no model read, **Load a model** next to the picker
  opens it; after a load, the picker switches to the binding the model was loaded
  for.

Layout (T17): the conversation rail on the left, the thread in the middle,
and the inspector on the right.
- **The rail** lists conversations grouped by project, General first; a
  group folds. **Load older conversations** adds the next page in the
  current Conversations or Archived list. **«** collapses the rail to a
  strip with New conversation, search
  (the command palette) and the open conversation's initial; **»** expands
  it.
- **The thread** marks the turn in focus with a line in its gutter. Click a
  turn, or press ↑/↓ while the thread has focus, to move the focus. A thin
  strip on the thread's right edge has one tick per turn: answered,
  flagged by the check (numbers, citations or links), unanswered, or
  streaming. A click on a tick
  jumps to that turn.
- **The inspector** has tabs: Turn, Memory, Suggestions, Models,
  Maintenance (←/→ moves between them). **Panels** in the top bar shows or
  hides it. Below 1100 px wide it slides over the thread; Esc or a click
  outside closes it.
- **The composer** carries the conversation's controls as chips above the
  message box: Model, Web (Off, Auto, On), Remember across chats, the
  memory scope, and granted hosts. Under the box, **context** shows the last
  stored turn's admitted input against its input allowance, with its stored
  label, for example `837 / 4000 (utf8_bytes, estimate)`. It reads "not
  recorded" when nothing was stored and shows nothing before the first
  turn. It is never a prediction for the message being typed.
- **The command palette** (⌘K on macOS, Ctrl+K elsewhere, or the ⌘K button
  in the top bar) searches conversation titles and actions: new
  conversation, switch to a ready model, web mode, Remember across chats,
  show a tab, archive, delete, collapse the rail. Each action makes the same
  call as its button. Use **Show archived conversations** or **Show active
  conversations** to switch lists, and **Load older conversations** to add
  more titles while keeping the search text. Delete opens the usual
  confirmation. Arrows, Enter and Esc work it; Esc returns the focus where
  it was.
- Below 720 px the rail is a drawer across the top (picking a conversation
  closes it) and the inspector covers the screen.

The page remembers, in this browser only, whether the inspector is open,
its tab, whether the rail is collapsed, which project groups are folded,
and each conversation's unsent message. A draft is removed when it is
sent, when its box is emptied, and when its conversation is deleted from
the page; a conversation deleted with the CLI leaves its draft in the
browser until you clear it. Light or dark follows the system setting.

Proof view (a switch on the top bar, and in the command palette): on a
turn that sent sources, a sentence that cites one is printed in full ink
with a fine rule under it, and a sentence that cites none is printed
lighter. It shows what is cited, not what is true. Pointing at a cited
sentence (or, with the view off, at a citation) shows the passage with
the words the two share marked; shared words are not proof either. The
sentences are cut by the same rule the answer check uses, and come with
each stored answer as `sentences`.

The margin of a turn you watched is its time, drawn by this browser's
clock: dotted while it prepared and searched, dashed while the model
thought, solid while it wrote, with a notch where each citation arrived;
the line under the answer gives the same in seconds, and the characters
per second. It is not stored: a turn opened later has a plain margin.

The page loads nothing from outside the machine. Its typefaces are files
of this app, under the SIL Open Font License (`frontend/src/fonts/`, with
each licence): Literata for answers, Schibsted Grotesk for controls, IBM
Plex Mono for readouts; the system's fonts stand behind them. A code
block whose fence names a language is coloured (`lowlight`, MIT, over
highlight.js's common languages); a block with no language, or one the
set does not have, is shown plain.

Every count reads like `6273 (utf8_bytes, estimate)`: the method, then
whether it is exact. A value that was not stored shows as "not recorded".

Read-only routes for the interface:
`GET /api/turns/{id}/diagnostics` and `GET /api/turns/{id}/sources`.
`GET /api/settings` says what the process runs under that the page shows as
chips: offline, the library and its index, computed answers.
`GET /api/conversations/{id}/export` downloads the conversation as Markdown
(messages, answers, who answered, checks, and the sources' titles and
addresses, not their text); the command palette has "Export as Markdown".
One answer can be saved too (T51a): **Save** under a stored answer offers
Markdown (the stored text, from
`GET /api/turns/{turn}/answers/{answer}/export`), PDF (the browser's print
of that answer alone) and Word (a `.docx` written by the page), and each
code block has its own Save, named by its language. A save acts on the
answer the page is showing: if a retry has since replaced it, the Markdown
route refuses and says to reload. An answer that ended at the output cap
says "Stopped at the output limit" under it. A saved `.html` block is an
ordinary file: opened in a browser, its scripts run.

**Combine into file** joins code split across separate responses into one
editable HTML file (T58). Open the conversation, choose **Combine into file**,
select two or more code blocks, arrange their order, and name the file with
an `.html` extension. Review the ends of each block before choosing **Create
HTML file**. The default join inserts one newline; **Exact join** inserts
nothing, for a split within a line. Markdown fences and surrounding prose
are excluded. Repeated boundaries are flagged, but nothing is repaired or
removed automatically.

Edit the HTML source and choose **Save changes** (or Cmd/Ctrl+S). **Files**
reopens saved files for that conversation. Save before **Download HTML** or
**Static preview** so both use the revision shown in the editor. Text hints
can flag missing document endings; they do not validate syntax or guarantee
that a combined file runs. Static preview retains its existing gate and
removes scripts and external dependencies, including Three.js. Download
the HTML to use it outside that preview.

Files persist in the local store and are included in whole-store backups
and exports. They are read-only in archived conversations and cleared when
their conversation is deleted. A later answer retry cannot overwrite a file;
a conflicting edit is refused and leaves the browser draft intact. Combining
and editing never send file text to a model or add it to memory. Restarting
`serve` upgrades to schema v27 after the normal pre-upgrade backup; reload
the page to use the new controls. Defaults are unchanged.

**Continue** can extend the latest saved answer when it stops at the output
limit. It is off by default. To opt in, set a continuation allowance for new
turns and qualify the GGUF and llama-server launch used by the Models panel.
Each click that dispatches uses one continuation and one attempt. A successful
join is saved as one answer. If the model fails or produces no visible text,
the prior answer stays available. [Configure Continue](docs/tickets/T51.md#configuring-continue)

**New document** is an opt-in workflow for writing prose in sections. Under
`[bindings.local.execution]`, set `max_document_attempts_per_job = 6` and
load the GGUF from the Models panel. Choose **New document**, enter the
brief, and review the proposed outline. Each line is a title and purpose
separated by `|`. **Save outline** keeps edits. **Approve and write**
freezes their order and starts writing. **Stop writing** or closing the
page pauses progress. Open the document from the conversation list to
resume. The completed document's **Save** menu exports Markdown, Word or
PDF via print. The job uses its own brief and approved sections. The
allowance defaults to zero. On two short English and Spanish writing tasks,
TwIL-8B and Qwen 27B each passed all four jobs under the latest factual
and prose checks. Longer and unseen briefs remain unverified.
[Local results and scope](evals/runs/2026-11-25-t51c/section-scope.md)


An `html` block of a stored answer can also be previewed in the page
(T51a, D57). It is off unless config names the Step 0 record it rests on:

```toml
[preview]
step0_record = "/full/path/to/measurements/2026-11-24-t51a-step0-chrome-158-2.json"
```

It is offered to Google Chrome only. Preview draws a cleaned copy of the
block, not the block as written: no script, and no address other than an
image held in the block or a place in the same page, so nothing is loaded
from anywhere else and the page can look different. The panel says what
was removed. The page checks the cleaned copy with the browser's own
parser first and shows nothing if the check finds something off the
allowed list (`src/chat_harness/preview_allowed.json`). Copy and Save
still give the block as written. `uv run python
tools/preview_step0/run.py` runs the browser check behind that record.
While a turn runs, the stream sends `progress` events with the count of
reasoning characters so far (T17b), and the page shows what the turn is
doing and the seconds since it was sent, by the browser's clock.
A turn with web work also sends a `stage` event as each step starts,
before `turn` (T17c): searching, reading N pages, reading the library,
waiting for the model, fitting the sources. A refusal after the first
stage arrives as a `refused` event with the status and error body an HTTP
refusal has. Chat prints the same stages, one line each.

A file with a message (T27): "Attach file" beside the message box, or in
chat `/attach <path>`, sends one `.md`, `.txt`, `.html` or `.pdf` file
with your next message. Its text goes to a local model only; a hosted
binding refuses it. A file that fits the evidence allowance is sent
whole, a larger one is selected against the message, and the turn is not
searched unless the message asks or Web is On. Routes:
`PUT /api/conversations/{id}/attachment` (the file's bytes as the body,
its name percent-encoded in `X-Attachment-Name`) and `DELETE` on the same
path. The bytes are not written to disk; the passages wait in memory for
at most ten minutes and are stored with the turn that sends them.

PDF ingestion (T52), for both attachments and the local library, refuses
documents above 200 pages or 1,000,000 extracted characters (title included).
It also bounds decoded streams, total page content and parsing work. A limit
or parser warning refuses the whole document; it does not silently retain
an incomplete extraction. These are ingestion limits, not OCR or a hard
process memory/time limit. An existing library index needs an explicit
`uv run python -m chat_harness library index --config config.local.toml`
rebuild to apply the new PDF policy; saved conversation evidence is preserved.

The Settings tab (T31) switches, for the running process only, the
`[web]` choices (online, the coverage trigger, corroboration, the query
form, pronoun follow-ups, the library for how-to requests (T33),
selection, the shortest passage, the name
check, freeing the model while searching), the `[context]` history
choices and the `[computed]` kinds: `PATCH /api/settings`. The config file
is not written; a restart returns to its values. Refused while an answer
is in progress.

The whole store as two files in a folder you name, the SQLite file and a
JSONL dump (plan step 9.1):

```sh
uv run python -m chat_harness export --out ~/chat-harness-export
```

Both hold every conversation's text and every note, are readable by you
only, and should stay out of the repository. The store is read, not
changed or upgraded. To restore, open the copy with `--db`. There is no
import of the JSONL.
Archive and delete (T16): `PATCH /api/conversations/{id}` with
`{"archived": true|false}`, `GET /api/conversations?archived=true`,
`GET /api/conversations/{id}/deletion` (the counts the confirmation shows),
and `DELETE /api/conversations/{id}` with an optional
`{"forget_memory": true}`.
`GET /api/conversations` lists 50 rows by default. Pass its `next_cursor`
back as `cursor` with the same archive filter to get the next page. A
null cursor means the list is complete.

The page has a model picker, a conversation list, streaming answers, Stop,
Retry, and Reset cache. Under each answer, where it was generated and where
its search went stay in view, with one summary line (binding, state,
attempts). **Sources (n)** and **Details** open the turn in the Turn tab.
Hovering a citation such as `[S1]` highlights its source there; clicking it
opens the tab at that source's passages. Failures,
warnings, notices of a model change, and an unanswered turn's state are
never folded. An attempt that finishes without writing any text (for
example when reasoning used the whole output cap) is shown as "no answer
text", not as an empty answer: the turn stays unanswered, is left out of
later prompts, and Retry runs it again within its attempt ceiling (T14). Status lines (loads, mode changes, a binding's startup notes)
collect in **Notices (n)** in the bar, folded until opened.
Answers show their Markdown as layout: headings, lists, bold and italic,
inline and fenced code, quotes, rules, pipe tables, and http(s) links. The
marks' characters are hidden on screen; the stored answer is unchanged, so
citations and check flags still cover the characters they name. Nothing in
an answer is parsed as HTML, and only http(s) links become links.
A new conversation can take a project, the Remember across chats switch, and
a web mode, under **Options for the next one**. A first Send from the empty
view starts its conversation with them too. The Web chip changes the web mode later. The Memory panel lists, saves,
corrects, forgets, and undoes maintenance on notes. The Maintenance panel
shows the backlog and has Run now, Pause, and Resume. The Suggested notes
panel has Suggest notes for the open conversation, each suggestion with its
source message, editable text, kind, and scope, Accept and Reject, and the
rejected ones with Erase (API: `POST /api/conversations/{id}/suggest`,
`GET /api/candidates`, `POST /api/candidates/{id}/accept|reject|erase`).
Searched answers list
their sources as links:
- each citation links to its source in the Turn tab;
- an unknown id is struck through;
- unsupported and uncited sentences are underlined and labeled.

**Access:**
- The server listens only on 127.0.0.1 and has no login.
- It refuses requests addressed to any other host name, and state-changing
  requests from other web origins.
- Closing the page mid-answer stops that answer.

**Busy refusals** happen before an attempt is counted. A conversation has one
answer in progress at a time, including one in a CLI session. There is one
local generation at a time per server process. Hosted answers do not wait for
it. An answer that arrives during a local maintenance call waits for that
call instead of being refused.

## Factual evaluation (DECISIONS D12, tickets E1 and E2)

For controlled local checks of page revalidation and evidence fitting, use
`uv run python -m chat_harness.evaluation diagnose --model "<file>.gguf"`.
The [T37/T39 diagnostic guide](docs/t37-t39-local-validation.md) lists the
commands for both current models and explains the synthetic stores,
fixture Tavily/pages, artifacts and answer-review requirements.

To measure whether a local model follows a pinned note (T44 Stage B):

```bash
uv run python -m chat_harness.evaluation pins --model TwIL-8B-Q8_0-verbose.gguf --extra-args "--reasoning off"
```

It needs no hosted key: web is off and there is no judge. Two instructions
(answer in the other language; at most two sentences) are each tried as an
ordinary saved note and as a pin, on four English and four Spanish
questions, each in a new conversation of a new synthetic store: 32 answers
a run, or 32 times `--repeat N`. The checks are exact rules (a count of
each language's function words; a count of sentences), and each result
names the rule and its numbers. A match is not a quality verdict. Records
and a report go to `evals/runs/t44-pins_<id>/`. A hosted binding is
refused before anything is created or sent.

To measure the same beside web results (T45), add a recording:

```bash
uv run python -m chat_harness.evaluation pins --model TwIL-8B-Q8_0-verbose.gguf --extra-args "--reasoning off" --replay evals/runs/2026-11-17-local-web_auto-59f6017f.web
```

It runs the recording's own question set (the one its manifest names;
`--set` to name it yourself) in three arms: nothing saved, the language
pin, the length pin. That is 90 answers on a 30-question set. The web is
answered from the recording, as in a replayed row, so nothing reaches
the web and no key is needed. The no-pin answers are checked by both
rules, so the report shows each pin's result beside what the same
questions give unpinned. It also says, per answer, whether the pin
changed what else the model was sent and whether the answer cites a
source. A question the recording cannot answer generates nothing and is
counted as missed. Source markers such as `[S1]` are removed before
sentences are counted.

Three arms run on the confirmed questions in
[evals/factual/questions.toml](evals/factual/questions.toml), one arm per run:
- `bare` sends each question alone, with no system prompt, search, or memory.
- `web_auto` and `web_on` send each question as a new conversation in that
  web mode, with memory off, through the harness: routing, search, packing,
  and the D8 check all run as in chat, including the T18 guards (the
  no-lookup note and the unsent-link rule; the header records
  `source_guards: true`). Runs written before 2026-11-09 have no such field
  and ran with the guards off.

A judge binding then labels each answer, and a report summarizes the labels.
Every entry starts as a `candidate`; only you confirm gold answers. The
runner refuses a set with no confirmed entries. Each run makes one dispatch
per question and never retries. The confirmed set is frozen so rows compare
over time; new questions go into a new file
([evals/factual/README.md](evals/factual/README.md)).

`run --dry-run` prints what a run would do and stops: the model (read from
`/props` for a detecting binding), the arm, the question count and the set's
checksum, the coverage trigger setting, and the output path. It writes
nothing and sends no question. For a detecting binding, a run's header
records the loaded model under `model`, including how llama-server was
launched (`model.launch`: the slot count and `/props`'
`default_generation_settings` as sent; a field `/props` does not send is
null).

```bash
uv run python -m chat_harness.evaluation run --binding small_hosted --arm web_on
uv run python -m chat_harness.evaluation judge evals/runs/<run>.jsonl --judge-binding strong_hosted
uv run python -m chat_harness.evaluation report evals/runs/<run>.judged.jsonl
```

A harness run keeps its conversations in `evals/runs/<run>.db`, which is
gitignored. That database holds the fetched passages. The run file names its
sources by alias, URL, and title, without passage text. Its report adds the
web outcomes, the D8 totals, and every flag.

### One model's whole row: `row`

`row` runs everything a model's row needs, unattended:

```bash
uv run python -m chat_harness.evaluation row --models TwIL-8B-Q8_0-verbose.gguf Qwen3.8-27B-UD-IQ3_XXS.gguf
```

For each model file (by path or file name, under `[local_models] folders`),
it starts llama-server through the Models launcher with the launch flags in
`config.local.toml`, unless `/props` already reports that file. Then, in order:
- the packing probe;
- the bare arm;
- Web Auto with the coverage trigger off (the baseline);
- Web Auto with `no_passages`;
- with `--also-boundary` or `--also-web-on`, those runs too;
- with `--repeat N`, the baseline again, under the same settings, until it
  has N runs. Complete baseline runs already in the output folder count.
- with `--arms baseline` (T26), only the probe, the baseline and its
  repeats; the bare and `no_passages` arms are not run;
- with `--extra-args "<flags>"` (T26), those launch flags are added to
  `[local_models] args` for this command only, for example
  `--extra-args "--reasoning off"`. The config is not edited, a
  llama-server the command did not start is refused, and a run made under
  other extra flags is never reused.
  The row file then has "Repeats of the baseline": each rate per run, its
  lowest and highest count, and the questions whose label differs between
  runs. Each repeat searches again (one search per question).

It judges each run with `strong_hosted` (`--no-judge` skips this; without the
judge's key the files say "not judged"). Then it writes the probe report, a
coverage report per harness run, one comparison, and
`measurements/<date>-row-<model file stem>.md`. That file is built from those
records only, and ends with a **Spot checks** section for you to fill. The
row stops the server it started and never deletes anything.

- **Resuming.** A step whose complete run file already exists for the same
  model, arm, trigger setting, D8 rules and question set is reused. A row
  interrupted overnight picks up where it stopped.
- **Model changes.** If the loaded model changes during a row, the row stops
  and writes no row file; the finished runs stay.
- **Another model loaded.** If another model is already loaded, the row
  refuses. With `--replace` it stops that server, but only if an earlier
  chat-harness run started it.

`compare --all-rows` writes one table across the latest row of every model
(`measurements/<date>-all-rows.md`). It has one column per model file and
arm; nothing is averaged across models.

**A recorded web (T42).** Two runs of one arm differ partly because each
searches and reads its pages again. To take that out:

```bash
uv run python -m chat_harness.evaluation row --models TwIL-8B-Q8_0-verbose.gguf --record
```

The baseline arm also saves every search and page response it receives, in
`evals/runs/<run>.web/` beside its run file (ignored by git: these are
copies of other sites' pages). The provider key is in no file. Then:

```bash
uv run python -m chat_harness.evaluation row --models TwIL-8B-Q8_0-verbose.gguf Qwen3.8-27B-UD-IQ3_XXS.gguf --replay evals/runs/<run>.web --repeat 3
```

- Every harness arm reads that recording and nothing else: no search, no
  page fetch, no key needed. The time in each request is the recording's.
- `--repeat N` then shows how far the model's own answers differ on
  identical pages.
- `--also-web` works for the settings that act after the requests:
  `selection`, `min_passage_words`, `entity_check`, `max_passages`, and
  `corroboration=check` or `instruct`. `--also-context evidence_fit=pass_over`
  works too. A setting that changes what is requested is refused: it needs
  a live row.
- A request the recording does not hold is sent nowhere. That question is
  left out of every column of the comparison, and the report counts it.
- The gold's age (`--max-gold-age-days`) and `valid_until` are measured
  against the recording's day, so a recording made while the gold is fresh
  stays usable.
- The row uses the same question set the recording was made on, and refuses
  another.

To measure D8's false-flag rate:

```bash
uv run python -m chat_harness.evaluation flags evals/runs/<run>.jsonl
```

This writes two files:
- `<run>.flags.toml`, for committing: one entry per unsupported or uncited
  flag. Set each `verdict` to `correct_flag` or `false_flag`.
- `<run>.flags-review.md`, gitignored: each flag with its answer and the
  text the model saw for the sources it cites.

The report reads the labels file when it exists, and refuses one that does
not match its run. Delete an old report to write it again.

To rerun the D8 check under the current rules on a harness run's stored
answers, with no model or search call:

```bash
uv run python -m chat_harness.evaluation recheck evals/runs/<run>.jsonl
```

This writes `<run>.d8r<rules>.jsonl`, and a `.judged.jsonl` beside it when
the run was judged. The request is not stored, so the link rule cannot run
again: each answer keeps its stored unsent-link flags and count. The judge's verdicts carry over, since the answers are
the same. `flags` on the rechecked run starts each flag that is identical to
a labeled flag of the source run with that verdict.

To compare runs of the same question set:

```bash
uv run python -m chat_harness.evaluation compare evals/runs/<bare>.judged.jsonl evals/runs/<web_on>.judged.jsonl
```

To tabulate a harness run's key-term coverage (T19), from its records or
recomputed from the passages in its database, with no model or search call:

```bash
uv run python -m chat_harness.evaluation coverage-report evals/runs/<web_auto>.judged.jsonl
```

This writes `<run>.coverage.md`: per category and per judge label, how many
anchors each question had and how many were in none of the sent passages,
and how many items each candidate rule would fire on. It applies no rule.
The first tables, over the 2026-10-27/28 hosted runs, are in
`measurements/2026-11-08-t19-coverage-hosted.md`.

Each step writes a new file next to its input and never overwrites existing
results.

### Archived experiments (E3–E15)

E3 through E15 tried to make the local model check its own evidence: a
sufficiency step, claim-to-quote mappings, and a series of review gates and
studies. None passed semantic acceptance; DECISIONS D18 records why (the
reviewer is correlated with the proposal). Their code was removed on
2026-11-09 and is kept at the git tag `pre-archive-e-series`. Each brief in
[docs/tickets](docs/tickets) (E3.md to E15.md), the review documents in
`docs/`, and the run records in `evals/runs/` remain as the record of what was
tried and how it scored.

## Tests

Fixture transport, no network (the default):

```bash
uv run pytest
```

Live, opt-in. This runs the provider compatibility suite
(`tests/test_provider_compat.py`) against a real binding from
`config.local.toml`, and makes a few small paid requests on hosted bindings:

```bash
uv run pytest tests/test_provider_compat.py --binding=small_hosted
```

The search provider test runs live against the `[web]` section with
`--web-live` (needs its key in the environment):

```bash
uv run pytest tests/test_search.py --web-live -k search_provider
```

Use `--harness-config <path>` to point at another config file. The Phase 0
runner keeps its own stdlib suite, run from `tools/phase0` with
`python3 -m unittest discover -s tests`.

### Interface (frontend/)

Changing the interface needs Node 22 or later and pnpm. From `frontend/`:

```bash
pnpm install
```

```bash
pnpm test
```

```bash
pnpm typecheck
```

```bash
pnpm build
```

`pnpm build` writes the bundle to `src/chat_harness/web/app/`; commit it
with the source change. Its `build-info.json` holds a hash of the sources,
and `uv run pytest` fails when the bundle is older than them.

The Vitest tests read real API responses from `frontend/src/fixtures/`.
pytest checks that those responses still have the API's shape. After an
intended API change, rewrite them:

```bash
uv run pytest tests/test_ui_fixtures.py --update-ui-fixtures
```
