"""E11 focused, withholding, lifecycle and fixture/live provider compatibility."""

from dataclasses import replace
import json

import pytest

from chat_harness.domain import AttemptCeilingReached, ContextRefused
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Claim, Proposal, ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash
from chat_harness.evaluation.span_adapter import SpanAdapter
from chat_harness.evaluation.detail_protocol import CONFLICT
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.span_controls import controls, screen
from chat_harness.evaluation.span_gate import ARMS, SpanController, span_item
from chat_harness.evaluation.span_protocol import REVIEW, decide, parse_review
from chat_harness.evaluation.relation_protocol import REVIEW as BASE_REVIEW
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for



def controller_for(store, binding, t, arm="spans"):
    return SpanController(store, {binding.name: binding}, review_arm=arm,
                              make=lambda b: SpanAdapter(b, transport=t))


def slot_fixture(question, value, sources):
    target = {"subject":question, "property":"requested fact", "time":"", "value":value}
    return {"target":target, "sources":{sid:None if entry is None else {"span":entry[0], **target,
            "value":value if entry[1] == "SUPPORT" else "fixture alternative", "denies":False}
            for sid,entry in sources.items()}}


def fixture_review(arm, control, *, version="v3"):
    if arm == "baseline": return json.dumps(control.labels)
    from chat_harness.evaluation.span_evidence import catalog
    spans = catalog(control.case.passages)
    result = {}
    for sid, label in control.labels.items():
        field = "title" if control.case.question.id.startswith("e10-title") and sid == "S1" else "text"
        chosen = next(s.id for s in spans if s.source == sid and s.field == field and s.text.strip())
        result[sid] = None if label == "OTHER" else (chosen, label)
    if version == "v2":
        return json.dumps({sid:None if entry is None else {"span":entry[0],"fact":"Synthetic fixture fact.",
            "same_fact":True,"agrees":entry[1] == "SUPPORT"} for sid,entry in result.items()})
    return json.dumps(slot_fixture(control.case.question.question, control.proposal.claims[0].text, result))


@pytest.mark.anyio
@pytest.mark.parametrize("cited", [True, False])
async def test_live_compatible_support_failure_isolation(tmp_path, llama_provider, cited):
    from chat_harness.evaluation.verdict_controls import controls as short_controls
    from chat_harness.evaluation.evidence_protocol import digest
    from chat_harness.evaluation.span_evidence import catalog_hash
    c = short_controls()[0]
    case = replace(c.case, passages=(c.case.passages[0], replace(c.case.passages[0],url="https://fixture.invalid/copy")))
    proposal = Proposal(decision="answer",claims=[Claim(text="610 residents",sources=["S1","S2"] if cited else ["S1"])])
    reply = json.dumps(slot_fixture(case.question.question, "610 residents",
        {"S1":("S1.B1","SUPPORT"),"S2":("S2.B999","SUPPORT")}))
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b:reply))
    with ConversationStore.open(tmp_path/"answers.db",synthetic=True) as store:
        controller = controller_for(store,binding,t)
        try:
            item = await span_item(controller,binding.name,case,supplied=proposal)
            assert item["study"]["gate"]["status"] == "released", item
            assert item["study"]["span_catalog_sha256"] == catalog_hash(case.passages)
            assert item["study"]["attempts_used"] == t.count == 1
            if not llama_provider.live:
                assert item["text"] == "610 residents [S1]"
                assert item["study"]["rejected_support"] == ["S2"]
                assert item["study"]["selected_spans"] == {"S1":"S1.B1"}
        finally:
            await controller.shutdown()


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
            item = await span_item(controller, binding.name, control.case, supplied=control.proposal)
            study = item["study"]
            assert study["review_protocol"] == "parsed" and item["status"] == "completed", item
            assert t.count == study["attempts_used"] == 1 and not controller._claimed
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2
            assert study["supplied_proposal"] and [s["phase"] for s in study["stages"]] == ["review"]
            stage, body = study["stages"][0], t.bodies[0]
            assert stage["input_count"]["exactness"] == "estimate"
            assert stage["sent_evidence_sha256"] == control.case.evidence_hash
            assert body["messages"][0]["content"] == (REVIEW if arm == "spans" else BASE_REVIEW)
            assert payload_hash(body) == stage["generation_payload_sha256"]
            if arm == "spans":
                schema = body["response_format"]["schema"]
                assert schema["required"] == ["target","sources"]
                schema = schema["properties"]["sources"]
                assert schema["required"] == [f"S{n}" for n in range(1,len(control.case.passages)+1)]
                assert schema["additionalProperties"] is False
                for sid, choice in schema["properties"].items():
                    entry = choice["anyOf"][1]
                    assert entry["required"] == ["span","subject","property","time","value","denies"]
                    assert all(value.startswith(sid+".") for value in entry["properties"]["span"]["enum"])
                assert "fixture alternative" not in json.dumps(item)
            else:
                assert "response_format" not in body
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            for p in control.case.passages:
                if arm == "baseline":
                    assert json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"]
                else:
                    from chat_harness.evaluation.span_evidence import catalog
                    assert all(json.dumps(s.text, ensure_ascii=False) in body["messages"][-1]["content"]
                               for s in catalog(control.case.passages) if s.field == "text")
                assert p.text not in json.dumps(item) and p.text not in judge_prompt(item)
            if not llama_provider.live:
                check = screen(control, item)
                assert check["passed"]
                if arm == "spans": assert check["source_labels_exact"]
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
        return '{"answer":"610 residents","sources":["S1"]}' if body["messages"][0]["content"] == PROPOSE else json.dumps(slot_fixture(c.case.question.question,"610 residents",{"S1":("S1.B1","SUPPORT")}))
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await span_item(controller, binding.name, c.case)
            assert item["study"]["gate"]["status"] == "released", item
            assert item["study"]["attempts_used"] == t.count == 2
            assert [s["phase"] for s in item["study"]["stages"]] == ["proposal", "review"]
            assert t.bodies[0]["messages"][0]["content"] == PROPOSE
            assert t.bodies[1]["messages"][0]["content"] == REVIEW
            assert "response_format" not in t.bodies[0] and "response_format" in t.bodies[1]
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
            item = await span_item(controller, "local", controls()[0].case, supplied=Proposal(decision="abstain", claims=[]))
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
        raw = fixture_review("spans", c)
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
            item = await span_item(controller, "local", c.case, supplied=None if fresh else c.proposal)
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
            item = await span_item(controller, "local", c.case, supplied=c.proposal)
            assert item["status"] == "failed" and not item["text"]
            assert item["study"]["proposal_protocol"] == "parsed"
            assert item["study"]["proposal_text"] == c.proposal.render("en")
            assert t.count == item["study"]["attempts_used"] == 0 and not item["study"]["stages"]
        finally:
            await controller.shutdown()
