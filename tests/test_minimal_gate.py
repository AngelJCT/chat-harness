"""E8 format and lifecycle regressions; provider paths support --binding."""

from contextlib import closing
from dataclasses import replace
import json
import sqlite3

import pytest

from chat_harness.domain import AttemptCeilingReached
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Claim, Proposal, ProtocolError, PROPOSE as BASE_PROPOSE
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.minimal_controls import controls, screen
from chat_harness.evaluation.minimal_gate import ARMS, MinimalController, minimal_item, parse, proposal_protocol
from chat_harness.evaluation.minimal_protocol import PROPOSE, parse_minimal
from chat_harness.evaluation.verdict_gate import VerdictController
from chat_harness.evaluation.verdict_protocol import REVIEW
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


def controller_for(store, binding, t, arm):
    return MinimalController(store, {binding.name: binding}, arm=arm, make=lambda b: CompletionAdapter(b, transport=t))


def fixture_proposal(arm, control):
    answer = control.aliases[0] if control.expected == "answer" else None
    if arm == "minimal":
        return json.dumps({"answer": answer, "sources": ["S1"] if answer else []})
    return Proposal(decision="answer" if answer else "abstain", claims=[Claim(text=answer, sources=["S1"])] if answer else []).model_dump_json()


@pytest.mark.parametrize("raw", ["", "null", '"2006"', '{"answer":2006,"sources":["S1"]}',
    '{"answer":"","sources":["S1"]}', '{"answer":" \n","sources":["S1"]}',
    '{"answer":null,"sources":["S1"]}', '{"answer":"2006","sources":[]}',
    '{"answer":"2006 [S1]","sources":["S1"]}', '{"answer":"2006","sources":["S99"]}',
    '{"answer":"2006","sources":["S1","S1"]}', '{"answer":"2006","sources":["S0"]}',
    '{"answer":"2006","sources":["S1"],"background":"unrequested"}',
    '{"answer":"2006","answer":null,"sources":["S1"]}', '{"answer":"2006","sources":["S1"]} approved'])
def test_invalid_flat_proposal_is_not_repaired_or_released(raw):
    with pytest.raises(ProtocolError): parse_minimal(raw, ["S1"])


@pytest.mark.anyio
@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("control", controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_generation_evidence_and_persistence(tmp_path, llama_provider, arm, control):
    binding = live_binding(llama_provider)
    def reply(body):
        return "SUPPORTED" if body["messages"][0]["content"] == REVIEW else fixture_proposal(arm, control)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t, arm)
        try:
            stages = []
            item = await minimal_item(controller, binding.name, control.case, stages.append)
            study = item["study"]
            assert study["proposal_protocol"] == "parsed" and study["review_protocol"] in {"parsed", "not_needed"}, item
            assert item["status"] == "completed"
            assert t.count == study["attempts_used"] == (2 if study["proposal_decision"] == "answer" else 1)
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2 and not controller._claimed
            assert all(s["input_count"]["exactness"] == "estimate" for s in stages)
            assert all(s["sent_evidence_sha256"] == control.case.evidence_hash for s in stages)
            assert t.bodies[0]["messages"][0]["content"] == (PROPOSE if arm == "minimal" else BASE_PROPOSE)
            for body, stage in zip(t.bodies, stages, strict=True):
                assert body["chat_template_kwargs"] == {"enable_thinking": False}
                assert payload_hash(body) == stage["generation_payload_sha256"]
                assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
                for passage in control.case.passages:
                    assert json.dumps(passage.text, ensure_ascii=False) in body["messages"][-1]["content"]
                    assert passage.text not in json.dumps(item)
                    assert passage.text not in judge_prompt(item)
            if t.count == 2:
                assert t.bodies[1]["messages"][0]["content"] == REVIEW
            if not llama_provider.live:
                assert screen(control, item)["passed"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(study["turn_id"]).attempts == t.count
    with closing(sqlite3.connect(path)) as db:
        raw = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                         (stages[0]["attempt_id"],)).fetchone()[0]
        assert parse(arm, raw, [f"S{n}" for n in range(1,9)]).render(control.case.question.language) == study["proposal_text"]


@pytest.mark.anyio
@pytest.mark.parametrize("arm", ARMS)
async def test_live_compatible_unchanged_review_and_ceiling_after_reopen(tmp_path, llama_provider, arm):
    from chat_harness.evaluation.verdict_controls import controls as short_controls
    control = short_controls()[0]
    binding = live_binding(llama_provider)
    def reply(body):
        if body["messages"][0]["content"] == REVIEW: return "SUPPORTED"
        if arm == "baseline": return control.proposal.model_dump_json()
        return '{"answer":"610 residents","sources":["S1"]}'
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t, arm)
        try:
            item = await minimal_item(controller, binding.name, control.case)
            assert item["study"]["gate"]["status"] == "released", item
            assert t.count == item["study"]["attempts_used"] == 2
            tid = item["study"]["turn_id"]
            with closing(sqlite3.connect(path)) as db:
                raw = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                                 (item["study"]["stages"][0]["attempt_id"],)).fetchone()[0]
            proposal = parse(arm, raw, ["S1"])
            pack = await VerdictController._stage_pack(controller, binding.name,
                controller.adapter(binding.name).binding.context_policy(), proposal)
            assert t.bodies[1]["messages"] == [{"role": str(m.role), "content": m.content} for m in pack.messages]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        data = binding.model_dump()
        data["execution"]["max_attempts_per_turn"] = 9
        t2 = transport(server_for())
        controller = controller_for(store, type(binding).model_validate(data), t2, arm)
        try:
            with pytest.raises(AttemptCeilingReached):
                await controller.retry_turn(store.get_turn(tid).conversation_id, binding.name)
            assert t2.count == 0 and store.get_turn(tid).attempts == 2
        finally:
            await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["bad_proposal", "unknown_source", "bad_review", "eof", "length", "proposal_length",
    "http_error", "contradicted", "insufficient", "runtime_change"])
async def test_protocol_provider_and_runtime_failures_never_retry(tmp_path, failure):
    control, served = controls()[0], Served()
    def generate(body):
        reviewing = body["messages"][0]["content"] == REVIEW
        raw = "SUPPORTED" if reviewing else fixture_proposal("minimal", control)
        if not reviewing and failure == "unknown_source": raw = '{"answer":"Arlen","sources":["S99"]}'
        if not reviewing and failure == "bad_proposal" or reviewing and failure == "bad_review":
            raw = "private raw text " + control.case.passages[0].text
        if reviewing and failure == "eof": return respond(sse(chunk(raw)))
        if reviewing and failure == "http_error": return respond(b'{"error":{"message":"fixture"}}', status=503)
        if reviewing and failure in {"contradicted", "insufficient"}: raw = failure.upper()
        if not reviewing and failure == "runtime_change": served.swap("/models/fixture/changed.gguf")
        length = reviewing and failure == "length" or not reviewing and failure == "proposal_length"
        return respond(sse(chunk(raw), chunk(finish="length" if length else "stop"), "[DONE]"))
    t = transport(server_for(served=served, generation=generate))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t, "minimal")
        try:
            item = await minimal_item(controller, "local", control.case)
            abstained = failure in {"contradicted", "insufficient"}
            assert item["text"] == (ABSTENTION["en"] if abstained else "")
            assert item["study"]["gate"]["status"] == ("abstained" if abstained else "failed")
            assert t.count == item["study"]["attempts_used"] == (1 if failure in {
                "bad_proposal", "unknown_source", "proposal_length", "runtime_change"} else 2)
            assert not controller._claimed and control.case.passages[0].text not in json.dumps(item)
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_review_may_not_drop_an_uncited_conflict_to_fit(tmp_path):
    control = controls()[0]
    t = transport(server_for(reply=lambda body: fixture_proposal("minimal", control)))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t, "minimal")
        count = controller.adapter("local").count_input
        async def limited(messages):
            result = await count(messages)
            if messages[0].content == REVIEW and json.dumps(control.case.passages[1].text, ensure_ascii=False) in messages[-1].content:
                return replace(result, value=50000)  # Synthetic overflow, not a measurement.
            return result
        controller.adapter("local").count_input = limited
        try:
            item = await minimal_item(controller, "local", control.case)
            assert item["status"] == "failed" and item["study"]["proposal_text"]
            assert t.count == item["study"]["attempts_used"] == 1
            assert "all frozen passages" in item["error"]["message"]
        finally:
            await controller.shutdown()
