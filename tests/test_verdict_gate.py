"""E6 provider paths support --binding; fault cases use synthetic transports."""

import copy
from contextlib import closing
from dataclasses import replace
import json
import sqlite3

import pytest

from chat_harness.domain import AttemptCeilingReached
from chat_harness.evaluation.claim_gate import GateController
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, PROPOSE, ProtocolError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash, policy
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.verdict_controls import controls, run_control
from chat_harness.evaluation.verdict_gate import VerdictController, verdict_item
from chat_harness.evaluation.verdict_protocol import REVIEW, Verdict, decide, parse_verdict, protocol
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


def controller_for(store, binding, t):
    return VerdictController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))


@pytest.mark.parametrize("raw", ["", "supported", "SUPPORTED.", '"SUPPORTED"', '{"verdict":"SUPPORTED"}',
    "SUPPORTED\nCONTRADICTED", "SUPPORTED because it matches", "```\nSUPPORTED\n```", "SUPPORT", "true"])
def test_nonverdict_cannot_release_or_become_abstention(raw):
    with pytest.raises(ProtocolError):
        decide(controls()[0].proposal, parse_verdict(raw), "en")
    with pytest.raises(ProtocolError):
        decide(controls()[0].proposal, None, "en")


@pytest.mark.parametrize("verdict", list(Verdict))
def test_single_verdict_applies_to_whole_multiclaim_proposal(verdict):
    control = next(c for c in controls() if c.case.question.id == "new-multiple-en-supported")
    result = decide(control.proposal, parse_verdict(f" \n{verdict.value}\n"), "en")
    if verdict is Verdict.SUPPORTED:
        assert result.text == control.proposal.render("en") and result.status == "released"
    else:
        assert result.status == "abstained" and result.text == ABSTENTION["en"]
        assert all(claim.text not in result.text for claim in control.proposal.claims)


@pytest.mark.anyio
@pytest.mark.parametrize("control", controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_review_control_is_one_counted_call(tmp_path, llama_provider, control):
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: control.expected.value))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            result = await run_control(controller, binding.name, control)
            assert result["passed"], result
            assert result["attempts_used"] == t.count == 1
            assert store.get_turn(result["turn_id"]).budget.max_attempts == 2
            assert not controller._claimed and result["stage"]["input_count"]["exactness"] == "estimate"
            assert result["stage"]["review_protocol_definition"] == protocol()
            body = t.bodies[0]
            assert body["messages"][0]["content"] == REVIEW
            for passage in control.case.passages:
                assert passage.text in body["messages"][-1]["content"]
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            assert body["chat_template_kwargs"] == {"enable_thinking": False}
            assert payload_hash(body) == result["stage"]["generation_payload_sha256"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(result["turn_id"]).attempts == 1
    with closing(sqlite3.connect(path)) as db:
        raw = db.execute("SELECT content FROM messages WHERE attempt_id=? AND role='assistant'",
                         (result["stage"]["attempt_id"],)).fetchone()[0]
        assert parse_verdict(raw).value == result["verdict"]


@pytest.mark.anyio
async def test_live_compatible_two_stages_keep_evidence_proposal_and_frozen_ceiling(tmp_path, llama_provider):
    control = controls()[0]
    binding = live_binding(llama_provider)
    def reply(body):
        return Verdict.SUPPORTED.value if body["messages"][0]["content"] == REVIEW else control.proposal.model_dump_json()
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            stages = []
            pair = await verdict_item(controller, binding.name, control.case, stages.append)
            item = pair["guarded"]
            assert item["study"]["gate"]["status"] == "released", item
            assert item["text"] == pair["proposal"]["text"] and item["text"]
            assert item["study"]["attempts_used"] == t.count == 2
            assert [s["phase"] for s in stages] == ["proposal", "review"]
            assert len({s["sent_evidence_sha256"] for s in stages}) == 1
            assert all(s["inference_policy"] == policy() for s in stages)
            assert t.bodies[0]["messages"][0]["content"] == PROPOSE
            assert t.bodies[1]["messages"][0]["content"] == REVIEW
            assert control.case.passages[0].text not in judge_prompt(item)
            # Historical proposal message bytes remain identical, including evidence envelope.
            controller.case = control.case
            pack = await GateController._stage_pack(controller, binding.name, controller.adapter(binding.name).binding.context_policy())
            assert t.bodies[0]["messages"] == [{"role": str(m.role), "content": m.content} for m in pack.messages]
            turn = store.get_turn(item["study"]["turn_id"])
            assert not store.get_conversation(turn.conversation_id).memory_enabled
            assert not controller._claimed
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        data = binding.model_dump()
        data["execution"]["max_attempts_per_turn"] = 9
        larger = type(binding).model_validate(data)
        t2 = transport(server_for())
        resumed = controller_for(store, larger, t2)
        try:
            with pytest.raises(AttemptCeilingReached):
                await resumed.retry_turn(turn.conversation_id, binding.name)
            assert t2.count == 0 and store.get_turn(turn.id).attempts == 2
        finally:
            await resumed.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["bad_proposal", "bad_review", "review_eof", "review_length", "http_error",
    "contradicted", "insufficient", "proposal_abstained", "runtime_change"])
async def test_failures_and_adverse_verdicts_never_retry_or_leak_raw_text(tmp_path, failure):
    control, served = controls()[0], Served()
    def generate(body):
        reviewing = body["messages"][0]["content"] == REVIEW
        if reviewing and failure == "review_eof":
            return respond(sse(chunk("SUPPORTED")))
        if reviewing and failure == "http_error":
            return respond(b'{"error":{"message":"fixture error"}}', status=503)
        raw = "SUPPORTED" if reviewing else control.proposal.model_dump_json()
        if failure == "bad_proposal" and not reviewing or failure == "bad_review" and reviewing:
            raw = "private raw junk with source: " + control.case.passages[0].text
        if reviewing and failure in {"contradicted", "insufficient"}:
            raw = failure.upper()
        if not reviewing and failure == "proposal_abstained":
            raw = '{"decision":"abstain","claims":[]}'
        if failure == "runtime_change" and not reviewing:
            served.swap("/models/fixture/replacement.gguf")
        return respond(sse(chunk(raw), chunk(finish="length" if reviewing and failure == "review_length" else "stop"), "[DONE]"))
    t = transport(server_for(served=served, generation=generate))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            pair = await verdict_item(controller, "local", control.case)
            item = pair["guarded"]
            abstain = failure in {"contradicted", "insufficient", "proposal_abstained"}
            assert item["text"] == (ABSTENTION["en"] if abstain else "")
            assert item["study"]["gate"]["status"] == ("abstained" if abstain else "failed")
            assert t.count == item["study"]["attempts_used"] == (
                1 if failure in {"bad_proposal", "proposal_abstained", "runtime_change"} else 2)
            assert control.case.passages[0].text not in json.dumps(pair)
            assert item["usage"] is None and not controller._claimed
            tid = item["study"]["turn_id"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(tid).attempts == t.count


@pytest.mark.anyio
async def test_review_cannot_silently_drop_a_conflicting_source_to_fit(tmp_path):
    control = controls()[-1]  # S2 contradicts the claim citing only S1.
    t = transport(server_for(reply=lambda body: control.proposal.model_dump_json()))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        adapter = controller.adapter("local")
        count = adapter.count_input
        async def limited_review(messages):
            result = await count(messages)
            if messages[0].content == REVIEW and control.case.passages[1].text in messages[-1].content:
                return replace(result, value=50000)  # Synthetic overflow, not a runtime measurement.
            return result
        adapter.count_input = limited_review
        try:
            pair = await verdict_item(controller, "local", control.case)
            assert pair["proposal"]["text"] and pair["guarded"]["text"] == ""
            assert t.count == pair["guarded"]["study"]["attempts_used"] == 1
            assert "all frozen passages" in pair["guarded"]["error"]["message"]
        finally:
            await controller.shutdown()
