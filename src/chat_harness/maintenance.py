"""Maintenance (T10a): canonical English text and aliases for saved notes, in the background.

A job takes one scope's pending events (storage/maintenance.py) and, for each
note that lacks canonical English text (when it is not in English) or
aliases, makes one call to the maintenance binding: the note alone, with no
history and no memory attachment. The reply is three tagged lines, validated
here; an invalid reply is retried while the note's attempts last, and every
dispatch is recorded before anything is sent. Fields the user supplied are
never replaced: the job only fills what is missing, marked machine-derived.

A call that fails (transport, HTTP error, deadline) fails the job; a pause,
a shutdown, or the process ending cancels it. Either way nothing is
committed and the range stays pending. After a failure, the worker leaves
that scope alone until it changes again or Run now is pressed, so a broken
binding is not called in a loop.

In `serve`, the worker runs one job at a time. For a local binding it takes
the local pool for each call only while no answer holds it or waits for it.
Pause is stored and survives a restart; Run now runs one pass over every
pending scope, even while paused. Forgetting a note cancels this process's
call for it and waits for that call to end.

T10b adds a second job kind, candidate extraction (extraction.py,
storage/extraction.py), under the same bounds, ceiling, pause, and pool. The
worker takes whichever kind and scope has the oldest pending entry. Each
queued message gets one call with the message alone; switching memory off for
a conversation cancels this process's call for one of its messages.

T13a: on a detecting llama-server binding, a job runs on whatever model is
loaded, and never switches models. The worker reads /props before each call;
when the model changed since the job started, the job ends (cancelled)
without applying anything, and the next pass runs on the new model. Its
capacity bound is checked when the capacity is read. Each attempt records the
model it was sent to.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable

from chat_harness import extraction
from chat_harness.extraction import _QUOTES, InvalidReply
from chat_harness.config import Binding, ExtractionSettings, MaintenanceSettings, check_maintenance_capacity
from chat_harness.attempt import AttemptStream
from chat_harness.domain import (
    AttemptResult,
    AttemptStatus,
    CallRole,
    CapabilityError,
    ChatRequest,
    ExecutionBudget,
    Exactness,
    FinishReason,
    HarnessError,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
    new_id,
)
from chat_harness.memory import SHORT_ID, InvalidMemory, MemoryItem, clean_aliases, clean_language
from chat_harness.policy import destination_of
from chat_harness.pool import LocalPool
from chat_harness.providers.base import ChatAdapter
from chat_harness.storage.extraction import (
    KIND as EXTRACT,
    ExtractClaim,
    ExtractionStore,
    ExtractResult,
    MessageOutcome,
    MessageWork,
)
from chat_harness.storage.maintenance import (
    KIND as DERIVE,
    Claim,
    JobRecord,
    MaintenanceStore,
    NoteOutcome,
    NoteWork,
    ResultRecord,
    ScopeBacklog,
    ScopeBusy,
)
from chat_harness.storage.memory import current_item
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore

# Design choices, not measurements: what a valid reply may hold.
MAX_ENGLISH_CHARS = 1000
MAX_ALIAS_CHARS = 80
MAX_ALIASES = 8

# UNVERIFIED: that a ~9B model follows this three-line format. Exercised live once, on two
# synthetic notes, with qwen/qwen3.8-27b (small_hosted, 2026-10-29): both replies were valid.
SYSTEM = (
    "You prepare a saved note so that it can be found later by searching in English or Spanish. "
    "Reply with exactly these three lines and nothing else:\n"
    "Language: <the note's language as a tag, such as en or es>\n"
    "English: <the note in English; if it is already in English, repeat it>\n"
    "Aliases: <2 to 6 short search phrases in English and Spanish, separated by semicolons>"
)

_TAG = re.compile(r"^[\s*_#>\-]*(language|english|aliases)[\s*_]*:[\s*_]*(.*?)[\s*_]*$", re.IGNORECASE)


class MaintenanceRefused(HarnessError):
    """Maintenance cannot run: not configured, or the data policy does not allow its binding."""


@dataclass(frozen=True)
class Derived:
    language: str
    english: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    """A finished job and its notes' (or messages') outcomes (none unless it committed)."""

    job: JobRecord
    results: tuple[ResultRecord | ExtractResult, ...]


# --- the call and its reply ------------------------------------------------------------------


def prompt(item: MemoryItem) -> tuple[Message, ...]:
    tag = f" (language tag: {item.original_language})" if item.original_language else ""
    return Message(Role.SYSTEM, SYSTEM), Message(Role.USER, f"Note{tag}:\n{item.original_text}")


def is_english(tag: str | None) -> bool:
    return tag is not None and (tag.lower() == "en" or tag.lower().startswith("en-"))


def needs_call(item: MemoryItem) -> bool:
    """Whether the note lacks aliases, or canonical English text while it may not be in English."""
    return not item.aliases or (item.canonical_text_en is None and not is_english(item.original_language))


def parse(text: str, finish_reason: FinishReason | None = None) -> Derived:
    """The reply's three tagged lines. Other lines are ignored; a tag given twice keeps its last line."""
    if finish_reason is FinishReason.LENGTH:
        raise InvalidReply("cut off at max_output_tokens")
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = _TAG.match(line)
        if match:
            found[match.group(1).lower()] = match.group(2).strip()
    missing = [tag for tag in ("language", "english", "aliases") if not found.get(tag)]
    if missing:
        raise InvalidReply(f"no {', '.join(t.capitalize() + ':' for t in missing)} line")
    try:
        language = clean_language(found["language"].strip(_QUOTES + " ."))
    except InvalidMemory:
        raise InvalidReply("the Language: line is not a language tag") from None
    if language is None:
        raise InvalidReply("the Language: line is empty")
    english = found["english"].strip(_QUOTES + " ")
    if not english:
        raise InvalidReply("the English: line is empty")
    if len(english) > MAX_ENGLISH_CHARS:
        raise InvalidReply(f"the English: line is over {MAX_ENGLISH_CHARS} characters")
    aliases = clean_aliases(a.strip(_QUOTES + " .[]()") for a in re.split(r"[;,]", found["aliases"]))
    if not aliases:
        raise InvalidReply("the Aliases: line has no aliases")
    if len(aliases) > MAX_ALIASES:
        raise InvalidReply(f"the Aliases: line has {len(aliases)} aliases, over {MAX_ALIASES}")
    if any(len(a) > MAX_ALIAS_CHARS for a in aliases):
        raise InvalidReply(f"an alias is over {MAX_ALIAS_CHARS} characters")
    return Derived(language, english, aliases)


def fields_from(item: MemoryItem, derived: Derived) -> tuple[str | None, tuple[str, ...]]:
    """What a reply fills: canonical text only for a note that is missing it and is not in English
    (the user's tag decides, else the reply's), aliases only when the note has none."""
    canonical = None
    if item.canonical_text_en is None and not is_english(item.original_language or derived.language):
        if " ".join(derived.english.casefold().split()) != " ".join(item.original_text.casefold().split()):
            canonical = derived.english
    return canonical, (() if item.aliases else derived.aliases)


# --- jobs ---------------------------------------------------------------------------------------


class _Stop(Exception):
    """Paused or shut down: the job is cancelled and commits nothing."""


class _CallFailed(Exception):
    def __init__(self, stored: str, full: str | None = None) -> None:
        super().__init__(stored)
        self.stored = stored  # written by the harness: no note text, no provider message
        self.full = full or stored  # shown while this process runs


@dataclass
class _Progress:
    job: JobRecord
    total: int
    done: int = 0
    waiting_for_pool: bool = False


@dataclass
class _Call:
    subject: str  # the note (T10a) or the message (T10b) the call is about
    conversation_id: str | None  # the message's conversation (T10b)
    stream: AttemptStream
    done: asyncio.Future[None]


class Maintenance:
    def __init__(
        self,
        store: ConversationStore,
        settings: MaintenanceSettings | None,
        *,
        binding: Binding | None,
        adapter: Callable[[], ChatAdapter],
        prepare: Callable[[], Awaitable[list[str]]],
        pool: LocalPool,
        identity: Callable[[], ModelIdentity | None] = lambda: None,
    ) -> None:
        """`prepare` checks the binding's runtime (for a detecting binding, it reads /props again), and
        `identity` is the model a detecting binding last read, or None."""
        self.store = store
        self.records = MaintenanceStore(store)
        self.extracts = ExtractionStore(store)
        self.settings = settings
        self.extraction: ExtractionSettings | None = None if settings is None else settings.extraction
        self.binding = binding
        self._adapter = adapter
        self._prepare = prepare
        self._identity = identity
        self._job_model: ModelIdentity | None = None  # the model the running job started on
        self.pool = pool
        self.local = binding is not None and destination_of(binding).local
        self._task: asyncio.Task[None] | None = None
        self._wake: asyncio.Event | None = None
        self._halt = False  # pause or shutdown: stop after the current call
        self._closing = False
        self._run_requested = False
        self._progress: _Progress | None = None
        self._call: _Call | None = None
        self._last_error: str | None = None  # the last failure's full message, in this process only
        pool.on_free(self.wake)

    # --- readiness and switches ----------------------------------------------------------

    @property
    def problem(self) -> str | None:
        """Why maintenance cannot run, or None."""
        if self.settings is None or self.binding is None:
            return "maintenance is not configured (no [maintenance] section)"
        destination = destination_of(self.binding)
        if not destination.local and not self.store.synthetic:
            return (f"{self.binding.name} sends to {destination.host}; saved notes stay on this machine "
                    "unless the store is synthetic")
        return None

    @property
    def extraction_problem(self) -> str | None:
        """Why candidate extraction cannot run, or None."""
        if self.extraction is None:
            return "candidate extraction is not configured (no [maintenance.extraction] section)"
        return self.problem

    def pause(self) -> None:
        self.records.set_paused(True)
        self._halt, self._run_requested = True, False
        self.wake()

    def resume(self) -> None:
        self.records.set_paused(False)
        self._halt = False
        self.wake()

    def run_now(self) -> None:
        """Ask the worker for one pass over every pending scope, even while paused."""
        self._require_ready()
        if self._task is None:
            raise MaintenanceRefused("the maintenance worker is not running in this process; use `maintain`")
        self._run_requested, self._halt = True, False
        self.wake()

    def wake(self) -> None:
        if self._wake is not None:
            self._wake.set()

    def _require_ready(self) -> None:
        problem = self.problem
        if problem is not None:
            raise MaintenanceRefused(problem)

    # --- the worker -----------------------------------------------------------------------

    def start(self) -> None:
        """Start the background worker (serve). It does nothing until maintenance is configured."""
        if self._task is None and self.settings is not None:
            self._task = asyncio.create_task(self._work())

    async def _work(self) -> None:
        while not self._closing:
            try:
                ran = await self._step()
            except Exception as exc:  # recorded for the status; the worker keeps going
                self._last_error = f"worker error: {exc}"
                ran = False
            if not ran and not self._closing:
                await self._idle(self.settings.poll_s)

    async def _step(self) -> bool:
        """Run a pass (Run now) or one job (on its own). Returns whether there was work."""
        if self.problem is not None:
            return False
        if self._run_requested:
            self._run_requested = False
            await self.run_pass()
            return True
        if self.records.paused:
            return False
        work = self._next_work(include_failed=False)
        if work is None:
            return False
        await self.run_job(work[1], kind=work[0])
        return True

    async def run_pass(self) -> list[Report]:
        """Jobs until no scope has pending events, even while paused (Run now, `maintain`). Stops at the
        first job that does not commit or when paused/stopped."""
        self._require_ready()
        reports: list[Report] = []
        while not self._closing and not self._halt and (work := self._next_work(include_failed=True)) is not None:
            report = await self.run_job(work[1], kind=work[0])
            if report is None:
                break
            reports.append(report)
            if report.job.status != "committed":
                break
        return reports

    def _next_work(self, *, include_failed: bool) -> tuple[str, str] | None:
        """The job kind and scope with the oldest pending entry that may run now."""
        self.records.reap()  # a dead process's job no longer holds its scope
        backlog = self.records.backlog()
        if self.extraction is not None:
            self.extracts.reap()
            backlog += self.extracts.backlog()
        for scope in sorted(backlog, key=lambda b: b.oldest_pending_at or ""):
            if scope.running is None and (include_failed or not scope.waiting_for_change):
                return scope.kind, scope.scope_key
        return None

    async def _idle(self, timeout: float) -> None:
        event = self._event()
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except TimeoutError:
            pass
        event.clear()

    def _event(self) -> asyncio.Event:
        if self._wake is None:
            self._wake = asyncio.Event()
        return self._wake

    async def shutdown(self) -> None:
        """Cancel the current call, record the job as cancelled, and stop the worker."""
        self._closing = self._halt = True
        if self._call is not None:
            self._call.stream.cancel()
        self.wake()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    def stop(self) -> None:
        """Stop the current pass after cancelling its call (Ctrl-C in `maintain`)."""
        self._closing = self._halt = True
        if self._call is not None:
            self._call.stream.cancel()
        self.wake()

    async def cancel_note(self, memory_id: str) -> bool:
        """Cancel this process's call for the note, and wait until it ends. Returns whether there was one."""
        call = self._call
        if call is None or call.conversation_id is not None or call.subject != memory_id:
            return False
        call.stream.cancel()
        await asyncio.shield(call.done)
        return True

    async def cancel_conversation(self, conversation_id: str) -> bool:
        """Cancel this process's extraction call for a message of the conversation (memory switched off),
        and wait until it ends. Returns whether there was one."""
        call = self._call
        if call is None or call.conversation_id != conversation_id:
            return False
        call.stream.cancel()
        await asyncio.shield(call.done)
        return True

    # --- one job ----------------------------------------------------------------------------

    async def run_job(self, scope_key: str, *, kind: str = DERIVE) -> Report | None:
        """Claim the scope's pending range of one job kind, call per note (or message), and commit. None when
        nothing was claimed."""
        if kind == EXTRACT:
            problem = self.extraction_problem
            if problem is not None:
                raise MaintenanceRefused(problem)
            records = self.extracts
        else:
            self._require_ready()
            records = self.records
        try:
            await self._take_pool()
        except _Stop:
            return None
        try:
            await self._prepare()
            binding = self._adapter().binding  # a detecting binding, fitted to the loaded model
            if binding.detects:
                try:
                    check_maintenance_capacity(self.settings, binding)
                except ValueError as exc:
                    raise MaintenanceRefused(str(exc)) from None
            self._job_model = self._identity()
        finally:
            if self.local:
                self.pool.release_maintenance()
        records.reap()
        try:
            claim = self._claim(kind, scope_key, binding)
        except ScopeBusy:
            return None
        if claim is None:
            return None
        items = claim.messages if kind == EXTRACT else claim.notes
        self._progress = _Progress(claim.job, len(items))
        try:
            outcomes = await (self._extract_outcomes(claim) if kind == EXTRACT else self._outcomes(claim))
            results = records.commit(claim.job.id, outcomes)
            return Report(records.job(claim.job.id), tuple(results))
        except _Stop as stop:
            records.finish(claim.job.id, "cancelled", str(stop))
        except _CallFailed as failed:
            records.finish(claim.job.id, "failed", failed.stored)
            self._last_error = failed.full
        except asyncio.CancelledError:
            records.finish(claim.job.id, "cancelled", "its task was cancelled")
            raise
        except Exception as exc:
            records.finish(claim.job.id, "failed", f"internal error ({type(exc).__name__})")
            self._last_error = f"internal error: {exc}"
            raise
        finally:
            self._progress = None
            self._job_model = None
        return Report(records.job(claim.job.id), ())

    def _claim(self, kind: str, scope_key: str, binding: Binding) -> Claim | ExtractClaim | None:
        given = dict(binding_name=binding.name, model_id=binding.model.model_id,
                     destination=destination_of(binding).label)
        if kind == EXTRACT:
            return self.extracts.claim(scope_key, max_messages=self.settings.max_notes_per_job, **given)
        return self.records.claim(scope_key, max_notes=self.settings.max_notes_per_job, **given)

    async def _outcomes(self, claim: Claim) -> dict[str, NoteOutcome]:
        outcomes = {}
        for note in claim.notes:
            outcomes[note.memory_id] = await self._note(claim.job, note)
            self._progress.done += 1
        return outcomes

    async def _count_pooled(self, messages: tuple[Message, ...]) -> TokenCount:
        """Count input while holding the local pool and verifying runtime identity (T61)."""
        await self._take_pool()
        try:
            await self._same_model()
            return await self._adapter().count_input(messages)
        finally:
            if self.local:
                self.pool.release_maintenance()

    async def _note(self, job: JobRecord, note: NoteWork) -> NoteOutcome:
        item = note.item
        if item is None:
            return NoteOutcome("forgotten", None, detail="forgotten before the job read it")
        if not needs_call(item):
            return NoteOutcome("nothing_to_derive", item.revision, detail="it has its English text and aliases")
        prior = self.records.attempts_used(item.id, item.revision)
        max_attempts = self.settings.max_attempts_per_note
        if prior >= max_attempts:
            return NoteOutcome("invalid_output", item.revision,
                               detail=f"{prior} prior attempts reached max_attempts_per_note ({max_attempts})")
        messages = prompt(item)
        count = await self._count_pooled(messages)
        if count.exactness is Exactness.UNAVAILABLE or count.value is None:
            raise _CallFailed(f"input counting is unavailable ({count.method})")
        limit = self.settings.max_input_tokens
        if count.value > limit:
            return NoteOutcome("too_long", item.revision, detail=f"input {count.label()} over max_input_tokens {limit}")
        last = None
        remaining = max_attempts - prior
        for seq in range(1, remaining + 1):
            done = await self._attempt(
                job, item.id, None, messages, count, seq,
                dispatch=lambda attempt_id: self.records.dispatch(job.id, item, seq=seq, attempt_id=attempt_id,
                                                                  admitted=count, identity=self._job_model),
                finish=self.records.finish_attempt, parse=parse, changed=lambda: self._changed(item),
            )
            if isinstance(done, NoteOutcome):
                return done
            result, derived, invalid = done
            if derived is not None:
                canonical, aliases = fields_from(item, derived)
                if canonical is None and not aliases:
                    return NoteOutcome("nothing_to_derive", item.revision, detail="the reply filled nothing missing")
                return NoteOutcome("derived", item.revision, canonical_en=canonical, aliases=aliases)
            if result.status is AttemptStatus.COMPLETED:
                last = invalid
                continue
            if result.status is AttemptStatus.CANCELLED:
                changed = self._changed(item)
                if changed is not None:
                    return changed
                raise _Stop("shut down" if self._closing else "paused")
            error = result.error
            raise _CallFailed(
                f"attempt {seq} on {item.id[:SHORT_ID]}: {error.kind}"
                + (f" (HTTP {error.http_status})" if error.http_status else ""),
                f"attempt {seq} on {item.id[:SHORT_ID]}: {error.kind}: {error.message}",
            )
        label = f"{max_attempts} attempts" + (f" ({prior} prior)" if prior else "")
        return NoteOutcome("invalid_output", item.revision, detail=f"{label}; the last: {last}")

    async def _attempt(
        self, job: JobRecord, subject: str, conversation_id: str | None, messages: tuple[Message, ...],
        count: TokenCount, seq: int, *, dispatch: Callable[[str], None],
        finish: Callable[..., None], parse: Callable[[str, FinishReason | None], Any],
        changed: Callable[[], Any],
    ) -> tuple[AttemptResult, Any, str | None] | Any:
        """One dispatch, recorded first (`dispatch`), holding the local pool for a local binding. Returns the
        result with the parsed reply or why it is invalid, or `changed()`'s outcome when the subject changed
        before anything was sent."""
        await self._take_pool()
        try:
            await self._same_model()
            adapter = self._adapter()
            settings = self.settings
            binding = adapter.binding
            request = ChatRequest(
                conversation_id=job.id, turn_id=f"{job.id}:{subject}", attempt_id=new_id("matt"),
                call_role=CallRole.MAINTENANCE, binding_name=binding.name,
                model_id=binding.model.model_id, messages=messages,
                budget=ExecutionBudget(settings.max_attempts_per_note, settings.max_output_tokens,
                                       settings.attempt_deadline_s),
                admitted_input=count, model_identity=self._job_model,
            )
            try:
                stream = adapter.start(request)
            except CapabilityError as exc:
                raise _CallFailed(f"refused before dispatch: {exc}") from None
            try:
                dispatch(request.attempt_id)
            except StoreError as exc:  # nothing was sent
                outcome = changed()
                if outcome is not None:
                    return outcome
                raise _CallFailed(f"dispatch refused: {exc}") from None
            call = _Call(subject, conversation_id, stream, asyncio.get_running_loop().create_future())
            self._call = call
            try:
                async for _ in stream:
                    pass
            finally:
                self._call = None
                call.done.set_result(None)
            result = stream.result
            parsed = invalid = None
            if result.status is AttemptStatus.COMPLETED:
                try:
                    parsed = parse(result.text, result.finish_reason)
                except InvalidReply as exc:
                    invalid = exc.reason
            finish(request.attempt_id, result, invalid_reason=invalid)
            return result, parsed, invalid
        finally:
            if self.local:
                self.pool.release_maintenance()

    async def _same_model(self) -> None:
        """Before each call on a detecting or local-folder binding: re-read the runtime, and end the job when
        another model is served than the one it started on."""
        started_on = self._job_model
        if started_on is None:
            return
        try:
            await self._prepare()
        except HarnessError as exc:
            raise _CallFailed(f"llama-server could not be read before a call: {exc}") from None
        now = self._identity()
        if (started_on.build is None and now is not None and now.build is not None
                and replace(started_on, build=now.build).serves(now)):
            self._job_model = now
            return
        if now is None or not now.serves(started_on):
            change = "the loaded model is unknown" if now is None else now.change_from(started_on)
            raise _Stop(f"{change}; nothing from this job was applied")

    async def _take_pool(self) -> None:
        """For a local binding, wait until no answer holds the pool or waits for it."""
        while True:
            if self._halt:
                raise _Stop("shut down" if self._closing else "paused")
            if not self.local or self.pool.try_maintenance():
                if self._progress is not None:
                    self._progress.waiting_for_pool = False
                return
            if self._progress is not None:
                self._progress.waiting_for_pool = True
            await self._idle(self.settings.poll_s)

    # --- one extraction job (T10b) ------------------------------------------------------------

    async def _extract_outcomes(self, claim: ExtractClaim) -> dict[str, MessageOutcome]:
        outcomes = {}
        for work in claim.messages:
            outcomes[work.message_id] = await self._message(claim.job, work)
            self._progress.done += 1
        return outcomes

    async def _message(self, job: JobRecord, work: MessageWork) -> MessageOutcome:
        if work.text is None:
            return MessageOutcome("memory_off", detail="memory was off for its conversation when the job read it")
        prior = self.extracts.attempts_used(work.message_id)
        max_attempts = self.settings.max_attempts_per_note
        if prior >= max_attempts:
            return MessageOutcome("invalid_output",
                                  detail=f"{prior} prior attempts reached max_attempts_per_note ({max_attempts})")
        limit = self.extraction.max_candidates_per_message
        messages = extraction.prompt(work.text, limit=limit)
        count = await self._count_pooled(messages)
        if count.exactness is Exactness.UNAVAILABLE or count.value is None:
            raise _CallFailed(f"input counting is unavailable ({count.method})")
        if count.value > self.settings.max_input_tokens:
            return MessageOutcome("too_long", detail=f"input {count.label()} over max_input_tokens "
                                                     f"{self.settings.max_input_tokens}")

        def changed() -> MessageOutcome | None:
            if self.extracts.eligible(work.message_id):
                return None
            return MessageOutcome("memory_off", detail="memory was switched off while the job ran")

        last = None
        remaining = max_attempts - prior
        for seq in range(1, remaining + 1):
            done = await self._attempt(
                job, work.message_id, work.conversation_id, messages, count, seq,
                dispatch=lambda attempt_id: self.extracts.dispatch(job.id, work.message_id, seq=seq,
                                                                   attempt_id=attempt_id, admitted=count,
                                                                   identity=self._job_model),
                finish=self.extracts.finish_attempt,
                parse=lambda text, finish_reason: extraction.parse(text, finish_reason, limit=limit),
                changed=changed,
            )
            if isinstance(done, MessageOutcome):
                return done
            result, reply, invalid = done
            if reply is not None:
                if not reply.proposals:
                    return MessageOutcome("nothing_found")
                kept = tuple(p for p in reply.proposals if extraction.grounded(p.text, work.text))
                return MessageOutcome("proposed", kept, ungrounded=len(reply.proposals) - len(kept),
                                      over_limit=reply.over_limit)
            if result.status is AttemptStatus.COMPLETED:
                last = invalid
                continue
            if result.status is AttemptStatus.CANCELLED:
                outcome = changed()
                if outcome is not None:
                    return outcome
                raise _Stop("shut down" if self._closing else "paused")
            error = result.error
            short = work.message_id[:SHORT_ID]
            raise _CallFailed(
                f"attempt {seq} on {short}: {error.kind}" + (f" (HTTP {error.http_status})" if error.http_status else ""),
                f"attempt {seq} on {short}: {error.kind}: {error.message}",
            )
        label = f"{max_attempts} attempts" + (f" ({prior} prior)" if prior else "")
        return MessageOutcome("invalid_output", detail=f"{label}; the last: {last}")

    def _changed(self, item: MemoryItem) -> NoteOutcome | None:
        current = current_item(self.store._conn, item.id)
        if current is None or current.status != "active":
            return NoteOutcome("forgotten", item.revision, detail="forgotten while the job ran")
        if current.revision != item.revision:
            return NoteOutcome("changed_since", item.revision,
                               detail=f"changed to revision {current.revision} after the job read it")
        return None

    # --- status ---------------------------------------------------------------------------------

    def status(self) -> dict:
        """The backlog and the worker's state, for the API, the page, and the CLI."""
        self.records.reap()
        backlog = self.records.backlog()
        now = dt.datetime.now(dt.timezone.utc)
        oldest = min((b.oldest_pending_at for b in backlog if b.oldest_pending_at), default=None)
        progress = self._progress
        last = self.records.last_finished()
        return {
            "configured": self.settings is not None,
            "binding": None if self.binding is None else self.binding.name,
            "destination": None if self.binding is None else destination_of(self.binding).label,
            "problem": self.problem,
            "paused": self.records.paused,
            "worker": self._task is not None and not self._task.done(),
            "state": self._state(progress),
            "running": None if progress is None else {
                "job": _job_view(progress.job), "kind": progress.job.kind, "notes_done": progress.done,
                "notes": progress.total, "waiting_for_pool": progress.waiting_for_pool,
            },
            "pending_events": sum(b.pending_events for b in backlog),
            "oldest_pending_at": oldest,
            "oldest_pending_age_s": None if oldest is None else (now - dt.datetime.fromisoformat(oldest)).total_seconds(),
            "scopes": [_scope_view(b) for b in backlog],
            "last_committed": _job_view(self.records.last("committed")),
            "last_failed": _job_view(self.records.last("failed")),
            "last_error": self._last_error,
            "last_job": _job_view(last),
            "last_results": [] if last is None else [vars(r) for r in self.records.results(last.id)],
            "extraction": self._extraction_status(now),
        }

    def _extraction_status(self, now: dt.datetime) -> dict:
        self.extracts.reap()
        backlog = self.extracts.backlog()
        oldest = min((b.oldest_pending_at for b in backlog if b.oldest_pending_at), default=None)
        last = self.extracts.last_finished()
        return {
            "configured": self.extraction is not None,
            "problem": self.extraction_problem,
            "max_candidates_per_message": None if self.extraction is None else self.extraction.max_candidates_per_message,
            "pending_messages": sum(b.pending_events for b in backlog),
            "oldest_pending_at": oldest,
            "oldest_pending_age_s": None if oldest is None else (now - dt.datetime.fromisoformat(oldest)).total_seconds(),
            "scopes": [_scope_view(b) for b in backlog],
            "last_committed": _job_view(self.extracts.last("committed")),
            "last_failed": _job_view(self.extracts.last("failed")),
            "last_job": _job_view(last),
            "last_results": [] if last is None else [vars(r) for r in self.extracts.results(last.id)],
            "pending_candidates": self.extracts.pending_count(),
        }

    def _state(self, progress: _Progress | None) -> str:
        if self.problem is not None:
            return "not running: " + self.problem
        if progress is not None:
            return "waiting for the local pool" if progress.waiting_for_pool else "running"
        if self.records.paused:
            return "paused"
        return "idle" if self._task is not None else "not running in this process"


def _job_view(job: JobRecord | None) -> dict | None:
    return None if job is None else vars(job)


def _scope_view(scope: ScopeBacklog) -> dict:
    return {
        "scope_key": scope.scope_key, "processed_through": scope.processed_through,
        "pending_events": scope.pending_events, "pending_notes": scope.pending_notes,
        "oldest_pending_at": scope.oldest_pending_at, "latest_event": scope.latest_event,
        "running_job": None if scope.running is None else scope.running.id,
        "waiting_for_change": scope.waiting_for_change,
    }


def status_lines(status: dict) -> list[str]:
    """The status as short lines, for the CLI."""
    if not status["configured"]:
        lines = [f"maintenance: {status['state']}"]
    else:
        lines = [f"maintenance: {status['state']} · binding {status['binding']} ({status['destination']})"
                 + (" · paused" if status["paused"] and status["state"] != "paused" else "")]
    running = status["running"]
    if running is not None:
        job = running["job"]
        if running["kind"] == EXTRACT:
            lines.append(f"running: extraction job {job['id'][:12]} on {job['scope_key']}, "
                         f"{running['notes_done']}/{running['notes']} messages")
        else:
            lines.append(f"running: job {job['id'][:12]} on {job['scope_key']}, events {job['after_event'] + 1}-"
                         f"{job['through_event']}, {running['notes_done']}/{running['notes']} notes")
    if status["pending_events"]:
        age = status["oldest_pending_age_s"]
        lines.append(f"pending: {status['pending_events']} event{'s' if status['pending_events'] != 1 else ''}"
                     + ("" if age is None else f", oldest {_age(age)} old"))
        for scope in status["scopes"]:
            wait = " · waiting for a change or Run now after a failed job" if scope["waiting_for_change"] else ""
            lines.append(f"  {scope['scope_key']}: {scope['pending_events']} events, {scope['pending_notes']} notes"
                         f"{wait}")
    else:
        lines.append("pending: nothing")
    for label, key in (("last committed", "last_committed"), ("last failed", "last_failed")):
        job = status[key]
        if job is not None:
            lines.append(f"{label}: job {job['id'][:12]} on {job['scope_key']} at {job['finished_at']}"
                         + (f": {job['error']}" if job["error"] else ""))
    if status["last_error"]:
        lines.append(f"last error in this process: {status['last_error']}")
    results = status["last_results"]
    if results:
        lines.append("last job's notes: " + ", ".join(f"{r['memory_id'][:SHORT_ID]} {r['outcome']}" for r in results))
    return lines + _extraction_lines(status["extraction"])


def _extraction_lines(status: dict) -> list[str]:
    if not status["configured"]:
        return ["extraction: not configured (no [maintenance.extraction] section)"]
    lines = [f"extraction: up to {status['max_candidates_per_message']} candidates per message · "
             f"{status['pending_candidates']} pending your review"]
    if status["pending_messages"]:
        age = status["oldest_pending_age_s"]
        lines.append(f"  queued: {status['pending_messages']} message{'s' if status['pending_messages'] != 1 else ''}"
                     + ("" if age is None else f", oldest {_age(age)} old"))
        for scope in status["scopes"]:
            wait = " · waiting for a new message or Run now after a failed job" if scope["waiting_for_change"] else ""
            lines.append(f"    {scope['scope_key']}: {scope['pending_events']} messages{wait}")
    else:
        lines.append("  queued: nothing")
    for label, key in (("last committed", "last_committed"), ("last failed", "last_failed")):
        job = status[key]
        if job is not None:
            lines.append(f"  {label}: job {job['id'][:12]} on {job['scope_key']} at {job['finished_at']}"
                         + (f": {job['error']}" if job["error"] else ""))
    results = status["last_results"]
    if results:
        lines.append("  last job's messages: " + ", ".join(_result_line(r) for r in results))
    return lines


def _result_line(result: dict) -> str:
    counts = [f"{result[k]} {k.replace('_', ' ')}" for k in ("stored", "duplicate", "suppressed", "ungrounded",
                                                              "over_limit") if result[k]]
    return f"{result['message_id'][:SHORT_ID]} {result['outcome']}" + (f" ({', '.join(counts)})" if counts else "")


def _age(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"
