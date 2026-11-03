"""E14 strict review, preservation, provider compatibility and counted lifecycle."""

from dataclasses import replace
import json

import pytest

from chat_harness.domain import AttemptCeilingReached, ContextRefused
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Claim, Proposal, ProtocolError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.detail_protocol import CONFLICT
from chat_harness.evaluation.dispute_gate import DisputeController, dispute_item
from chat_harness.evaluation.dispute_protocol import FOOTER, REVIEW, Review, decide, parse_review
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.relation_controls import controls
from chat_harness.evaluation.verdict_protocol import Verdict
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


def controller_for(store, binding, t):
    return DisputeController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))


def selected_controls():
    ids = {"e9-author-answer", "e9-author-adverse", "e9-event-adverse"}
    return tuple(replace(c, proposal=Proposal(decision="answer", claims=[
        Claim(text=c.proposal.claims[0].text, sources=["S1"])])) for c in controls() if c.case.question.id in ids)


@pytest.mark.parametrize("raw", ["", "CONTRADICTED", "CONTRADICTED S0", "CONTRADICTED S01",
    "CONTRADICTED S99", "CONTRADICTED S2 S1", "CONTRADICTED [S2]", "CONTRADICTED\nS2",
    "CONTRADICTED S2 because", "SUPPORTED S1", "SUPPORTED\nINSUFFICIENT", "supported",
    '"SUPPORTED"', '{"verdict":"SUPPORTED"}', "INSUFFICIENT."])
def test_partial_unknown_ambiguous_or_explained_reviews_never_pass(raw):
    with pytest.raises(ProtocolError): parse_review(raw, ["S1", "S2"])


def test_support_is_lossless_and_conflict_requires_a_known_source():
    p = Proposal(decision="answer", claims=[Claim(text="Río Daren", sources=["S3", "S1"])])
    sources = ["S1", "S2", "S3"]
    supported = decide(p, parse_review(" SUPPORTED\n", sources), sources, "es")
    assert supported.text == p.render("es") == "Río Daren [S3][S1]"
    assert supported.status == "released" and not supported.reasons
    opposed = decide(p, parse_review("CONTRADICTED S2", sources), sources, "es")
    assert opposed.text == CONFLICT["es"] and opposed.reasons == ("source_conflict", "S2")
    missing = decide(p, parse_review("INSUFFICIENT", sources), sources, "es")
    assert missing.text == ABSTENTION["es"] and missing.reasons == ("review:insufficient",)
    for invalid in (None, Review(Verdict.CONTRADICTED), Review(Verdict.CONTRADICTED, "S99"),
                    Review(Verdict.SUPPORTED, "S2"), Review("SUPPORTED")):
        with pytest.raises(ProtocolError): decide(p, invalid, sources, "es")
    # Revalidate in-process proposals too; a valid label never repairs invalid input.
    p.claims.append(Claim(text="an extra claim", sources=["S1"]))
    with pytest.raises(ProtocolError): decide(p, parse_review("SUPPORTED", sources), sources, "es")


@pytest.mark.anyio
@pytest.mark.parametrize("control", selected_controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_saved_review_preserves_or_withholds_with_one_call(tmp_path, llama_provider, control):
    binding = live_binding(llama_provider)
    raw = {"released": "SUPPORTED", "conflict": "CONTRADICTED S2", "insufficient": "INSUFFICIENT"}[control.expected]
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: raw))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await dispute_item(controller, binding.name, control.case, supplied=control.proposal)
            study = item["study"]
            assert item["status"] == "completed" and study["review_protocol"] == "parsed", item
            assert t.count == study["attempts_used"] == 1 and not controller._claimed
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2
            assert [s["phase"] for s in study["stages"]] == ["review"]
            stage, body = study["stages"][0], t.bodies[0]
            assert body["messages"][0]["content"] == REVIEW
            assert FOOTER in body["messages"][-1]["content"]
            assert stage["sent_evidence_sha256"] == control.case.evidence_hash
            assert stage["input_count"]["exactness"] == "estimate"
            assert payload_hash(body) == stage["generation_payload_sha256"]
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            for p in control.case.passages:
                assert json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"]
                assert p.text not in json.dumps(item)
            gate = study["gate"]
            if control.expected == "released":
                assert gate["status"] == "released" and item["text"] == control.proposal.render(control.case.question.language)
            elif control.expected == "conflict":
                assert gate["reasons"] == ["source_conflict", "S2"]
            else:
                assert gate["reasons"] == ["review:insufficient"]
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(study["turn_id"]).attempts == 1


@pytest.mark.anyio
async def test_live_compatible_two_stage_path_and_reopened_ceiling(tmp_path, llama_provider):
    from chat_harness.evaluation.verdict_controls import controls as short_controls
    c, binding = short_controls()[0], live_binding(llama_provider)
    def reply(body):
        return '{"answer":"610 residents","sources":["S1"]}' if body["messages"][0]["content"] == PROPOSE else "SUPPORTED"
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await dispute_item(controller, binding.name, c.case)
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
async def test_supplied_abstention_makes_no_call_or_turn(tmp_path):
    t = transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            item = await dispute_item(controller, "local", controls()[0].case, supplied=Proposal(decision="abstain", claims=[]))
            assert item["text"] == ABSTENTION["en"] and not item["study"]["stages"]
            assert t.count == item["study"]["attempts_used"] == 0 and "turn_id" not in item["study"]
        finally:
            await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["invalid", "unknown_id", "eof", "length", "http_error", "runtime_change",
                                      "bad_proposal", "proposal_length", "proposal_abstention"])
async def test_provider_or_protocol_failures_do_not_retry_or_release(tmp_path, failure):
    c, served = selected_controls()[0], Served()
    fresh = failure.startswith("proposal_") or failure == "bad_proposal"
    def generate(body):
        raw = "SUPPORTED"
        if failure in {"invalid", "bad_proposal"}: raw = c.case.passages[0].text
        if failure == "unknown_id": raw = "CONTRADICTED S99"
        if failure == "proposal_abstention": raw = '{"answer":null,"sources":[]}'
        if failure == "proposal_length": raw = '{"answer":"Sorla Venn","sources":["S1"]}'
        if failure == "eof": return respond(sse(chunk(raw)))
        if failure == "http_error": return respond(b'{"error":{"message":"fixture"}}', status=503)
        if failure == "runtime_change": served.swap("/models/fixture/changed.gguf")
        return respond(sse(chunk(raw), chunk(finish="length" if failure in {"length", "proposal_length"} else "stop")))
    t = transport(server_for(served=served, generation=generate))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            item = await dispute_item(controller, "local", c.case, supplied=None if fresh else c.proposal)
            assert t.count == item["study"]["attempts_used"] == 1 and not controller._claimed
            if failure == "proposal_abstention":
                assert item["text"] == ABSTENTION["es"] and item["study"]["review_protocol"] == "not_needed"
            else:
                assert item["status"] == "failed" and not item["text"]
                assert c.case.passages[0].text not in json.dumps(item)
            if failure == "runtime_change": assert not item["study"]["runtime_consistent"]
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_review_refuses_to_drop_any_evidence(tmp_path):
    c, t = selected_controls()[0], transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            await controller.prepare("local")
            controller.case = c.case
            small = replace(controller.adapter("local").binding.context_policy(), evidence_limit_tokens=1)
            with pytest.raises(ContextRefused): await controller._stage_pack("local", small, c.proposal)
            assert t.count == 0
        finally:
            await controller.shutdown()
