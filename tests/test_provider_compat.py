"""The common provider suite. Fixture transport by default; live with --binding=<name>.

These assert protocol behavior (lifecycle, history, usage honesty), not answer
quality.
"""

from __future__ import annotations

import pytest

from chat_harness.domain import AttemptStatus, Cancelled, Completed, Message, Role, TextDelta
from chat_harness.turn import Turn

pytestmark = pytest.mark.anyio


def turn(provider, messages):
    return Turn(provider.adapter, messages, conversation_id="conv_compat")


async def answer(provider, messages):
    stream = turn(provider, messages).dispatch()
    events = [e async for e in stream]
    return events, stream.result


async def test_ordinary_answer(provider):
    events, result = await answer(provider, [Message(Role.USER, "Reply with one short sentence about the sea.")])

    assert result.status is AttemptStatus.COMPLETED, result.error
    assert result.text.strip()
    assert isinstance(events[-1], Completed)
    assert provider.transport.count == 1


async def test_follow_up_sends_the_completed_history(provider):
    first_user = Message(Role.USER, "Remember the word teal. Reply with OK.")
    _, first = await answer(provider, [first_user])
    assert first.status is AttemptStatus.COMPLETED, first.error

    history = [first_user, Message(Role.ASSISTANT, first.text), Message(Role.USER, "Which word did I ask you to remember?")]
    _, second = await answer(provider, history)

    assert second.status is AttemptStatus.COMPLETED, second.error
    assert [m["role"] for m in provider.transport.bodies[1]["messages"]] == ["user", "assistant", "user"]
    assert provider.transport.bodies[1]["messages"][1]["content"] == first.text
    if not provider.live:
        assert second.text == "fixture reply 2"


async def test_reported_usage_is_typed_and_never_zero_filled(provider):
    _, result = await answer(provider, [Message(Role.USER, "Say hello.")])
    assert result.status is AttemptStatus.COMPLETED, result.error

    if result.usage is None:
        assert result.diagnostics.raw_usage is None  # unknown, not zero
        return
    raw = result.diagnostics.raw_usage
    expected = provider.adapter.binding.model.usage_exactness
    for key, count in (("prompt_tokens", result.usage.input_tokens), ("completion_tokens", result.usage.output_tokens)):
        if key not in raw:
            assert count is None
        else:
            assert (count.value, count.method, count.exactness) == (raw[key], "provider_reported", expected)


async def test_cancel_after_first_text_delivers_nothing_more(provider):
    stream = turn(provider, [Message(Role.USER, "Count from 1 to 200, separated by spaces.")]).dispatch()

    cancelled = False
    delivered, after_cancel = [], []
    async for event in stream:
        if cancelled:
            after_cancel.append(event)
        elif isinstance(event, TextDelta):
            delivered.append(event.text)
            stream.cancel()
            cancelled = True

    assert [type(e) for e in after_cancel] == [Cancelled]
    assert stream.result.status is AttemptStatus.CANCELLED
    assert stream.result.text == "".join(delivered)
    assert provider.transport.count == 1
