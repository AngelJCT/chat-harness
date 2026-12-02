"""Adapter for OpenAI-shaped streaming chat completions (DECISIONS D1).

Speaks `POST {base_url}/chat/completions` with `stream: true`, which hosted
APIs such as OpenRouter and llama-server's /v1 endpoint both accept. The
llama-server native endpoints (/tokenize, /apply-template, cache counters)
are a separate extension (T2n).

There are no retries here or in the HTTP client: one attempt is one request.
"""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any, AsyncIterator, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from chat_harness.attempt import AttemptStream, DiagnosticsBuilder
from chat_harness.config import PLACEHOLDER_MODEL_ID, Binding
from chat_harness.context import reconcile
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    AttemptError,
    AttemptEvent,
    Capability,
    CapabilityError,
    CapabilityReport,
    ChatRequest,
    Completed,
    ConfigError,
    ErrorKind,
    Exactness,
    Failed,
    FinishReason,
    Message,
    Support,
    Progress,
    TextDelta,
    TokenCount,
    Usage,
    UsageReported,
)

_ERROR_BODY_LIMIT = 64 * 1024
_MESSAGE_LIMIT = 500
_USAGE_METHOD = "provider_reported"
# UNVERIFIED: field names for separated reasoning text. `reasoning_content` is
# what llama-server and DeepSeek-style servers send; `reasoning` is what
# OpenRouter sends. A server that leaves reasoning inline in `content` (for
# example inside <think> tags) is not detected here.
_REASONING_FIELDS = ("reasoning_content", "reasoning")
PROGRESS_STEP = 200  # reasoning characters between two progress events (a design choice, not a measurement)
_FINISH_REASONS = {
    "stop": FinishReason.STOP,
    "length": FinishReason.LENGTH,
    "content_filter": FinishReason.CONTENT_FILTER,
    "tool_calls": FinishReason.TOOL_CALLS,
    "function_call": FinishReason.TOOL_CALLS,
}


class OpenAIChatAdapter:
    def __init__(
        self,
        binding: Binding,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        if binding.model.model_id == PLACEHOLDER_MODEL_ID:
            raise ConfigError(f"binding {binding.name!r}: set model.model_id (still {PLACEHOLDER_MODEL_ID})")
        self.binding = binding
        self._transport = transport
        self._api_key: str | None = None
        key_env = binding.connection.api_key_env
        if key_env:
            key = (os.environ if environ is None else environ).get(key_env)
            if not key:
                raise ConfigError(f"binding {binding.name!r}: environment variable {key_env} is not set")
            self._api_key = key

    def __repr__(self) -> str:
        return f"OpenAIChatAdapter(binding={self.binding.name!r})"

    @property
    def endpoint(self) -> str:
        return self.binding.connection.base_url.rstrip("/") + "/chat/completions"

    def capabilities(self) -> CapabilityReport:
        caps = self.binding.capabilities
        return CapabilityReport(
            binding_name=self.binding.name,
            model_id=self.binding.model.model_id,
            endpoint=self.endpoint,
            capabilities={cap: caps.get(cap) for cap in Capability},
            input_counting=Exactness.ESTIMATE,
            context_limit_tokens=self.binding.model.context_limit_tokens,
            max_output_tokens_limit=self.binding.model.max_output_tokens_limit,
        )

    async def prepare(self) -> list[str]:
        return []  # nothing to probe on a plain OpenAI-shaped endpoint

    async def count_input(self, messages: Sequence[Message]) -> TokenCount:
        # No counting endpoint on this path; exact counts through llama-server are T2n.
        return utf8_bytes_estimate(messages)

    def start(self, request: ChatRequest) -> AttemptStream:
        self._refuse_unimplemented(request)
        diagnostics = DiagnosticsBuilder()
        producer = self._produce(request, self._body(request), diagnostics)
        return AttemptStream(request.attempt_id, producer, diagnostics, request.budget.attempt_deadline_s)

    # --- request ------------------------------------------------------------

    def _refuse_unimplemented(self, request: ChatRequest) -> None:
        for capability in sorted(request.requested_capabilities()):
            support = self.binding.capabilities.get(capability)
            if support is not Support.SUPPORTED:
                raise CapabilityError(
                    capability,
                    f"binding {self.binding.name!r} marks {capability} as {support}; request refused before dispatch",
                )
            raise CapabilityError(
                capability,
                f"{capability} is marked supported for {self.binding.name!r}, but this adapter does not implement it "
                "yet (T0 is text-only); request refused before dispatch",
            )

    @staticmethod
    def _messages(messages: Sequence[Message]) -> list[dict[str, str]]:
        return [{"role": m.role.value, "content": m.content} for m in messages]

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        model = self.binding.model
        body: dict[str, Any] = {
            "model": request.model_id,
            "messages": self._messages(request.messages),
            "stream": True,
            self.binding.connection.output_limit_param: request.budget.max_output_tokens,
        }
        if model.temperature is not None:
            body["temperature"] = model.temperature
        if model.top_p is not None:
            body["top_p"] = model.top_p
        if self.binding.capabilities.stream_usage is Support.SUPPORTED:
            body["stream_options"] = {"include_usage": True}
        return body

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "text/event-stream", "Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _client(self) -> httpx.AsyncClient:
        conn = self.binding.connection
        timeout = httpx.Timeout(
            connect=conn.connect_timeout_s,
            read=conn.read_timeout_s,
            write=conn.read_timeout_s,
            pool=conn.connect_timeout_s,
        )
        # retries=0: no hidden re-dispatch. trust_env=False: no proxy or .netrc
        # credentials from the environment. Redirects are not followed.
        transport = self._transport or httpx.AsyncHTTPTransport(retries=0)
        return httpx.AsyncClient(transport=transport, timeout=timeout, follow_redirects=False, trust_env=False)

    # --- response -----------------------------------------------------------

    async def _produce(
        self, request: ChatRequest, body: dict[str, Any], diag: DiagnosticsBuilder
    ) -> AsyncIterator[AttemptEvent]:
        aid = request.attempt_id
        host = urlsplit(self.binding.connection.base_url).netloc
        got_response = False
        try:
            async with self._client() as client:
                async with client.stream("POST", self.endpoint, json=body, headers=self._headers()) as response:
                    got_response = True
                    diag.http_status = response.status_code
                    if not 200 <= response.status_code < 300:
                        message = await self._error_message(response, diag)
                        yield Failed(
                            aid,
                            AttemptError(ErrorKind.HTTP_STATUS, message, response.status_code),
                            client_closed=False,
                            remote_stopped=True,
                        )
                        return
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type != "text/event-stream":
                        raw_type = response.headers.get("content-type", "")
                        yield Failed(
                            aid,
                            AttemptError(
                                ErrorKind.NOT_STREAMING,
                                f"expected text/event-stream, got {raw_type or 'no content type'}",
                                response.status_code,
                            ),
                            client_closed=True,
                            remote_stopped=None,
                        )
                        return
                    async with contextlib.aclosing(self._parse(request, response, diag)) as events:
                        async for event in events:
                            yield event
        except httpx.ConnectTimeout:
            yield Failed(aid, AttemptError(ErrorKind.TIMEOUT, f"connect timeout to {host}"), False, True)
        except httpx.TimeoutException as exc:
            phase = "stream" if got_response else "response"
            message = f"no data from {host} within the read timeout while waiting for the {phase} ({type(exc).__name__})"
            yield Failed(aid, AttemptError(ErrorKind.TIMEOUT, message), True, None)
        except httpx.ConnectError:
            yield Failed(aid, AttemptError(ErrorKind.CONNECT, f"could not connect to {host}"), False, True)
        except httpx.DecodingError as exc:
            message = f"stream decoding failed ({type(exc).__name__})"
            yield Failed(aid, AttemptError(ErrorKind.STREAM_BROKEN, message), False, None)
        except httpx.InvalidURL as exc:
            message = f"invalid request URL ({type(exc).__name__})"
            yield Failed(aid, AttemptError(ErrorKind.CONNECT, message), False, None)
        except httpx.TransportError as exc:
            if got_response:
                message = f"connection ended before the stream completed ({type(exc).__name__})"
                yield Failed(aid, AttemptError(ErrorKind.STREAM_BROKEN, message), False, None)
            else:
                message = f"request to {host} failed before a response ({type(exc).__name__})"
                yield Failed(aid, AttemptError(ErrorKind.CONNECT, message), False, None)

    async def _parse(
        self, request: ChatRequest, response: httpx.Response, diag: DiagnosticsBuilder
    ) -> AsyncIterator[AttemptEvent]:
        """Decode server-sent events. Ends with exactly one Completed or Failed."""
        aid = request.attempt_id
        state = _StreamState()
        data_lines: list[str] = []
        async for line in response.aiter_lines():
            if line:
                if line.startswith(":"):
                    continue  # SSE comment, e.g. a keepalive
                name, _, value = line.partition(":")
                if name == "data":
                    data_lines.append(value[1:] if value.startswith(" ") else value)
                continue
            if data_lines:
                data, data_lines = "\n".join(data_lines), []
                if data:
                    for event in self._on_data(request, data, state, diag):
                        yield event
                    if state.terminal:
                        return
        if data_lines:
            data = "\n".join(data_lines)
            if data:
                for event in self._on_data(request, data, state, diag):
                    yield event
                if state.terminal:
                    return
        diag.stream_ended = True
        if state.finish_seen:
            diag.warnings.append("stream ended without [DONE] after a finish reason")
            self._before_completion(request, state, diag)
            terminal: AttemptEvent = _completed(aid, state)
        else:
            terminal = Failed(
                aid,
                AttemptError(ErrorKind.STREAM_TRUNCATED, "stream ended without a finish reason or [DONE]"),
                client_closed=False,
                remote_stopped=None,
            )
        for event in _with_usage(aid, state, terminal):
            yield event

    def _on_data(
        self, request: ChatRequest, data: str, state: _StreamState, diag: DiagnosticsBuilder
    ) -> list[AttemptEvent]:
        aid = request.attempt_id
        if data.strip() == "[DONE]":
            diag.done_marker = True
            diag.stream_ended = True
            if not state.finish_seen:
                diag.warnings.append("[DONE] arrived without a finish reason")
            state.terminal = True
            self._before_completion(request, state, diag)
            return _with_usage(aid, state, _completed(aid, state))
        try:
            chunk = json.loads(data)
        except ValueError:
            chunk = None
        if not isinstance(chunk, dict):
            state.terminal = True
            return _with_usage(aid, state, Failed(
                aid, AttemptError(ErrorKind.MALFORMED_STREAM, "a stream event was not a JSON object"), True, None
            ))
        if chunk.get("error") is not None:
            error = chunk["error"]
            raw = (error.get("message") or error.get("type") or error.get("code") or error) if isinstance(error, dict) else error
            message = self._safe(str(raw))
            diag.provider_message = message
            state.terminal = True
            return _with_usage(aid, state, Failed(
                aid, AttemptError(ErrorKind.PROVIDER_ERROR, f"provider reported an error: {message}"), True, None
            ))
        diag.response_id = diag.response_id or _str_or_none(chunk.get("id"))
        diag.reported_model = diag.reported_model or _str_or_none(chunk.get("model"))
        self._on_chunk(request, chunk, diag)
        if isinstance(chunk.get("timings"), dict):
            # llama-server b11669 reports per-request `timings` in stream chunks (seen live
            # 2026-10-25). UNVERIFIED for other builds.
            diag.extra["timings"] = chunk["timings"]
        usage = chunk.get("usage")
        if isinstance(usage, dict) and usage:
            parsed_usage = self._usage(usage, request, diag)
            if state.usage is None or any(
                getattr(parsed_usage, field) is not None
                for field in ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens")
            ):
                diag.raw_usage = usage
                state.usage = parsed_usage
        events: list[AttemptEvent] = []
        for choice in chunk.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            if choice.get("index", 0) != 0:
                diag.warnings.append(f"ignored choice index {choice.get('index')}")
                continue
            delta = choice.get("delta") or {}
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str) and content:
                    events.append(TextDelta(aid, content))
                before = diag.reasoning_chars
                for key in _REASONING_FIELDS:
                    if isinstance(delta.get(key), str):
                        diag.reasoning_chars += len(delta[key])
                # T17b: say that the model is thinking, and how much, at its first reasoning text and then
                # each time another PROGRESS_STEP characters have arrived. The text itself goes nowhere.
                if diag.reasoning_chars > before and (
                        before == 0 or diag.reasoning_chars // PROGRESS_STEP > before // PROGRESS_STEP):
                    events.append(Progress(aid, diag.reasoning_chars))
                if delta.get("tool_calls"):
                    diag.warnings.append("ignored tool call deltas (native tools were not requested)")
            finish = choice.get("finish_reason")
            if isinstance(finish, str) and finish:
                state.finish_seen = True
                state.raw_finish = finish
        return events

    def _on_chunk(self, request: ChatRequest, chunk: Mapping[str, Any], diag: DiagnosticsBuilder) -> None:
        pass  # a hook for each decoded stream object that is not an error (the MLX adapter reads its identity)

    def _before_completion(self, request: ChatRequest, state: _StreamState, diag: DiagnosticsBuilder) -> None:
        """Runs once, before the Completed event: check the admitted count against the report."""
        warning = reconcile(request.admitted_input, self._reported_input_total(state, diag))
        if warning is not None:
            diag.warnings.append(warning)
            self._count_contradicted(request, request.admitted_input, warning)

    def _reported_input_total(self, state: _StreamState, diag: DiagnosticsBuilder) -> int | None:
        usage = state.usage
        return None if usage is None or usage.input_tokens is None else usage.input_tokens.value

    def _count_contradicted(self, request: ChatRequest, admitted: TokenCount, warning: str) -> None:
        pass  # this adapter's estimate has nothing to downgrade

    def _usage(self, raw: Mapping[str, Any], request: ChatRequest, diag: DiagnosticsBuilder) -> Usage:
        exactness = Exactness(self.binding.model.usage_exactness)

        def count(value: Any) -> TokenCount | None:
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return TokenCount(value, _USAGE_METHOD, exactness)
            return None

        def detail(key: str, field: str) -> Any:
            details = raw.get(key)
            return details.get(field) if isinstance(details, dict) else None

        usage = Usage(
            input_tokens=count(raw.get("prompt_tokens")),
            output_tokens=count(raw.get("completion_tokens")),
            cached_input_tokens=count(detail("prompt_tokens_details", "cached_tokens")),
            reasoning_tokens=count(detail("completion_tokens_details", "reasoning_tokens")),
        )
        cap = request.budget.max_output_tokens
        if usage.output_tokens is not None and usage.output_tokens.value > cap:
            warning = f"reported output tokens {usage.output_tokens.value} exceed the requested cap {cap}"
            if warning not in diag.warnings:
                diag.warnings.append(warning)
        return usage

    async def _error_message(self, response: httpx.Response, diag: DiagnosticsBuilder) -> str:
        raw = bytearray()
        async for piece in response.aiter_bytes():
            raw.extend(piece)
            if len(raw) >= _ERROR_BODY_LIMIT:
                break
        detail: str | None = None
        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            error = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(error, dict) and error.get("message"):
                detail = str(error["message"])
            elif isinstance(error, str):
                detail = error
        except ValueError:
            pass
        if detail is None:
            return f"HTTP {response.status_code}"
        diag.provider_message = self._safe(detail)
        return f"HTTP {response.status_code}: {diag.provider_message}"

    def _safe(self, text: str) -> str:
        if self._api_key:
            text = text.replace(self._api_key, "[redacted]")
        return text if len(text) <= _MESSAGE_LIMIT else text[:_MESSAGE_LIMIT] + "…"


class _StreamState:
    def __init__(self) -> None:
        self.finish_seen = False
        self.raw_finish: str | None = None
        self.usage: Usage | None = None
        self.terminal = False


def _with_usage(attempt_id: str, state: _StreamState, terminal: AttemptEvent) -> list[AttemptEvent]:
    """Put the single usage event, if any was reported, just before the terminal event."""
    if state.usage is None:
        return [terminal]
    return [UsageReported(attempt_id, state.usage), terminal]


def _completed(attempt_id: str, state: _StreamState) -> Completed:
    reason = _FINISH_REASONS.get(state.raw_finish, FinishReason.OTHER) if state.raw_finish else FinishReason.NOT_REPORTED
    return Completed(attempt_id, reason, state.raw_finish)


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None
