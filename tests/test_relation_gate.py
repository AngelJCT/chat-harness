"""E9 pruning, withholding, lifecycle and fixture/live provider compatibility."""

from dataclasses import replace
import json

import pytest

from chat_harness.domain import AttemptCeilingReached, ContextRefused
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Claim, Proposal, ProtocolError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.detail_protocol import CONFLICT
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.relation_controls import controls, screen
from chat_harness.evaluation.relation_gate import ARMS, RelationController, relation_item
from chat_harness.evaluation.relation_protocol import Relations, REVIEW, decide, parse_relations
from chat_harness.evaluation.verdict_protocol import REVIEW as BASE_REVIEW
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


def controller_for(store, binding, t, arm="relations"):
    return RelationController(store, {binding.name: binding}, review_arm=arm,
                              make=lambda b: CompletionAdapter(b, transport=t))


def fixture_review(arm, control):
    return json.dumps(control.labels) if arm == "relations" else {
        "released": "SUPPORTED", "conflict": "CONTRADICTED", "insufficient": "INSUFFICIENT"}[control.expected]


@pytest.mark.parametrize("raw", ["", "null", "[]", '"SUPPORT"', '{"S1":true}', '{"S1":1}',
    '{"S1":"support"}', '{"S1":"SUPPORTED"}', '{"S1":"SUPPORT","S1":"OTHER"}',
    '{"S1":"SUPPORT"}', '{"S1":"SUPPORT","S2":"OTHER","S99":"OTHER"}',
    '{"S1":"SUPPORT","S2":"OTHER","reason":"private"}', '{"S1":"SUPPORT","S2":null}',
    '{"S1":"SUPPORT","S2":"OTHER"} confirmed'])
def test_partial_ambiguous_and_invalid_source_maps_never_pass(raw):
    with pytest.raises(ProtocolError): parse_relations(raw, ["S1", "S2"])


def test_pruning_keeps_text_order_and_never_adds_uncited_support():
    p = Proposal(decision="answer", claims=[Claim(text="842 residents", sources=["S3", "S1"])])
    labels = parse_relations('{"S1":"OTHER","S2":"SUPPORT","S3":"SUPPORT"}', ["S1", "S2", "S3"])
    out = decide(p, labels, ["S1", "S2", "S3"], "en")
    assert out.text == "842 residents [S3]" and out.status == "released"
    assert p.claims[0].sources == ["S3", "S1"]
    # An uncited supporter cannot repair the absence of support in original citations.
    labels.root["S3"] = "OTHER"
    assert decide(p, labels, ["S1", "S2", "S3"], "en").reasons == ("no_supported_citation",)
    labels.root["S2"] = "CONFLICT"
    out = decide(p, labels, ["S1", "S2", "S3"], "es")
    assert out.text == CONFLICT["es"] and out.reasons == ("source_conflict", "S2")
    labels.root.pop("S1")
    with pytest.raises(ProtocolError): decide(p, labels, ["S1", "S2", "S3"], "en")


def test_in_process_invalid_proposals_and_missing_review_are_not_released():
    c = controls()[0]
    with pytest.raises(ProtocolError): decide(c.proposal, None, list(c.labels), "en")
    p = Proposal(decision="answer", claims=[*c.proposal.claims, Claim(text="extra", sources=["S1"])])
    with pytest.raises(ProtocolError): decide(p, Relations(c.labels), list(c.labels), "en")
    with pytest.raises(ProtocolError): decide(Proposal(decision="abstain", claims=c.proposal.claims), None, list(c.labels), "en")


@pytest.mark.anyio
@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("control", controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_source_review_and_saved_proposal_counting(tmp_path, llama_provider, arm, control):
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: fixture_review(arm, control)))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t, arm)
        try:
            item = await relation_item(controller, binding.name, control.case, supplied=control.proposal)
            study = item["study"]
            assert study["review_protocol"] == "parsed" and item["status"] == "completed", item
            assert t.count == study["attempts_used"] == 1 and not controller._claimed
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2
            assert study["supplied_proposal"] and [s["phase"] for s in study["stages"]] == ["review"]
            stage, body = study["stages"][0], t.bodies[0]
            assert stage["input_count"]["exactness"] == "estimate"
            assert stage["sent_evidence_sha256"] == control.case.evidence_hash
            assert body["messages"][0]["content"] == (REVIEW if arm == "relations" else BASE_REVIEW)
            assert payload_hash(body) == stage["generation_payload_sha256"]
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            for p in control.case.passages:
                assert json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"]
                assert p.text not in json.dumps(item) and p.text not in judge_prompt(item)
            if not llama_provider.live:
                check = screen(control, item)
                assert check["passed"] is (arm == "relations" or control.expected != "released")
                if arm == "relations": assert check["source_labels_exact"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(study["turn_id"]).attempts == 1


@pytest.mark.anyio
async def test_live_compatible_two_stage_path_and_reopened_ceiling(tmp_path, llama_provider):
    from chat_harness.evaluation.verdict_controls import controls as short_controls
    c = short_controls()[0]
    binding = live_binding(llama_provider)
    def reply(body):
        return '{"answer":"610 residents","sources":["S1"]}' if body["messages"][0]["content"] == PROPOSE else '{"S1":"SUPPORT"}'
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await relation_item(controller, binding.name, c.case)
            assert item["study"]["gate"]["status"] == "released", item
            assert item["study"]["attempts_used"] == t.count == 2
            assert [s["phase"] for s in item["study"]["stages"]] == ["proposal", "review"]
            assert t.bodies[0]["messages"][0]["content"] == PROPOSE
            assert t.bodies[1]["messages"][0]["content"] == REVIEW
            tid = item["study"]["turn_id"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        data = binding.model_dump()
        data["execution"]["max_attempts_per_turn"] = 9
        t2 = transport(server_for())
        controller = controller_for(store, type(binding).model_validate(data), t2)
        try:
            with pytest.raises(AttemptCeilingReached):
                await controller.retry_turn(store.get_turn(tid).conversation_id, binding.name)
            assert t2.count == 0 and store.get_turn(tid).attempts == 2
        finally:
            await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("arm", ARMS)
async def test_supplied_abstention_makes_no_call_or_turn(tmp_path, arm):
    t = transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t, arm)
        try:
            item = await relation_item(controller, "local", controls()[0].case, supplied=Proposal(decision="abstain", claims=[]))
            assert item["text"] == ABSTENTION["en"] and not item["study"]["stages"]
            assert t.count == item["study"]["attempts_used"] == 0 and "turn_id" not in item["study"]
        finally:
            await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["invalid", "missing_id", "eof", "length", "http_error", "runtime_change",
                                      "bad_proposal", "proposal_length", "proposal_abstention"])
async def test_provider_protocol_failures_and_fresh_abstention_never_retry(tmp_path, failure):
    c, served = controls()[0], Served()
    fresh = failure.startswith("proposal_") or failure == "bad_proposal"
    def generate(body):
        raw = json.dumps(c.labels)
        if failure == "invalid" or failure == "bad_proposal": raw = c.case.passages[0].text
        if failure == "missing_id": raw = '{"S1":"SUPPORT"}'
        if failure == "proposal_abstention": raw = '{"answer":null,"sources":[]}'
        if failure == "proposal_length": raw = '{"answer":"1976","sources":["S1"]}'
        if failure == "eof": return respond(sse(chunk(raw)))
        if failure == "http_error": return respond(b'{"error":{"message":"fixture"}}', status=503)
        if failure == "runtime_change": served.swap("/models/fixture/changed.gguf")
        return respond(sse(chunk(raw), chunk(finish="length" if failure in {"length", "proposal_length"} else "stop")))
    t = transport(server_for(served=served, generation=generate))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            item = await relation_item(controller, "local", c.case, supplied=None if fresh else c.proposal)
            assert t.count == item["study"]["attempts_used"] == 1 and not controller._claimed
            if failure == "proposal_abstention":
                assert item["text"] == ABSTENTION["en"] and item["study"]["review_protocol"] == "not_needed"
            else:
                assert item["status"] == "failed" and not item["text"]
                assert c.case.passages[0].text not in json.dumps(item)
            if failure == "runtime_change": assert not item["study"]["runtime_consistent"]
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_review_refuses_to_silently_drop_evidence(tmp_path):
    c, t = controls()[0], transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            await controller.prepare("local")
            controller.case = c.case
            p = replace(controller.adapter("local").binding.context_policy(), evidence_limit_tokens=1)
            with pytest.raises(ContextRefused): await controller._stage_pack("local", p, c.proposal)
            assert t.count == 0
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_admission_failure_retains_supplied_proposal_without_inventing_a_call(tmp_path, monkeypatch):
    c, t = controls()[0], transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        async def refuse(*args): raise ContextRefused("fixture admission refusal")
        monkeypatch.setattr(controller, "new_turn", refuse)
        try:
            item = await relation_item(controller, "local", c.case, supplied=c.proposal)
            assert item["status"] == "failed" and not item["text"]
            assert item["study"]["proposal_protocol"] == "parsed"
            assert item["study"]["proposal_text"] == c.proposal.render("en")
            assert t.count == item["study"]["attempts_used"] == 0 and not item["study"]["stages"]
        finally:
            await controller.shutdown()
