"""A user turn: frozen admission and the generative-attempt ceiling.

The binding and budget are resolved once when the turn is admitted. Every
dispatch, including a retry after failure or cancellation, gets a new attempt
ID and counts against the ceiling. The dispatch that would exceed it is
refused before any request is sent.

A turn resumed after a restart passes its stored budget and the number of
attempts already recorded. That snapshot can become stale: the store checks
the persisted ceiling atomically when recording a dispatch. With a recorder,
each dispatch is recorded before any request can be sent; if that recording
fails, nothing is sent.

A turn built from a context pack (T6) sends the pack's messages and hands the
pack to the recorder with each dispatch.

A turn on a detecting llama-server binding (T13a) is built with the model
the server reported just before (`model_identity`); each dispatch carries it,
so the attempt records the model it ran on. `notices` holds lines for the
answer, such as a change of loaded model.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Protocol, Sequence

from chat_harness.attempt import AttemptStream
from chat_harness.context import Pack
from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptResult,
    AttemptStatus,
    CallRole,
    ChatRequest,
    ContinueTarget,
    DocumentTarget,
    ExecutionBudget,
    Message,
    ModelIdentity,
    Thinking,
    new_id,
)
from chat_harness.providers.base import ChatAdapter


class TurnRecorder(Protocol):
    def attempt_dispatched(self, request: ChatRequest, context: Pack | None) -> None: ...

    def attempt_finished(self, turn_id: str, result: AttemptResult) -> None: ...


class Turn:
    def __init__(
        self,
        adapter: ChatAdapter,
        messages: Sequence[Message],
        *,
        conversation_id: str,
        turn_id: str | None = None,
        call_role: CallRole = CallRole.ANSWER,
        structured_output_schema: Mapping[str, Any] | None = None,
        thinking: Thinking | None = None,
        budget: ExecutionBudget | None = None,
        prior_attempts: int = 0,
        recorder: TurnRecorder | None = None,
        context: Pack | None = None,
        model_identity: ModelIdentity | None = None,
        notices: Sequence[str] = (),
        answered_by: str | None = None,
        continuation: ContinueTarget | None = None,
        producing_gguf: str | None = None,
        document: DocumentTarget | None = None,
        check_launch: Callable[[], None] | None = None,
        workspace_file_id: str | None = None,
        workspace_base_revision: int | None = None,
        workspace_base_name: str | None = None,
        workspace_base_body: str | None = None,
        workspace_auto_capture: bool = False,
        code_continue_lang: str | None = None,
        code_continue_body: str | None = None,
        code_continue_source: dict | None = None,
    ) -> None:
        if context is not None and tuple(messages) != context.messages:
            raise ValueError("a turn built from a context pack must send the pack's messages")
        self._adapter = adapter
        self.binding = adapter.binding
        self.budget = budget or self.binding.execution.budget()
        self.conversation_id = conversation_id
        self.turn_id = turn_id or new_id("turn")
        self.call_role = call_role
        self.messages = tuple(messages)
        self._structured_output_schema = structured_output_schema
        self._thinking = thinking
        self._prior_attempts = prior_attempts
        self._recorder = recorder
        self.context = context
        self.model_identity = model_identity
        self.notices = list(notices)
        self.document = document
        self.continuation = continuation
        self.producing_gguf = producing_gguf
        self._check_launch = check_launch
        self.workspace_file_id = workspace_file_id
        self.workspace_base_revision = workspace_base_revision
        self.workspace_base_name = workspace_base_name
        self.workspace_base_body = workspace_base_body
        self.workspace_auto_capture = workspace_auto_capture
        self.code_continue_lang = code_continue_lang
        self.code_continue_body = code_continue_body
        self.code_continue_source = code_continue_source
        self.answered_by = answered_by  # T25: "controller:<kind>" when the controller computes the answer
        self._streams: list[AttemptStream] = []

    @property
    def attempts_used(self) -> int:
        return self._prior_attempts + len(self._streams)

    def dispatch(self) -> AttemptStream:
        if self.attempts_used >= self.budget.max_attempts:
            raise AttemptCeilingReached(
                f"attempt ceiling reached ({self.attempts_used}/{self.budget.max_attempts}) for turn {self.turn_id}"
            )
        if self._check_launch:
            self._check_launch()
        request = ChatRequest(
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            attempt_id=new_id("att"),
            call_role=self.call_role,
            binding_name=self.binding.name,
            model_id=self.binding.model.model_id,
            messages=self.messages,
            budget=self.budget,
            structured_output_schema=self._structured_output_schema,
            thinking=self._thinking,
            admitted_input=None if self.context is None else self.context.input_count,
            model_identity=self.model_identity,
            answered_by=self.answered_by,
            continuation=self.continuation, document=self.document,
            producing_gguf=self.producing_gguf,
            runtime=(self.binding.runtime or "openai-chat") if self.answered_by is None else None,
        )
        # A capability refusal raises here, before the attempt is counted or sent.
        stream = self._adapter.start(request)
        if self._recorder is not None:
            # The request goes out only when the stream is first iterated, so a
            # recording failure here means nothing was sent.
            self._recorder.attempt_dispatched(request, self.context)
            stream.add_finish_callback(lambda result: self._recorder.attempt_finished(self.turn_id, result))
        self._streams.append(stream)
        return stream

    def results(self) -> list[AttemptResult]:
        return [s.result for s in self._streams if s.finished]

    def answer(self) -> AttemptResult | None:
        """The latest completed attempt with text in this process, or None. Partial text is never an answer,
        and neither is a completion with no text."""
        for result in reversed(self.results()):
            if result.has_answer:
                return result
        return None
