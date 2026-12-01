"""The D12 arms: bare, and the harness with Web Auto or Web On.

Bare: each question alone, with no system prompt, no search, no memory.

Harness (E2): each question is a new conversation in the arm's web mode, with
memory off, sent through the controller like any user message, so routing,
search, packing, admission, and the D8 check run unchanged. The run's
database keeps the fetched passages; the records name sources by alias, URL,
and title, and carry no passage text.

Every arm: one dispatch per question; a failed generation is an outcome, not
something to retry.

T15: every item records where its wall time went (`generation_s`,
`first_visible_text_s`; harness arms also `admission_s` and `counting_s`),
its dispatch count, and, for a detecting binding, the model it ran on.
Harness arms also record counter calls, counting HTTP requests and tokenizer
cache hits. Only the evaluation runner wraps the adapter's counter. A run is
evidence about one model file: when the server reports another model, the
arm stops with a `stopped` record instead of mixing two models in one file.
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Mapping, Sequence
from unittest.mock import patch

from dataclasses import asdict

from chat_harness.config import Binding, WebSettings
from chat_harness.controller import Controller
from chat_harness.domain import AttemptResult, HarnessError, Message, ModelIdentity, Role, TextDelta
from chat_harness.evaluation.counting import CountingProbe
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.recording import missed_text
from chat_harness.grounding import RULES
from chat_harness.evaluation.records import (
    attempt_fields,
    count_to_dict,
    harness_revision,
    identity_fields,
    launch_fields,
    question_snapshot,
    refused_fields,
    seconds,
    server_timings,
)
from chat_harness.labels import sent
from chat_harness.providers.base import ChatAdapter
from chat_harness.search.coverage import RULE as COVERAGE_RULE
from chat_harness.search.library import Library
from chat_harness.search.pipeline import STALE_GUIDANCE_VERSION
from chat_harness.search.routing import WebMode
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from chat_harness.views import check_view, citation_views, source_views

ARM_BARE = "bare"
ARM_WEB_AUTO = "web_auto"
ARM_WEB_ON = "web_on"
ARM_LIBRARY = "library"  # T21: web off, the local library on — the offline arm. Local bindings only.
WEB_MODES = {ARM_WEB_AUTO: WebMode.AUTO, ARM_WEB_ON: WebMode.ON, ARM_LIBRARY: WebMode.OFF}
ARMS = (ARM_BARE, *WEB_MODES)
WALL_TIME_NOTE = "wall_time_s is measured client-side and includes network time"
HARNESS_TIME_NOTE = "wall_time_s includes routing, search, page fetches, and counting as well as generation"
TIMING_NOTE = ("all *_s fields are client-side monotonic-clock differences; generation_s runs from dispatch to the "
               "terminal event and first_visible_text_s to the first answer text delta, excluding separate reasoning; "
               "admission_s covers routing, search, fetches, counting, and admission; count_calls counts count_input "
               "calls, count_http_requests counts HTTP requests during those calls, and tokenizer_cache_hits counts "
               "reuse of native tokenization results")
SEARCHED_THEN_REFUSED = "already been sent"  # the T14 note on a refusal that followed a search
STOPPED_MODEL_CHANGED = "model changed"


def run_header(
    adapter: ChatAdapter, *, run_id: str, set_path: Path, set_sha256: str, questions: int, repo_root: Path,
    arm: str = ARM_BARE, identity: ModelIdentity | None = None,
    gold_oldest_as_of: str | None = None, expired: Sequence[Mapping[str, str]] = (),
    model_launch: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """`gold_oldest_as_of` and `expired` (T38): the earliest date a question's gold was checked, and the
    confirmed questions left out because their `valid_until` has passed. Each is in the header only when the
    set has such a question. `model_launch` (T26, a row): what the row knows of how it launched the server
    (`launch_args`, `launch_extra`), added to `model`; None adds nothing."""
    binding = adapter.binding
    model = identity_fields(identity)
    if model is not None:  # plan step 1.2: two rows with different launches are never mistaken for one
        model["launch"] = launch_fields(getattr(adapter, "last_props", None))
        model.update(model_launch or {})
    dated: dict[str, Any] = {}
    if gold_oldest_as_of is not None:
        dated["gold_oldest_as_of"] = gold_oldest_as_of
    if expired:
        dated["expired"] = [dict(e) for e in expired]
    return {
        "record": "run",
        "kind": "factual",
        "arm": arm,
        "run_id": run_id,
        "binding": binding.name,
        "model_id": binding.model.model_id,
        "model": model,  # a detecting binding's loaded model (T15); None when named in config
        "endpoint": adapter.capabilities().endpoint,
        "sampling": {"temperature": binding.model.temperature, "top_p": binding.model.top_p},
        "max_output_tokens": binding.execution.max_output_tokens,
        "attempt_deadline_s": binding.execution.attempt_deadline_s,
        "usage_exactness": binding.model.usage_exactness,
        "question_set": str(set_path),
        "question_set_sha256": set_sha256,
        "questions": questions,
        "harness": harness_revision(repo_root),
        "started_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "note": WALL_TIME_NOTE if arm == ARM_BARE else HARNESS_TIME_NOTE,
        "timing_note": TIMING_NOTE,
        **dated,
    }


def library_header(library: Library | None) -> dict[str, Any] | None:
    """The local library an arm could read (T21): its roots by folder name (not where they are on this
    machine), and the index's size and build time. None: no library is configured."""
    if library is None:
        return None
    files, passages = library.counts()
    header = {"roots": [root.name for root in library.roots], "files": files, "passages": passages,
              "built_at": library.built_at()}
    if library.form() == "kept":  # T35: an index read the other way is another library; flat is as before
        header["file_code"] = "kept"
    return header


def harness_header(binding: Binding, web: WebSettings, database: Path,
                   library: Library | None = None) -> dict[str, Any]:
    """What a harness arm adds to the run header: the limits, web bounds, D8 rules, and where the passages are.
    `source_guards`: the arm ran with T18's note and link rule, as chat does (absent from earlier runs: off)."""
    return {
        "library": library_header(library),
        "d8_rules": RULES,
        "coverage_rule": COVERAGE_RULE,  # T43 (DECISIONS D44): D9 trigger 2's rule; absent from earlier runs: r1
        "source_guards": True,
        "stale_web_guidance": STALE_GUIDANCE_VERSION,
        "memory": "off",
        "database": str(database),
        "context_policy": asdict(binding.context_policy()),
        "web": web.model_dump(mode="json", exclude={"api_key_env", "local_roots"}),
    }


def bare_messages(question: Question) -> list[Message]:
    return [Message(Role.USER, question.question)]


def stopped_record(before: ModelIdentity, now: ModelIdentity, *, done: int) -> dict[str, Any]:
    """The trailing record of an arm that stopped because the server reported another model (T15)."""
    return {"record": "stopped", "reason": STOPPED_MODEL_CHANGED, "items_done": done,
            "was": identity_fields(before), "now": identity_fields(now), "detail": now.change_from(before)}


def _changed(expected: ModelIdentity | None, found: ModelIdentity | None) -> bool:
    return expected is not None and found is not None and found.key != expected.key


async def _generate(stream) -> tuple[AttemptResult, dict[str, Any]]:
    """Drain an attempt stream, timing the first text delta and the terminal event."""
    started = time.monotonic()
    first = None
    async for event in stream:
        if first is None and isinstance(event, TextDelta):
            first = time.monotonic()
    ended = time.monotonic()
    return stream.result, {"first_visible_text_s": seconds(started, first), "generation_s": seconds(started, ended)}


async def run_bare(
    adapter: ChatAdapter, questions: Sequence[Question], *, run_id: str, identity: ModelIdentity | None = None,
) -> AsyncIterator[dict[str, Any]]:
    refresh: Callable[[], Any] | None = getattr(adapter, "refresh", None) if identity is not None else None
    for done, question in enumerate(questions):
        if refresh is not None:  # a detecting binding reads /props before each item, as the controller does
            await refresh()
            found = getattr(adapter, "identity", None)
            if _changed(identity, found):
                yield stopped_record(identity, found, done=done)
                return
        messages = bare_messages(question)
        stream = Turn(adapter, messages, conversation_id=run_id).dispatch()
        started = time.monotonic()
        result, timing = await _generate(stream)
        yield {
            "record": "item",
            "question": question_snapshot(question),
            "messages": [{"role": m.role.value, "content": m.content} for m in messages],
            **attempt_fields(result),
            "wall_time_s": round(time.monotonic() - started, 3),
            **timing,
            "server_timings": server_timings(result),  # T26
            "dispatches": 1,
            "model": identity_fields(getattr(adapter, "identity", None)) if identity is not None else None,
        }


async def run_harness(
    controller: Controller, binding_name: str, arm: str, questions: Sequence[Question],
    identity: ModelIdentity | None = None, misses: Callable[[], Sequence[Mapping[str, Any]]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """`misses` (T42, a replayed arm): every request so far that was not in the recording. A question whose
    turn adds to it is not answered: its record is a refusal carrying `replay_missed`, with no dispatch."""
    store = controller.store
    adapter = controller.adapter(binding_name)
    probe = CountingProbe(adapter)
    with patch.object(adapter, "count_input", probe):
        for done, question in enumerate(questions):
            conversation = store.create_conversation(memory_enabled=False, web_mode=str(WEB_MODES[arm])).id
            probe.reset()
            before = len(misses()) if misses is not None else 0
            started = time.monotonic()
            refused: Exception | None = None
            turn = None
            try:
                turn = await controller.new_turn(conversation, question.question, binding_name)
            except HarnessError as exc:  # refused before anything was sent to the model
                refused = exc
            admitted = time.monotonic()
            missed = [dict(m) for m in misses()[before:]] if misses is not None else []
            if turn is not None and _changed(identity, turn.model_identity):
                controller.release(turn)
                yield stopped_record(identity, turn.model_identity, done=done)
                return
            if turn is not None and missed:  # admitted on less than the recording run read: not this arm's answer
                controller.release(turn)
                refused = HarnessError(missed_text(missed))
            if refused is not None:
                yield {
                    "record": "item",
                    "question": question_snapshot(question),
                    **refused_fields(refused),
                    "wall_time_s": seconds(started, admitted),
                    "admission_s": seconds(started, admitted),
                    **probe.fields(),
                    "first_visible_text_s": None, "generation_s": None, "server_timings": None, "dispatches": 0,
                    "searched_then_refused": SEARCHED_THEN_REFUSED in str(refused),
                    "model": identity_fields(controller.identity(binding_name)) if identity is not None else None,
                    "harness": {"conversation_id": conversation, "turn_id": None},
                    **({"replay_missed": missed} if missed else {}),
                }
                continue
            try:
                result, timing = await _generate(turn.dispatch())
            finally:
                controller.release(turn)
            yield {
                "record": "item",
                "question": question_snapshot(question),
                **attempt_fields(result),
                "wall_time_s": round(time.monotonic() - started, 3),
                "admission_s": seconds(started, admitted),
                **probe.fields(),
                **timing,
                "server_timings": server_timings(result),  # T26
                "dispatches": turn.attempts_used,
                "searched_then_refused": False,
                "model": identity_fields(turn.model_identity) if identity is not None else None,
                "harness": harness_fields(store, turn, result),
            }


def harness_fields(store: ConversationStore, turn: Turn, result: AttemptResult) -> dict[str, Any]:
    """The turn as the harness admitted and checked it, read back from the store. No passage text."""
    record = store.get_turn(turn.turn_id)
    pack = turn.context
    answered = result.has_answer
    web = None if record.web is None else {**vars(record.web), "mode": str(record.web.mode)}
    library = record.library
    if web is not None and library is not None:  # T21: a turn that only read the library carries its D9 mark there
        if library.searched and web["from_sources"] is None:
            web["from_sources"] = library.from_sources
        web["library"] = vars(library)
    return {
        "conversation_id": turn.conversation_id,
        "turn_id": turn.turn_id,
        "context": {"label": pack.label(), "input": count_to_dict(pack.input_count),
                    "input_allowance": pack.policy.hard_input_allowance},
        "web": web,
        # T36: every page requested for the turn, with why one was not read. The store keeps only a count.
        "fetches": None if pack.web is None else [
            {"url": f.url, "status": f.status, "reason": f.reason, "detail": f.detail, "replacement": f.replacement}
            for f in pack.web.fetches],
        "sources": source_views(sent(pack)),
        "evidence_passed_over": pack.passed_over,  # T39: candidates tried that did not fit; 0 under "stop"
        "check": check_view(store.answer_check(result.attempt_id)) if answered else None,
        "citations": citation_views(result.text, record.seq, store.aliases(turn.conversation_id)) if answered else [],
    }
