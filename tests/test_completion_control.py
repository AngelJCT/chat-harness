"""E5 lifecycle tests; successful provider paths support --binding=local.

Adversarial transport tests stay synthetic. No fixture verdict is a model
quality measurement; the separately saved live canaries gate the live pilot.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from chat_harness.domain import AttemptCeilingReached, ConfigError, Exactness, Message, Role
from chat_harness.evaluation.claim_gate import GateController, gate_binding, gate_item
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash, policy
from chat_harness.evaluation.completion_canaries import CANARIES, annotate_stage, run_canary
from chat_harness.evaluation.evidence_study import StudyManifest
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from support import Served, chunk, fake_llama_server, fixture_tokens, make_binding, render_chatml, respond, sse, transport


def binding_for_fixture():
    return make_binding("local", connection={"base_url": "http://127.0.0.1:8080/v1"},
        model={"detect": True, "model_id": None, "context_limit_tokens": None},
        llama_server={"base_url": "http://127.0.0.1:8080"}, execution={"evidence_limit_tokens": 4096})


def review_json(correct=True):
    return json.dumps({"sufficient": True, "answers_question": True, "consistent_with_all_sources": correct,
        "claims": [{"id": "C1", "same_entity": True, "same_event": True,
                    "qualifiers_preserved": True, "supported": correct}]})


def server_for(*, reply=lambda body: review_json(), served=None, control="supported", captures=None,
               generation=None):
    base = fake_llama_server(served=served or Served(), reply=reply, timings=False)

    async def handler(request):
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        if captures is not None:
            captures.append((path, body))
        if path == "/apply-template":
            if control == "unavailable":
                return httpx.Response(404)
            prompt = render_chatml(body["messages"]) + "<think>\n"
            if control != "ignored" and body.get("chat_template_kwargs") == {"enable_thinking": False}:
                prompt += "\n</think>\n\n"
            if control == "changed_prefix":
                prompt += "not the supported layout"
            return httpx.Response(200, json={"prompt": prompt})
        if generation is not None and path.endswith("/chat/completions"):
            return generation(body)
        return await base(request)

    return handler


def controller_for(store, binding, t):
    return GateController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))


def live_binding(provider):
    return gate_binding(provider.adapter.binding, StudyManifest(source_run=Path("unused"),
        question_set=Path("unused"), question_ids=["synthetic"])) if provider.live else binding_for_fixture()


@pytest.mark.anyio
@pytest.mark.parametrize("canary", CANARIES, ids=lambda c: c.name)
@pytest.mark.parametrize("correct", [True, False], ids=["correct", "wrong"])
async def test_live_compatible_review_canary(tmp_path, llama_provider, canary, correct):
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: review_json(correct)))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            result = await run_canary(controller, binding.name, canary, correct)
            assert result["passed"], result
            assert result["attempts_used"] == t.count == 1
            assert store.get_turn(result["turn_id"]).budget.max_attempts == 2
            assert result["stage"]["input_count"]["exactness"] == "estimate"
            assert result["stage"]["template_preflight"]["passed"]
            assert result["stage"]["inference_policy"] == policy()
            assert not controller._claimed
            assert t.bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(result["turn_id"]).attempts == 1


@pytest.mark.anyio
async def test_live_compatible_two_stages_keep_persisted_ceiling(tmp_path, llama_provider):
    binding = live_binding(llama_provider)
    canary = CANARIES[0]
    def reply(body):
        return review_json() if "Review a proposed answer" in body["messages"][0]["content"] else (
            canary.proposal(True).model_dump_json())
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            pair = await gate_item(controller, binding.name, canary.case(True))
            result = pair["guarded"]
            assert result["study"]["gate"]["status"] == "released", result
            assert result["study"]["attempts_used"] == t.count == 2
            for stage in result["study"]["stages"]:
                audit = annotate_stage(controller.adapter(binding.name), stage)
                assert audit["input_count"]["exactness"] == "estimate"
                body = next(b for b in t.bodies if payload_hash(b) == audit["generation_payload_sha256"])
                assert audit["counting_payload_sha256"] == payload_hash({k: body[k] for k in
                    ("messages", "chat_template_kwargs")})
            tid = result["study"]["turn_id"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        resumed_binding = binding.model_copy(update={"execution": binding.execution.model_copy(
            update={"max_attempts_per_turn": 9})})
        resumed = controller_for(store, resumed_binding, transport(server_for()))
        try:
            turn = store.get_turn(tid)
            assert turn.attempts == turn.budget.max_attempts == 2
            with pytest.raises(AttemptCeilingReached):
                await resumed.retry_turn(turn.conversation_id, binding.name)
            assert resumed.adapter(binding.name)._transport.count == 0
        finally:
            await resumed.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("control", ["ignored", "unavailable", "changed_prefix"])
async def test_refuses_unsupported_renderer_before_generation(tmp_path, control):
    t = transport(server_for(control=control))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        result = await run_canary(controller, "local", CANARIES[0], True)
        assert not result["passed"] and result["attempts_used"] == t.count == 0
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_native_counts_use_same_rendering_and_ignore_default_qualification():
    captures = []
    t = transport(server_for(captures=captures))
    adapter = CompletionAdapter(binding_for_fixture(), transport=t)
    adapter.counting_records = lambda identity: (True, "verified default mode")
    try:
        await adapter.prepare()
        messages = (Message(Role.USER, "Synthetic parity check"),)
        count = await adapter.count_input(messages)
        expected = render_chatml([{"role": "user", "content": messages[0].content}]) + "<think>\n\n</think>\n\n"
        assert count.value == len(fixture_tokens(expected)) and count.exactness is Exactness.ESTIMATE
        assert captures[-2] == ("/apply-template", {"messages": [{"role": "user", "content": messages[0].content}],
                                                   "chat_template_kwargs": {"enable_thinking": False}})
        assert captures[-1][1]["content"] == expected
        assert adapter.capabilities().input_counting is Exactness.ESTIMATE and not adapter._verified
        with pytest.raises(ConfigError, match="qualification"):
            await adapter.verify_counting()
        assert t.count == 0
        # A new/un-counted message cannot be dispatched under a stale count.
        turn = Turn(adapter, [Message(Role.USER, "Not counted")], conversation_id="synthetic",
                    model_identity=adapter.identity)
        with pytest.raises(LlamaServerError, match="not counted"):
            turn.dispatch()
        assert t.count == 0
    finally:
        await t.aclose()


@pytest.mark.parametrize("endpoint", ["generation", "native"])
def test_control_cannot_be_sent_to_external_hosts(endpoint):
    data = binding_for_fixture().model_dump()
    data["connection" if endpoint == "generation" else "llama_server"]["base_url"] = "https://external.invalid"
    with pytest.raises(ConfigError):
        CompletionAdapter(type(binding_for_fixture()).model_validate(data))


@pytest.mark.anyio
async def test_live_compatible_ordinary_adapter_has_no_experimental_payload_or_count_policy(llama_provider):
    captures = []
    t = llama_provider.transport if llama_provider.live else transport(server_for(captures=captures))
    adapter = LlamaServerAdapter(live_binding(llama_provider), transport=t)
    adapter.counting_records = lambda identity: (True, "default-mode verified")
    try:
        await adapter.prepare()
        assert adapter.capabilities().input_counting is Exactness.EXACT
        turn = Turn(adapter, [Message(Role.USER, "Synthetic ordinary request")], conversation_id="synthetic",
                    model_identity=adapter.identity)
        async for _ in turn.dispatch():
            pass
        assert t.count == 1
        assert "chat_template_kwargs" not in t.bodies[0]
        assert all("chat_template_kwargs" not in body for path, body in captures if path in
                   ("/apply-template", "/v1/chat/completions"))
    finally:
        await t.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["malformed", "eof", "runtime_change"])
async def test_failed_canary_stays_counted_and_persisted_without_fallback(tmp_path, failure):
    served = Served()
    def generate(body):
        if failure == "runtime_change":
            served.swap("/models/fixture/replacement.gguf")
        return respond(sse(chunk("bad output"))) if failure == "eof" else respond(sse(
            chunk("not JSON" if failure == "malformed" else review_json()), chunk(finish="stop"), "[DONE]"))
    t = transport(server_for(served=served, generation=generate))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        result = await run_canary(controller, "local", CANARIES[0], True)
        assert not result["passed"] and result["status"] == "failed"
        assert result["attempts_used"] == t.count == 1
        assert not controller._claimed and result["stage"]["inference_policy"] == policy()
        await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(result["turn_id"]).attempts == 1
