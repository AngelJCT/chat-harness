"""llama-server native extension, fixture by default; live with --binding=<name> on a
binding with a [llama_server] section. On a live server these are the T2n
qualification checks: whether apply-template + tokenize counts what the chat
endpoint processes, and whether the stream reports its timings.
"""

from __future__ import annotations

import pytest

from chat_harness.context import pack_context
from chat_harness.domain import AttemptStatus, Message, Role
from chat_harness.turn import Turn

pytestmark = pytest.mark.anyio


async def answered(provider, system, history, current):
    adapter = provider.adapter
    pack = await pack_context(
        adapter.count_input, adapter.binding.context_policy(), system=system, history=history, current=current
    )
    stream = Turn(adapter, pack.messages, conversation_id="conv_llama_compat", context=pack).dispatch()
    async for _ in stream:
        pass
    return pack, stream.result


async def test_the_server_is_usable_and_counts_natively(llama_provider):
    notes = await llama_provider.adapter.prepare()

    assert notes[0].startswith("llama-server: build")
    assert not any("native counting unavailable" in n for n in notes), notes


async def test_the_native_count_is_what_the_server_processed(llama_provider):
    await llama_provider.adapter.prepare()
    system = "You answer in one short sentence."

    pack, first = await answered(llama_provider, system, [], "Name a color.")
    assert first.status is AttemptStatus.COMPLETED, first.error
    d = first.diagnostics
    assert pack.input_count.method == "llama_server_tokenize"
    assert (d.server_prompt_tokens, d.server_cached_tokens) != (None, None), "the stream reported no timings"
    assert d.server_prompt_tokens + d.server_cached_tokens == pack.input_count.value

    history = [(Message(Role.USER, "Name a color."), Message(Role.ASSISTANT, first.text))]
    pack, second = await answered(llama_provider, system, history, "Name another one.")
    assert second.status is AttemptStatus.COMPLETED, second.error
    d = second.diagnostics
    assert d.server_prompt_tokens + d.server_cached_tokens == pack.input_count.value
    assert not [w for w in d.warnings if "input" in w], d.warnings
