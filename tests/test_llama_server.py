"""llama-server extension boundaries that run on fixtures only: startup refusals,
fallback, contradicted counts, cache counters, and slot reset (T2n)."""

from __future__ import annotations

import httpx
import pytest

from chat_harness import cli
from chat_harness.config import parse_config
from chat_harness.context import pack_context
from chat_harness.domain import ConfigError, ContextRefused, Exactness, HarnessError, Message, Role, TokenCount
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from support import (
    adapter_for, drain, fake_chat_server, fake_llama_server, fixture_tokens, make_binding, render_chatml, transport,
)

NATIVE = {"base_url": "http://fixture.invalid"}
EXACT = {**NATIVE, "input_counting": "exact", "input_counting_source": "measurements/fixture.md"}


def llama(handler=None, **native):
    t = transport(handler or fake_llama_server())
    return adapter_for(make_binding(llama_server={**NATIVE, **native}), t), t


def expected_count(messages: list[Message]) -> int:
    return len(fixture_tokens(render_chatml([{"role": m.role.value, "content": m.content} for m in messages])))


async def answer_once(adapter, current, history=()):
    pack = await pack_context(
        adapter.count_input, adapter.binding.context_policy(), system=None, history=list(history), current=current
    )
    stream = Turn(adapter, pack.messages, conversation_id="conv_t2n", context=pack).dispatch()
    await drain(stream)
    return pack, stream.result


# --- counting --------------------------------------------------------------------------


@pytest.mark.anyio
async def test_admission_counts_with_the_servers_template_and_tokenizer():
    adapter, t = llama()
    await adapter.prepare()
    messages = [Message(Role.SYSTEM, "be brief"), Message(Role.USER, "¿qué hora es?")]

    count = await adapter.count_input(messages)

    assert count == TokenCount(expected_count(messages), "llama_server_tokenize", Exactness.ESTIMATE)
    assert t.requests[-2:] == [("POST", "/apply-template"), ("POST", "/tokenize")]


def test_exact_counting_needs_a_qualification_source():
    data = {"bindings": {"local": {
        "connection": {"base_url": "http://x.invalid/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
        "model": {"model_id": "m"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 64, "attempt_deadline_s": 5},
        "llama_server": {**NATIVE, "input_counting": "exact"},
    }}}
    with pytest.raises(ConfigError, match="input_counting_source"):
        parse_config(data)


@pytest.mark.anyio
async def test_a_qualified_count_is_exact_until_the_server_contradicts_it():
    adapter, _ = llama(fake_llama_server(offset=2), **EXACT)
    await adapter.prepare()

    pack, result = await answer_once(adapter, "hello there")

    assert pack.input_count.exactness is Exactness.EXACT
    [warning] = [w for w in result.diagnostics.warnings if "admitted" in w]
    assert f"server reported {pack.input_count.value + 2} input tokens" in warning
    assert (await adapter.count_input([Message(Role.USER, "again")])).exactness is Exactness.ESTIMATE
    assert adapter.capabilities().input_counting is Exactness.ESTIMATE


@pytest.mark.anyio
async def test_a_count_the_server_confirms_stays_exact():
    adapter, _ = llama(**EXACT)
    await adapter.prepare()

    pack, first = await answer_once(adapter, "hello there")
    _, second = await answer_once(adapter, "and again", [(Message(Role.USER, "hello there"), Message(Role.ASSISTANT, first.text))])

    assert first.diagnostics.warnings == () and second.diagnostics.warnings == ()
    assert (await adapter.count_input([Message(Role.USER, "x")])).exactness is Exactness.EXACT
    assert second.diagnostics.server_cached_tokens > 0  # the shared prefix was reused


@pytest.mark.anyio
async def test_an_estimate_below_the_reported_input_is_flagged():
    t = transport(fake_chat_server())  # reports 11 prompt tokens
    adapter = adapter_for(make_binding(capabilities={"stream_usage": "supported"}), t)

    pack, result = await answer_once(adapter, "hi")  # utf8_bytes: 4 + 2

    assert pack.input_count.value == 6
    assert any("was below the 11 input tokens the server reported" in w for w in result.diagnostics.warnings)


@pytest.mark.anyio
async def test_a_counting_failure_mid_session_refuses_the_message():
    server, stopped = fake_llama_server(), []

    def handler(request):
        if stopped:
            raise httpx.ConnectError("refused")
        return server(request)

    adapter, _ = llama(handler)
    await adapter.prepare()
    stopped.append(True)  # the server goes away during the session
    with pytest.raises(ContextRefused, match="could not connect to fixture.invalid"):
        await pack_context(adapter.count_input, adapter.binding.context_policy(), system=None, history=[], current="hi")


# --- startup (D13) ---------------------------------------------------------------------


@pytest.mark.anyio
async def test_startup_reports_the_server_and_its_counting():
    adapter, _ = llama()

    notes = await adapter.prepare()

    assert notes == [
        "llama-server: build b0000-fixture · slots 1 · slot context 8192",
        "input counting: llama_server_tokenize (estimate)",
    ]


@pytest.mark.anyio
async def test_startup_refuses_an_unreachable_server():
    def down(request):
        raise httpx.ConnectError("refused")

    adapter, _ = llama(down)
    with pytest.raises(HarnessError, match="could not connect.*Start it first"):
        await adapter.prepare()


@pytest.mark.anyio
async def test_startup_refuses_a_slot_context_smaller_than_the_configured_capacity():
    adapter, _ = llama(fake_llama_server(props={"default_generation_settings": {"n_ctx": 4096}}))  # capacity 8192

    with pytest.raises(ConfigError, match="slot context of 4096 tokens, smaller than .* 8192"):
        await adapter.prepare()


@pytest.mark.anyio
async def test_startup_warns_about_missing_context_and_shared_slots():
    adapter, _ = llama(fake_llama_server(props={"default_generation_settings": {}, "total_slots": 2}))

    notes = await adapter.prepare()

    assert any("did not report its slot context" in n for n in notes)
    assert any("reports 2 slots, not 1" in n for n in notes)


@pytest.mark.anyio
async def test_without_native_counting_the_session_falls_back_visibly():
    adapter, _ = llama(fake_llama_server(template=False), **EXACT)

    notes = await adapter.prepare()

    assert any("native counting unavailable (/apply-template returned HTTP 404: File Not Found)" in n for n in notes)
    count = await adapter.count_input([Message(Role.USER, "hi")])
    assert (count.method, count.exactness) == ("utf8_bytes", Exactness.ESTIMATE)


# --- cache counters and slot reset through the CLI ----------------------------------------


def chat(adapter, store, inputs):
    lines = iter(inputs)
    out: list[str] = []
    conversation_id = store.create_conversation().id
    assert cli.run_chat(adapter, store, conversation_id, read_line=lambda p: next(lines, None), write=out.append,
                        handle_sigint=False) == 0
    return "".join(out), conversation_id


def test_server_cache_counters_are_stored_and_shown(tmp_path):
    adapter, _ = llama()
    with ConversationStore.open(tmp_path / "chat.db") as store:
        out, conversation_id = chat(adapter, store, ["hello there", "and again"])
        second = store.last_turn(conversation_id)
        [attempt] = store.attempts(second.id)

    assert out.startswith("binding: fixture") and "llama-server: build b0000-fixture" in out
    assert attempt.server_cached_tokens > 0 and attempt.server_generated_tokens == 3
    assert attempt.server_prompt_tokens + attempt.server_cached_tokens == attempt.admitted_input.value
    assert (f"server: {attempt.server_prompt_tokens} new + {attempt.server_cached_tokens} cached prompt tokens") in out


def test_missing_timings_stay_unknown(tmp_path):
    adapter, _ = llama(fake_llama_server(timings=False))
    with ConversationStore.open(tmp_path / "chat.db") as store:
        out, conversation_id = chat(adapter, store, ["hello"])
        [attempt] = store.attempts(store.last_turn(conversation_id).id)

    assert (attempt.server_prompt_tokens, attempt.server_cached_tokens, attempt.server_generated_tokens) == (None,) * 3
    assert "· server:" not in out


def test_reset_cache_erases_the_slots_and_says_what_it_does_not_clear(tmp_path):
    adapter, t = llama()
    with ConversationStore.open(tmp_path / "chat.db") as store:
        out, _ = chat(adapter, store, ["hello", "/reset-cache"])

    assert ("POST", "/slots/0?action=erase") in t.requests
    assert "[slot 0 erased (" in out and "cached tokens)]" in out
    assert "--cache-ram), if enabled, is not cleared" in out
    assert t.count == 1  # not a generative attempt


def test_reset_cache_passes_on_the_servers_refusal(tmp_path):
    serve = fake_llama_server()
    # The body llama-server b11669 returned when started without --slot-save-path.
    refusal = {"error": {"code": 501, "type": "not_supported_error",
                         "message": "This server does not support slots action. Start it with `--slot-save-path`"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/slots/"):
            return httpx.Response(501, json=refusal)
        return serve(request)

    adapter, _ = llama(handler)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        out, _ = chat(adapter, store, ["/reset-cache"])

    assert "[slot 0 not erased: /slots/0 returned HTTP 501: This server does not support slots action. " \
           "Start it with `--slot-save-path`]" in out


def test_reset_cache_on_another_binding_is_refused(tmp_path):
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(tmp_path / "chat.db") as store:
        out, _ = chat(adapter, store, ["/reset-cache"])

    assert "[/reset-cache needs a llama-server binding]" in out


@pytest.mark.anyio
async def test_resolve_counting_basis_after_contradiction_and_probe2_native_count_failure(tmp_path, monkeypatch):
    from chat_harness.domain import ModelIdentity
    from chat_harness.providers.llama_server import VERIFY_PROBES, LlamaServerError, VerificationIncomplete

    model = tmp_path / "m.gguf"
    model.write_bytes(b"gguf")
    adapter, t = llama()
    await adapter.prepare()
    ident = ModelIdentity(model_path=str(model), request_model="m.gguf", capacity=4096, read_at="now",
                          file_size=4, file_mtime="1", build="b1", template_sha256="a" * 64)
    adapter.identity = ident
    adapter.counting_records = lambda _id: (True, "verified")
    adapter._contradicted = True
    adapter.resolve_counting_basis()
    assert adapter.counting_basis == "contradicted this session; verify again"

    t = transport(fake_llama_server(props={"model_path": str(model)}))
    detect_adapter = adapter_for(
        make_binding(
            model={"detect": True, "model_id": None, "context_limit_tokens": None, "context_limit_source": None},
            llama_server=NATIVE,
        ),
        t,
    )
    await detect_adapter.prepare()
    native = detect_adapter._native_count

    async def fail_probe2(messages):
        if messages == VERIFY_PROBES[1]:
            raise LlamaServerError("counting failed")
        return await native(messages)

    monkeypatch.setattr(detect_adapter, "_native_count", fail_probe2)
    with pytest.raises(VerificationIncomplete, match="probe 2: counting failed") as exc:
        await detect_adapter.verify_counting()
    assert exc.value.dispatches == 1
