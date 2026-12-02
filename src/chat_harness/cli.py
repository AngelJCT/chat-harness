"""Thin streaming CLI over the shared controller (plan T05).

Conversations live in the conversation store (T4). Each request carries the
store's canonical history: only turns with a completed answer, so an
unanswered turn never leaves two user messages in a row or partial text in
the context. The controller (T5) checks the data policy and packs that history
within the binding's limits (T6) before a turn is admitted; a message that
cannot fit is not stored or sent. Resuming a conversation on a binding whose
host has no grant asks first.

Memory commands (T9) save, list, correct, and forget the user's notes without
a model call; `/memory on|off` is the conversation's Remember across chats
switch.

`/web off|auto|on` sets the conversation's web mode (T7). Each turn says
whether it searched and why, the sources it sent (once per source, with their
aliases), and when its answer is not from sources. An answer that used sources
gets the D8 number check (T8): its counts and each flagged sentence.

`maintain` (T10a) runs one maintenance pass and exits, or shows the backlog,
or pauses and resumes the worker. In the chat, `/memory` marks text that
maintenance derived, and `/undo <id>` restores the revision before a job's.

Candidates (T10b): with `[maintenance.extraction]` configured, the chat
queues messages that match a cue, and `/suggest` queues the rest of the
conversation; `serve` or `maintain` runs the extraction. `/candidates` lists
what is waiting for review, `/accept <id> [text]` saves one as a note (with
your edit, if given), `/reject <id>` keeps it from being suggested again, and
`/erase <id>` removes a rejected one's text.

`serve` with a `[local_models]` section (T13b) can load the GGUF files in its
folders; the chat attaches to whatever llama-server serves.

`verify-counting` (T13a) runs Verify counting on a detecting llama-server
binding's loaded model, or on an MLX binding's folder (T47b), and prints each
probe's numbers. In the chat, a
detecting binding's model is read again before each turn, and a change is
printed before the answer. When llama-server cannot be read then, or serves a
model too small for the binding's output reserve and margin, the message is
not stored or sent and the chat stays open. A deleted conversation is not
resumed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import stat
import sys
from pathlib import Path
from typing import Callable, Sequence

from chat_harness.attempt import AttemptStream
from chat_harness.attachment import AttachmentRefused
from chat_harness.config import ContextSettings, ExtractionSettings, load_config
from chat_harness.controller import Busy, Controller, RetryRefused
from chat_harness.domain import (
    AttemptCeilingReached,
    ConfigError,
    ContextRefused,
    HarnessError,
    Role,
    TextDelta,
)
from chat_harness.labels import (
    attempt_summary,
    check_lines,
    header,
    memory_header,
    sent,
    source_lines,
    sources_note,
    web_header,
)
from chat_harness.local_models import LocalModels
from chat_harness.maintenance import MaintenanceRefused, Report, status_lines
from chat_harness.memory import (
    SHORT_ID,
    InvalidMemory,
    MemoryConflict,
    MemoryForgotten,
    MemoryItem,
    MemoryOff,
    UndoRefused,
    UnknownMemory,
)
from chat_harness.policy import DestinationNotGranted
from chat_harness.providers import make_adapter
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.lamq import LamqServerError
from chat_harness.providers.llama_server import LlamaServerError
from chat_harness.providers.mlx_server import MlxServerError
from chat_harness.search.pipeline import WebSearch
from chat_harness.search.routing import DEFAULT_MODE, InvalidWebMode, WebMode
from chat_harness.storage.extraction import KIND as EXTRACT, CandidateRefused, UnknownCandidate
from chat_harness.storage.feedback import FeedbackRefused, UnknownAnswer
from chat_harness.storage.migrations import LATEST, StoreError
from chat_harness.storage.store import ConversationStore, default_db_path
from chat_harness.turn import Turn

ReadLine = Callable[[str], "str | None"]
Write = Callable[[str], None]

HELP = (
    "Type a message. /retry re-runs the last turn, /reset-cache erases llama-server's slot cache, /quit exits. "
    "Ctrl-C stops a streaming answer.\n"
    "Memory: /remember <text> saves a note, /memory lists notes in scope, /memory on|off switches Remember "
    "across chats, /edit <id> <text> corrects a note, /forget <id> forgets one, /undo <id> undoes a maintenance "
    "job's revision, /pin <id> sends a note with every turn in its scope, /unpin <id> stops that.\n"
    "Suggestions: /suggest queues this conversation for suggested notes, /candidates lists them, "
    "/accept <id> [text] saves one, /reject <id> rejects one, /erase <id> erases a rejected one's text.\n"
    "Feedback on the last answer: /correct note <text> saves your correction as a note (a fact), "
    "/correct example <text> as an example (how to answer), /good [phrase] marks the answer good; an example "
    "applies to requests containing every word of its phrase (the request, unless given), and "
    "/applies <id> <phrase> changes it.\n"
    "Web: /web shows the web mode, /web off|auto|on sets it.\n"
    "File: /attach <path> sends a file (.md .txt .html .pdf) with your next message, to a local model only; "
    "/attach shows the one waiting, /attach off removes it.\n"
)
SYNTHETIC_HELP = "mark a new database as synthetic (fixtures only): its memory may go to hosted bindings"
REPLAY_TURNS = 3
SERVE_PORT = 8765


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat_harness")
    commands = parser.add_subparsers(dest="command", required=True)
    db_help = f"conversation database (default: {default_db_path()})"
    config_help = "TOML config file (default: %(default)s)"

    chat = commands.add_parser("chat", help="interactive streaming chat")
    chat.add_argument("--config", default="config.local.toml", help=config_help)
    chat.add_argument("--binding", default=None, help="binding name (default: the config's default_binding)")
    chat.add_argument("--system", default=None, help="system message for a new conversation")
    chat.add_argument("--resume", default=None, metavar="ID|last", help="continue a stored conversation")
    chat.add_argument("--db", type=Path, default=None, help=db_help)
    chat.add_argument("--project", default=None, help="project for a new conversation (default: General only)")
    chat.add_argument("--no-memory", action="store_true", help="a new conversation with Remember across chats off")
    chat.add_argument("--synthetic", action="store_true", help=SYNTHETIC_HELP)
    chat.add_argument("--web", choices=[str(m) for m in WebMode], default=None,
                      help=f"web mode for a new conversation (default: {DEFAULT_MODE})")

    listing = commands.add_parser("conversations", help="list stored conversations")
    listing.add_argument("--db", type=Path, default=None, help=db_help)
    listing.add_argument("--limit", type=int, default=20)

    serve = commands.add_parser("serve", help="HTTP API and web page on 127.0.0.1 (T5)")
    serve.add_argument("--config", default="config.local.toml", help=config_help)
    serve.add_argument("--db", type=Path, default=None, help=db_help)
    serve.add_argument("--port", type=int, default=SERVE_PORT, help="port on 127.0.0.1 (default: %(default)s)")
    serve.add_argument("--synthetic", action="store_true", help=SYNTHETIC_HELP)

    maintain = commands.add_parser("maintain", help="run one maintenance pass, or show or switch the worker (T10a)")
    maintain.add_argument("--config", default="config.local.toml", help=config_help)
    maintain.add_argument("--db", type=Path, default=None, help=db_help)
    maintain.add_argument("--synthetic", action="store_true", help=SYNTHETIC_HELP)
    switch = maintain.add_mutually_exclusive_group()
    switch.add_argument("--status", action="store_true", help="show the backlog; run nothing")
    switch.add_argument("--pause", action="store_true", help="pause the worker (stored; survives restarts)")
    switch.add_argument("--resume", action="store_true", help="resume the worker")

    verify = commands.add_parser("verify-counting",
                                 help="check counting on a detecting llama-server binding's loaded model (T13a) "
                                      "or a local mlx-lm or lamq model folder")
    verify.add_argument("--config", default="config.local.toml", help=config_help)
    verify.add_argument("--binding", default=None, help="binding name (default: the config's default_binding)")
    verify.add_argument("--db", type=Path, default=None, help=db_help)

    library = commands.add_parser("library", help="the local library: files as sources for a local binding (T21)")
    library_commands = library.add_subparsers(dest="library_command", required=True)
    index = library_commands.add_parser("index", help="read the folders in [web] local_roots into the index")
    index.add_argument("--config", default="config.local.toml", help=config_help)

    export = commands.add_parser("export", help="copy the whole store into a folder: the SQLite file and a JSONL dump")
    export.add_argument("--db", type=Path, default=None, help=db_help)
    export.add_argument("--out", type=Path, required=True, help="folder for the two files (created if missing)")

    args = parser.parse_args(argv)
    try:
        if args.command == "conversations":
            return _list(args)
        if args.command == "export":
            return _export(args)
        if args.command == "library":
            return _library_index(args)
        if args.command == "verify-counting":
            return _verify(args)
        if args.command == "serve":
            return _serve(args)
        if args.command == "maintain":
            return _maintain(args)
        return _chat(args)
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _library_index(args: argparse.Namespace) -> int:
    """Bring the library's index in line with the files under `[web] local_roots` (T21). Reads files on this
    machine and writes the index beside the default store; sends nothing anywhere and calls no model."""
    config = load_config(args.config)
    if config.web is None or not config.web.local_roots:
        raise ConfigError(f"{args.config} lists no folder in [web] local_roots, so there is nothing to index")
    library = WebSearch(config.web).library
    print(f"indexing {', '.join(str(root) for root in library.roots)} into {library.index_path}", flush=True)
    report = library.index(progress=lambda line: print(line, flush=True))
    for refused in report.refused:
        print(f"not read: {refused.path}: {refused.reason}")
    files, passages = library.counts()
    print(f"{report.read} read, {report.kept} unchanged, {report.removed} removed, {len(report.refused)} not read; "
          f"the index holds {files} file{'s' if files != 1 else ''} and {passages} passages (built {report.built_at}"
          f"; code blocks {library.form()})")
    return 0


def open_store(path: str | Path, *, synthetic: bool = False) -> ConversationStore:
    """Open a store, and say so on stderr when opening it upgraded it: where the earlier version was copied,
    and that deleting a conversation does not reach that copy."""
    store = ConversationStore.open(path, synthetic=synthetic)
    if store.backup is not None:
        print(f"[store upgraded to schema v{LATEST}; the earlier version is copied to {store.backup}. Deleting a "
              "conversation does not reach that copy; delete the file when you no longer need it]",
              file=sys.stderr, flush=True)
    return store


def _export(args: argparse.Namespace) -> int:
    """The whole store as two files (plan step 9.1). The store is read, never upgraded or changed."""
    from chat_harness.export import export_store

    copy, dump, counts = export_store(Path(args.db or default_db_path()), args.out)
    rows = sum(counts.values())
    print(f"copied the store to {copy}")
    print(f"wrote {rows} row{'s' if rows != 1 else ''} from {len(counts)} tables to {dump}")
    print("both files hold every conversation's text and every note; they are readable by you only. Keep them "
          "out of the repository. To restore, open the copy: --db " + str(copy))
    return 0


def _chat(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    adapter = make_adapter(config.binding(args.binding))
    web = None if config.web is None else WebSearch(config.web)
    with open_store(args.db or default_db_path(), synthetic=args.synthetic) as store:
        conversation_id = _conversation(store, args)
        extraction = None if config.maintenance is None else config.maintenance.extraction
        return run_chat(adapter, store, conversation_id, read_line=_read_line, write=_write, web=web,
                        extraction=extraction, computed=() if config.computed is None else config.computed.kinds,
                        context=config.context)


def _conversation(store: ConversationStore, args: argparse.Namespace) -> str:
    if args.resume is None:
        return store.create_conversation(args.system, project=args.project, memory_enabled=not args.no_memory,
                                         web_mode=args.web or DEFAULT_MODE).id
    for flag, given in (("--system", args.system is not None), ("--project", args.project is not None),
                        ("--no-memory", args.no_memory), ("--web", args.web is not None)):
        if given:
            raise ConfigError(f"{flag} applies to a new conversation; a stored conversation keeps its own")
    record = store.latest_conversation() if args.resume == "last" else store.get_conversation(args.resume)
    if record is None:
        raise ConfigError(f"no stored conversation {args.resume!r}")
    return record.id


def _list(args: argparse.Namespace) -> int:
    with open_store(args.db or default_db_path()) as store:
        for c in store.list_conversations(args.limit):
            scope = f"  project {c.project}" if c.project else ""
            memory = "" if c.memory_enabled else "  memory off"
            print(f"{c.id}  {c.updated_at}  {c.answered}/{c.turns} answered{scope}{memory}  web {c.web_mode}  "
                  f"{c.title or '(untitled)'}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from chat_harness.api import create_app

    config = load_config(args.config)
    db = args.db or default_db_path()
    with open_store(db, synthetic=args.synthetic) as store:
        launchers = {section: LocalModels(settings, config.binding(settings.binding), data_dir=Path(db).parent)
                     for section, settings in (("local_models", config.local_models), ("mlx_models", config.mlx_models),
                                               ("lamq_models", config.lamq_models))
                     if settings is not None}
        app = create_app(Controller.from_config(config, store, **launchers), port=args.port, preview=config.preview)
        print(f"chat-harness: http://127.0.0.1:{args.port}/ (loopback only; Ctrl-C stops)", flush=True)
        for launcher in launchers.values():
            if record := launcher.earlier:
                print(f"a {launcher.server_name} started by an earlier run still runs {record.file_name} "
                      f"(pid {record.pid}); the Models panel offers Stop", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def _verify(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(args.db or default_db_path()) as store:
        controller = Controller.from_config(config, store)
        name = config.binding(args.binding).name
        record = asyncio.run(controller.verify_counting(name))
        for line in verification_lines(name, record):
            print(line)
    return 0


def verification_lines(binding_name: str, record) -> list[str]:
    template = "not reported" if record.template_sha256 is None else f"sha256 {record.template_sha256[:12]}"
    # T47b: an MLX record's hash covers the template with the binding's template arguments; its build is the
    # server's version string.
    what = "chat template and arguments" if record.runtime == "mlx" else "chat template"
    lines = [f"verify counting on {binding_name}: {record.model_file} · build {record.build or 'not reported'} · "
             f"{what} {template}"]
    for n, probe in enumerate(record.probes, 1):
        verdict = "match" if probe.matches else "MISMATCH"
        if record.runtime in ("mlx", "lamq"):  # prompt_n is computed here; the server reports total and reused
            lines.append(f"  probe {n}: own count {probe.native} · server reported {probe.prompt_n + probe.cache_n} "
                         f"input tokens ({probe.cache_n} reused) · {verdict}")
            continue
        if record.runtime == "llama-server":
            lines.append(f"  probe {n}: native {probe.native} · prompt_n {probe.prompt_n} + cache_n {probe.cache_n} = "
                         f"{probe.prompt_n + probe.cache_n} · {verdict}")
        else:
            lines.append(f"  probe {n}: own count {probe.native} · recorded input total {probe.prompt_n + probe.cache_n}"
                         f" · runtime unrecorded · {verdict}")
    then = ("counts on this model are labeled exact from now on" if record.outcome == "exact"
            else "counts on this model stay estimate")
    if record.runtime == "lamq" and record.outcome == "exact":
        then = "to qualify admission, use Verify counting in the Models session that loaded Inkling"
    lines.append(f"outcome: {record.outcome} ({record.dispatches} dispatches) · recorded {record.verified_at}; {then}")
    return lines


def _maintain(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(args.db or default_db_path(), synthetic=args.synthetic) as store:
        maintenance = Controller.from_config(config, store).maintenance
        if args.pause:
            maintenance.pause()
            print("[maintenance paused: the worker in serve starts no new call; Run now and `maintain` still run]")
        elif args.resume:
            maintenance.resume()
            print("[maintenance resumed]")
        elif not args.status:
            for report in asyncio.run(_maintenance_pass(maintenance)):
                for line in report_lines(report):
                    print(line)
        for line in status_lines(maintenance.status()):
            print(line)
    return 0


async def _maintenance_pass(maintenance) -> list[Report]:
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGINT, maintenance.stop)
    except (NotImplementedError, RuntimeError):
        pass
    try:
        return await maintenance.run_pass()
    finally:
        try:
            loop.remove_signal_handler(signal.SIGINT)
        except (NotImplementedError, RuntimeError):
            pass


def report_lines(report: Report) -> list[str]:
    job = report.job
    what = "extraction job" if job.kind == EXTRACT else "job"
    span = "queue entries" if job.kind == EXTRACT else "events"
    lines = [f"{what} {job.id[:12]} on {job.scope_key}, {span} {job.after_event + 1}-{job.through_event}: {job.status}"
             + (f" ({job.error})" if job.error else "")]
    for result in report.results:
        subject = result.message_id if job.kind == EXTRACT else result.memory_id
        line = f"  {subject[:SHORT_ID]} {result.outcome}"
        if job.kind == EXTRACT and result.outcome == "proposed":
            line += (f": {result.stored} stored, {result.duplicate} duplicate, {result.suppressed} suppressed, "
                     f"{result.ungrounded} ungrounded, {result.over_limit} over the limit")
        lines.append(line + (f": {result.detail}" if result.detail else ""))
    return lines


def run_chat(
    adapter: ChatAdapter,
    store: ConversationStore,
    conversation_id: str,
    *,
    read_line: ReadLine,
    write: Write,
    handle_sigint: bool = True,
    web: WebSearch | None = None,
    extraction: ExtractionSettings | None = None,
    computed: Sequence[str] = (),
    context: ContextSettings | None = None,
) -> int:
    binding = adapter.binding
    controller = Controller(store, {binding.name: binding}, make=lambda _: adapter, web=web, extraction=extraction,
                            source_guards=True, computed=computed, context=context)
    controller._require_conversation(conversation_id)  # unknown or deleted (T16): refused before anything is read
    binding.check_limits()  # refuses a binding without limits before anything else
    notes = asyncio.run(controller.prepare(binding.name))  # may refuse: unreachable server, too small a slot context
    policy = adapter.binding.context_policy()  # a detecting binding's, cut to the loaded model
    write(header(adapter, policy))
    write(memory_header(store.get_conversation(conversation_id), policy, store.synthetic))
    write(web_header(store.get_conversation(conversation_id), policy, web))
    for note in notes:
        write(f"{note}\n")
    if not _destination_allowed(controller, conversation_id, read_line, write):
        return 2
    _replay(store, conversation_id, write)
    _unanswered(store, conversation_id, write)
    write(HELP)

    while True:
        line = read_line("you> ")
        if line is None or line.strip() == "/quit":
            return 0
        if not line.strip():
            continue
        if line.strip() == "/reset-cache":
            _reset_cache(controller, binding.name, write)
            continue
        # A refusal by the store (a busy database, a rule it enforces, the conversation deleted from the page
        # meanwhile) is said and the session goes on: it is not a reason to lose the chat.
        try:
            handled = any(command(controller, conversation_id, line.strip(), write) for command in (
                _memory_command, _candidate_command, _feedback_command, _web_command, _attach_command))
        except StoreError as exc:
            write(f"[{exc}]\n")
            continue
        if handled:
            continue
        if line.strip() == "/retry":
            turn = _prepared(write, controller.retry_turn(conversation_id, binding.name))
        else:
            turn = _prepared(write, controller.new_turn(
                conversation_id, line, binding.name, on_stage=lambda name, detail: write(stage_line(name, detail)),
                attachment=controller.attachment(conversation_id)))
        if turn is not None:
            for notice in turn.notices:
                write(f"[{notice}]\n")
            if turn.answered_by is not None:  # T25
                write(f"[computed by the harness ({turn.answered_by.partition(':')[2]}); no model is called. "
                      "/retry asks the model instead]\n")
            try:
                _run_attempt(turn, write, handle_sigint, store)
            finally:
                controller.release(turn)


def _destination_allowed(controller: Controller, conversation_id: str, read_line: ReadLine, write: Write) -> bool:
    """Ask before a stored conversation's history goes to a host it has no grant for."""
    binding = next(iter(controller.bindings.values()))
    try:
        controller.require_destination(conversation_id, binding)
        return True
    except DestinationNotGranted as exc:
        host = exc.host
    turns = len(controller.store.turns(conversation_id))
    write(
        f"[conversation {conversation_id} has {turns} stored turn{'s' if turns != 1 else ''} not granted for {host}; "
        f"continuing on {binding.name} sends its history there]\n"
    )
    answer = read_line(f"allow {host} for this conversation? [y/N] ")
    if answer is None or answer.strip().lower() not in ("y", "yes"):
        write("[not granted; nothing was sent]\n")
        return False
    controller.store.grant(conversation_id, host)
    write(f"[granted {host} for this conversation]\n")
    return True


def _memory_command(controller: Controller, conversation_id: str, line: str, write: Write) -> bool:
    """Run a memory command. Returns False when the line is not one."""
    command, _, rest = line.partition(" ")
    rest = rest.strip()
    if command not in ("/remember", "/memory", "/edit", "/forget", "/undo", "/pin", "/unpin"):
        return False
    memory = controller.memory
    try:
        if command == "/remember":
            if not rest:
                write("[usage: /remember <text>]\n")
                return True
            conversation = controller.store.get_conversation(conversation_id)
            item = controller.remember(rest, conversation_id=conversation_id, project=conversation.project)
            write(f"[remembered {item.id[:SHORT_ID]} · {item.scope} · revision 1]\n")
        elif command == "/memory" and rest in ("on", "off"):
            before = controller.maintenance.extracts.candidates(conversation_id=conversation_id)
            _, lines = asyncio.run(controller.set_memory_enabled(conversation_id, rest == "on"))
            if rest == "on":
                write("[Remember across chats is on for this conversation]\n")
            else:
                write("[Remember across chats is off for this conversation: it retrieves no memory and saves none; "
                      "its own history is still kept]\n")
                if before:
                    write(f"[{len(before)} suggested note{'s' if len(before) != 1 else ''} from it withdrawn, "
                          "their text erased]\n")
            for text in lines:
                write(f"[{text}]\n")
        elif command == "/memory":
            conversation = controller.store.get_conversation(conversation_id)
            items = memory.in_scope(conversation.project)
            scope = "General" + (f" + project {conversation.project}" if conversation.project else "")
            write(f"[{len(items)} note{'s' if len(items) != 1 else ''} in scope ({scope})]\n")
            for item in items:
                if item.is_exemplar:
                    write(f"  {item.id[:SHORT_ID]} r{item.revision} · {item.scope} · exemplar ({item.outcome}) · "
                          f"applies to: {item.applicability}\n")
                    write(f"    request: {_first_line(item.request_text)}\n    answer: {_first_line(item.original_text)}\n")
                    continue
                pin = "pinned · " if memory.is_pinned(item.id) else ""
                write(f"  {item.id[:SHORT_ID]} r{item.revision} · {item.scope} · {pin}{item.kind} · {item.original_text}\n")
                for line in _derived_lines(item):
                    write(f"    {line}\n")
            for usage in (memory.usage(None), *([memory.usage(conversation.project)] if conversation.project else [])):
                write(f"[pinned in {usage.scope}: {usage.used}/{usage.limit} characters, {usage.pinned} "
                      f"note{'s' if usage.pinned != 1 else ''}]\n")  # T44
        elif command == "/edit":
            given, _, text = rest.partition(" ")
            if not given or not text.strip():
                write("[usage: /edit <id> <text>]\n")
                return True
            current = memory.get(memory.resolve(given))
            edited = controller.edit(current.id, revision=current.revision, text=text)  # as the API edits one
            if edited.revision == current.revision:
                write(f"[{current.id[:SHORT_ID]} unchanged]\n")
                return True
            write(f"[{edited.id[:SHORT_ID]} is now revision {edited.revision}]\n")
            if (current.canonical_text_en or current.aliases) and not (edited.canonical_text_en or edited.aliases):
                write("[its canonical English text and aliases were cleared: they belonged to the old text]\n")
        elif command in ("/pin", "/unpin"):  # T44: only the user pins
            if not rest:
                write(f"[usage: {command} <id>]\n")
                return True
            memory_id = memory.resolve(rest)
            was = memory.is_pinned(memory_id)
            item = memory.pin(memory_id) if command == "/pin" else memory.unpin(memory_id)
            usage = memory.usage(item.project)
            done = (("already pinned" if was else "pinned") if command == "/pin"
                    else ("unpinned" if was else "not pinned"))
            write(f"[{item.id[:SHORT_ID]} {done} · {item.scope} · pinned: {usage.used}/{usage.limit} characters]\n")
        elif command == "/undo":
            if not rest:
                write("[usage: /undo <id>]\n")
                return True
            current = memory.get(memory.resolve(rest))
            restored = memory.undo(current.id, revision=current.revision)
            write(f"[{restored.id[:SHORT_ID]} is now revision {restored.revision}: revision {current.revision - 1} "
                  "restored, without the maintenance job's text]\n")
        else:
            if not rest:
                write("[usage: /forget <id>]\n")
                return True
            _, lines = asyncio.run(controller.forget(memory.resolve(rest)))
            for text in lines:
                write(f"[{text}]\n")
    except (UnknownMemory, MemoryForgotten, MemoryConflict, MemoryOff, InvalidMemory, UndoRefused) as exc:
        write(f"[{exc}]\n")
    return True


def _candidate_command(controller: Controller, conversation_id: str, line: str, write: Write) -> bool:
    """Run a candidate command (T10b). Returns False when the line is not one."""
    command, _, rest = line.partition(" ")
    rest = rest.strip()
    if command not in ("/suggest", "/candidates", "/accept", "/reject", "/erase"):
        return False
    extracts = controller.maintenance.extracts
    try:
        if command == "/suggest":
            queued = controller.suggest(conversation_id)
            write(f"[{queued} message{'s' if queued != 1 else ''} queued for suggested notes; `serve` or `maintain` "
                  "reads them, and /candidates lists what they suggest]\n")
        elif command == "/candidates":
            conversation = controller.store.get_conversation(conversation_id)
            pending = [c for c in extracts.candidates() if c.project in (None, conversation.project)]
            write(f"[{len(pending)} suggested note{'s' if len(pending) != 1 else ''} waiting for review]\n")
            for c in pending:
                write(f"  {c.short_id} · {c.scope} · {c.kind} · {c.text}\n")
                write(f"    {c.label}: {_excerpt(c.source_text)}\n")
        elif command == "/accept":
            given, _, text = rest.partition(" ")
            if not given:
                write("[usage: /accept <id> [text]]\n")
                return True
            candidate, item = controller.accept(extracts.resolve(given), text=text.strip() or None)
            write(f"[saved {item.id[:SHORT_ID]} · {item.scope} · {item.kind} · revision 1 from {candidate.short_id}]\n")
        elif command == "/reject":
            if not rest:
                write("[usage: /reject <id>]\n")
                return True
            candidate = controller.reject(extracts.resolve(rest))
            write(f"[rejected {candidate.short_id}: the same text is not suggested again in {candidate.scope}; "
                  f"/erase {candidate.short_id} removes it]\n")
        else:
            if not rest:
                write("[usage: /erase <id>]\n")
                return True
            _, lines = controller.erase(extracts.resolve(rest))
            for text in lines:
                write(f"[{text}]\n")
    except (UnknownCandidate, CandidateRefused, MaintenanceRefused, MemoryOff, InvalidMemory) as exc:
        write(f"[{exc}]\n")
    return True


def _excerpt(text: str, limit: int = 120) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _feedback_command(controller: Controller, conversation_id: str, line: str, write: Write) -> bool:
    """Correct or mark good the last stored answer (T12a). Returns False when the line is not one."""
    command, _, rest = line.partition(" ")
    rest = rest.strip()
    if command not in ("/correct", "/good", "/applies"):
        return False
    try:
        if command == "/applies":
            given, _, phrase = rest.partition(" ")
            if not given or not phrase.strip():
                write("[usage: /applies <id> <phrase>]\n")
                return True
            current = controller.memory.get(controller.memory.resolve(given))
            edited = controller.edit(current.id, revision=current.revision, applicability=phrase)
            write(f"[{edited.id[:SHORT_ID]} r{edited.revision} applies to requests containing: {edited.applicability}]\n")
            return True
        last = controller.store.last_turn(conversation_id)
        if last is None or last.answer_message_id is None:
            write("[no stored answer to give feedback on]\n")
            return True
        if command == "/good":
            _, item = controller.approve(last.answer_message_id, applicability=rest or None)
            write(f"[marked good: {item.id[:SHORT_ID]} · exemplar · {item.scope} · revision 1 · applies to "
                  f"requests containing: {item.applicability}]\n")
            return True
        saved_as, _, text = rest.partition(" ")
        if saved_as not in ("note", "example") or not text.strip():
            write("[usage: /correct note <text>, or /correct example <text>]\n")
            return True
        _, item = controller.correct(last.answer_message_id, text, saved_as="exemplar" if saved_as == "example" else "note")
        if item.is_exemplar:
            write(f"[saved your correction as {item.id[:SHORT_ID]} · exemplar · {item.scope} · revision 1 · applies "
                  f"to requests containing: {item.applicability}; /applies {item.id[:SHORT_ID]} <phrase> narrows it]\n")
        else:
            write(f"[saved your correction as note {item.id[:SHORT_ID]} · {item.scope} · revision 1]\n")
    except (UnknownMemory, MemoryForgotten, MemoryConflict, MemoryOff, InvalidMemory, UnknownAnswer,
            FeedbackRefused) as exc:
        write(f"[{exc}]\n")
    return True


def _first_line(text: str | None, limit: int = 100) -> str:
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    more = len(line) > limit or "\n" in (text or "").strip()
    return (line[:limit] + "…") if more else line


def _derived_lines(item: MemoryItem) -> list[str]:
    lines = []
    if item.canonical_text_en:
        lines.append(f"English{' (machine translation)' if item.canonical_derived else ''}: {item.canonical_text_en}")
    if item.aliases:
        lines.append(f"Aliases{' (machine-made)' if item.aliases_derived else ''}: {'; '.join(item.aliases)}")
    return lines


def _web_command(controller: Controller, conversation_id: str, line: str, write: Write) -> bool:
    """Show or set the web mode. Returns False when the line is not a web command."""
    command, _, rest = line.partition(" ")
    if command != "/web":
        return False
    try:
        if rest.strip():
            controller.store.set_web_mode(conversation_id, rest.strip())
        write(f"[web: {controller.store.get_conversation(conversation_id).web_mode} for this conversation]\n")
    except InvalidWebMode as exc:
        write(f"[{exc}]\n")
    return True


def _attach_command(controller: Controller, conversation_id: str, line: str, write: Write) -> bool:
    """Attach a file to the next message, show the one waiting, or remove it (T27). Returns False when the
    line is not this command."""
    command, _, rest = line.partition(" ")
    if command != "/attach":
        return False
    rest = rest.strip()
    if rest == "off":
        write("[the attached file was removed]\n" if controller.detach(conversation_id) else "[no file is attached]\n")
        return True
    if rest:
        path = Path(rest).expanduser()
        try:
            if controller.web is None:
                raise AttachmentRefused("attaching a file needs a [web] section: its passage size and file size bound "
                                        "are set there")
            limit = controller.web.settings.local_max_file_bytes
            st = path.stat()
            if not stat.S_ISREG(st.st_mode):
                raise AttachmentRefused(f"{path.name} is not a regular file; nothing was attached")
            if st.st_size > limit:
                raise AttachmentRefused(f"{path.name} is {st.st_size} bytes, over local_max_file_bytes "
                                        f"({limit}); nothing was attached")
            with path.open("rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    raise AttachmentRefused(f"{path.name} is not a regular file; nothing was attached")
                data = f.read(limit + 1)
            if len(data) > limit:
                raise AttachmentRefused(f"{path.name} is over local_max_file_bytes ({limit}); nothing was attached")
            controller.attach(conversation_id, path.name, data)
        except OSError as exc:
            write(f"[not attached: {path.name} cannot be read: {exc.strerror or exc}]\n")
            return True
        except AttachmentRefused as exc:
            write(f"[not attached: {exc}]\n")
            return True
    waiting = controller.attachment(conversation_id)
    if waiting is None:
        write("[no file is attached]\n")
    else:
        info = waiting.info
        write(f"[attached {info.name}: {info.passages} passage{'s' if info.passages != 1 else ''}, {info.bytes} "
              "bytes. It goes with your next message, to a local model only; /attach off removes it]\n")
    return True


def stage_line(name: str, detail: dict) -> str:
    """What a turn with web work is doing before the model is called (T17c), as chat prints it."""
    pages = detail.get("pages")
    text = {
        "library": "reading the local library",
        "searching": f"searching on {detail.get('host')}",
        "searching_again": f"searching once more on {detail.get('host')}, without the one site found",
        "reading": f"reading {pages} page{'s' if pages != 1 else ''}",
        "waiting": "waiting for the model: another answer is running",
        "fitting": "fitting the sources to the context",
    }.get(name, name)
    return f"[{text}…]\n"


def _prepared(write: Write, preparing) -> Turn | None:
    try:
        return asyncio.run(preparing)
    except ContextRefused as exc:
        write(f"[not sent: {exc}]\n")
    except AttemptCeilingReached as exc:
        write(f"[{exc}; send a new message to start a new turn]\n")
    except (RetryRefused, Busy, DestinationNotGranted) as exc:
        write(f"[{exc}]\n")
    except AttachmentRefused as exc:  # T27: the file stays attached; nothing was sent or stored
        write(f"[not sent: {exc}]\n")
    except StoreError as exc:  # the store refused (busy, or the conversation was deleted meanwhile)
        write(f"[not sent: {exc}]\n")
    except (LlamaServerError, MlxServerError, LamqServerError, ConfigError) as exc:
        # A detecting binding's /props read before the turn (T13a): the server did not answer, or the model it
        # serves now cannot take this binding's turns. An MLX binding's server or folder check (T47a) likewise.
        # Nothing was stored; the next message reads it again.
        write(f"[not sent: {exc}]\n")
    return None


def _replay(store: ConversationStore, conversation_id: str, write: Write) -> None:
    history = [m for m in store.history(conversation_id) if m.role is not Role.SYSTEM]
    write(f"conversation: {conversation_id}\n")
    if not history:
        return
    shown = history[-2 * REPLAY_TURNS :]
    write(f"[resumed: {len(history) // 2} answered turns; last {len(shown) // 2} shown]\n")
    for message in shown:
        speaker = "you" if message.role is Role.USER else "assistant"
        write(f"{speaker}> {message.content}\n")


_LAST_ATTEMPT = {
    "abandoned": "its last attempt was abandoned when its session ended",
    "completed": "its last attempt completed with no answer text",
    "failed": "its last attempt failed",
    "cancelled": "its last attempt was cancelled",
    "dispatched": "its last attempt has no recorded outcome",
}


def _unanswered(store: ConversationStore, conversation_id: str, write: Write) -> None:
    """On resume, say whether the last turn is waiting for an answer and whether /retry can run it."""
    record = store.last_turn(conversation_id)
    if record is None or record.answer_text is not None:
        return
    attempts = store.attempts(record.id)
    why = _LAST_ATTEMPT.get(attempts[-1].status, attempts[-1].status) if attempts else "no attempt was made"
    first_line = record.user_text.strip().splitlines()[0] if record.user_text.strip() else ""
    used, ceiling = record.attempts, record.budget.max_attempts
    if used < ceiling:
        then = f"/retry runs it again as attempt {used + 1}/{ceiling}"
    else:
        then = f"its attempts are spent ({used}/{ceiling}); send a new message"
    write(f"[unanswered: {first_line[:60]!r} · {why} · {then}]\n")


def _reset_cache(controller: Controller, name: str, write: Write) -> None:
    try:
        lines = asyncio.run(controller.reset_cache(name))
    except ConfigError as exc:  # not a llama-server binding
        lines = [str(exc)]
    for line in lines:
        write(f"[{line}]\n")


def _run_attempt(turn: Turn, write: Write, handle_sigint: bool, store: ConversationStore) -> None:
    try:
        stream = turn.dispatch()
    except AttemptCeilingReached as exc:
        write(f"[{exc}; send a new message to start a new turn]\n")
        return
    except (Busy, StoreError) as exc:  # e.g. another process dispatched, or a note changed after packing
        write(f"[not sent: {exc}]\n")
        return
    asyncio.run(_consume(stream, write, handle_sigint))
    write(f"[{attempt_summary(stream.result, turn)}]\n")
    for source in source_lines(sent(turn.context)):
        write(f"[{source}]\n")
    pack = turn.context
    if pack is not None and pack.coverage is not None:
        for line in pack.coverage.lines() or ["no key terms in the message"]:
            write(f"[coverage: {line}]\n")
    if stream.result.has_answer:
        for line in check_lines(stream.result.text, store.answer_check(stream.result.attempt_id)):
            write(f"[{line}]\n")
    note = sources_note(turn.context)
    if note is not None:
        write(f"[{note}]\n")
    for warning in stream.result.diagnostics.warnings:
        write(f"[warning: {warning}]\n")


async def _consume(stream: AttemptStream, write: Write, handle_sigint: bool) -> None:
    loop = asyncio.get_running_loop()
    restore = _install_sigint(loop, stream) if handle_sigint else None
    try:
        write("assistant> ")
        async for event in stream:
            if isinstance(event, TextDelta):
                write(event.text)
        write("\n")
    finally:
        if restore is not None:
            restore()


def _install_sigint(loop: asyncio.AbstractEventLoop, stream: AttemptStream) -> Callable[[], None]:
    try:
        loop.add_signal_handler(signal.SIGINT, stream.cancel)
        return lambda: loop.remove_signal_handler(signal.SIGINT)
    except (NotImplementedError, RuntimeError):
        # Platforms without loop signal handlers (e.g. Windows).
        previous = signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(stream.cancel))
        return lambda: signal.signal(signal.SIGINT, previous)


def _read_line(prompt: str) -> str | None:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def _write(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()
