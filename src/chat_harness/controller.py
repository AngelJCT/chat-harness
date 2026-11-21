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
import time
import datetime as dt
import zoneinfo
from typing import Awaitable, Callable, Mapping, Sequence

from chat_harness import extraction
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
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptEvent,
    ChatRequest,
    ConfigError,
    ContextPolicy,
    ContextRefused,
    HarnessError,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
)
from chat_harness.local_models import LocalModel, LocalModels, LoadRefused
from chat_harness.maintenance import Maintenance, MaintenanceRefused
from chat_harness.memory import MemoryItem, MemoryOff, applicable, pinned_block
from chat_harness.policy import LOCAL, Destination, DestinationNotGranted, destination_of
from chat_harness.pool import Busy, LocalPool
from chat_harness.providers import make_adapter
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError, VerificationIncomplete
from chat_harness.search.pipeline import HOW_TO_FLOOR, LibraryLookup, Stage, WebSearch, WebTurn
from chat_harness.search.passages import Attached
from chat_harness.search.routing import Route, WebMode, asks_for_search, how_to, route, skipped, supplied_urls
from chat_harness.storage.extraction import Candidate
from chat_harness.storage.feedback import Feedback, FeedbackStore
from chat_harness.storage.memory import UNCHANGED, Forgotten, MemoryStore
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.verification import VerificationRecord, VerificationStore, basis
from chat_harness.storage.store import (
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
        self.bindings = dict(bindings)
        self.default_binding = default_binding
        self._make = make
        self._adapters: dict[str, ChatAdapter] = {}
        self._notes: dict[str, list[str]] = {}
        self._notices: dict[str, list[str]] = {}  # for the binding's next answer, e.g. a change of loaded model
        self._claimed: set[str] = set()  # conversations with an answer in progress here
        self.pool = LocalPool()  # the one local generation pool, shared with maintenance
        # T27: the file read for a conversation's next message, with when it stops waiting (loop time).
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
            identity=lambda: self.identity(name),
        )
        if maintenance is None and extraction is not None:
            self.maintenance.extraction = extraction

    @classmethod
    def from_config(
        cls,
        config: HarnessConfig,
        store: ConversationStore,
        *,
        make: AdapterFactory = make_adapter,
        web: WebSearch | None = None,
        local_models: LocalModels | None = None,
        source_guards: bool = True,
    ):
        """The configured harness, as `serve` runs it: with the T18 source guards unless told otherwise."""
        if web is None and config.web is not None:
            web = WebSearch(config.web)
        return cls(store, config.bindings, default_binding=config.default_binding, make=make, web=web,
                   maintenance=config.maintenance, local_models=local_models, source_guards=source_guards,
                   computed=() if config.computed is None else config.computed.kinds, context=config.context)

    # --- bindings ----------------------------------------------------------------

    def binding(self, name: str | None = None) -> Binding:
        return choose_binding(self.bindings, self.default_binding, name)

    def adapter(self, name: str) -> ChatAdapter:
        if name not in self._adapters:
            adapter = self._make(self.binding(name))
            if isinstance(adapter, LlamaServerAdapter) and adapter.detects:
                adapter.counting_records = lambda identity: basis(self.verifications.latest(identity))
                adapter.on_contradiction = lambda request: self._contradicted(name, request)
            self._adapters[name] = adapter
        return self._adapters[name]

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

    def notes(self, name: str) -> list[str] | None:
        """The binding's startup notes, or None if it has not been prepared in this process."""
        return self._notes.get(name)

    async def prepare(self, name: str) -> list[str]:
        """Check the binding's runtime once per process; a failure is not cached, so it is checked again. A
        detecting binding reads /props again on every call; a change of model is kept for the next answer."""
        try:
            adapter = self.adapter(name)
            if name not in self._notes:
                self._notes[name] = await adapter.prepare()
                return self._notes[name]
            detecting = self.detecting(name)
            if detecting is not None:
                notice = await detecting.refresh()
                if notice is not None:
                    self._notices.setdefault(name, []).append(notice)
                    self._notes[name] = detecting.notes
            return self._notes[name]
        except LlamaServerError as exc:
            exited = None if self.local_models is None or name != self.local_models.binding_name else (
                self.local_models.exit_note())
            if exited is None:
                raise
            raise LlamaServerError(f"{exc} ({exited})") from None

    def _contradicted(self, name: str, request: ChatRequest) -> None:
        """A report contradicted an exact count on a detecting binding: mark the model's verification record."""
        try:
            self.verifications.contradict(request)
        except StoreError:
            pass  # the session is demoted to estimate either way; the record is checked again on the next read
        adapter = self.detecting(name)
        if adapter is not None:
            adapter.resolve_counting_basis()

    async def verify_counting(self, name: str) -> VerificationRecord:
        """Run T2n's probes on the loaded model of a detecting binding and store the outcome. Holds the local
        pool; refused while an answer, a maintenance call, or another verification holds it."""
        binding = self.binding(name)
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
            probes, dispatches = await adapter.verify_counting()
            await self.prepare(name)  # the record must name the model that answered the probes
            if adapter.identity is None or adapter.identity.key != probed.key:
                raise VerificationIncomplete(f"the loaded model changed during the check "
                                             f"({adapter.identity.change_from(probed)})", dispatches)
            record = self.verifications.record(name, probed, probes, dispatches)
            adapter.resolve_counting_basis(verified_now=True)
            return record
        finally:
            if local:
                self.pool.release_verification()

    # --- models `serve` loads (T13b) ----------------------------------------------------

    def _require_local_models(self) -> LocalModels:
        if self.local_models is None:
            raise LoadRefused("no model can be loaded here: add a [local_models] section to the config and use "
                              "`serve`")
        return self.local_models

    async def load_model(self, path: str) -> tuple[LocalModel, list[str], str | None]:
        """Stop the server the app started and start one with `path`, a file in the model list, then read the
        loaded model. Holds the local pool; refused while an answer, a maintenance call, a verification, or another
        load holds it. Returns the model, what was done, and why the binding cannot take turns on it (None: it
        can)."""
        models = self._require_local_models()
        model = models.find(path)
        self.pool.claim_load(f"loading {model.name}")
        try:
            lines = await models.load(model)
            name = models.binding_name
            try:
                await self.prepare(name)
            except HarnessError as exc:
                return model, lines, str(exc)
            identity = self.identity(name)
            if identity is None or identity.model_path != model.path:
                raise LoadRefused(f"llama-server at {models.binding.llama_server.base_url} reports "
                                  f"{'no model' if identity is None else identity.file_name}, not {model.name}")
            return model, lines, None
        finally:
            self.pool.release_load()

    async def stop_earlier_server(self) -> list[str]:
        """Stop the llama-server an earlier run started and left running. Holds the local pool."""
        models = self._require_local_models()
        self.pool.claim_load("stopping llama-server")
        try:
            return await models.stop_earlier()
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
        return self.hold(conversation_id, self.read_file(name, data))

    def read_file(self, name: str, data: bytes) -> Attachment:
        """The file as an attachment. Touches no store, so the API reads a large file in a worker thread."""
        if self.web is None:
            raise AttachmentRefused("attaching a file needs a [web] section: its passage size and file size bound "
                                    "are set there")
        return read_attachment(name, data, passage_words=self.web.settings.passage_words,
                               max_bytes=self.web.settings.local_max_file_bytes,
                               keep_code=self.web.settings.file_code == "kept")  # T35

    def hold(self, conversation_id: str, attachment: Attachment) -> Attachment:
        self._require_conversation(conversation_id)
        self._sweep_attachments()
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
                       on_stage: Stage | None = None, attachment: Attachment | None = None) -> Turn:
        """A claimed, admitted turn ready to dispatch. Release it with `release` (or run it with `start`).
        `on_stage` (T17c) is told what a turn with web work is doing before the model is called: "library",
        "searching", "reading", "searching_again", "waiting" (for the model, T28) and "fitting". A turn
        without web work reports no stage. `attachment` (T27): the file sent with this message; a hosted
        binding refuses it before anything else happens."""
        binding = self.binding(binding_name)
        binding.check_limits()
        self._require_conversation(conversation_id)
        if attachment is not None:
            self._require_attachable(binding)
        await self._claim(conversation_id, binding)
        try:
            self.require_destination(conversation_id, binding)
            # T27: a message with a file is about the file; the controller computes nothing for it.
            computed = None if attachment is not None else self._computed(conversation_id, text)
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
                web, lent = await self._web_for(binding, conversation_id, text, policy, on_stage, attachment)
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
                pack = await self._pack(binding, conversation_id, text, policy, before_seq=None, web=web,
                                        count=_estimate if unasked else None)
            except ContextRefused as exc:
                if web.route.search and web.search_status != "not_run":  # the pre-fit check should prevent this
                    raise ContextRefused(f"{exc} Note: the message's query had already been sent to "
                                         f"{web.provider_host} before this refusal.") from None
                raise
            cue = None if self.maintenance.extraction is None else extraction.cue(text)
            record = self.store.admit_turn(conversation_id, text, binding, context=policy, web=WebRecord.of(pack),
                                           evidence=pack, extraction_cue=cue, identity=self.identity(binding.name))
            if cue is not None:
                self.maintenance.wake()
            held = self._attachments.get(conversation_id)
            if attachment is not None and held is not None and held[0] is attachment:
                del self._attachments[conversation_id]  # it went with this turn; the next message has none
            return self._turn(binding, record, pack, prior_attempts=0, computed=computed)
        except BaseException:
            self._release(conversation_id)
            raise

    async def retry_turn(self, conversation_id: str, binding_name: str | None = None) -> Turn:
        """The conversation's last turn, claimed, for another attempt on its own binding."""
        self._require_conversation(conversation_id)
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
            if binding.detects and record.context.working_limit_tokens > capacity:
                raise RetryRefused(
                    f"the last turn was admitted with a working limit of {record.context.working_limit_tokens} "
                    f"tokens, but llama-server now serves {self.identity(binding.name).file_name} with a slot "
                    f"context of {capacity}; send a new message to start a new turn"
                )
            web = self._retried_web(record)
            pack = await self._pack(
                binding, conversation_id, record.user_text, record.context, before_seq=record.seq, web=web
            )
            return self._turn(binding, record, pack, prior_attempts=record.attempts)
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
        turn's recorded key terms, when that turn's query went to the search provider. None otherwise."""
        last = self.store.last_turn(conversation_id)
        if last is None or last.web is None or not last.web.searched or not last.web.coverage:
            return None
        names = [t["text"] for t in last.web.coverage.get("terms", ()) if t.get("kind") == "name"]
        return max(names, key=len) if names else None

    def _route(self, conversation: ConversationRecord, binding: Binding, text: str, policy: ContextPolicy,
               attachment: Attachment | None = None) -> Route:
        routed = self._route_web(conversation, binding, text, policy)
        if attachment is None or not routed.search:
            return routed
        # T27: the question is about the file. Its message is searched only when it asks for a search or
        # Web is On; a URL in it is still fetched.
        if routed.mode is WebMode.ON or asks_for_search(text):
            return routed
        urls = "; the supplied URL is fetched" if len(routed.urls) == 1 else (
            "; the supplied URLs are fetched" if routed.urls else "")
        return dataclasses.replace(
            routed, search=False, query=None, subject=None,
            reason="a file is attached: the message is not searched unless it asks for a search or Web is On" + urls)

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
                       on_stage: Stage | None = None, attachment: Attachment | None = None
                       ) -> tuple[WebTurn, bool]:
        """Route the message, and run its web work and its library lookup when it has some. The second value
        is whether the local pool was lent meanwhile (T28)."""
        conversation = self.store.get_conversation(conversation_id)
        as_of = self._now()  # the turn's one instant for its temporal envelope
        routed = self._route(conversation, binding, text, policy, attachment)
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
              computed: Computed | None = None) -> Turn:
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
        return Turn(
            adapter if computed is None else ComputedAdapter(adapter, computed),
            pack.messages,
            conversation_id=record.conversation_id,
            turn_id=record.id,
            budget=record.budget,
            prior_attempts=prior_attempts,
            recorder=StoreRecorder(self.store, links=self.source_guards,
                                   corroborate=self.web is not None and self.web.settings.corroboration != "off",
                                   entities=self.web is not None and self.web.settings.entity_check),
            context=pack,
            model_identity=self.identity(binding.name),
            notices=notices,
            answered_by=None if computed is None else answered_by(computed),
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
        return self.store.set_archived(conversation_id, archived)

    def deletion_preview(self, conversation_id: str) -> DeletionPreview:
        self._require_conversation(conversation_id)
        items = self.memory.from_conversation(conversation_id)
        examples = sum(1 for i in items if i.is_exemplar)
        hosts = tuple(sorted({t.destination for t in self.store.turns(conversation_id)
                              if t.destination not in (None, LOCAL)}))
        return DeletionPreview(len(self.store.turns(conversation_id)), len(items) - examples, examples, hosts)

    def _delete_refusals(self) -> list[str]:
        """Why a delete must wait. The store rechecks recorded work under its write lock."""
        reasons = []
        if self._claimed or self._running:
            reasons.append("an answer is in progress")
        if self.pool.maintenance_holds:
            reasons.append("a maintenance call is running")
        return list(dict.fromkeys(reasons + self.store.delete_refusals()))

    async def delete_conversation(self, conversation_id: str, *, forget_memory: bool = False) -> DeletionResult:
        """Delete a conversation (D27): clear its text and keep its rows, forget the notes and examples saved
        from it when asked, then erase local llama-server slots that may hold its prompt. Refused while an answer
        or a job runs, so nothing commits from it afterwards."""
        self._require_conversation(conversation_id)
        refusals = self._delete_refusals()
        if refusals:
            raise Busy(f"not deleted: {'; '.join(refusals)}. Delete it when that ends")
        items = self.memory.from_conversation(conversation_id)
        deletion = self.store.delete_conversation(conversation_id)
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
        erased = await self._erase_local_caches()
        if not erased:
            lines.append("server cache: no local llama-server binding, nothing to erase")
        lines += [f"server cache: {line}" for line in erased]
        lines.append("copies outside this app (backups, exports, a hosted model that received a turn) are not "
                     "affected")
        return DeletionResult(deletion, notes, examples, forgotten,
                              bool(erased) and not any("not erased" in line for line in erased), lines)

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
                running.events.put_nowait(event)
        except Exception as exc:
            running.error = exc
        finally:
            self._running.pop(running.attempt_id, None)
            self.release(running.turn)
            running.events.put_nowait(None)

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
        await self.maintenance.shutdown()
        if self.local_models is not None:
            await self.local_models.shutdown()  # the server this process started
