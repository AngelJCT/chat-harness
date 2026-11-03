"""The D12 arms: bare, and the harness with Web Auto or Web On.

Bare: each question alone, with no system prompt, no search, no memory.

Harness (E2): each question is a new conversation in the arm's web mode, with
memory off, sent through the controller like any user message, so routing,
search, packing, admission, and the D8 check run unchanged. The run's
database keeps the fetched passages; the records name sources by alias, URL,
and title, and carry no passage text.

Every arm: one dispatch per question; a failed generation is an outcome, not
something to retry.
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

from dataclasses import asdict

from chat_harness.config import Binding, WebSettings
from chat_harness.controller import Controller
from chat_harness.domain import AttemptResult, AttemptStatus, HarnessError, Message, Role
from chat_harness.evaluation.questions import Question
from chat_harness.grounding import RULES
from chat_harness.evaluation.records import (
    attempt_fields,
    count_to_dict,
    harness_revision,
    question_snapshot,
    refused_fields,
)
from chat_harness.labels import sent
from chat_harness.providers.base import ChatAdapter
from chat_harness.search.routing import WebMode
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from chat_harness.views import check_view, citation_views, source_views

ARM_BARE = "bare"
ARM_WEB_AUTO = "web_auto"
ARM_WEB_ON = "web_on"
WEB_MODES = {ARM_WEB_AUTO: WebMode.AUTO, ARM_WEB_ON: WebMode.ON}
ARMS = (ARM_BARE, *WEB_MODES)
WALL_TIME_NOTE = "wall_time_s is measured client-side and includes network time"
HARNESS_TIME_NOTE = "wall_time_s includes routing, search, page fetches, and counting as well as generation"


def run_header(
    adapter: ChatAdapter, *, run_id: str, set_path: Path, set_sha256: str, questions: int, repo_root: Path,
    arm: str = ARM_BARE,
) -> dict[str, Any]:
    binding = adapter.binding
    return {
        "record": "run",
        "kind": "factual",
        "arm": arm,
        "run_id": run_id,
        "binding": binding.name,
        "model_id": binding.model.model_id,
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
    }


def harness_header(binding: Binding, web: WebSettings, database: Path) -> dict[str, Any]:
    """What a harness arm adds to the run header: the limits, web bounds, D8 rules, and where the passages are."""
    return {
        "d8_rules": RULES,
        "memory": "off",
        "database": str(database),
        "context_policy": asdict(binding.context_policy()),
        "web": web.model_dump(mode="json", exclude={"api_key_env"}),
    }


def bare_messages(question: Question) -> list[Message]:
    return [Message(Role.USER, question.question)]


async def run_bare(adapter: ChatAdapter, questions: Sequence[Question], *, run_id: str) -> AsyncIterator[dict[str, Any]]:
    for question in questions:
        messages = bare_messages(question)
        stream = Turn(adapter, messages, conversation_id=run_id).dispatch()
        started = time.monotonic()
        async for _ in stream:
            pass
        elapsed = time.monotonic() - started
        yield {
            "record": "item",
            "question": question_snapshot(question),
            "messages": [{"role": m.role.value, "content": m.content} for m in messages],
            **attempt_fields(stream.result),
            "wall_time_s": round(elapsed, 3),
        }


async def run_harness(
    controller: Controller, binding_name: str, arm: str, questions: Sequence[Question]
) -> AsyncIterator[dict[str, Any]]:
    store = controller.store
    for question in questions:
        conversation = store.create_conversation(memory_enabled=False, web_mode=str(WEB_MODES[arm])).id
        started = time.monotonic()
        try:
            turn = await controller.new_turn(conversation, question.question, binding_name)
        except HarnessError as exc:  # refused before anything was sent to the model
            yield {
                "record": "item",
                "question": question_snapshot(question),
                **refused_fields(exc),
                "wall_time_s": round(time.monotonic() - started, 3),
                "harness": {"conversation_id": conversation, "turn_id": None},
            }
            continue
        try:
            stream = turn.dispatch()
            async for _ in stream:
                pass
        finally:
            controller.release(turn)
        yield {
            "record": "item",
            "question": question_snapshot(question),
            **attempt_fields(stream.result),
            "wall_time_s": round(time.monotonic() - started, 3),
            "harness": harness_fields(store, turn, stream.result),
        }


def harness_fields(store: ConversationStore, turn: Turn, result: AttemptResult) -> dict[str, Any]:
    """The turn as the harness admitted and checked it, read back from the store. No passage text."""
    record = store.get_turn(turn.turn_id)
    pack = turn.context
    completed = result.status is AttemptStatus.COMPLETED
    web = None if record.web is None else {**vars(record.web), "mode": str(record.web.mode)}
    return {
        "conversation_id": turn.conversation_id,
        "turn_id": turn.turn_id,
        "context": {"label": pack.label(), "input": count_to_dict(pack.input_count),
                    "input_allowance": pack.policy.hard_input_allowance},
        "web": web,
        "sources": source_views(sent(pack)),
        "check": check_view(store.answer_check(result.attempt_id)) if completed else None,
        "citations": citation_views(result.text, record.seq, store.aliases(turn.conversation_id)) if completed else [],
    }
