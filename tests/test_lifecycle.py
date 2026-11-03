"""Cancellation, deadlines, the attempt ceiling, and capability refusal."""

from __future__ import annotations

import asyncio
import time

import pytest

from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptStatus,
    Cancelled,
    CapabilityError,
    Completed,
    ErrorKind,
    Message,
    Role,
    TextDelta,
    Thinking,
)
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.turn import Turn
from support import adapter_for, answer_body, chunk, drain, make_binding, respond, sse, streamed, transport, user_turn

pytestmark = pytest.mark.anyio


async def test_cancel_mid_stream_closes_the_connection_and_delivers_nothing_more():
    closed: list[bool] = []
    body = streamed(sse(chunk("first")), hang=30, closed=closed)
    stream = user_turn(adapter_for(make_binding(), transport(lambda r: respond(body())))).dispatch()

    started = time.monotonic()
    after_cancel = []
    cancelled = False
    async for event in stream:
        if cancelled:
            after_cancel.append(event)
        elif isinstance(event, TextDelta):
            stream.cancel()
            cancelled = True

    assert time.monotonic() - started < 5
    assert [type(e) for e in after_cancel] == [Cancelled]
    result = stream.result
    assert result.status is AttemptStatus.CANCELLED
    assert (result.text, result.interrupted) == ("first", True)
    assert (result.client_closed, result.remote_stopped) == (True, None)
    assert closed == [True]


async def test_events_queued_before_cancel_are_dropped_even_if_the_provider_finished():
    stream = user_turn(adapter_for(make_binding(), transport(lambda r: respond(answer_body("one ", "two"))))).dispatch()

    events = []
    async for event in stream:
        events.append(event)
        if isinstance(event, TextDelta):
            await asyncio.sleep(0.05)  # let the provider stream run to [DONE]
            stream.cancel()

    assert [type(e).__name__ for e in events] == ["Started", "TextDelta", "Cancelled"]
    assert not any(isinstance(e, Completed) for e in events)
    result = stream.result
    assert result.text == "one "
    # The provider had already ended its stream, so generation is known to have stopped.
    assert (result.client_closed, result.remote_stopped) == (False, True)


async def test_cancel_before_dispatch_sends_nothing():
    t = transport(lambda r: respond(answer_body("ok")))
    stream = user_turn(adapter_for(make_binding(), t)).dispatch()
    stream.cancel()

    events = await drain(stream)

    assert [type(e) for e in events] == [Cancelled]
    assert t.count == 0


async def test_attempt_deadline_ends_a_stalled_stream():
    body = streamed(sse(chunk("partial")), hang=30)
    binding = make_binding(execution={"attempt_deadline_s": 0.2})
    stream = user_turn(adapter_for(binding, transport(lambda r: respond(body())))).dispatch()

    await drain(stream)

    result = stream.result
    assert result.error.kind is ErrorKind.TIMEOUT and "deadline" in result.error.message
    assert (result.text, result.interrupted, result.client_closed) == ("partial", True, True)


async def test_ceiling_counts_every_dispatch_and_refuses_before_sending():
    t = transport(lambda r: respond(b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"}))
    turn = user_turn(adapter_for(make_binding(execution={"max_attempts_per_turn": 2}), t))

    await drain(turn.dispatch())
    assert t.count == 1  # one request per failed attempt: no hidden retry
    await drain(turn.dispatch())
    assert t.count == 2
    with pytest.raises(AttemptCeilingReached):
        turn.dispatch()

    assert t.count == 2
    assert turn.attempts_used == 2
    assert turn.answer() is None


async def test_retry_does_not_merge_interrupted_text_into_the_answer():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return respond(streamed(sse(chunk("Parti")), hang=30)())
        return respond(answer_body("Full ", "answer"))

    t = transport(handler)
    turn = user_turn(adapter_for(make_binding(), t), "question")

    first = turn.dispatch()
    async for event in first:
        if isinstance(event, TextDelta):
            first.cancel()
    await drain(turn.dispatch())

    assert first.result.interrupted and first.result.text == "Parti"
    assert turn.answer().text == "Full answer"
    assert t.bodies[0]["messages"] == t.bodies[1]["messages"] == [{"role": "user", "content": "question"}]
    assert first.result.attempt_id != turn.answer().attempt_id


@pytest.mark.parametrize("support", ["unverified", "unsupported", "supported"])
@pytest.mark.parametrize(
    "option,capability",
    [({"thinking": Thinking.OFF}, "thinking_control"), ({"structured_output_schema": {"type": "object"}}, "structured_output")],
)
async def test_unimplemented_capability_is_refused_before_dispatch(support, option, capability):
    t = transport(lambda r: respond(answer_body("ok")))
    adapter = adapter_for(make_binding(capabilities={capability: support}), t)
    turn = Turn(adapter, [Message(Role.USER, "hi")], conversation_id="conv_test", **option)

    with pytest.raises(CapabilityError) as raised:
        turn.dispatch()

    assert raised.value.capability == capability
    assert t.count == 0
    assert turn.attempts_used == 0



async def test_cancel_that_races_an_already_dequeued_delta_still_wins():
    # The cancel is scheduled ahead of the consumer's wake-up for delta "b", the
    # way a Ctrl-C handler can fire between a dequeue and its delivery.
    holder = []

    async def body():
        yield sse(chunk("a"))
        await asyncio.sleep(0.05)  # the consumer takes "a" and waits for more
        asyncio.get_running_loop().call_soon(holder[0].cancel)
        yield sse(chunk("b"))
        await asyncio.sleep(30)

    stream = user_turn(adapter_for(make_binding(), transport(lambda r: respond(body())))).dispatch()
    holder.append(stream)

    events = await drain(stream)

    assert [type(e).__name__ for e in events] == ["Started", "TextDelta", "Cancelled"]
    assert stream.result.text == "a"


async def test_refused_connection_fails_once_without_retry_backoff():
    # Uses the real HTTP transport. httpx connection retries back off by 0.5s
    # and more after the first, so a prompt failure means no hidden retries.
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    binding = make_binding(connection={"base_url": f"http://127.0.0.1:{port}/v1"})
    stream = user_turn(OpenAIChatAdapter(binding, environ={})).dispatch()

    started = time.monotonic()
    await drain(stream)

    assert stream.result.error.kind is ErrorKind.CONNECT
    assert time.monotonic() - started < 0.4
