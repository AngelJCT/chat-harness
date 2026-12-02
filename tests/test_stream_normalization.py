"""Stream decoding and failure normalization against fixture streams."""

from __future__ import annotations

import httpx
import pytest

from chat_harness.domain import (
    AttemptStatus,
    Completed,
    ErrorKind,
    Exactness,
    Failed,
    FinishReason,
    TextDelta,
    UsageReported,
)
from support import answer_body, chunk, make_binding, respond, run_once, sse, streamed, transport

pytestmark = pytest.mark.anyio


def static(body: bytes, status: int = 200, headers: dict | None = None):
    return transport(lambda request: respond(body, status, headers))


async def test_text_survives_arbitrary_byte_boundaries_and_multibyte_characters():
    body = answer_body("año ", "😀 ", "listo")
    pieces = [body[i : i + 3] for i in range(0, len(body), 3)]
    t = transport(lambda request: respond(streamed(*pieces)()))

    events, result = await run_once(make_binding(), t)

    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "año 😀 listo"
    assert result.status is AttemptStatus.COMPLETED
    assert result.text == "año 😀 listo"
    assert result.finish_reason is FinishReason.STOP


@pytest.mark.parametrize("exactness", ["estimate", "exact"])
async def test_usage_only_final_chunk_is_reported_once_with_configured_exactness(exactness):
    usage = {"prompt_tokens": 20, "completion_tokens": 4, "prompt_tokens_details": {"cached_tokens": 16}}
    binding = make_binding(model={"usage_exactness": exactness}, capabilities={"stream_usage": "supported"})

    events, result = await run_once(binding, static(answer_body("ok", usage=usage)))

    usage_events = [e for e in events if isinstance(e, UsageReported)]
    assert len(usage_events) == 1
    assert isinstance(events[-1], Completed) and events[-2] is usage_events[0]
    reported = result.usage
    assert (reported.input_tokens.value, reported.output_tokens.value, reported.cached_input_tokens.value) == (20, 4, 16)
    assert reported.input_tokens.method == "provider_reported"
    assert reported.input_tokens.exactness is Exactness(exactness)
    assert reported.reasoning_tokens is None  # not reported, so unknown rather than zero


async def test_missing_usage_stays_unknown():
    events, result = await run_once(make_binding(), static(answer_body("ok")))

    assert result.usage is None
    assert not any(isinstance(e, UsageReported) for e in events)


@pytest.mark.parametrize("support,sent", [("supported", True), ("unverified", False), ("unsupported", False)])
async def test_stream_usage_is_requested_only_when_marked_supported(support, sent):
    t = static(answer_body("ok"))
    await run_once(make_binding(capabilities={"stream_usage": support}), t)

    assert ("stream_options" in t.bodies[0]) is sent


async def test_output_cap_is_sent_under_the_configured_parameter_name():
    t = static(answer_body("ok"))
    binding = make_binding(connection={"output_limit_param": "max_completion_tokens"}, execution={"max_output_tokens": 77})
    await run_once(binding, t)

    assert t.bodies[0]["max_completion_tokens"] == 77
    assert "max_tokens" not in t.bodies[0]


async def test_reasoning_fields_never_become_text():
    body = sse(
        chunk(reasoning_content="thinking about it"),
        chunk(reasoning="more thought"),
        chunk("the answer"),
        chunk(finish="stop"),
        "[DONE]",
    )
    events, result = await run_once(make_binding(), static(body))

    assert [e.text for e in events if isinstance(e, TextDelta)] == ["the answer"]
    assert result.text == "the answer"
    assert result.diagnostics.reasoning_chars == len("thinking about it") + len("more thought")


async def test_sse_comments_and_other_fields_are_ignored():
    body = b": keepalive\n\nevent: message\nid: 1\n" + sse(chunk("ok"), chunk(finish="stop"), "[DONE]")
    _, result = await run_once(make_binding(), static(body))

    assert result.status is AttemptStatus.COMPLETED and result.text == "ok"


async def test_pre_stream_http_error_is_one_failed_request():
    t = static(b'{"error": {"message": "model not found"}}', 404, {"content-type": "application/json"})

    events, result = await run_once(make_binding(), t)

    assert isinstance(events[-1], Failed)
    assert result.error.kind is ErrorKind.HTTP_STATUS and result.error.http_status == 404
    assert "model not found" in result.error.message
    assert (result.text, result.interrupted, result.remote_stopped) == ("", False, True)
    assert t.count == 1


async def test_non_streaming_success_response_is_a_failure_not_an_answer():
    t = static(b'{"choices": [{"message": {"content": "hi"}}]}', 200, {"content-type": "application/json"})

    _, result = await run_once(make_binding(), t)

    assert result.error.kind is ErrorKind.NOT_STREAMING
    assert result.status is AttemptStatus.FAILED and result.text == ""


async def test_mid_stream_disconnect_marks_partial_text_interrupted():
    body = streamed(sse(chunk("Hel")), then=httpx.RemoteProtocolError("peer closed connection"))
    t = transport(lambda request: respond(body()))

    _, result = await run_once(make_binding(), t)

    assert result.status is AttemptStatus.FAILED
    assert result.error.kind is ErrorKind.STREAM_BROKEN
    assert (result.text, result.interrupted) == ("Hel", True)
    assert result.remote_stopped is None
    assert t.count == 1


async def test_clean_eof_without_finish_reason_is_truncation():
    _, result = await run_once(make_binding(), static(sse(chunk("Hel"))))

    assert result.error.kind is ErrorKind.STREAM_TRUNCATED
    assert result.interrupted is True


async def test_finish_reason_without_done_marker_completes_with_a_warning():
    _, result = await run_once(make_binding(), static(sse(chunk("ok"), chunk(finish="length"))))

    assert result.status is AttemptStatus.COMPLETED
    assert result.finish_reason is FinishReason.LENGTH
    assert result.diagnostics.done_marker is False
    assert any("[DONE]" in w for w in result.diagnostics.warnings)


async def test_malformed_event_fails_the_attempt():
    _, result = await run_once(make_binding(), static(sse(chunk("a")) + b"data: {not json\n\n"))

    assert result.error.kind is ErrorKind.MALFORMED_STREAM
    assert (result.text, result.interrupted) == ("a", True)


async def test_provider_error_event_mid_stream():
    body = sse(chunk("a"), {"error": {"message": "upstream overloaded"}})
    _, result = await run_once(make_binding(), static(body))

    assert result.error.kind is ErrorKind.PROVIDER_ERROR
    assert "upstream overloaded" in result.error.message
    assert result.interrupted is True


async def test_read_timeout_mid_stream():
    body = streamed(sse(chunk("a")), then=httpx.ReadTimeout("timed out"))
    _, result = await run_once(make_binding(), transport(lambda request: respond(body())))

    assert result.error.kind is ErrorKind.TIMEOUT
    assert (result.client_closed, result.remote_stopped, result.interrupted) == (True, None, True)


async def test_unknown_finish_reason_is_other_with_raw_value_kept():
    events, result = await run_once(make_binding(), static(answer_body("ok", finish="eos_token")))

    assert result.finish_reason is FinishReason.OTHER
    assert events[-1].raw_finish_reason == "eos_token"


async def test_empty_finish_reason_null_error_empty_usage_and_decoding_error():
    empty_finish = sse(chunk("a"), {"id": "1", "choices": [{"index": 0, "delta": {}, "finish_reason": ""}]})
    _, res = await run_once(make_binding(), static(empty_finish))
    assert res.error is not None and res.error.kind is ErrorKind.STREAM_TRUNCATED

    null_error = sse(chunk("a"), {"id": "1", "choices": [], "error": None}, chunk(finish="stop")) + b"data: [DONE]\n\n"
    _, res_ok = await run_once(make_binding(), static(null_error))
    assert res_ok.status is AttemptStatus.COMPLETED and res_ok.text == "a"

    empty_usage = (
        sse(
            chunk("a"),
            {"id": "1", "choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
            {"id": "1", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {}},
        )
        + b"data: [DONE]\n\n"
    )
    _, res_usage = await run_once(make_binding(), static(empty_usage))
    assert res_usage.usage.input_tokens.value == 5 and res_usage.usage.output_tokens.value == 2

    def raise_decoding(_request):
        raise httpx.DecodingError("corrupt compressed stream")

    _, res_dec = await run_once(make_binding(), transport(raise_decoding))
    assert res_dec.error is not None and res_dec.error.kind is ErrorKind.STREAM_BROKEN
