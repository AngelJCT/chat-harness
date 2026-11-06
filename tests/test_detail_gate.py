"""E7 lifecycle/provenance regressions; opt-in live paths use --binding."""

from contextlib import closing
from dataclasses import replace
import json
import sqlite3

import pytest

from chat_harness.domain import AttemptCeilingReached
from chat_harness.evaluation.claim_gate import GateController
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, PROPOSE, Proposal, ProtocolError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.detail_controls import controls
from chat_harness.evaluation.detail_gate import DetailController, detail_item, review_case
from chat_harness.evaluation.detail_protocol import CONFLICT, REVIEW, decide, parse_audit, protocol, verdict
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.verdict_protocol import Verdict
from chat_harness.storage.store import ConversationStore
from support import Served, chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for


def controller_for(store, binding, t):
    return DetailController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))


def fixture_audit(control):
    """Synthetic model response exercises plumbing, not semantic accuracy."""
    case, proposal = control.case, control.proposal
    sources = [{"id": f"S{n}", "conflicts": []} for n, _ in enumerate(case.passages, 1)]
    claims = [{"id": f"C{n}", "unsupported_details": [],
               "support": [{"source": "S1", "quote": case.passages[0].text}]}
              for n, _ in enumerate(proposal.claims, 1)]
    if control.expected is Verdict.CONTRADICTED:
        position = 8 if "-s8-" in case.question.id else (2 if len(case.passages) > 1 else 1)
        sources[position - 1]["conflicts"] = [{"claim": "C1", "quote": case.passages[position - 1].text}]
    elif control.expected is Verdict.INSUFFICIENT:
        claims[0]["unsupported_details"] = [proposal.claims[0].text]
        claims[0]["support"] = []
    return {"sources": sources, "claims": claims, "answer_coverage": "COMPLETE"}


@pytest.mark.parametrize("mutation", ["source_missing", "source_duplicate", "source_unknown", "claim_missing",
    "claim_duplicate", "claim_unknown", "conflict_unknown", "conflict_duplicate", "conflict_quote",
    "support_uncited", "support_unknown", "support_quote", "support_blank", "support_duplicate", "invented_detail",
    "empty_detail", "extra", "coverage_type", "duplicate_json", "trailing"])
def test_invalid_or_unbound_audit_cannot_release(mutation):
    control = controls()[-1]
    body = fixture_audit(control)
    if mutation == "source_missing": body["sources"].pop()
    elif mutation == "source_duplicate": body["sources"].append(body["sources"][0])
    elif mutation == "source_unknown": body["sources"][0]["id"] = "S99"
    elif mutation == "claim_missing": body["claims"] = []
    elif mutation == "claim_duplicate": body["claims"] *= 2
    elif mutation == "claim_unknown": body["claims"][0]["id"] = "C99"
    elif mutation == "conflict_unknown": body["sources"][-1]["conflicts"][0]["claim"] = "C99"
    elif mutation == "conflict_duplicate": body["sources"][-1]["conflicts"] *= 2
    elif mutation == "conflict_quote": body["sources"][-1]["conflicts"][0]["quote"] = "invented counterevidence"
    elif mutation in {"support_uncited", "support_unknown"}: body["claims"][0]["support"][0]["source"] = "S2" if mutation == "support_uncited" else "S99"
    elif mutation == "support_quote": body["claims"][0]["support"][0]["quote"] = "invented support"
    elif mutation == "support_blank": body["claims"][0]["support"][0]["quote"] = " "
    elif mutation == "support_duplicate": body["claims"][0]["support"] *= 2
    elif mutation in {"invented_detail", "empty_detail"}: body["claims"][0]["unsupported_details"] = ["invented" if mutation == "invented_detail" else ""]
    elif mutation == "extra": body["approval"] = True
    elif mutation == "coverage_type": body["answer_coverage"] = True
    raw = json.dumps(body)
    if mutation == "duplicate_json": raw = raw[:-1] + ', "answer_coverage":"COMPLETE"}'
    if mutation == "trailing": raw += " approved"
    with pytest.raises(ProtocolError):
        decide(control.proposal, parse_audit(raw, control.proposal, control.case.passages), control.case.passages, "es")


def test_whole_claim_missing_extra_detail_and_conflict_precedence():
    control = controls()[-1]
    body = fixture_audit(control)
    body["claims"][0]["unsupported_details"] = [control.proposal.claims[0].text]
    audit = parse_audit(json.dumps(body), control.proposal, control.case.passages)
    assert verdict(audit) is Verdict.CONTRADICTED
    assert decide(control.proposal, audit, control.case.passages, "es").text == CONFLICT["es"]
    body["sources"][-1]["conflicts"] = []
    audit = parse_audit(json.dumps(body), control.proposal, control.case.passages)
    assert verdict(audit) is Verdict.INSUFFICIENT
    assert decide(control.proposal, audit, control.case.passages, "es").text == ABSTENTION["es"]
    # No independent semantic assertion is made merely because this quote exists.
    body["claims"][0]["unsupported_details"] = []
    body["claims"][0]["support"] = []
    assert verdict(parse_audit(json.dumps(body), control.proposal, control.case.passages)) is Verdict.INSUFFICIENT
    body = fixture_audit(controls()[0])
    body["answer_coverage"] = "INCOMPLETE"
    assert verdict(parse_audit(json.dumps(body), controls()[0].proposal, controls()[0].case.passages)) is Verdict.INSUFFICIENT


@pytest.mark.anyio
@pytest.mark.parametrize("control", controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_review_coverage_counting_and_persistence(tmp_path, llama_provider, control):
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: json.dumps(fixture_audit(control))))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            row = await review_case(controller, binding.name, control.case, control.proposal)
            assert row["review_protocol"] == "parsed" and row["verdict"] == control.expected.value, row
            assert row["attempts_used"] == t.count == 1
            assert store.get_turn(row["turn_id"]).budget.max_attempts == 2 and not controller._claimed
            assert row["stage"]["input_count"]["exactness"] == "estimate"
            assert row["stage"]["review_protocol_definition"] == protocol()
            assert payload_hash(t.bodies[0]) == row["stage"]["generation_payload_sha256"]
            assert t.bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}
            for p in control.case.passages:
                assert json.dumps(p.text, ensure_ascii=False) in t.bodies[0]["messages"][-1]["content"]
                assert p.text not in json.dumps({k: v for k, v in row.items() if k != "text"})
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(t.bodies[0])
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(row["turn_id"]).attempts == 1
    with closing(sqlite3.connect(path)) as db:
        raw = db.execute("SELECT content FROM messages WHERE attempt_id=? AND role='assistant'",
                         (row["stage"]["attempt_id"],)).fetchone()[0]
        assert verdict(parse_audit(raw, control.proposal, control.case.passages)).value == row["verdict"]


@pytest.mark.anyio
async def test_live_compatible_two_stage_release_and_frozen_ceiling(tmp_path, llama_provider):
    control = controls()[0]
    binding = live_binding(llama_provider)
    def reply(body):
        return json.dumps(fixture_audit(control)) if body["messages"][0]["content"] == REVIEW else control.proposal.model_dump_json()
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            pair = await detail_item(controller, binding.name, control.case)
            item = pair["guarded"]
            assert item["study"]["gate"]["status"] == "released", item
            assert item["text"] == pair["proposal"]["text"] and item["text"]
            assert t.count == item["study"]["attempts_used"] == 2
            assert t.bodies[0]["messages"][0]["content"] == PROPOSE
            assert t.bodies[1]["messages"][0]["content"] == REVIEW
            assert control.case.passages[0].text not in judge_prompt(item)
            assert len({s["sent_evidence_sha256"] for s in item["study"]["stages"]}) == 1
            controller.case = control.case
            pack = await GateController._stage_pack(controller, binding.name, controller.adapter(binding.name).binding.context_policy())
            assert t.bodies[0]["messages"] == [{"role": str(m.role), "content": m.content} for m in pack.messages]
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
@pytest.mark.parametrize("failure", ["bad_proposal", "bad_review", "missing_source", "missing_detail", "conflict",
    "eof", "length", "proposal_length", "http_error", "runtime_change", "abstained"])
async def test_fail_closed_without_retry_or_raw_output_leak(tmp_path, failure):
    control, served = controls()[0], Served()
    def generation(body):
        reviewing = body["messages"][0]["content"] == REVIEW
        audit = fixture_audit(control)
        if failure == "missing_source": audit["sources"] = []
        if failure == "missing_detail": audit["claims"][0]["unsupported_details"] = [control.proposal.claims[0].text]
        if failure == "conflict": audit["sources"][0]["conflicts"] = [{"claim": "C1", "quote": control.case.passages[0].text}]
        raw = json.dumps(audit) if reviewing else control.proposal.model_dump_json()
        if failure == "bad_review" and reviewing or failure == "bad_proposal" and not reviewing:
            raw = "private source-bearing junk " + control.case.passages[0].text
        if reviewing and failure == "http_error": return respond(b'{"error":{"message":"fixture"}}', status=503)
        if reviewing and failure == "eof": return respond(sse(chunk(raw)))
        if not reviewing and failure == "runtime_change": served.swap("/models/fixture/changed.gguf")
        if not reviewing and failure == "abstained": raw = '{"decision":"abstain","claims":[]}'
        length = failure == "length" and reviewing or failure == "proposal_length" and not reviewing
        return respond(sse(chunk(raw), chunk(finish="length" if length else "stop"), "[DONE]"))
    t = transport(server_for(served=served, generation=generation))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            pair = await detail_item(controller, "local", control.case)
            item = pair["guarded"]
            expected = CONFLICT["en"] if failure == "conflict" else ABSTENTION["en"] if failure in {"missing_detail", "abstained"} else ""
            assert item["text"] == expected
            assert item["study"]["gate"]["status"] == ("abstained" if expected else "failed")
            assert t.count == item["study"]["attempts_used"] == (1 if failure in {
                "bad_proposal", "proposal_length", "runtime_change", "abstained"} else 2)
            assert control.case.passages[0].text not in json.dumps(pair) and not controller._claimed
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_review_refuses_truncated_bundle_and_skips_supplied_abstention(tmp_path):
    control = controls()[-1]
    t = transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        count = controller.adapter("local").count_input
        async def limited(messages):
            result = await count(messages)
            if messages[0].content == REVIEW and json.dumps(control.case.passages[-1].text, ensure_ascii=False) in messages[-1].content:
                return replace(result, value=50000)  # Synthetic overflow, not a measurement.
            return result
        controller.adapter("local").count_input = limited
        try:
            row = await review_case(controller, "local", control.case, control.proposal)
            assert row["status"] == "failed" and "all frozen passages" in row["error"]
            assert row["attempts_used"] == t.count == 0 and not controller._claimed
            row = await review_case(controller, "local", control.case, Proposal(decision="abstain", claims=[]))
            assert row["status"] == "abstained" and row["attempts_used"] == 0 and row["stage"] is None
        finally:
            await controller.shutdown()
