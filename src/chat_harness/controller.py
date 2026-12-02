"""Shared controller: what the CLI and the API both do before and around an attempt (T5).

A new turn is checked in this order, and refused before it is stored or
anything is sent:
1. the binding has context limits;
2. the conversation has no other answer in progress (this process, or another
   live process recorded as an attempt owner), and for a local binding the
   one local generation pool is free;
3. the data policy allows its destination for this conversation;
4. the binding is prepared (llama-server /props, once per process; for a
   detecting binding, read again before every turn, T13a);
5. the message is routed by the conversation's web mode (T7); a turn that
   searches or fetches first checks that the message itself fits, so nothing
   goes to the search provider for a message that would be refused;
6. the context is packed within the binding's limits, with web evidence when
   the turn found some and the binding has an evidence allowance, and with
   retrieved memory when the conversation's switch is on, the binding has a
   memory allowance, and the destination is local (or the store is synthetic);
   the pinned notes of the conversation's scope (T44) go under the same gates.

The turn is then admitted with its web record and its sources (T8), and the
conversation (and the local pool) stay claimed until its attempt ends. A retry
resolves to the last turn's own binding, model, limits, and destination, under
the same checks. It resends the passages stored at admission, under the same
aliases and with no new search, in this process or after a restart; a turn
stored before evidence storage (v7) that sent passages cannot be retried.
History goes out with prior answers' citations scoped to their turns, each
followed by a stub for the sources it cites.

For the API, `start` runs an attempt in its own task so its outcome is
recorded whether or not anyone is still reading its events.

Remember, edit, and forget (T9) also go through the controller, so the CLI
and the API apply the same rules; forgetting also erases the slots of the
configured local llama-server bindings.

Maintenance (T10a) shares the one local generation pool: an answer that
arrives during a maintenance call waits for that call, and maintenance starts
no call while an answer holds the pool or waits for it. Forgetting a note
first cancels this process's maintenance call for it and waits for it to end.

Candidate extraction (T10b): when extraction is configured, a new turn's
message is checked against the cue rules and, on a match, queued in the same
transaction as the message (only while the conversation's memory is on).
Suggest notes queues the rest of a conversation. Accepting a candidate saves
it as a note through the remember path; switching memory off withdraws the
conversation's pending candidates and cancels this process's extraction call
for one of its messages.

Feedback (T12a): Correct saves the user's correction of a stored answer as a
note or as an exemplar, and Mark good saves the answer as an exemplar
(storage/feedback.py). Exemplars are retrieved under the same gates as notes,
and need the binding's exemplar allowance.

Any local model (T13a, D15): a detecting llama-server binding's turns are
admitted under its limits cut to the loaded model's slot context, and store
the model they were admitted on. A changed model is noticed when /props is
read, and the next answer carries a notice line, stored with the turn. A
retry runs on whatever is loaded, unless the turn's frozen working limit
exceeds its capacity. Verify counting runs T2n's probes under the local pool
and stores the outcome (storage/verification.py); a contradiction during use
marks that record.

Releasing the model during web work (T28, `[web] release_model`): the turn
is prepared, routed and checked for fit while it holds the local pool, lends
the pool for its search and page reads, and takes it back before its context
is fitted. It then reads the loaded model again and is admitted under that
model's limits. The conversation itself stays claimed throughout.

Settings changed while the app runs (T31): `change_settings` replaces the
switchable `[web]`, `[computed]` and `[context]` values for this process
only, refused while an answer is in progress. The config file is not written.

Load a model (T13b): with `local_models` (only `serve` passes one), a load
holds the local pool while the server the app started is stopped and one with
the chosen file starts, then reads the model as T13a does. A server the app
started that exited is named in the binding's problem.
"""

from __future__ import annotations

import asyncio
import dataclasses
import contextlib
import time
import datetime as dt
import zoneinfo
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Sequence

from chat_harness import extraction
from chat_harness.code_edit import (apply_model_edit, has_closed_complete_html_block, is_complete_html_document,
                                    stitch_code_continuation, suggest_filename, _bounded_diff, truncated_code_block, workspace_file_block)
from chat_harness.attachment import Attachment, AttachmentRefused, read_attachment
from chat_harness.attempt import AttemptStream
from chat_harness.computed import Computed, ComputedAdapter, answered_by, compute
from pydantic import ValidationError

from chat_harness.config import (
    Binding,
    ComputedSettings,
    ContextSettings,
    ExtractionSettings,
    HarnessConfig,
    MaintenanceSettings,
    check_maintenance,
    choose_binding,
)
from chat_harness.context import Pack, pack_context, require_fit, require_fit_pinned
from chat_harness.continuation import base_fingerprint, gguf_fingerprint
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptEvent,
    ChatRequest,
    Completed,
    ConfigError,
    ContextPolicy,
    ContextRefused,
    ContinueRefused,
    ContinueTarget,
    DocumentTarget,
    HarnessError,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
)
from chat_harness.local_models import LocalModel, LocalModels, LoadRefused
from chat_harness.maintenance import Maintenance, MaintenanceRefused
from chat_harness.memory import MemoryItem, MemoryOff, applicable, pinned_block, plain
from chat_harness.policy import LOCAL, Destination, DestinationNotGranted, destination_of
from chat_harness.pool import Busy, LocalPool
from chat_harness.providers import make_adapter
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError, VerificationIncomplete
from chat_harness.providers.lamq import LamqAdapter, LamqServerError
from chat_harness.providers.mlx_server import MlxServerAdapter, MlxServerError
from chat_harness.search.coverage import phrase_pattern
from chat_harness.search.pipeline import HOW_TO_FLOOR, LibraryLookup, Stage, WebSearch, WebTurn
from chat_harness.search.passages import Attached
from chat_harness.search.routing import Route, WebMode, asks_for_search, how_to, route, skipped, supplied_urls
from chat_harness.storage.combined_files import FileRefused
from chat_harness.storage.extraction import Candidate
from chat_harness.storage.feedback import Feedback, FeedbackStore
from chat_harness.storage.memory import UNCHANGED, Forgotten, MemoryStore
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.verification import VerificationRecord, VerificationStore, basis
from chat_harness.storage.store import (
    AttemptRecord,
    ConversationDeleted,
    ConversationRecord,
    ConversationStore,
    Deletion,
    StoreRecorder,
    TurnRecord,
    WebRecord,
)
from chat_harness.turn import Turn

AdapterFactory = Callable[[Binding], ChatAdapter]

# T31: the `[web]` values the page may change while the app runs. Bounds, hosts, keys and folders are not here.
WEB_SWITCHES = ("enabled", "coverage_trigger", "corroboration", "query_form", "selection", "min_passage_words",
                "entity_check", "pronoun_subject", "release_model", "library_cue", "unread_page", "fresh_pages", "result_dates")
CONTEXT_SWITCHES = ("history_window", "history_step", "history_digest", "evidence_fit")
ATTACHMENT_TTL_S = 600  # T27: how long a file read for a conversation waits for its message; a policy value


async def _estimate(messages: Sequence[Message]) -> TokenCount:
    """T34: the count of a request no model is sent, taken without asking a runtime. Typed an estimate."""
    return utf8_bytes_estimate(messages)


class RetryRefused(HarnessError):
    pass


class UnknownConversation(HarnessError):
    pass


class SettingRefused(HarnessError):
    """A change `change_settings` does not make (T31): not a switch, or not a value the setting takes."""


@dataclasses.dataclass(frozen=True)
class DeletionPreview:
    """What deleting a conversation would clear and keep, from the store (T16), for its confirmation."""

    turns: int
    notes: int  # active notes saved from it
    examples: int  # active examples saved from it; each keeps a copy of one answer
    hosts: tuple[str, ...]  # external hosts its turns went to
    combined_files: int = 0


@dataclasses.dataclass(frozen=True)
class DeletionResult:
    deletion: Deletion
    notes_kept: int
    examples_kept: int
    forgotten: int  # notes and examples forgotten with it
    server_cache_erased: bool  # every local llama-server slot answered the erase
    lines: list[str]


class Running:
    """An attempt the controller drives in its own task. `events` ends with None."""

    def __init__(self, turn: Turn, stream: AttemptStream) -> None:
        self.turn = turn
        self.stream = stream
        self.events: asyncio.Queue[AttemptEvent | None] = asyncio.Queue()
        self.error: Exception | None = None  # e.g. the store refused to record the outcome
        self.workspace_update: dict | None = None
        self.task: asyncio.Task[None] | None = None

    @property
    def attempt_id(self) -> str:
        return self.stream.attempt_id

    def cancel(self) -> None:
        self.stream.cancel()


class Controller:
    def __init__(
        self,
        store: ConversationStore,
        bindings: Mapping[str, Binding],
        *,
        default_binding: str | None = None,
        make: AdapterFactory = make_adapter,
        web: WebSearch | None = None,
        maintenance: MaintenanceSettings | None = None,
        extraction: ExtractionSettings | None = None,
        local_models: LocalModels | None = None,
        mlx_models: LocalModels | None = None,
        lamq_models: LocalModels | None = None,
        source_guards: bool = False,
        computed: Sequence[str] = (),
        context: ContextSettings | None = None,
        now: Callable[[], dt.datetime] | None = None,
    ) -> None:
        """`extraction` without `maintenance`: a process that runs no maintenance (the CLI chat) but queues
        messages for extraction and handles candidates; `serve` or `maintain` runs the jobs. `source_guards`
        (T18, DECISIONS D28): the no-lookup note and the unsent-link rule. `chat`, `serve` and the evaluation
        arms turn them on (plan 2026-11-08: one turn path); a controller built directly has them off. `now`
        (T42): the instant a turn takes as its time; None is the wall clock, as before. A replayed
        evaluation arm passes its recording's time."""
        self.store = store
        self._now: Callable[[], dt.datetime] = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self.source_guards = source_guards
        # T25: the kinds of answer the controller computes itself (computed.KINDS). Empty: none, as before.
        self.computed = tuple(computed)
        self.context = context or ContextSettings()  # T29: how history is fitted; the default is as before
        # T31: what the process started with, so the page can say which values were changed since.
        self._started = {"web": None if web is None else web.settings, "computed": self.computed,
                         "context": self.context}
        self.memory = MemoryStore(store)
        self.feedback = FeedbackStore(store)
        self.verifications = VerificationStore(store)
        self.web = web
        self.local_models = local_models  # the models `serve` may load (T13b)
        self.mlx_models = mlx_models
        self.lamq_models = lamq_models
        self.folder_launcher = mlx_models or lamq_models
        self.launchers = {m.runtime: m for m in (local_models, mlx_models, lamq_models) if m is not None}
        self.bindings = dict(bindings)
        self.default_binding = default_binding
        self._make = make
        self._adapters: dict[str, ChatAdapter] = {}
        self._notes: dict[str, list[str]] = {}
        self._notices: dict[str, list[str]] = {}  # for the binding's next answer, e.g. a change of loaded model
        self._claimed: set[str] = set()  # conversations with an answer in progress here
        self.pool = LocalPool()  # the one local generation pool, shared with maintenance
        # T27: the file read for a conversation's next message, with when it stops waiting (loop time).
        self._uploading: dict[str, object] = {}  # only the latest in-flight read may publish
        self._attachments: dict[str, tuple[Attachment, float]] = {}
        self._clock: Callable[[], float] = time.monotonic
        self._running: dict[str, Running] = {}
        if maintenance is not None:
            try:
                check_maintenance(maintenance, self.bindings)
            except ValueError as exc:
                raise ConfigError(str(exc)) from None
        name = None if maintenance is None else maintenance.binding
        self.maintenance = Maintenance(
            store, maintenance, binding=None if name is None else self.bindings[name],
            adapter=lambda: self.adapter(name), prepare=lambda: self.prepare(name), pool=self.pool,
            identity=lambda: self._record_identity(name),
        )
        if maintenance is None and extraction is not None:
            self.maintenance.extraction = extraction
        self._preview_revoke_hooks: list[Callable[[str | None], None]] = []
        self._shutdown_hooks: list[Callable[[], None]] = []

    def add_preview_revoke_hook(self, fn: Callable[[str | None], None]) -> None:
        self._preview_revoke_hooks.append(fn)

    def add_shutdown_hook(self, fn: Callable[[], None]) -> None:
        self._shutdown_hooks.append(fn)

    def _revoke_preview(self, conversation_id: str | None) -> None:
        for fn in self._preview_revoke_hooks:
            fn(conversation_id)

    @classmethod
    def from_config(
        cls,
        config: HarnessConfig,
        store: ConversationStore,
        *,
        make: AdapterFactory = make_adapter,
        web: WebSearch | None = None,
        local_models: LocalModels | None = None,
        mlx_models: LocalModels | None = None,
        lamq_models: LocalModels | None = None,
        source_guards: bool = True,
    ):
        """The configured harness, as `serve` runs it: with the T18 source guards unless told otherwise."""
        if web is None and config.web is not None:
            web = WebSearch(config.web)
        return cls(store, config.bindings, default_binding=config.default_binding, make=make, web=web,
                   maintenance=config.maintenance, local_models=local_models, mlx_models=mlx_models, lamq_models=lamq_models,
                   source_guards=source_guards,
                   computed=() if config.computed is None else config.computed.kinds, context=config.context)

    # --- bindings ----------------------------------------------------------------

    def binding(self, name: str | None = None) -> Binding:
        return choose_binding(self.bindings, self.default_binding, name)

    def adapter(self, name: str) -> ChatAdapter:
        if name not in self._adapters:
            adapter = self._make(self.binding(name))
            if isinstance(adapter, LlamaServerAdapter) and adapter.detects:
                adapter.counting_identity_of = lambda identity: self._counting_identity(name, identity)
                adapter.counting_records = lambda identity: basis(self.verifications.latest(
                    self._counting_identity(name, identity)))
                adapter.on_contradiction = lambda request: self._contradicted(name, request)
            elif isinstance(adapter, MlxServerAdapter):  # T47b: records keyed by the counting identity
                adapter.counting_records = lambda identity: basis(self.verifications.latest(identity))
                adapter.on_contradiction = lambda request: self._contradicted(name, request)
            elif isinstance(adapter, LamqAdapter):
                launcher = self.lamq_models
                if (launcher and launcher.binding_name == name and launcher.started
                        and launcher.started.model == adapter.folder):
                    child = launcher.process
                    adapter.same_child = lambda: launcher.process is child and launcher.running()
                adapter.on_contradiction = self._lamq_contradicted
            self._adapters[name] = adapter
        return self._adapters[name]

    def _counting_identity(self, name: str, identity: ModelIdentity) -> ModelIdentity:
        launcher = self.local_models
        return launcher.counting_identity(identity) if launcher and launcher.binding_name == name else identity

    def detecting(self, name: str) -> LlamaServerAdapter | None:
        """The binding's adapter, when it detects its model from llama-server (T13a)."""
        adapter = self.adapter(name)
        return adapter if isinstance(adapter, LlamaServerAdapter) and adapter.detects else None

    async def reset_cache(self, name: str) -> list[str]:
        """Erase a llama-server binding's slot cache. The lines to show: each slot's outcome, then what
        the erase does not clear."""
        adapter = self.adapter(self.binding(name).name)
        if not isinstance(adapter, LlamaServerAdapter):
            raise ConfigError("/reset-cache needs a llama-server binding")
        return await adapter.erase_slots() + ["a RAM prompt cache (--cache-ram), if enabled, is not cleared by this"]

    def _known_without_runtime(self, name: str) -> bool:
        """T34: whether a llama-server binding's model and limits are known without asking the server: named
        in the config, or (a detecting binding) read earlier in this process and fit for its turns. False
        for a binding whose preparation asks no runtime: nothing is skipped for it."""
        adapter = self.adapter(name)
        if not isinstance(adapter, LlamaServerAdapter):
            return False
        return not adapter.detects or (adapter.identity is not None and adapter.unfit is None)

    def identity(self, name: str) -> ModelIdentity | None:
        """The model a detecting binding last read from the server; None for other bindings."""
        adapter = self.detecting(name)
        return None if adapter is None else adapter.identity

    def mlx(self, name: str) -> MlxServerAdapter | None:
        """The binding's adapter, when it serves an MLX model folder (T47a)."""
        adapter = self.adapter(name)
        return adapter if isinstance(adapter, MlxServerAdapter) else None

    def _record_identity(self, name: str) -> ModelIdentity | None:
        """The loaded llama-server model or MLX folder to record for the turn and its attempts."""
        adapter = self.adapter(name)
        if isinstance(adapter, (MlxServerAdapter, LamqAdapter)):
            return adapter.identity
        return self.identity(name)

    def notes(self, name: str) -> list[str] | None:
        """The binding's startup notes, or None if it has not been prepared in this process."""
        return self._notes.get(name)

    async def prepare(self, name: str) -> list[str]:
        """Check the binding's runtime once per process; a failure is not cached, so it is checked again. A
        detecting binding reads /props again on every call, and an MLX binding checks its server and folder again
        (T47a); a change of model is kept for the next answer."""
        try:
            adapter = self.adapter(name)
            if name not in self._notes or isinstance(adapter, LamqAdapter):
                self._notes[name] = await adapter.prepare()
                return self._notes[name]
            refreshing = self.detecting(name) or self.mlx(name)
            if refreshing is not None:
                notice = await refreshing.refresh()
                if notice is not None:
                    self._notices.setdefault(name, []).append(notice)
                self._notes[name] = refreshing.notes  # its counting note follows the basis resolved just now
            elif isinstance(adapter, LlamaServerAdapter):
                self._notes[name] = adapter.notes  # named in config: no request; the note follows a contradiction
            return self._notes[name]
        except (LlamaServerError, MlxServerError, LamqServerError) as exc:
            launcher = self.launchers.get(self.bindings[name].runtime)
            exited = launcher.exit_note() if launcher and launcher.binding_name == name else None
            if exited is None:
                raise
            raise type(exc)(f"{exc} ({exited})") from None

    def _contradicted(self, name: str, request: ChatRequest) -> None:
        """A report contradicted an exact count on a detecting binding: mark the model's verification record."""
        try:
            self.verifications.contradict(request)
        except StoreError:
            pass  # the session is demoted to estimate either way; the record is checked again on the next read
        adapter = self.detecting(name) or self.mlx(name)
        if adapter is not None:
            adapter.resolve_counting_basis()

    def _lamq_contradicted(self, record_id: str, request: ChatRequest) -> None:
        # The adapter already demoted admission. A store error must not discard the streamed answer.
        with contextlib.suppress(StoreError):
            self.verifications.contradict_record(record_id, request)
        if request.binding_name in self._adapters:
            self._notes[request.binding_name] = self._adapters[request.binding_name].notes

    async def verify_counting(self, name: str) -> VerificationRecord:
        """Run T2n's probes on the loaded model of a detecting binding and store the outcome. Holds the local
        pool; refused while an answer, a maintenance call, or another verification holds it."""
        binding = self.binding(name)
        if binding.mlx is not None:
            return await self._verify_folder(name, binding)
        if not binding.detects:
            source = None if binding.llama_server is None else binding.llama_server.input_counting_source
            raise ConfigError(f"binding {name!r} names its model in config"
                              + (f" (counting qualified by {source})" if source else "")
                              + "; Verify counting is for a binding with model.detect = true")
        local = destination_of(binding).local
        if local:
            self.pool.claim_verification(name)
        try:
            await self.prepare(name)
            adapter = self.detecting(name)
            probed = adapter.identity
            counting_identity = self._counting_identity(name, probed)
            probes, dispatches = await adapter.verify_counting()
            await self.prepare(name)  # the record must name the model that answered the probes
            if (adapter.identity is None or adapter.identity.key != probed.key
                    or self._counting_identity(name, adapter.identity).key != counting_identity.key):
                raise VerificationIncomplete(f"the loaded model changed during the check "
                                             f"({adapter.identity.change_from(probed)})", dispatches)
            record = self.verifications.record(name, counting_identity, probes, dispatches)
            adapter.resolve_counting_basis(verified_now=True)
            self._notes[name] = adapter.notes  # the counting note says what this check found
            return record
        finally:
            if local:
                self.pool.release_verification()

    async def _verify_folder(self, name: str, binding: Binding) -> VerificationRecord:
        """Compare fixed probes with streamed usage under the same lock as chat and model switching."""
        local = destination_of(binding).local
        if local:
            self.pool.claim_verification(name)
        try:
            await self.prepare(name)
            adapter = self.adapter(name)
            if isinstance(adapter, LamqAdapter):
                owned = adapter.same_child()
                probes, dispatches = await adapter.verify_counting()
                try:
                    await self.prepare(name)
                except LamqServerError as exc:
                    raise VerificationIncomplete(str(exc), dispatches) from None
                if owned and not adapter.same_child():
                    raise VerificationIncomplete("the lamq process changed during the check", dispatches)
                record = self.verifications.record(name, adapter.identity, probes, dispatches, runtime="lamq")
                qualified = record.outcome == "exact" and owned
                reason = record.basis
                if record.outcome == "exact" and not owned:
                    reason = "probes matched on an attached server; load in Models and verify to qualify admission"
                adapter.set_counting_result(record.id if qualified else None, reason)
                self._notes[name] = adapter.notes
                return record
            before = adapter.counting_identity()
            probes, dispatches = await adapter.verify_counting()
            await self.prepare(name)  # the folder read again: the record must name what answered the probes
            after = adapter.counting_identity()
            # Verification can discover the build for the first time. All on-disk inputs must still match.
            if before is None or after is None or dataclasses.replace(before, build=after.build).key != after.key:
                raise VerificationIncomplete("the model folder changed on disk during the check", dispatches)
            record = self.verifications.record(name, after, probes, dispatches, runtime="mlx")
            adapter.resolve_counting_basis(verified_now=True)
            self._notes[name] = adapter.notes  # the counting note says what this check found
            return record
        finally:
            if local:
                self.pool.release_verification()

    # --- models `serve` loads (T13b) ----------------------------------------------------

    async def load_model(self, path: str, *, thinking=None) -> tuple[LocalModel, list[str], str | None]:
        """Validate both ports and the selection before replacing an owned child. Hold the pool through rebind."""
        if not self.launchers:
            raise LoadRefused("no model can be loaded here: configure [local_models], [mlx_models] or [lamq_models] and use serve")
        self.pool.claim_load(f"loading {Path(path).name}")
        try:
            locker = self.folder_launcher or self.local_models
            lock = locker.switch_lock() if locker else contextlib.nullcontext()
            with lock:
                # Prefer the validated packed format if a folder also contains ordinary MLX weights.
                model = next((m for launcher in reversed(self.launchers.values()) for m in launcher.models()[0]
                              if m.path == path), None)
                if model is None:
                    raise LoadRefused(f"{path!r} is not in the model list under the configured folders")
                launcher = self.launchers[model.runtime]
                peers = [m for m in self.launchers.values() if m is not launcher]
                from chat_harness.thinking import ThinkingChoice, template_args

                thinking = thinking or ThinkingChoice()
                lines = await launcher.load(model, peers=peers, thinking=thinking)
                self._revoke_preview(None)
                for peer in peers:
                    pname = peer.binding_name
                    self._adapters.pop(pname, None)
                    self._notes.pop(pname, None)
                    self._notices.pop(pname, None)
                    if peer.binding.mlx is not None:
                        self.bindings[pname] = peer.binding
                name = launcher.binding_name
                if launcher.binding.mlx is not None:
                    # A fresh process needs a fresh adapter even when a folder of the same name was loaded.
                    base = launcher.binding
                    self.bindings[name] = base.model_copy(update={
                        "mlx": base.mlx.model_copy(update={"model_folder": model.path,
                            "chat_template_args": template_args(base.mlx.chat_template_args, thinking)
                            if model.runtime == "mlx" else base.mlx.chat_template_args}),
                        "model": base.model.model_copy(update={"model_id": model.name}),
                    })
                # A reload can change rendering with identical model metadata. Drop native count caches too.
                previous_adapter = self._adapters.get(name)
                previous_identity = previous_adapter.identity if isinstance(previous_adapter, LlamaServerAdapter) else None
                self._adapters.pop(name, None)
                self._notes.pop(name, None)
                if launcher.binding.mlx is not None:
                    self._notices.pop(name, None)
                try:
                    await self.prepare(name)
                except HarnessError as exc:
                    return model, lines, str(exc)
                identity = self._record_identity(name)
                if identity is None or identity.model_path != model.path:
                    raise LoadRefused(f"{launcher.server_name} at {launcher.root_url} reports "
                                      f"{'no model' if identity is None else identity.file_name}, not {model.name}")
                if previous_identity is not None and not identity.serves(previous_identity):
                    self._notices.setdefault(name, []).append(identity.change_from(previous_identity))
                return model, lines, None
        finally:
            self.pool.release_load()

    async def unload_model(self, binding: str | None = None) -> list[str]:
        """Stop the app-owned running local server and forget its cached runtime state."""
        if binding is not None:
            managed = next((m for m in self.launchers.values() if m.binding_name == binding), None)
            if managed is None:
                raise LoadRefused("no managed server for this binding")
            if not managed.running():
                raise LoadRefused(f"no app-started {managed.server_name} is currently running")
        else:
            managed = next((m for m in self.launchers.values() if m.running()), None)
            if managed is None:
                raise LoadRefused("no app-started local model is currently running")
        self.pool.claim_load(f"unloading {managed.server_name}")
        try:
            with managed.switch_lock():
                lines = await managed._stop_owned()
            self._revoke_preview(None)
            name = managed.binding_name
            if managed.binding.mlx is not None:
                self.bindings[name] = managed.binding
            self._adapters.pop(name, None)
            self._notes.pop(name, None)
            self._notices.pop(name, None)
            return lines
        finally:
            self.pool.release_load()

    async def stop_external_server(self, binding: str | None = None, *, expected_pid: int | None = None) -> list[str]:
        """Stop one explicitly confirmed external local server after runtime ownership checks."""
        if binding is not None:
            managed = next((m for m in self.launchers.values() if m.binding_name == binding), None)
            if managed is None:
                raise LoadRefused("no managed server for this binding")
        else:
            managed = None
        self.pool.claim_load("stopping external server" if managed is None else f"stopping external {managed.server_name}")
        try:
            if managed is None:
                answering = []
                for candidate in self.launchers.values():
                    if candidate.running():
                        continue
                    ok, _ = await candidate.probe()
                    if ok:
                        answering.append(candidate)
                if not answering:
                    raise LoadRefused("no external local server is currently answering")
                if len(answering) > 1:
                    raise LoadRefused("multiple external local servers are answering; choose one explicitly")
                managed = answering[0]
            with managed.switch_lock():
                lines = await managed.stop_external(expected_pid=expected_pid)
            self._revoke_preview(None)
            name = managed.binding_name
            if managed.binding.mlx is not None:
                self.bindings[name] = managed.binding
            self._adapters.pop(name, None)
            self._notes.pop(name, None)
            self._notices.pop(name, None)
            return lines
        finally:
            self.pool.release_load()

    async def stop_earlier_server(self, binding: str | None = None) -> list[str]:
        managed = next((m for m in self.launchers.values() if m.binding_name == binding), None) if binding else (
            self.local_models or self.folder_launcher)
        if managed is None:
            raise LoadRefused("no managed server for this binding")
        self.pool.claim_load(f"stopping {managed.server_name}")
        try:
            locker = self.folder_launcher or self.local_models
            lock = locker.switch_lock() if locker else contextlib.nullcontext()
            with lock:
                return await managed.stop_earlier()
        finally:
            self.pool.release_load()

    # --- data policy -----------------------------------------------------------------

    def require_destination(self, conversation_id: str, binding: Binding) -> Destination:
        destination = destination_of(binding)
        if destination.local or self.store.has_grant(conversation_id, destination.host):
            return destination
        if self.store.last_turn(conversation_id) is None:
            return destination  # the first turn creates its grant when it is admitted
        raise DestinationNotGranted(conversation_id, destination.host)

    # --- turns ---------------------------------------------------------------------------

    # --- a file attached to the next message (T27) -------------------------------------------

    def attach(self, conversation_id: str, name: str, data: bytes) -> Attachment:
        """Read a file for the conversation's next message. It replaces one already waiting. The text is
        kept in memory only, for ATTACHMENT_TTL_S; the bytes are not kept at all."""
        upload = self.begin_upload(conversation_id)
        try:
            return self.hold(conversation_id, self.read_file(name, data), upload)
        finally:
            self.finish_upload(conversation_id, upload)

    def begin_upload(self, conversation_id: str, owner: str = "") -> object:
        self._require_conversation(conversation_id)
        self.store.require_regular_chat(conversation_id)
        self.store.release_upload_cleanup(conversation_id, except_upload=owner)
        token = object()
        self._uploading[conversation_id] = token
        return token

    def finish_upload(self, conversation_id: str, token: object) -> None:
        if self._uploading.get(conversation_id) is token:
            del self._uploading[conversation_id]

    def read_file(self, name: str, data: bytes) -> Attachment:
        """The file as an attachment. Touches no store, so the API reads a large file in a worker thread."""
        if self.web is None:
            raise AttachmentRefused("attaching a file needs a [web] section: its passage size and file size bound "
                                    "are set there")
        return read_attachment(name, data, passage_words=self.web.settings.passage_words,
                               max_bytes=self.web.settings.local_max_file_bytes,
                               keep_code=self.web.settings.file_code == "kept")  # T35

    def hold(self, conversation_id: str, attachment: Attachment, upload: object) -> Attachment:
        self._require_conversation(conversation_id)
        self._sweep_attachments()
        if self._uploading.get(conversation_id) is not upload:
            raise AttachmentRefused("this file was replaced or removed before it finished reading")
        self.store.release_upload_cleanup(conversation_id)
        self._attachments[conversation_id] = (attachment, self._clock() + ATTACHMENT_TTL_S)
        return attachment

    def _sweep_attachments(self) -> None:
        """Drop every file that has waited too long, whichever conversation it was read for: a conversation
        nobody returns to must not keep its file's text in memory until the process ends."""
        now = self._clock()
        for conversation_id in [c for c, (_, until) in self._attachments.items() if now >= until]:
            del self._attachments[conversation_id]

    def attachment(self, conversation_id: str) -> Attachment | None:
        """The file waiting for the conversation's next message, if it has not waited too long."""
        self._sweep_attachments()
        held = self._attachments.get(conversation_id)
        return None if held is None else held[0]

    def detach(self, conversation_id: str) -> bool:
        self._uploading.pop(conversation_id, None)
        self.store.release_upload_cleanup(conversation_id)
        return self._attachments.pop(conversation_id, None) is not None

    def _require_attachable(self, binding: Binding, policy: ContextPolicy | None = None) -> None:
        """An attached file's text goes to a local binding only (T27, as the library's, D30), and needs the
        evidence allowance its passages are fitted to. Refused before anything is sent or stored."""
        destination = destination_of(binding)
        if not destination.local:
            raise AttachmentRefused(
                f"{binding.name} sends to {destination.host}, and an attached file's text stays on this machine. "
                "Nothing was sent. Choose a local model, or remove the file")
        if self.web is None:
            raise AttachmentRefused("attaching a file needs a [web] section")
        if policy is not None and policy.evidence_limit_tokens is None:
            raise AttachmentRefused(f"{binding.name} has no evidence allowance (execution.evidence_limit_tokens), "
                                    "which an attached file's passages are fitted to. Nothing was sent")

    async def new_turn(self, conversation_id: str, text: str, binding_name: str | None = None, *,
                       on_stage: Stage | None = None, attachment: Attachment | None = None, edit_file_id: str | None = None, auto_workspace: bool = False) -> Turn:
        """A claimed, admitted turn ready to dispatch. Release it with `release` (or run it with `start`).
        `on_stage` (T17c) is told what a turn with web work is doing before the model is called: "library",
        "searching", "reading", "searching_again", "waiting" (for the model, T28) and "fitting". A turn
        without web work reports no stage. `attachment` (T27): the file sent with this message; a hosted
        binding refuses it before anything else happens."""
        binding = self.binding(binding_name)
        binding.check_limits()
        self._require_conversation(conversation_id)
        self.store.require_regular_chat(conversation_id)
        if attachment is not None:
            self._require_attachable(binding)
        await self._claim(conversation_id, binding)
        try:
            self.require_destination(conversation_id, binding)
            # T27: a message with a file is about the file; the controller computes nothing for it.
            workspace_file = None
            if edit_file_id is not None:
                current_file = self.store.combined_files.get(conversation_id, edit_file_id)
                workspace_file = (current_file["name"], current_file["revision"], current_file["body"])
            computed = None if attachment is not None or edit_file_id is not None else self._computed(conversation_id, text)
            # T34 (D36): an answer the controller computes is sent to no model, so its turn asks llama-server
            # nothing, up or down: it is admitted on the model and limits this process already knows.
            unasked = computed is not None and self._known_without_runtime(binding.name)
            if not unasked:
                try:
                    await self.prepare(binding.name)
                except LlamaServerError as exc:
                    if computed is None:
                        raise
                    raise LlamaServerError(
                        f"{exc} The controller computed this answer ({computed.kind}), but {binding.name} has "
                        "read no model in this run, so the turn has no model or limits to record. Load a model, "
                        "or use a binding whose model is named in the config.") from None
            binding = self.adapter(binding.name).binding  # a detecting binding, fitted to the loaded model
            policy = binding.context_policy()  # new turns are admitted under these limits
            if attachment is not None:
                self._require_attachable(binding, policy)
            if computed is None:
                web, lent = await self._web_for(binding, conversation_id, text, policy, on_stage, attachment,
                                                edit_file_id is not None, workspace_file=workspace_file)
                if lent:  # T28: another answer may have run meanwhile; admit under the model loaded now
                    await self.prepare(binding.name)
                    binding = self.adapter(binding.name).binding
                    policy = binding.context_policy()
                if web.runs and on_stage is not None:
                    on_stage("fitting", {})
            else:  # T25: the controller answers; nothing is searched, fetched or read from the library
                mode = self.store.get_conversation(conversation_id).web_mode
                web = WebTurn(skipped(mode, f"the controller computed the answer ({computed.kind}); nothing was "
                                            "searched" + ("; llama-server was not asked" if unasked else "")),
                              self._now(), None if self.web is None else self.web.settings.timezone)
            # Pack before admitting, so a message that cannot fit leaves nothing behind.
            try:
                # A controller-only answer has no prompt to send to lamq's counting endpoints.
                estimate_locally = unasked or (computed is not None and binding.runtime == "lamq")
                pack = await self._pack(binding, conversation_id, text, policy, before_seq=None, web=web,
                                        count=_estimate if estimate_locally else None, workspace_file=workspace_file)
            except ContextRefused as exc:
                if web.route.search and web.search_status != "not_run":  # the pre-fit check should prevent this
                    raise ContextRefused(f"{exc} Note: the message's query had already been sent to "
                                         f"{web.provider_host} before this refusal.") from None
                raise
            workspace_base_revision = None if workspace_file is None else workspace_file[1]
            workspace_auto_capture = bool(
                auto_workspace and edit_file_id is None and self.store.combined_files.active_file(conversation_id) is None
            )
            cue = None if self.maintenance.extraction is None else extraction.cue(text)
            record = self.store.admit_turn(conversation_id, text, binding, context=policy, web=WebRecord.of(pack),
                                           evidence=pack, extraction_cue=cue,
                                           identity=self._record_identity(binding.name),
                                           workspace_file_id=edit_file_id,
                                           workspace_base_revision=workspace_base_revision,
                                           workspace_auto_capture=workspace_auto_capture)
            if cue is not None:
                self.maintenance.wake()
            held = self._attachments.get(conversation_id)
            if attachment is not None and held is not None and held[0] is attachment:
                del self._attachments[conversation_id]  # it went with this turn; the next message has none
            return self._turn(binding, record, pack, prior_attempts=0, computed=computed,
                                  workspace_file_id=edit_file_id,
                                  workspace_base_revision=workspace_base_revision,
                                  workspace_base_name=None if workspace_file is None else workspace_file[0],
                                  workspace_base_body=None if workspace_file is None else workspace_file[2],
                                  workspace_auto_capture=workspace_auto_capture)
        except BaseException:
            self._release(conversation_id)
            raise

    async def continue_code_turn(self, conversation_id: str, source_turn_id: str, answer_message_id: str,
                                 binding_name: str | None = None) -> Turn:
        """Admit one cross-runtime turn that continues a truncated code block without searching the web."""
        record = self._require_conversation(conversation_id)
        self.store.require_regular_chat(conversation_id)
        if record.archived_at is not None:
            raise ContinueRefused("unarchive the conversation before continuing code")
        try:
            source = self.store.get_turn(source_turn_id)
        except StoreError:
            raise ContinueRefused("the selected answer is unavailable to continue") from None
        if source.conversation_id != conversation_id or source.answer_message_id != answer_message_id or source.answer_text is None:
            raise ContinueRefused("the selected answer is unavailable to continue")

        source_meta = None
        edit_file_id = base_rev = base_name = None
        partial_body = None
        lang = ""
        turn_files = self.store.combined_files.turn_revisions(conversation_id)
        if source.id in turn_files:
            f = self.store.combined_files.get(conversation_id, turn_files[source.id]["file_id"])
            if not is_complete_html_document(f["body"]):
                lang, partial_body = "html", f["body"]
                edit_file_id, base_rev, base_name = f["id"], f["revision"], f["name"]
        if partial_body is None:
            found = truncated_code_block(source.answer_text)
            if found is None:
                raise ContinueRefused("the selected answer has no truncated code block to continue")
            block_idx, lang, partial_body = found
            source_meta = {"turn_id": source.id, "answer_message_id": answer_message_id, "block_index": block_idx,
                           "language": lang or None}

        binding = self.binding(binding_name)
        binding.check_limits()
        await self._claim(conversation_id, binding)
        try:
            self.require_destination(conversation_id, binding)
            await self.prepare(binding.name)
            binding = self.adapter(binding.name).binding
            policy = binding.context_policy()
            mode = self.store.get_conversation(conversation_id).web_mode
            web = WebTurn(skipped(mode, "continuing a truncated code block: the message is not searched"),
                          self._now(), None if self.web is None else self.web.settings.timezone)
            user_text = f"Continue truncated {lang or 'code'} block"
            pack = await self._pack(binding, conversation_id, user_text, policy, before_seq=None, web=web,
                                    code_continuation=(lang, partial_body))
            cue = None if self.maintenance.extraction is None else extraction.cue(user_text)
            admitted = self.store.admit_turn(conversation_id, user_text, binding, context=policy, web=WebRecord.of(pack),
                                             evidence=pack, extraction_cue=cue,
                                             identity=self._record_identity(binding.name),
                                             workspace_file_id=edit_file_id,
                                             workspace_base_revision=base_rev,
                                             workspace_auto_capture=False)
            if cue is not None:
                self.maintenance.wake()
            return self._turn(binding, admitted, pack, prior_attempts=0,
                              workspace_file_id=edit_file_id,
                              workspace_base_revision=base_rev,
                              workspace_base_name=base_name,
                              workspace_base_body=partial_body if edit_file_id else None,
                              workspace_auto_capture=False,
                              code_continue_lang=lang,
                              code_continue_body=partial_body,
                              code_continue_source=source_meta)
        except BaseException:
            self._release(conversation_id)
            raise

    def continuation_model(self, name: str) -> str | None:
        launcher = self.local_models
        binding = self.bindings.get(name)
        if (launcher and binding and binding.llama_server and binding.llama_server.continuations
                and launcher.qualified_for_continue(binding, self.identity(name))):
            return launcher.loaded_gguf
        return None

    def can_continue(self, record: TurnRecord, attempts: Sequence[AttemptRecord]) -> bool:
        if (not record.budget.max_continuations or record.runtime != "llama-server" or not record.answer_text
                or len(attempts) >= record.budget.max_attempts or any(a.status == "dispatched" for a in attempts)
                or sum(a.continuation_parent_id is not None for a in attempts) >= record.budget.max_continuations):
            return False
        parent = next((a for a in attempts if a.id == record.answer_attempt_id), None)
        return bool(parent and parent.finish_reason == "length" and parent.base_messages_fingerprint
                    and parent.base_messages_fingerprint.startswith("messages-v1:")
                    and parent.producing_gguf_fingerprint
                    and parent.producing_gguf_fingerprint == self.continuation_model(record.binding_name))

    def _continuation_guard(self, record: TurnRecord, target: ContinueTarget) -> tuple[AttemptRecord, Callable[[], None]]:
        attempts = self.store.attempts(record.id)
        if not self.can_continue(record, attempts):
            raise ContinueRefused("this cutoff, launch or remaining continuation allowance does not qualify")
        parent = next(a for a in attempts if a.id == target.attempt_id)
        launcher = self.local_models
        child, argv = launcher.process, tuple(launcher.started.argv)
        identity = self.identity(record.binding_name)

        def recheck() -> None:
            current = self.identity(record.binding_name)
            if (child is not launcher.process or not launcher.started or tuple(launcher.started.argv) != argv
                    or current is None or not identity.serves(current)
                    or self.continuation_model(record.binding_name) != parent.producing_gguf_fingerprint):
                raise ContinueRefused("the qualified serving instance changed before dispatch")

        return parent, recheck

    async def retry_turn(self, conversation_id: str, binding_name: str | None = None,
                         *, continuation: ContinueTarget | None = None) -> Turn:
        """The conversation's last turn, claimed, for another attempt on its own binding."""
        self._require_conversation(conversation_id)
        self.store.require_regular_chat(conversation_id)
        record = self.store.last_turn(conversation_id)
        if record is None:
            raise RetryRefused("nothing to retry")
        binding = self.bindings.get(binding_name or record.binding_name)
        # A detecting binding's turn may be retried on whatever model is loaded now, within its frozen limits.
        if binding is None or record.binding_name != binding.name or (
                not binding.detects and record.model_id != binding.model.model_id):
            raise RetryRefused(
                f"the last turn was admitted on {record.binding_name} ({record.model_id}) and can only be retried "
                "there; send a new message to start a new turn"
            )
        if continuation:
            if (record.answer_message_id != continuation.answer_message_id or record.answer_attempt_id != continuation.attempt_id
                    or record.runtime != "llama-server" or not record.budget.max_continuations or not destination_of(binding).local
                    or not self.local_models or self.local_models.binding_name != binding.name or not self.local_models.running()):
                raise ContinueRefused("Continue requires the latest kept cutoff on a qualified local llama-server")
        historical_mlx = record.runtime is None and any(a.runtime == "mlx" for a in self.store.attempts(record.id))
        if "lamq" in (record.runtime, binding.runtime) and record.runtime != binding.runtime:
            raise RetryRefused("the original runtime differs from this binding; send a new message")
        if record.runtime in ("mlx", "lamq") or historical_mlx or binding.mlx is not None:
            if binding.mlx is None or record.mlx_folder != str(Path(binding.mlx.model_folder).resolve()):
                raise RetryRefused("the original MLX folder cannot be confirmed for this retry; send a new message")
        if record.context is None:
            raise RetryRefused("the last turn was stored before context admission (T6) and cannot be retried; "
                               "send a new message")
        destination = destination_of(binding).label
        if record.destination is not None and record.destination != destination:
            raise RetryRefused(
                f"the last turn was admitted for {record.destination}, but {binding.name} now sends to "
                f"{destination}; send a new message to start a new turn"
            )
        if record.attempts >= record.budget.max_attempts:
            raise AttemptCeilingReached(
                f"attempt ceiling reached ({record.attempts}/{record.budget.max_attempts}) for turn {record.id}"
            )
        await self._claim(conversation_id, binding)
        try:
            self.require_destination(conversation_id, binding)  # a revoked grant also refuses retries
            await self.prepare(binding.name)
            binding = self.adapter(binding.name).binding
            capacity = binding.model.context_limit_tokens
            if binding.mlx is not None and record.context.working_limit_tokens > capacity:
                raise RetryRefused(f"the frozen working limit exceeds this MLX binding's current capacity of "
                                   f"{capacity} tokens; send a new message")
            if binding.detects and record.context.working_limit_tokens > capacity:
                raise RetryRefused(
                    f"the last turn was admitted with a working limit of {record.context.working_limit_tokens} "
                    f"tokens, but llama-server now serves {self.identity(binding.name).file_name} with a slot "
                    f"context of {capacity}; send a new message to start a new turn"
                )
            check_launch = None
            if continuation:
                parent, check_launch = self._continuation_guard(record, continuation)
            workspace_file = None
            if record.workspace_file_id is not None:
                if record.workspace_base_revision is None:
                    raise RetryRefused("this turn's workspace file revision is unavailable; send a new message")
                rev = self.store.combined_files.get_revision(
                    conversation_id, record.workspace_file_id, record.workspace_base_revision
                )
                if rev is None:
                    raise RetryRefused("the workspace file for this turn is unavailable; send a new message")
                workspace_file = (rev["name"], rev["revision"], rev["body"])
            web = self._retried_web(record)
            pack = await self._pack(
                binding, conversation_id, record.user_text, record.context, before_seq=record.seq, web=web,
                workspace_file=workspace_file,
            )
            if continuation:
                if base_fingerprint(pack.messages) != parent.base_messages_fingerprint:
                    raise ContinueRefused("the packed base changed since the cutoff")
                messages = (*pack.messages, Message(Role.ASSISTANT, record.answer_text))
                adapter = self.detecting(binding.name)
                count = await require_fit(adapter.count_continuation, record.context, messages)
                pack = dataclasses.replace(pack, messages=messages, input_count=count)
                await self.prepare(binding.name)  # read /props again after counting, under the generation claim
                check_launch()
            return self._turn(
                binding, record, pack, prior_attempts=record.attempts, continuation=continuation,
                check_launch=check_launch,
                workspace_file_id=record.workspace_file_id,
                workspace_base_revision=record.workspace_base_revision,
                workspace_base_name=None if workspace_file is None else workspace_file[0],
                workspace_base_body=None if workspace_file is None else workspace_file[2],
                workspace_auto_capture=record.workspace_auto_capture,
            )
        except BaseException:
            self._release(conversation_id)
            raise

    def release(self, turn: Turn) -> None:
        self._release(turn.conversation_id)

    async def _pack(
        self,
        binding: Binding,
        conversation_id: str,
        text: str,
        policy: ContextPolicy,
        *,
        before_seq: int | None,
        web: WebTurn | None,
        count: Callable[[Sequence[Message]], Awaitable[TokenCount]] | None = None,
        workspace_file: tuple[str, int, str] | None = None,
        code_continuation: tuple[str, str] | None = None,
    ) -> Pack:
        """`count` (T34): how the request is counted when the binding's own counting must not be asked."""
        conversation = self.store.get_conversation(conversation_id)
        history = self.store.exchanges(conversation_id, before_seq=before_seq, as_sent=True)
        memory, excluded = self._memory_for(conversation, binding, text, policy)
        exemplars, exemplars_excluded = self._exemplars_for(conversation, binding, text, policy, excluded)
        pins, pins_excluded = self._pins_for(conversation, binding, policy)  # T44: read again on every pack
        if pins:  # a pinned note goes in its own block, never also as a retrieved one
            pinned = {item.id for item in pins}
            memory = [item for item in memory if item.id not in pinned]
        adapter = self.adapter(binding.name)
        # T18: a turn with no web block, after an answer that cited a stored source, carries the no-lookup note.
        # A retry repacks under the same rule (its earlier turns are the same).
        note = (self.source_guards and not (web is not None and web.runs)
                and self.store.cites_stored_source(conversation_id, before_seq=before_seq))
        stepped = self.context.history_window == "stepped"
        return await pack_context(
            count or adapter.count_input, policy, system=conversation.system_prompt, history=history, current=text,
            memory=memory, memory_excluded=excluded, exemplars=exemplars, exemplars_excluded=exemplars_excluded,
            pins=pins, pins_excluded=pins_excluded, web=web, no_lookup_note=note,
            coverage_trigger="off" if self.web is None else self.web.settings.coverage_trigger,  # D29 (T19)
            corroboration="off" if self.web is None else self.web.settings.corroboration,  # D31 (T22)
            history_window=self.context.history_window, history_step=self.context.history_step,  # T29
            history_floor=self._history_floor(conversation_id, before_seq) if stepped else 0,
            history_digest=self.context.history_digest,
            evidence_fit=self.context.evidence_fit,  # D41 (T39)
            workspace_file=workspace_file,
            code_continuation=code_continuation,
        )

    def _history_floor(self, conversation_id: str, before_seq: int | None) -> int:
        """How many exchanges the turn before this one left out, from its last attempt's record (T29)."""
        turns = [t for t in self.store.turns(conversation_id) if before_seq is None or t.seq < before_seq]
        if not turns:
            return 0
        return next((a.context_left_out for a in reversed(self.store.attempts(turns[-1].id))
                     if a.context_left_out is not None), 0)

    def _subject(self, conversation_id: str) -> str | None:
        """The name a pronoun in the next message stands for (T30): the longest name among the previous
        turn's recorded key terms that went to the search provider in `last.web.query` (D33). None otherwise."""
        last = self.store.last_turn(conversation_id)
        if last is None or last.web is None or not last.web.searched or not last.web.query or not last.web.coverage:
            return None
        folded_query = plain(last.web.query.casefold())
        names = [
            t["text"] for t in last.web.coverage.get("terms", ())
            if t.get("kind") == "name" and (pat := phrase_pattern(t["text"])) is not None and pat.search(folded_query)
        ]
        return max(names, key=len) if names else None

    def _route(self, conversation: ConversationRecord, binding: Binding, text: str, policy: ContextPolicy,
               attachment: Attachment | None = None, workspace_editing: bool = False) -> Route:
        routed = self._route_web(conversation, binding, text, policy)
        if (attachment is None and not workspace_editing) or not routed.search:
            return routed
        # T27: the question is about the file. Its message is searched only when it asks for a search or
        # Web is On; a URL in it is still fetched.
        if routed.mode is WebMode.ON or asks_for_search(text):
            return routed
        urls = "; the supplied URL is fetched" if len(routed.urls) == 1 else (
            "; the supplied URLs are fetched" if routed.urls else "")
        why = ("a file is attached" if attachment is not None
               else "an active workspace file is open for editing")
        return dataclasses.replace(
            routed, search=False, query=None, subject=None,
            reason=f"{why}: the message is not searched unless it asks for a search or Web is On" + urls)

    def _route_web(self, conversation: ConversationRecord, binding: Binding, text: str,
                   policy: ContextPolicy) -> Route:
        mode = conversation.web_mode
        if mode is WebMode.OFF:
            return skipped(mode, "off for this conversation")
        if self.web is None:
            return skipped(mode, "web search is not configured (no [web] section)")
        if not self.web.settings.enabled:  # T21: nothing leaves the machine; a supplied URL is not fetched either
            return skipped(mode, "offline: local documents only ([web] enabled = false)")
        if policy.evidence_limit_tokens is None:
            return skipped(mode, f"{binding.name} has no evidence allowance (execution.evidence_limit_tokens)")
        subject = self._subject(conversation.id) if self.web.settings.pronoun_subject else None
        routed = route(text, mode, max_query_chars=self.web.settings.max_query_chars,
                       query_form=self.web.settings.query_form, subject=subject)
        missing = self.web.client.missing_key()
        if routed.search and missing:  # configuration, not a failed search: nothing is sent, D9 does not apply
            # No query, so no subject either (T30): the library is then asked by the message's own cue or not at all.
            routed = dataclasses.replace(routed, search=False, query=None, subject=None,
                                         reason=f"{routed.reason}; not searched: {missing}")
        return routed

    def _library_for(self, conversation: ConversationRecord, binding: Binding, text: str,
                     policy: ContextPolicy, routed: Route | None = None) -> str | None:
        """Whether this turn reads the local library (T21, DECISIONS D30): a key of `LIBRARY_STATUS`, or None
        when no library is configured. Library text goes to a local binding only; the rule is here, not in
        a prompt. Web mode Off still reads it: Off means no query leaves the machine, and the library is on
        the machine; whether the message calls for a lookup is then decided by Auto's rules (D10)."""
        if self.web is None or self.web.library is None:
            return None
        if not destination_of(binding).local:
            return "hosted"
        if policy.evidence_limit_tokens is None:
            return "no_allowance"
        if self.web.library.built_at() is None:
            return "no_index"
        mode = WebMode.AUTO if conversation.web_mode is WebMode.OFF else conversation.web_mode
        if routed is not None and routed.subject:  # T30: the web query names the pronoun's subject; so does this
            return "searched"
        cue = route(text, mode, max_query_chars=self.web.settings.max_query_chars).search
        return "searched" if cue else "no_cue"

    def _how_to(self, text: str, library: str | None) -> str | None:
        """T33 (D35): the how-to cue that has the library read for a message Auto's rules gave no lookup, or
        None. Only under `[web] library_cue = "procedural"`; every other reason not to read it stands."""
        if library != "no_cue" or self.web.settings.library_cue != "procedural":
            return None
        return how_to(text)

    async def _web_for(self, binding: Binding, conversation_id: str, text: str, policy: ContextPolicy,
                       on_stage: Stage | None = None, attachment: Attachment | None = None, workspace_editing: bool = False,
                       workspace_file: tuple[str, int, str] | None = None,
                       ) -> tuple[WebTurn, bool]:
        """Route the message, and run its web work and its library lookup when it has some. The second value
        is whether the local pool was lent meanwhile (T28)."""
        conversation = self.store.get_conversation(conversation_id)
        as_of = self._now()  # the turn's one instant for its temporal envelope
        routed = self._route(conversation, binding, text, policy, attachment, workspace_editing)
        library = self._library_for(conversation, binding, text, policy, routed)
        if attachment is not None and library is not None:
            library = "attached"  # T27: the question is about the file; the library is not read
        asks_how = self._how_to(text, library)
        if asks_how is not None:
            # T33: the library is read; the web route is not changed, so no query and no fetch is made. The
            # turn's stored reason says why, since `turn_library.status` has one code for a lookup that ran.
            library = "searched"
            routed = dataclasses.replace(
                routed, reason=f"{routed.reason}; the library is read for a how-to request ({asks_how!r})")
        looked = None if library is None else LibraryLookup(library)
        info = None if attachment is None else attachment.info
        if not routed.runs and library != "searched" and attachment is None:
            return WebTurn(routed, as_of, None if self.web is None else self.web.settings.timezone,
                           library=looked), False
        # Nothing goes to the search provider or a page for a message that could not be admitted. The required
        # set after web work is the message plus the web block, so the check carries the longest no-passage
        # block (T14); a real block, with or without passages, is admitted by the same allowance.
        head = (Message(Role.SYSTEM, conversation.system_prompt),) if conversation.system_prompt else ()
        probe = text + "\n\n" + WebTurn(routed, as_of, self.web.settings.timezone,
                                        library=looked, attachment=info).longest_none_block()
        if workspace_file is not None:
            probe = probe + "\n\n" + workspace_file_block(*workspace_file)
        count = self.adapter(binding.name).count_input
        pins, _ = self._pins_for(conversation, binding, policy)  # T44: required with the message, after the web block
        if pins:
            with_pins = probe + "\n\n" + pinned_block(pins)
            await require_fit_pinned(count, policy, head + (Message(Role.USER, with_pins),),
                                     head + (Message(Role.USER, probe),), len(pins))
        else:
            await require_fit(count, policy, head + (Message(Role.USER, probe),))
        # T28: the checks above ran under the pool; only the search and the page reads run without it.
        lend = self.web.settings.release_model and routed.runs and self.pool.answer == conversation_id
        if lend:
            self.pool.lend(conversation_id)
        turn = await self.web.run(routed, text, as_of=as_of, library=library == "searched", on_stage=on_stage,
                                  attached=None if attachment is None else attachment.source, attachment=info,
                                  library_floor=1 if asks_how is None else HOW_TO_FLOOR)
        if lend:
            await self.pool.take_back(
                conversation_id, None if on_stage is None else lambda: on_stage("waiting", {}))
        turn = turn if library in (None, "searched") else dataclasses.replace(turn, library=looked)
        return turn, lend

    def _retried_web(self, record: TurnRecord) -> WebTurn | None:
        """The web work a retry sends again: the passages stored at admission, never a new search."""
        stored = record.web
        if stored is None:
            return None
        as_of = dt.datetime.fromisoformat(stored.as_of_utc)
        kept = record.library  # T21: the library lookup as admitted; a retry reads no index
        library = None if kept is None else LibraryLookup(kept.status, kept.hits, kept.files, kept.index_built_at)
        had = record.attachment  # T27: the file as admitted; a retry resends its stored passages, in their order
        attachment = None if had is None else Attached(had.name or "(deleted)", had.bytes, had.sha256, had.passages)
        if not (stored.searched or stored.urls_supplied or (kept is not None and kept.searched) or had is not None):
            return WebTurn(skipped(stored.mode, stored.reason), as_of, stored.timezone, library=library)
        sent = self.store.turn_sources(record.id)
        if stored.passages_sent and len(sent) != stored.passages_sent:
            raise RetryRefused(
                "this turn's web sources were not stored (it predates evidence storage); "
                "send the message again to search again"
            )
        urls = supplied_urls(record.user_text) if stored.urls_supplied else ()
        route = Route(stored.mode, stored.searched, stored.reason, stored.query, urls,
                      subject=(stored.coverage or {}).get("subject"))  # T30: the terms stay the query's
        return WebTurn(
            route, as_of, stored.timezone, provider_host=stored.provider_host, search_status=stored.search_status,
            search_error=stored.search_error, results=stored.results, candidates=tuple(s.passage for s in sent),
            restored=True, none_reason=stored.no_source_reason, library=library, attachment=attachment,
            stored_trigger=(stored.coverage or {}).get("trigger"),  # T43: the form and rule it was decided under
            attached_whole=had is not None and had.whole,
        )

    def _memory_for(
        self, conversation: ConversationRecord, binding: Binding, text: str, policy: ContextPolicy
    ) -> tuple[list[MemoryItem], str | None]:
        """Retrieved memories for this request, or why there are none."""
        excluded = self._memory_gate(conversation, binding, policy)
        if excluded is not None:
            return [], excluded
        return self.memory.retrieve(text, project=conversation.project), None

    def _memory_gate(self, conversation: ConversationRecord, binding: Binding, policy: ContextPolicy) -> str | None:
        """Why this request may carry no saved note or pin, or None: it may. The same gates for both (T44)."""
        if not conversation.memory_enabled:
            return "off for this conversation"
        destination = destination_of(binding)
        if not destination.local and not self.store.synthetic:
            return f"stays on this machine; not sent to {destination.host}"
        if policy.memory_limit_tokens is None:
            return f"{binding.name} has no memory allowance (execution.memory_limit_tokens)"
        return None

    def _pins_for(
        self, conversation: ConversationRecord, binding: Binding, policy: ContextPolicy
    ) -> tuple[list[MemoryItem], str | None]:
        """T44: the pinned notes this request is sent, under the notes' gates, or why none is. ([], None): the
        scope has no pinned note, so there is nothing to say."""
        pins = self.memory.pins(project=conversation.project)
        if not pins:
            return [], None
        excluded = self._memory_gate(conversation, binding, policy)
        return ([], excluded) if excluded is not None else (pins, None)

    def _exemplars_for(
        self, conversation: ConversationRecord, binding: Binding, text: str, policy: ContextPolicy,
        memory_excluded: str | None,
    ) -> tuple[list[MemoryItem], str | None]:
        """The exemplars whose phrase this request covers, under the notes' gates, or why there are none."""
        if memory_excluded is not None:
            return [], memory_excluded
        if policy.exemplar_limit_tokens is None:
            return [], f"{binding.name} has no exemplar allowance (execution.exemplar_limit_tokens)"
        return applicable(self.memory.exemplars(project=conversation.project), text), None

    def _computed(self, conversation_id: str, text: str) -> Computed | None:
        """The controller's own answer to a message (T25), or None: the model answers. The clock is the web
        settings' time zone, or UTC without a [web] section."""
        if not self.computed:
            return None
        zone = "UTC" if self.web is None else self.web.settings.timezone
        now = self._now().astimezone(zoneinfo.ZoneInfo(zone))
        return compute(text, self.computed, now=now, zone=zone,
                       earlier=lambda: self.store.user_messages(conversation_id))

    def _turn(self, binding: Binding, record: TurnRecord, pack: Pack, *, prior_attempts: int,
              computed: Computed | None = None, continuation: ContinueTarget | None = None,
              document: DocumentTarget | None = None,
              check_launch: Callable[[], None] | None = None,
              workspace_file_id: str | None = None,
              workspace_base_revision: int | None = None,
              workspace_base_name: str | None = None,
              workspace_base_body: str | None = None,
              workspace_auto_capture: bool = False,
              code_continue_lang: str | None = None,
              code_continue_body: str | None = None,
              code_continue_source: dict | None = None) -> Turn:
        """A retry never passes `computed`: the second attempt of a computed turn goes to the model."""
        notices = self._notices.pop(binding.name, [])
        self.store.record_notices(record.id, prior_attempts + 1, notices)  # kept past the stream
        adapter = self.adapter(binding.name)
        if computed is not None:
            # Admission counted the hypothetical request. Only a model dispatch sends its memory attachments.
            reason = "nothing sent to a model (controller computed the answer)"
            pack = dataclasses.replace(pack, memory=(), exemplars=(), memory_excluded=reason, exemplars_excluded=reason)
            if pack.pins:  # T44: nor its pinned block
                pack = dataclasses.replace(pack, pins=(), pins_excluded=reason, pins_tokens=None)
        identity = self._record_identity(binding.name)
        producing_gguf = None
        if (record.budget.max_continuations and computed is None and identity and binding.runtime == "llama-server"
                and destination_of(binding).local and identity.file_size is not None):
            launcher = self.local_models
            producing_gguf = (launcher.loaded_gguf if launcher and launcher.binding_name == binding.name and launcher.running()
                              else gguf_fingerprint(identity.model_path))
        return Turn(
            adapter if computed is None else ComputedAdapter(adapter, computed),
            pack.messages,
            conversation_id=record.conversation_id,
            turn_id=record.id,
            budget=record.budget,
            prior_attempts=prior_attempts,
            continuation=continuation, check_launch=check_launch, document=document,
            recorder=StoreRecorder(self.store, links=self.source_guards,
                                   corroborate=self.web is not None and self.web.settings.corroboration != "off",
                                   entities=self.web is not None and self.web.settings.entity_check),
            context=pack,
            model_identity=identity,
            producing_gguf=producing_gguf,
            notices=notices,
            answered_by=None if computed is None else answered_by(computed),
            workspace_file_id=workspace_file_id,
            workspace_base_revision=workspace_base_revision,
            workspace_base_name=workspace_base_name,
            workspace_base_body=workspace_base_body,
            workspace_auto_capture=workspace_auto_capture,
            code_continue_lang=code_continue_lang,
            code_continue_body=code_continue_body,
            code_continue_source=code_continue_source,
        )

    # --- settings changed while the app runs (T31) ---------------------------------------

    def settings(self) -> dict[str, dict]:
        """The switchable values now, and those the process started with."""
        def values(web, computed, context) -> dict:
            return {"web": None if web is None else {name: getattr(web, name) for name in WEB_SWITCHES},
                    "computed": list(computed),
                    "context": {name: getattr(context, name) for name in CONTEXT_SWITCHES}}

        return {"now": values(None if self.web is None else self.web.settings, self.computed, self.context),
                "started": values(self._started["web"], self._started["computed"], self._started["context"])}

    def change_settings(self, *, web: Mapping[str, object] | None = None, computed: Sequence[str] | None = None,
                        context: Mapping[str, object] | None = None) -> None:
        """Replace switchable values for this process; the config file is not written. All of a call's
        changes are checked before any is applied. Refused while an answer is in progress, so one turn
        never runs under two sets of values."""
        if self._claimed or self._running:
            raise Busy("an answer is in progress; change settings when it has ended")
        try:
            new_web = None
            if web:
                unknown = sorted(set(web) - set(WEB_SWITCHES))
                if unknown:
                    raise SettingRefused(f"not a setting the page can change: web.{', web.'.join(unknown)}")
                if self.web is None:
                    raise SettingRefused("web search is not configured (no [web] section); there is nothing to "
                                         "change")
                current = self.web.settings
                new_web = type(current).model_validate({**current.model_dump(), **web})
            new_context = None
            if context:
                unknown = sorted(set(context) - set(CONTEXT_SWITCHES))
                if unknown:
                    raise SettingRefused(f"not a setting the page can change: context.{', context.'.join(unknown)}")
                new_context = ContextSettings.model_validate({**self.context.model_dump(), **context})
            new_computed = None if computed is None else ComputedSettings.model_validate({"kinds": list(computed)}).kinds
        except ValidationError as exc:
            raise SettingRefused(f"invalid setting:\n{exc}") from None
        if new_web is not None:
            self.web.apply(new_web)
        if new_context is not None:
            self.context = new_context
        if new_computed is not None:
            self.computed = tuple(dict.fromkeys(new_computed))

    def _require_conversation(self, conversation_id: str) -> ConversationRecord:
        record = self.store.get_conversation(conversation_id)
        if record is None:
            raise UnknownConversation(f"no stored conversation {conversation_id!r}")
        if record.deleted_at is not None:
            raise ConversationDeleted(f"conversation {conversation_id} was deleted")
        return record

    # --- archive and delete (T16, D27) -----------------------------------------------------

    def set_archived(self, conversation_id: str, archived: bool) -> ConversationRecord:
        self._require_conversation(conversation_id)
        if archived:
            self._revoke_preview(conversation_id)
        return self.store.set_archived(conversation_id, archived)

    def deletion_preview(self, conversation_id: str) -> DeletionPreview:
        self._require_conversation(conversation_id)
        items = self.memory.from_conversation(conversation_id)
        examples = sum(1 for i in items if i.is_exemplar)
        hosts = tuple(sorted({t.destination for t in self.store.turns(conversation_id)
                              if t.destination not in (None, LOCAL)}))
        return DeletionPreview(len(self.store.turns(conversation_id)), len(items) - examples, examples, hosts,
                               len(self.store.combined_files.list(conversation_id)))

    def _delete_refusals(self) -> list[str]:
        """Why a delete must wait. The store rechecks recorded work under its write lock."""
        reasons = []
        if self._claimed or self._running:
            reasons.append("an answer is in progress")
        if self.pool.maintenance_holds:
            reasons.append("a maintenance call is running")
        return list(dict.fromkeys(reasons + self.store.delete_refusals()))

    async def delete_conversation(self, conversation_id: str, *, forget_memory: bool = False,
                                  failed_upload: str | None = None) -> DeletionResult:
        """Delete a conversation (D27): clear its text and keep its rows, forget the notes and examples saved
        from it when asked, then erase local llama-server slots that may hold its prompt. Refused while an answer
        or a job runs, so nothing commits from it afterwards."""
        self._require_conversation(conversation_id)
        refusals = self._delete_refusals()
        if refusals:
            raise Busy(f"not deleted: {'; '.join(refusals)}. Delete it when that ends")
        items = self.memory.from_conversation(conversation_id)
        if failed_upload is not None and (conversation_id in self._uploading or self.attachment(conversation_id)):
            raise Busy("an upload or attachment is using this conversation; it was kept")
        self._revoke_preview(conversation_id)
        deletion = self.store.delete_conversation(conversation_id, failed_upload=failed_upload)
        self._uploading.pop(conversation_id, None)
        self._attachments.pop(conversation_id, None)  # T27: a file still waiting for a message goes with it
        lines = [f"deleted: the text of {deletion.messages} messages in {deletion.turns} turns is gone from the store"]
        if deletion.snapshots_cleared or deletion.snapshots_kept:
            lines.append(f"web snapshots: {deletion.snapshots_cleared} cleared"
                         + (f", {deletion.snapshots_kept} kept (another conversation uses them)"
                            if deletion.snapshots_kept else ""))
        forgotten = 0
        if forget_memory:
            for item in items:
                self.memory.forget(item.id)
                await self.maintenance.cancel_note(item.id)
                forgotten += 1
            if forgotten:
                lines.append(f"forgot {forgotten} notes and examples saved from it")
        examples = 0 if forget_memory else sum(1 for i in items if i.is_exemplar)
        notes = 0 if forget_memory else len(items) - examples
        if notes or examples:
            lines.append(f"kept in memory: {notes} notes and {examples} examples saved from it"
                         + ("; each example keeps a copy of one answer" if examples else ""))
        if (forgotten and self.store.checkpoint() is False) or (not forgotten and deletion.log_truncated is False):
            lines.append("another connection kept the write-ahead log from emptying; older pages may stay in it "
                         "until the next checkpoint")
        erased = [] if failed_upload is not None else await self._erase_local_caches()
        if deletion.mlx_cache:
            lines.append("server cache: MLX prompt cache not erased; mlx_lm.server has no cache-clear endpoint")
        if deletion.lamq_cache:
            lines.append("server cache: any prompt cache used by lamq was not erased")
        if deletion.unknown_local_cache:
            lines.append("server cache: an older local attempt has no recorded runtime; its erasure is unconfirmed")
        unconfirmed_cache = deletion.mlx_cache or deletion.lamq_cache or deletion.unknown_local_cache
        if not erased and not (unconfirmed_cache or failed_upload):
            lines.append("server cache: no local llama-server binding, nothing to erase")
        lines += [f"server cache: {line}" for line in erased]
        lines.append("copies outside this app (backups, exports, a hosted model that received a turn) are not "
                     "affected")
        return DeletionResult(deletion, notes, examples, forgotten,
                              bool(erased) and not unconfirmed_cache
                              and not any("not erased" in line for line in erased), lines)

    # --- memory -----------------------------------------------------------------------------

    def remember(
        self, text: str, *, conversation_id: str | None = None, project: str | None = None, **fields
    ) -> MemoryItem:
        """Save the user's literal note (no model call). From a conversation, its switch must be on."""
        if conversation_id is not None:
            conversation = self.store.get_conversation(conversation_id)
            if conversation is None:
                raise UnknownConversation(f"no stored conversation {conversation_id!r}")
            if not conversation.memory_enabled:
                raise MemoryOff(f"Remember across chats is off for conversation {conversation_id}; nothing was saved")
        item = self.memory.remember(text, project=project, source_conversation_id=conversation_id, **fields)
        self.maintenance.wake()
        return item

    def edit(self, memory_id: str, *, revision: int, **fields) -> MemoryItem:
        """Correct a note (MemoryStore.edit); maintenance sees the change."""
        item = self.memory.edit(memory_id, revision=revision, **fields)
        self.maintenance.wake()
        return item

    def correct(self, message_id: str, text: str, *, saved_as: str, **fields) -> tuple[Feedback, MemoryItem]:
        """Save the user's correction of a stored answer as a note (a fact) or an exemplar (how to answer)."""
        feedback, item = self.feedback.correct(message_id, text, saved_as=saved_as, **fields)
        if not item.is_exemplar:
            self.maintenance.wake()
        return feedback, item

    def approve(self, message_id: str, **fields) -> tuple[Feedback, MemoryItem]:
        """Mark a stored answer good: an exemplar of it, unchanged."""
        return self.feedback.approve(message_id, **fields)

    async def forget(self, memory_id: str) -> tuple[Forgotten, list[str]]:
        """Forget a memory, stop this process's maintenance call for it, then erase local llama-server
        slots that may hold a prompt containing it."""
        forgotten = self.memory.forget(memory_id)
        if forgotten.item.is_exemplar:
            lines = [f"forgot {memory_id}: its request, answer, and phrase are gone from the memory store and its "
                     "revisions (exemplars are never in the search index)"]
        else:
            lines = [f"forgot {memory_id}: its text is gone from the memory store, its revisions, and the search index"]
        if self.feedback.for_memory(memory_id) is not None:
            lines.append("the feedback that saved it keeps only ids (its answer, turn, model), no text")
        if forgotten.log_truncated is False:
            lines.append("another connection kept the write-ahead log from emptying; older pages may stay in it "
                         "until the next checkpoint")
        if await self.maintenance.cancel_note(memory_id):
            lines.append("its maintenance call was cancelled; the job gets nothing for it")
        lines += await self._erase_local_caches()
        lines.append("conversation history is kept separately; messages you typed are not changed")
        return forgotten, lines

    async def set_memory_enabled(self, conversation_id: str, enabled: bool) -> tuple[ConversationRecord, list[str]]:
        """Switch Remember across chats. Off also withdraws the conversation's pending candidates (erasing their
        text) and stops this process's extraction call for one of its messages."""
        self._require_conversation(conversation_id)
        if enabled:
            self.store.require_regular_chat(conversation_id)
        before = self.store.get_conversation(conversation_id)
        record = self.store.set_memory_enabled(conversation_id, enabled)
        lines = []
        if before.memory_enabled and not enabled:
            if await self.maintenance.cancel_conversation(conversation_id):
                lines.append("its extraction call was cancelled; the job gets nothing from this conversation")
            if self.store.checkpoint() is False:
                lines.append("another connection kept the write-ahead log from emptying; older pages may stay in it "
                             "until the next checkpoint")
        return record, lines

    # --- candidates (T10b) --------------------------------------------------------------------

    def suggest(self, conversation_id: str) -> int:
        """Queue the conversation's eligible messages that are not queued yet (Suggest notes)."""
        self._require_conversation(conversation_id)
        self.store.require_regular_chat(conversation_id)
        if self.maintenance.extraction is None:
            raise MaintenanceRefused(self.maintenance.extraction_problem + "; nothing was queued")
        queued = self.maintenance.extracts.suggest(conversation_id)
        self.maintenance.wake()
        return queued

    def accept(
        self, candidate_id: str, *, text: str | None = None, kind: str | None = None, project=UNCHANGED
    ) -> tuple[Candidate, MemoryItem]:
        """Save a pending candidate, or the user's edit of it, as the user's note."""
        candidate, item = self.maintenance.extracts.accept(candidate_id, text=text, kind=kind, project=project)
        self.maintenance.wake()
        return candidate, item

    def reject(self, candidate_id: str) -> Candidate:
        return self.maintenance.extracts.reject(candidate_id)

    def erase(self, candidate_id: str) -> tuple[Candidate, list[str]]:
        candidate, log_truncated = self.maintenance.extracts.erase(candidate_id)
        lines = [f"erased the text of {candidate.short_id}; the same text may be suggested again"]
        if log_truncated is False:
            lines.append("another connection kept the write-ahead log from emptying; older pages may stay in it "
                         "until the next checkpoint")
        lines.append("conversation history is kept separately; the message it came from is not changed")
        return candidate, lines

    async def _erase_local_caches(self) -> list[str]:
        lines, seen = [], set()
        for name, binding in self.bindings.items():
            if binding.llama_server is None or not destination_of(binding).local:
                continue
            if binding.llama_server.base_url in seen:
                continue
            seen.add(binding.llama_server.base_url)
            try:
                adapter = self.adapter(name)
            except HarnessError as exc:
                lines.append(f"{name}: slots not erased: {exc}")
                continue
            if isinstance(adapter, LlamaServerAdapter):
                lines += [f"{name}: {line}" for line in await adapter.erase_slots()]
        return lines

    # --- claims: one answer per conversation, one local generation ------------------------

    async def _claim(self, conversation_id: str, binding: Binding) -> None:
        if conversation_id in self._claimed:
            raise Busy(f"conversation {conversation_id} already has an answer in progress")
        self.store.require_no_other_answer(conversation_id)  # rechecked atomically when dispatch is recorded
        self._claimed.add(conversation_id)
        if not destination_of(binding).local:
            return
        try:
            await self.pool.claim_answer(conversation_id)  # waits only for a maintenance call in progress
        except BaseException:
            self._claimed.discard(conversation_id)
            raise

    def _release(self, conversation_id: str) -> None:
        self._claimed.discard(conversation_id)
        self.pool.release_answer(conversation_id)

    # --- attempts run for the API ------------------------------------------------------------

    def start(self, turn: Turn) -> Running:
        """Dispatch a claimed turn's next attempt and drive it in its own task."""
        try:
            stream = turn.dispatch()
        except BaseException:
            self.release(turn)
            raise
        running = Running(turn, stream)
        self._running[running.attempt_id] = running
        running.task = asyncio.create_task(self._drive(running))
        return running

    async def _drive(self, running: Running) -> None:
        try:
            async for event in running.stream:
                if isinstance(event, Completed):
                    try:
                        running.workspace_update = self._apply_workspace_after_turn(running)
                    except Exception as exc:
                        running.workspace_update = {"status": "failed", "error": f"Workspace update failed: {exc}"}
                running.events.put_nowait(event)
        except Exception as exc:
            running.error = exc
        finally:
            self._running.pop(running.attempt_id, None)
            self.release(running.turn)
            running.events.put_nowait(None)

    def _apply_workspace_after_turn(self, running: Running) -> dict | None:
        turn = running.turn
        try:
            result = running.stream.result
        except RuntimeError:
            return None
        continuing_code = turn.code_continue_body is not None
        if (not result.has_answer or str(result.status) != "completed"
                or (str(result.finish_reason) != "stop" and not continuing_code)):
            return None
        cid = turn.conversation_id
        answer_text = result.text
        if turn.continuation is not None:
            answer_text = self.store.get_turn(turn.turn_id).answer_text or result.text
        try:
            if continuing_code:
                if turn.code_continue_lang != "html":
                    return None
                outcome = stitch_code_continuation(turn.code_continue_body or "", answer_text, lang="html")
                if outcome.kind == "none" or outcome.body is None:
                    return {"status": "failed", "name": turn.workspace_base_name or "code.html",
                            "error": outcome.error or "The continuation did not contain code to append."}
                complete = outcome.kind in ("complete", "replace")
                if turn.workspace_file_id is not None:
                    fid = turn.workspace_file_id; base_rev = turn.workspace_base_revision; base_name = turn.workspace_base_name
                    current = self.store.combined_files.get(cid, fid)
                    if current["revision"] != base_rev:
                        return {"status": "failed", "file_id": fid, "revision": current["revision"],
                                "error": "The file was edited while the model was answering; the model's edit was not applied."}
                    updated = self.store.combined_files.edit(cid, fid, base_rev, base_name, outcome.body,
                                                             edit_kind="ai_replace", turn_id=turn.turn_id)
                    if complete:
                        self.store.combined_files.set_active_file(cid, fid)
                    self._revoke_preview(cid)
                    return {"status": "applied", "mode": "continue", "complete": complete,
                            "file": {"id": updated["id"], "name": updated["name"], "revision": updated["revision"], "updated_at": updated["updated_at"]},
                            "previous_revision": base_rev, "blocks_applied": 1,
                            "lines_added": outcome.lines_added, "lines_removed": 0,
                            "diff": _bounded_diff(turn.code_continue_body or "", outcome.body)}
                name = suggest_filename(outcome.body)
                created = self.store.combined_files.create_from_text(
                    cid, name, outcome.body, turn_id=turn.turn_id,
                    sources=[turn.code_continue_source] if turn.code_continue_source else [], activate=complete)
                return {"status": "created", "mode": "continue", "complete": complete,
                        "file": {"id": created["id"], "name": created["name"], "revision": created["revision"], "updated_at": created["updated_at"]},
                        "lines_added": outcome.lines_added}
            if turn.workspace_file_id is not None:
                fid = turn.workspace_file_id; base_rev = turn.workspace_base_revision; base_name = turn.workspace_base_name
                current = self.store.combined_files.get(cid, fid)
                if current["revision"] != base_rev:
                    return {"status": "failed", "file_id": fid, "revision": current["revision"],
                            "error": "The file was edited while the model was answering; the model's edit was not applied."}
                outcome = apply_model_edit(turn.workspace_base_body or "", answer_text)
                if outcome.kind in ("patch", "replace") and outcome.new_body is not None:
                    updated = self.store.combined_files.edit(cid, fid, base_rev, base_name, outcome.new_body,
                                                             edit_kind=f"ai_{outcome.kind}", turn_id=turn.turn_id)
                    self._revoke_preview(cid)
                    return {"status": "applied", "mode": outcome.kind,
                            "file": {"id": updated["id"], "name": updated["name"], "revision": updated["revision"], "updated_at": updated["updated_at"]},
                            "previous_revision": base_rev, "blocks_applied": outcome.blocks_applied,
                            "lines_added": outcome.lines_added, "lines_removed": outcome.lines_removed, "diff": outcome.diff}
                if outcome.kind == "failed":
                    return {"status": "failed", "file_id": fid, "name": base_name, "revision": base_rev, "error": outcome.error}
                return None
            if turn.workspace_auto_capture and self.store.combined_files.active_file(cid) is None:
                found = has_closed_complete_html_block(answer_text)
                if found:
                    stored = self.store.get_turn(turn.turn_id)
                    created = self.store.combined_files.create_from_block(cid, suggest_filename(found[1]), {
                        "turn_id": turn.turn_id, "answer_message_id": stored.answer_message_id, "block_index": found[0]})
                    return {"status": "created", "file": {"id": created["id"], "name": created["name"],
                            "revision": created["revision"], "updated_at": created["updated_at"]}}
        except (FileRefused, Exception) as exc:
            if exc.__class__.__name__.endswith("Refused") or isinstance(exc, FileRefused):
                return {"status": "failed", "error": str(exc)}
            raise
        return None

    def cancel(self, attempt_id: str) -> bool:
        running = self._running.get(attempt_id)
        if running is None:
            return False
        running.cancel()
        return True

    async def shutdown(self) -> None:
        """Cancel every running attempt and maintenance call, wait until their outcomes are recorded, and stop the
        llama-server this process started."""
        running = list(self._running.values())
        for r in running:
            r.cancel()
        await asyncio.gather(*(r.task for r in running if r.task is not None), return_exceptions=True)
        self._revoke_preview(None)
        for fn in self._shutdown_hooks:
            fn()
        await self.maintenance.shutdown()
        for managed in self.launchers.values():
            await managed.shutdown()
