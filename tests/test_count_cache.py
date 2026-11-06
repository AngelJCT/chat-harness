"""T14: full-prompt counts and cache invalidation; successful paths support --binding.

No generation is needed to check native counting and identical packing. Runtime
swaps, bad responses and races are adversarial fixture-transport cases.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from dataclasses import replace

import httpx
import pytest

from chat_harness.config import Binding
from chat_harness.context import pack_context
from chat_harness.domain import ContextRefused, Exactness, Message, Role
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.passages import Passage
from chat_harness.search.pipeline import WebTurn
from chat_harness.search.routing import Route, WebMode
from chat_harness.storage.memory import MemoryStore
from chat_harness.storage.store import ConversationStore
from support import Served, fake_llama_server, make_binding, render_chatml, transport

pytestmark = pytest.mark.anyio
MESSAGES = (Message(Role.SYSTEM, "Read the supplied evidence."), Message(Role.USER, "¿Abrió en 2009?"))


def detecting(binding=None):
    source = (binding or make_binding(llama_server={"base_url": "http://fixture.invalid"})).model_dump()
    source["model"].update(detect=True, model_id=None, context_limit_tokens=None, context_limit_source=None)
    source["llama_server"].update(input_counting="estimate", input_counting_source=None)
    return Binding.model_validate(source)


def fixture_adapter(handler=None, *, served=None):
    t = transport(handler or fake_llama_server(served=served or Served()))
    return LlamaServerAdapter(detecting(), transport=t, environ={}), t


def tokenizations(t):
    return t.requests.count(("POST", "/tokenize"))


@pytest.fixture
async def counting_provider(llama_provider):
    if llama_provider.live:
        adapter = LlamaServerAdapter(detecting(llama_provider.adapter.configured),
                                     transport=llama_provider.transport)
        t = llama_provider.transport
    else:
        adapter, t = fixture_adapter()
    await adapter.prepare()
    return adapter, t


async def test_repeated_native_counts_reuse_only_tokenization(counting_provider):
    adapter, t = counting_provider
    before = tokenizations(t)
    first = await adapter.count_input(MESSAGES)
    assert tokenizations(t) == before + 1
    second = await adapter.count_input(MESSAGES)
    assert first == second and first.value is not None
    assert tokenizations(t) == before + 1
    assert t.requests[-1] == ("POST", "/apply-template")  # live rendering still happens
    assert len(adapter._token_counts) <= 256


async def test_repeated_packing_preserves_full_evidence_history_memory_and_typed_counts(counting_provider, tmp_path):
    adapter, t = counting_provider
    policy = adapter.binding.context_policy()
    policy = replace(policy, evidence_limit_tokens=700, memory_limit_tokens=200,
                     working_limit_tokens=policy.reserve_tokens + policy.safety_margin_tokens + 1600,
                     soft_limit_tokens=policy.reserve_tokens + policy.safety_margin_tokens + 1200)
    evidence = tuple(Passage(f"https://fixture.example/{n}", "Synthetic museum", text, False,
                             "2026-11-05T12:00:00Z", None, None) for n, text in enumerate([
        "The synthetic museum opened in 2009.",
        "This archive does not record the opening date.",
        "Another account says the same museum opened in 2010, not 2009.",
    ]))
    web = WebTurn(Route(WebMode.ON, True, "fixture", query="museum"),
                  dt.datetime(2026, 11, 5, tzinfo=dt.timezone.utc), "UTC", candidates=evidence)
    history = [(Message(Role.USER, f"Synthetic question {n}"), Message(Role.ASSISTANT, f"Response {n}"))
               for n in range(12)]
    with ConversationStore.open(tmp_path / "notes.db", synthetic=True) as store:
        note = MemoryStore(store).remember("Use short Spanish answers.", kind="preference", language="en")
        kwargs = dict(system="Use the supplied passages.", history=history, current="¿Cuándo abrió el museo?",
                      web=web, memory=[note])
        before = tokenizations(t)
        cold = await pack_context(adapter.count_input, policy, **kwargs)
        after_cold = tokenizations(t)
        warm = await pack_context(adapter.count_input, policy, **kwargs)
        assert warm == cold
        assert cold.evidence == evidence and cold.memory == (note.ref,)
        assert after_cold > before and tokenizations(t) == after_cold
        assert cold.input_count == await adapter.count_input(cold.messages)
        assert tokenizations(t) == after_cold
        print(f"T14 repeated pack: {after_cold - before} cold tokenizer requests; 0 warm; identical complete pack")


async def test_smaller_capacity_preserves_admission_and_a_near_limit_request():
    binding = detecting(make_binding(llama_server={"base_url": "http://fixture.invalid"}, execution={
        "working_limit_tokens": 22528, "soft_limit_tokens": 18432, "max_output_tokens": 8192,
        "safety_margin_tokens": 512, "evidence_limit_tokens": 6656, "memory_limit_tokens": 1024,
    }, model={"context_limit_tokens": 32768}))
    from chat_harness.counting import utf8_bytes_estimate

    async def count(messages):
        return utf8_bytes_estimate(messages)

    policies = [binding.fitted(model_name="synthetic", capacity=n, read_at="fixture").context_policy()
                for n in (32768, 24576)]
    assert policies[0] == policies[1]
    assert policies[1].hard_input_allowance == 13824
    kwargs = dict(system=None, history=[], current="x" * (13824 - len("user")))
    old = await pack_context(count, policies[0], **kwargs)
    new = await pack_context(count, policies[1], **kwargs)
    assert old == new and new.input_count.value == 13824
    with pytest.raises(ContextRefused):
        await pack_context(count, policies[1], **{**kwargs, "current": kwargs["current"] + "x"})


async def test_changed_rendering_is_recounted_even_when_messages_and_model_are_identical():
    base = fake_llama_server(served=Served())
    suffix = ["date one"]

    async def handler(request):
        if request.url.path == "/apply-template":
            prompt = render_chatml(json.loads(request.content)["messages"]) + suffix[0]
            return httpx.Response(200, json={"prompt": prompt})
        return await base(request)

    adapter, t = fixture_adapter(handler)
    await adapter.prepare()
    first = await adapter.count_input(MESSAGES)
    n = tokenizations(t)
    suffix[0] = "a different date with extra tokens"
    second = await adapter.count_input(MESSAGES)
    assert tokenizations(t) == n + 1 and first.value != second.value


@pytest.mark.parametrize("change", ["path", "build", "template", "capacity"])
async def test_runtime_changes_clear_old_counts_even_with_same_rendering(change):
    served = Served()
    adapter, t = fixture_adapter(served=served)
    await adapter.prepare()
    await adapter.count_input(MESSAGES)
    if change == "path":
        served.swap("/models/fixture/another.gguf")
    elif change == "capacity":
        served.n_ctx += 1024
    else:
        setattr(served, change, getattr(served, change) + "changed")
    await adapter.refresh()
    before = tokenizations(t)
    await adapter.count_input(MESSAGES)
    assert tokenizations(t) == before + 1


async def test_unknown_identity_uses_uncached_native_counts():
    t = transport(fake_llama_server())
    adapter = LlamaServerAdapter(make_binding(llama_server={"base_url": "http://fixture.invalid"}), transport=t)
    await adapter.prepare()
    before = tokenizations(t)
    await adapter.count_input(MESSAGES)
    await adapter.count_input(MESSAGES)
    assert tokenizations(t) == before + 2 and not adapter._token_counts


@pytest.mark.parametrize("failure", ["render", "tokenize"])
async def test_counting_failures_are_not_cached_and_invalidate_previous_entries(failure):
    base, broken = fake_llama_server(served=Served()), []

    async def handler(request):
        if broken and request.url.path == ("/apply-template" if failure == "render" else "/tokenize"):
            return httpx.Response(200, json={"prompt": ""} if failure == "render" else {"tokens": [True]})
        return await base(request)

    adapter, t = fixture_adapter(handler)
    await adapter.prepare()
    await adapter.count_input(MESSAGES)
    broken.append(True)
    bad = await adapter.count_input(MESSAGES if failure == "render" else (Message(Role.USER, "uncached"),))
    assert bad.exactness is Exactness.UNAVAILABLE and not adapter._token_counts
    broken.clear()
    before = tokenizations(t)
    assert (await adapter.count_input(MESSAGES)).value is not None
    assert tokenizations(t) == before + 1


async def test_current_exactness_is_not_frozen_in_the_cached_integer():
    adapter, t = fixture_adapter()
    await adapter.prepare()
    estimate = await adapter.count_input(MESSAGES)
    adapter._verified = True
    before = tokenizations(t)
    exact = await adapter.count_input(MESSAGES)
    assert estimate.value == exact.value and tokenizations(t) == before
    assert estimate.exactness is Exactness.ESTIMATE and exact.exactness is Exactness.EXACT
    adapter._contradicted = True
    assert (await adapter.count_input(MESSAGES)).exactness is Exactness.ESTIMATE


@pytest.mark.parametrize("qualified", [False, True])
async def test_a_reported_count_contradiction_invalidates_cached_lengths(qualified):
    from chat_harness.turn import Turn
    from support import drain

    adapter, t = fixture_adapter(fake_llama_server(served=Served(), offset=2))
    await adapter.prepare()
    adapter._verified = qualified
    pack = await pack_context(adapter.count_input, adapter.binding.context_policy(),
                              system=None, history=[], current="Synthetic request")
    await drain(Turn(adapter, pack.messages, conversation_id="synthetic", context=pack).dispatch())
    assert not adapter._token_counts
    before = tokenizations(t)
    count = await adapter.count_input(pack.messages)
    assert tokenizations(t) == before + 1 and count.exactness is Exactness.ESTIMATE


async def test_unreadable_runtime_invalidates_counts_before_refusing_refresh():
    from chat_harness.providers.llama_server import LlamaServerError

    served = Served()
    adapter, _ = fixture_adapter(served=served)
    await adapter.prepare()
    await adapter.count_input(MESSAGES)
    served.up = False
    with pytest.raises(LlamaServerError):
        await adapter.refresh()
    assert not adapter._token_counts


@pytest.mark.parametrize("reset", ["prepare", "erase_slots"])
async def test_reset_invalidates_counts(reset):
    adapter, t = fixture_adapter()
    await adapter.prepare()
    await adapter.count_input(MESSAGES)
    await getattr(adapter, reset)()
    before = tokenizations(t)
    await adapter.count_input(MESSAGES)
    assert tokenizations(t) == before + 1


async def test_token_count_cache_is_bounded_and_keeps_recent_entries(monkeypatch):
    monkeypatch.setattr("chat_harness.providers.llama_server._COUNT_CACHE_ENTRIES", 2)
    adapter, t = fixture_adapter()
    await adapter.prepare()
    prompts = [(Message(Role.USER, word),) for word in ("alpha", "bravo", "charlie")]
    for p in [prompts[0], prompts[1], prompts[0], prompts[2]]:
        await adapter.count_input(p)
    assert len(adapter._token_counts) == 2
    assert all(isinstance(k, bytes) and len(k) == 32 and isinstance(v, int)
               for k, v in adapter._token_counts.items())
    before = tokenizations(t)
    await adapter.count_input(prompts[0])
    assert tokenizations(t) == before
    await adapter.count_input(prompts[1])
    assert tokenizations(t) == before + 1


async def test_an_inflight_count_cannot_refill_a_reset_cache():
    base = fake_llama_server(served=Served())
    started, resume, hold = asyncio.Event(), asyncio.Event(), []

    async def handler(request):
        if hold and request.url.path == "/tokenize":
            started.set()
            await resume.wait()
        return await base(request)

    adapter, t = fixture_adapter(handler)
    await adapter.prepare()
    hold.append(True)
    pending = asyncio.create_task(adapter.count_input(MESSAGES))
    try:
        await asyncio.wait_for(started.wait(), 5)
        await adapter.erase_slots()
    finally:
        resume.set()
        await pending
    assert not adapter._token_counts
    before = tokenizations(t)
    await adapter.count_input(MESSAGES)
    assert tokenizations(t) == before + 1
