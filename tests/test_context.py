"""Context admission (T6): the admission rule, packing order, and refusal before dispatch."""

from __future__ import annotations

import pytest

from chat_harness.context import pack_context
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import ContextPolicy, ContextRefused, Exactness, Message, Role, TokenCount
from chat_harness.storage.store import ConversationStore, StoreRecorder
from chat_harness.turn import Turn
from support import adapter_for, drain, fake_chat_server, make_binding, transport

pytestmark = pytest.mark.anyio


async def estimate(messages):
    return utf8_bytes_estimate(messages)


def policy(working=4096, soft=None, margin=32, reserve=64) -> ContextPolicy:
    return ContextPolicy(working, soft, margin, reserve)


def exchanges(n: int) -> list[tuple[Message, Message]]:
    return [(Message(Role.USER, f"question {i}"), Message(Role.ASSISTANT, f"answer number {i}")) for i in range(n)]


@pytest.mark.parametrize("soft", [None, 200, 300, 600])
@pytest.mark.parametrize("n", [0, 1, 5, 40])
async def test_every_pack_satisfies_the_admission_rule_and_keeps_the_most_recent_history(n, soft):
    limits = policy(working=700, soft=soft)
    history = exchanges(n)

    pack = await pack_context(estimate, limits, system="be brief", history=history, current="now?")

    assert pack.input_count == utf8_bytes_estimate(pack.messages)  # counted in full, not summed
    assert pack.input_count.value + limits.reserve_tokens + limits.safety_margin_tokens <= limits.working_limit_tokens
    assert pack.input_count.value <= limits.soft_input_allowance
    assert (pack.exchanges, pack.left_out) == (pack.exchanges, n - pack.exchanges)
    kept = [m for exchange in history[n - pack.exchanges:] for m in exchange]
    assert list(pack.messages) == [Message(Role.SYSTEM, "be brief"), *kept, Message(Role.USER, "now?")]
    if pack.left_out:  # one more exchange would not have fit
        wider = (pack.messages[0], *history[n - pack.exchanges - 1], *pack.messages[1:])
        assert utf8_bytes_estimate(wider).value > limits.soft_input_allowance


def counting(record: list[int]):
    """An estimate counter that records how many messages each call counted."""

    async def count(messages):
        record.append(len(messages))
        return utf8_bytes_estimate(messages)

    return count


async def linear_reference(count, limits, *, system, history, current):
    """The pre-T14 history loop: one full count per k, stopping at the first that does not fit."""
    head = (Message(Role.SYSTEM, system),) if system else ()
    tail = (Message(Role.USER, current),)
    kept = 0
    for k in range(1, len(history) + 1):
        candidate = head + tuple(m for exchange in history[-k:] for m in exchange) + tail
        if (await count(candidate)).value > limits.soft_input_allowance:
            break
        kept = k
    return kept


@pytest.mark.parametrize("n", [0, 1, 2, 7, 50])
@pytest.mark.parametrize("soft", [None, 150, 300, 700, 4000])
async def test_history_packing_costs_logarithmic_counts_and_agrees_with_the_linear_loop(n, soft):
    import math

    limits = policy(working=4096, soft=soft)
    history = exchanges(n)
    calls: list[int] = []

    pack = await pack_context(counting(calls), limits, system="be brief", history=history, current="now?")

    history_counts = len(calls) - 1  # the first call counts the required messages
    assert history_counts <= max(1, math.ceil(math.log2(n + 1)))
    if n <= 1:
        assert history_counts <= 1
    assert pack.input_count == utf8_bytes_estimate(pack.messages)  # the chosen k's own full count
    assert pack.exchanges == await linear_reference(estimate, limits, system="be brief", history=history, current="now?")


async def test_a_long_current_request_is_kept_whole_when_history_must_go():
    limits = policy(working=4096, soft=200)  # soft input allowance 104
    current = "é" * 1500  # 3000 bytes: over the soft allowance, within the hard one

    pack = await pack_context(estimate, limits, system=None, history=exchanges(3), current=current)

    assert pack.messages == (Message(Role.USER, current),)
    assert (pack.exchanges, pack.left_out) == (0, 3)


async def test_a_request_that_cannot_fit_is_refused_with_the_numbers():
    with pytest.raises(ContextRefused) as refused:
        await pack_context(estimate, policy(working=4096), system="rules", history=[], current="x" * 4000)

    message = str(refused.value)
    assert "4015 (utf8_bytes, estimate)" in message  # role and content bytes: system 6+5, user 4+4000
    assert "input allowance of 4000" in message


async def test_unavailable_counting_is_refused_not_assumed_to_fit():
    async def unavailable(messages):
        return TokenCount.unavailable("no counter")

    with pytest.raises(ContextRefused, match="unavailable"):
        await pack_context(unavailable, policy(), system=None, history=[], current="hi")


async def test_another_counter_or_profile_repacks_the_same_conversation():
    history = exchanges(10)

    async def doubled(messages):  # another tokenizer: same text, different count and method
        return TokenCount(2 * utf8_bytes_estimate(messages).value, "other_tokenizer", Exactness.EXACT)

    roomy = await pack_context(estimate, policy(working=600), system=None, history=history, current="now?")
    recounted = await pack_context(doubled, policy(working=600), system=None, history=history, current="now?")
    tight = await pack_context(estimate, policy(working=400), system=None, history=history, current="now?")

    assert recounted.input_count.method == "other_tokenizer"
    assert recounted.input_count.value == 2 * utf8_bytes_estimate(recounted.messages).value
    assert roomy.exchanges > recounted.exchanges and roomy.exchanges > tight.exchanges


async def test_each_attempt_stores_its_admitted_count_apart_from_reported_usage(tmp_path):
    binding = make_binding(capabilities={"stream_usage": "supported"})
    adapter = adapter_for(binding, transport(fake_chat_server()))
    limits = binding.context_policy()
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation_id = store.create_conversation().id
        pack = await pack_context(adapter.count_input, limits, system=None, history=[], current="hello")
        record = store.admit_turn(conversation_id, "hello", binding, context=limits)
        turn = Turn(adapter, pack.messages, conversation_id=conversation_id, turn_id=record.id,
                    budget=record.budget, recorder=StoreRecorder(store), context=pack)
        await drain(turn.dispatch())

        [attempt] = store.attempts(record.id)
        assert attempt.admitted_input == TokenCount(9, "utf8_bytes", Exactness.ESTIMATE)  # "user" + "hello"
        assert attempt.input_tokens == TokenCount(11, "provider_reported", Exactness.ESTIMATE)
        assert (attempt.context_exchanges, attempt.context_left_out) == (0, 0)
        assert store.get_turn(record.id).context == limits


def test_a_turn_sends_exactly_its_pack():
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    pack_messages = (Message(Role.USER, "packed"),)

    class FakePack:
        messages = pack_messages

    with pytest.raises(ValueError, match="pack's messages"):
        Turn(adapter, [Message(Role.USER, "something else")], conversation_id="c", context=FakePack())


# --- T19 Stage B: D9 trigger 2 inside admission (DECISIONS D29) -----------------------------------


def _web_turn(*passages):
    import datetime as dt

    from chat_harness.search.passages import Source
    from chat_harness.search.pipeline import WebTurn
    from chat_harness.search.routing import Route, WebMode

    return WebTurn(Route(WebMode.ON, True, "on", "q"), dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC",
                   provider_host="search.invalid", search_status="ok", results=len(passages), candidates=passages,
                   sources=tuple(Source(p.url, (p,)) for p in passages))


def _passage(n: int, text: str):
    from chat_harness.search.passages import Passage

    return Passage(f"https://p.example/{n}", f"Page {n}", text, False, "2026-10-27T00:00:00+00:00", None, None)


QUESTION_Z = "What is the population of Zorvale, Kestrel Province?"


async def test_no_passages_form_withholds_the_fitted_passages_and_recounts():
    web = _web_turn(_passage(1, "Kestrel Province has many towns."), _passage(2, "Kestrel Province is hilly."))
    limits = policy(working=4096, soft=None)
    limits = type(limits)(**{**vars(limits), "evidence_limit_tokens": 2048})
    off = await pack_context(estimate, limits, system=None, history=[], current=QUESTION_Z, web=web)
    fired = await pack_context(estimate, limits, system=None, history=[], current=QUESTION_Z, web=web,
                               coverage_trigger="no_passages")
    assert len(off.evidence) == 2 and off.coverage.trigger is None and off.from_sources is True
    assert fired.evidence == () and fired.from_sources is False
    assert fired.coverage.passages == 2 and fired.coverage.trigger.form == "no_passages"
    assert fired.evidence_none == fired.coverage.trigger.reason == "none of the 2 passages read mentions 'Zorvale'"
    assert fired.messages[-1].content == QUESTION_Z + "\n\n" + web.block((), why_none=fired.evidence_none)
    assert fired.input_count.value == (await estimate(fired.messages)).value  # the admitted count is the sent request's


async def test_boundary_form_drops_passages_while_the_longer_block_does_not_fit():
    # The source-bearing request must exceed T41's required no-evidence block for a positive share.
    web = _web_turn(_passage(1, "Kestrel Province has many towns. " * 20),
                    _passage(2, "Kestrel Province is hilly. " * 20))
    limits = policy(working=4096, soft=None)
    roomy = type(limits)(**{**vars(limits), "evidence_limit_tokens": 2048})
    both = await pack_context(estimate, roomy, system=None, history=[], current=QUESTION_Z, web=web,
                              coverage_trigger="boundary")
    assert len(both.evidence) == 2 and both.coverage.trigger.form == "boundary" and both.from_sources is True
    assert "None of the 2 passages read mentions 'Zorvale'. Say so." in both.messages[-1].content
    assert both.input_count.value == (await estimate(both.messages)).value

    # An evidence allowance that fits two passages under the plain instruction but not under the longer one.
    plain_two = (await pack_context(estimate, roomy, system=None, history=[], current=QUESTION_Z, web=web))
    plain_one = await pack_context(estimate, roomy, system=None, history=[], current=QUESTION_Z, web=_web_turn(web.candidates[0]))
    # With no allowance, these candidates use the same budget-exclusion baseline as normal packing.
    base = (await pack_context(estimate, limits, system=None, history=[], current=QUESTION_Z, web=web)).input_count.value
    assert plain_two.input_count.value > base
    tight = type(limits)(**{**vars(limits), "evidence_limit_tokens": plain_two.input_count.value - base})
    one = await pack_context(estimate, tight, system=None, history=[], current=QUESTION_Z, web=web,
                             coverage_trigger="boundary")
    assert len(one.evidence) == 1 and one.coverage.passages == 1
    assert one.coverage.trigger.reason == "none of the 1 passage read mentions 'Zorvale'"
    assert one.input_count.value <= tight.hard_input_allowance
    assert one.input_count.value - base <= tight.evidence_limit_tokens
    assert plain_one.input_count.value < one.input_count.value  # the boundary line is in the count


async def test_the_default_leaves_evaluation_callers_as_they_were():
    web = _web_turn(_passage(1, "Kestrel Province has many towns."))
    limits = type(policy())(**{**vars(policy()), "evidence_limit_tokens": 2048})
    pack = await pack_context(estimate, limits, system=None, history=[], current=QUESTION_Z, web=web)
    assert len(pack.evidence) == 1 and pack.coverage is not None and pack.coverage.trigger is None
    assert "Answer from these sources." in pack.messages[-1].content
