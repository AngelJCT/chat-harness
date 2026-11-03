"""Credentials come from the environment and never appear in results or errors."""

from __future__ import annotations

import pytest

from chat_harness.domain import ConfigError
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from support import drain, make_binding, respond, transport, user_turn

SECRET = "sk-test-NOT-A-REAL-KEY-7f3a"
KEYED = {"connection": {"api_key_env": "FIXTURE_API_KEY"}}


def test_missing_key_variable_is_a_config_error_naming_only_the_variable():
    with pytest.raises(ConfigError) as raised:
        OpenAIChatAdapter(make_binding(**KEYED), environ={})

    assert "FIXTURE_API_KEY" in str(raised.value)


@pytest.mark.anyio
async def test_key_is_sent_as_bearer_and_never_echoed_back():
    echo = f'{{"error": {{"message": "invalid api key {SECRET}"}}}}'.encode()
    t = transport(lambda r: respond(echo, 401, {"content-type": "application/json"}))
    adapter = OpenAIChatAdapter(make_binding(**KEYED), transport=t, environ={"FIXTURE_API_KEY": SECRET})
    stream = user_turn(adapter).dispatch()

    events = await drain(stream)

    assert t.authorization == [f"Bearer {SECRET}"]
    result = stream.result
    assert "invalid api key [redacted]" in result.error.message
    for text in (repr(result), repr(events), repr(adapter), repr(adapter.binding), str(result.diagnostics)):
        assert SECRET not in text
