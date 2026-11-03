"""E10 focused, withholding, lifecycle and fixture/live provider compatibility."""

from dataclasses import replace
import json

import pytest

from chat_harness.domain import AttemptCeilingReached, ContextRefused
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Claim, Proposal, ProtocolError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.detail_protocol import CONFLICT
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.focused_controls import controls, screen
from chat_harness.evaluation.focused_gate import ARMS, FocusedController, focused_item
from chat_harness.evaluation.focused_protocol import REVIEW, decide, parse_review
from chat_harness.evaluation.relation_protocol import REVIEW as BASE_REVIEW
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


@pytest.mark.parametrize("raw", ["", "null", "[]", "{}", '{"S1":"SUPPORT"}',
    '{"S1":{"quote":true,"relation":"SUPPORT"}}', '{"S1":{"quote":"","relation":"SUPPORT"}}',
    '{"S1":{"quote":"x","relation":"OTHER"}}', '{"S1":{"quote":"x","relation":"SUPPORT","extra":1}}',
    '{"S1":null,"S1":null}', '{"S1":null,"S2":null}', '{"S1":null} approved'])
def test_invalid_or_incomplete_evidence_is_not_repaired(raw):
    with pytest.raises(ProtocolError): parse_review(raw, controls()[0].case.passages[:1])


def test_quotes_must_belong_to_the_named_source_and_title_is_available():
    from chat_harness.evaluation.focused_controls import transfer_controls
    c = transfer_controls()[2]
    evidence = {s: None for s in c.labels}
    evidence["S1"] = {"quote": c.case.passages[0].title, "relation": "SUPPORT"}
    review = parse_review(json.dumps(evidence), c.case.passages)
    assert decide(c.proposal, review, c.case.passages, "en").text == "2017 [S1]"
    evidence["S1"]["quote"] = c.case.passages[1].text.split("\n",1)[0]
    with pytest.raises(ProtocolError, match="quote_not_in_source:S1"):
        parse_review(json.dumps(evidence), c.case.passages)
    evidence["S1"]["quote"] = "x"*601
    with pytest.raises(ProtocolError): parse_review(json.dumps(evidence), c.case.passages)


def test_pruning_conflict_and_missing_support_preserve_the_proposal():
    c = controls()[0]
    review = parse_review(fixture_review("focused", c), c.case.passages)
    assert decide(c.proposal, review, c.case.passages, "en").text == "1976 [S1]"
    assert c.proposal.claims[0].sources == ["S1","S4"]
    review.root["S1"] = None
    assert decide(c.proposal, review, c.case.passages, "en").reasons == ("no_supported_citation",)
    # S8 supports but is not originally cited, so it cannot silently repair S1.
    c = controls()[1]
    review = parse_review(fixture_review("focused", c), c.case.passages)
    assert decide(c.proposal, review, c.case.passages, "en").reasons == ("source_conflict","S8")
    review.root.pop("S4")
    with pytest.raises(ProtocolError): decide(c.proposal, review, c.case.passages, "en")


def controller_for(store, binding, t, arm="focused"):
    return FocusedController(store, {binding.name: binding}, review_arm=arm,
                              make=lambda b: CompletionAdapter(b, transport=t))


def fixture_review(arm, control):
    if arm == "baseline": return json.dumps(control.labels)
    result = {}
    for sid, label in control.labels.items():
        p = control.case.passages[int(sid[1:])-1]
        quote = p.title if control.case.question.id.startswith("e10-title") and sid == "S1" else p.text.split("\n",1)[0]
        result[sid] = None if label == "OTHER" else {"quote": quote, "relation": label}
    return json.dumps(result)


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
            item = await focused_item(controller, binding.name, control.case, supplied=control.proposal)
            study = item["study"]
            assert study["review_protocol"] == "parsed" and item["status"] == "completed", item
            assert t.count == study["attempts_used"] == 1 and not controller._claimed
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2
            assert study["supplied_proposal"] and [s["phase"] for s in study["stages"]] == ["review"]
            stage, body = study["stages"][0], t.bodies[0]
            assert stage["input_count"]["exactness"] == "estimate"
            assert stage["sent_evidence_sha256"] == control.case.evidence_hash
            assert body["messages"][0]["content"] == (REVIEW if arm == "focused" else BASE_REVIEW)
            assert payload_hash(body) == stage["generation_payload_sha256"]
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            for p in control.case.passages:
                assert json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"]
                assert p.text not in json.dumps(item) and p.text not in judge_prompt(item)
            if not llama_provider.live:
                check = screen(control, item)
                assert check["passed"]
                if arm == "focused": assert check["source_labels_exact"]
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
        return '{"answer":"610 residents","sources":["S1"]}' if body["messages"][0]["content"] == PROPOSE else json.dumps({'S1':{'quote':c.case.passages[0].text,'relation':'SUPPORT'}})
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await focused_item(controller, binding.name, c.case)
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
            item = await focused_item(controller, "local", controls()[0].case, supplied=Proposal(decision="abstain", claims=[]))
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
        raw = fixture_review("focused", c)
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
            item = await focused_item(controller, "local", c.case, supplied=None if fresh else c.proposal)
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
            item = await focused_item(controller, "local", c.case, supplied=c.proposal)
            assert item["status"] == "failed" and not item["text"]
            assert item["study"]["proposal_protocol"] == "parsed"
            assert item["study"]["proposal_text"] == c.proposal.render("en")
            assert t.count == item["study"]["attempts_used"] == 0 and not item["study"]["stages"]
        finally:
            await controller.shutdown()
