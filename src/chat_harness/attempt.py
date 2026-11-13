"""One dispatched attempt: event delivery, cancellation, and the final result.

Provider-neutral. An adapter supplies a producer (an async iterator of
normalized events that ends with Completed or Failed). AttemptStream runs it
in a task, enforces the attempt deadline, and guarantees:

- exactly one terminal event per attempt;
- after cancel(), nothing else is delivered: no further text_delta and no
  completed, even if the provider had already finished;
- the HTTP stream is closed before the terminal event is returned;
- the result's text is exactly the text that was delivered.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from chat_harness.domain import (
    AttemptError,
    AttemptEvent,
    AttemptResult,
    AttemptStatus,
    Cancelled,
    Completed,
    ErrorKind,
    Failed,
    Progress,
    ProviderDiagnostics,
    Started,
    TextDelta,
    Usage,
    UsageReported,
)

_WAKE = object()


@dataclass
class DiagnosticsBuilder:
    """Mutable diagnostics an adapter fills while streaming; frozen into the result."""

    response_id: str | None = None
    reported_model: str | None = None
    http_status: int | None = None
    reasoning_chars: int = 0
    raw_usage: dict[str, Any] | None = None
    provider_message: str | None = None
    done_marker: bool = False
    stream_ended: bool = False
    server_prompt_tokens: int | None = None
    server_cached_tokens: int | None = None
    server_generated_tokens: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def freeze(self) -> ProviderDiagnostics:
        return ProviderDiagnostics(
            response_id=self.response_id,
            reported_model=self.reported_model,
            http_status=self.http_status,
            reasoning_chars=self.reasoning_chars,
            raw_usage=self.raw_usage,
            provider_message=self.provider_message,
            done_marker=self.done_marker,
            stream_ended=self.stream_ended,
            server_prompt_tokens=self.server_prompt_tokens,
            server_cached_tokens=self.server_cached_tokens,
            server_generated_tokens=self.server_generated_tokens,
            extra=dict(self.extra),
            warnings=tuple(self.warnings),
        )


class AttemptStream:
    """Async iterator of AttemptEvents for one attempt. Single use."""

    def __init__(
        self,
        attempt_id: str,
        producer: AsyncIterator[AttemptEvent],
        diagnostics: DiagnosticsBuilder,
        deadline_s: float,
    ) -> None:
        self.attempt_id = attempt_id
        self._producer = producer
        self._diagnostics = diagnostics
        self._deadline_s = deadline_s
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._started = False
        self._cancel_requested = False
        self._text: list[str] = []
        self._usage: Usage | None = None
        self._result: AttemptResult | None = None
        self._finish_callbacks: list[Callable[[AttemptResult], None]] = []
        self.internal_exception: Exception | None = None

    @property
    def result(self) -> AttemptResult:
        if self._result is None:
            raise RuntimeError("attempt has not finished")
        return self._result

    @property
    def finished(self) -> bool:
        return self._result is not None

    def add_finish_callback(self, callback: Callable[[AttemptResult], None]) -> None:
        """Called once with the result, before the terminal event is returned.

        If a callback raises (for example, the store refuses a write), the error
        surfaces from the iteration; the result itself stays available.
        """
        if self._result is not None:
            raise RuntimeError("attempt has already finished")
        self._finish_callbacks.append(callback)

    def cancel(self) -> None:
        """Request cancellation. Safe to call from a signal handler or repeatedly."""
        if self._result is not None or self._cancel_requested:
            return
        self._cancel_requested = True
        if self._task is not None:
            self._task.cancel()
        self._queue.put_nowait(_WAKE)

    def __aiter__(self) -> AttemptStream:
        return self

    async def __anext__(self) -> AttemptEvent:
        if self._result is not None:
            raise StopAsyncIteration
        if not self._started:
            self._started = True
            if self._cancel_requested:
                # Cancelled before dispatch: no request was sent.
                return await self._finish_cancelled(client_closed=False, remote_stopped=True)
            self._task = asyncio.create_task(self._pump())
            return Started(self.attempt_id)
        while True:
            if self._cancel_requested:
                return await self._cancelled()
            item = await self._queue.get()
            if self._cancel_requested:
                return await self._cancelled()
            if item is _WAKE:
                continue
            if isinstance(item, TextDelta):
                self._text.append(item.text)
                return item
            if isinstance(item, UsageReported):
                self._usage = item.usage
                return item
            if isinstance(item, Progress):
                return item
            if isinstance(item, Completed):
                return await self._finish(item, AttemptStatus.COMPLETED, None, False, True, item.finish_reason)
            if isinstance(item, Failed):
                return await self._finish(item, AttemptStatus.FAILED, item.error, item.client_closed, item.remote_stopped, None)
            raise TypeError(f"unexpected producer item {item!r}")

    async def _pump(self) -> None:
        try:
            async with asyncio.timeout(self._deadline_s):
                async for item in self._producer:
                    self._queue.put_nowait(item)
                    if isinstance(item, (Completed, Failed)):
                        return
            self._queue.put_nowait(self._internal_failure("producer ended without a terminal event"))
        except TimeoutError:
            self._queue.put_nowait(
                Failed(
                    self.attempt_id,
                    AttemptError(ErrorKind.TIMEOUT, f"attempt deadline of {self._deadline_s:g}s reached"),
                    client_closed=True,
                    remote_stopped=None,
                )
            )
        except Exception as exc:
            # A bug must end the attempt, not hang the consumer. The message
            # carries only the type; the exception stays on the stream.
            self.internal_exception = exc
            self._queue.put_nowait(self._internal_failure(f"internal error ({type(exc).__name__})"))
        finally:
            await self._producer.aclose()

    def _internal_failure(self, message: str) -> Failed:
        return Failed(
            self.attempt_id,
            AttemptError(ErrorKind.INTERNAL, message),
            client_closed=True,
            remote_stopped=None,
        )

    async def _settle(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _cancelled(self) -> Cancelled:
        # If the provider had already ended its stream, generation is known to have stopped.
        ended = self._diagnostics.stream_ended
        return await self._finish_cancelled(client_closed=not ended, remote_stopped=True if ended else None)

    async def _finish_cancelled(self, *, client_closed: bool, remote_stopped: bool | None) -> Cancelled:
        await self._settle()
        event = Cancelled(self.attempt_id, client_closed=client_closed, remote_stopped=remote_stopped)
        self._set_result(self._build(AttemptStatus.CANCELLED, None, client_closed, remote_stopped, None))
        return event

    async def _finish(self, event, status, error, client_closed, remote_stopped, finish_reason):
        await self._settle()
        self._set_result(self._build(status, error, client_closed, remote_stopped, finish_reason))
        return event

    def _set_result(self, result: AttemptResult) -> None:
        self._result = result
        for callback in self._finish_callbacks:
            callback(result)

    def _build(self, status, error, client_closed, remote_stopped, finish_reason) -> AttemptResult:
        text = "".join(self._text)
        return AttemptResult(
            attempt_id=self.attempt_id,
            status=status,
            text=text,
            interrupted=status is not AttemptStatus.COMPLETED and bool(text),
            finish_reason=finish_reason,
            usage=self._usage,
            error=error,
            client_closed=client_closed,
            remote_stopped=remote_stopped,
            diagnostics=self._diagnostics.freeze(),
        )
