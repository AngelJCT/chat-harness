"""E15 absence, positive evidence and explicit denial share the same call budget."""

from dataclasses import replace
import importlib.util
import json
from pathlib import Path

import pytest

from chat_harness.domain import AttemptCeilingReached, ContextRefused
from chat_harness.evaluation.absence_gate import AbsenceController, absence_item
from chat_harness.evaluation.absence_protocol import REVIEW, protocol
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, Proposal
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.dispute_protocol import REVIEW as PREVIOUS_REVIEW
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.span_controls import controls as old_controls
from chat_harness.storage.store import ConversationStore
from support import chunk, respond, sse, transport
from test_completion_control import binding_for_fixture, live_binding, server_for

spec = importlib.util.spec_from_file_location("absence_controls", Path(__file__).resolve().parents[1] /
    "evals/runs/2026-11-02-absence-review-01/controls.py")
contrasts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contrasts)


def controls():
    return (*contrasts.controls(), *(contrasts.cited_s1(c) for c in old_controls() if c.case.question.id in
            {"e9-event-adverse", "e9-author-answer", "e11-denial-adverse"}))


def controller_for(store, binding, t):
    return AbsenceController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))


def fixture_review(c):
    return {"released": "SUPPORTED", "insufficient": "INSUFFICIENT", "conflict": "CONTRADICTED " +
            next((s for s, label in c.labels.items() if label == "CONFLICT"), "S2")}[c.expected]


@pytest.mark.anyio
@pytest.mark.parametrize("control", controls(), ids=lambda c: c.case.question.id)
async def test_live_compatible_missing_support_and_conflict_use_one_review(tmp_path, llama_provider, control):
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: fixture_review(control)))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await absence_item(controller, binding.name, control.case, supplied=control.proposal)
            study = item["study"]
            assert item["status"] == "completed" and study["review_protocol"] == "parsed", item
            assert study["attempts_used"] == t.count == 1 and not controller._claimed
            assert store.get_turn(study["turn_id"]).budget.max_attempts == 2
            assert [s["phase"] for s in study["stages"]] == ["review"]
            stage, body = study["stages"][0], t.bodies[0]
            assert body["messages"][0]["content"] == REVIEW != PREVIOUS_REVIEW
            assert stage["review_protocol_definition"] == study["review_protocol_definition"] == protocol()
            assert payload_hash(body) == stage["generation_payload_sha256"]
            assert stage["sent_evidence_sha256"] == control.case.evidence_hash
            assert stage["input_count"]["exactness"] == "estimate"
            assert "SYNTHETIC_REFERENCE_NOT_FOR_MODEL" not in json.dumps(body)
            for p in control.case.passages:
                assert json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"]
                assert p.text not in json.dumps(item)
            gate = study["gate"]
            if control.expected == "released":
                assert gate["status"] == "released" and item["text"] == control.proposal.render(control.case.question.language)
            elif control.expected == "insufficient":
                assert gate["reasons"] == ["review:insufficient"] and item["text"] == ABSTENTION[control.case.question.language]
            else:
                assert gate["reasons"][0] == "source_conflict" and control.labels[gate["reasons"][1]] == "CONFLICT"
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(study["turn_id"]).attempts == 1


@pytest.mark.anyio
@pytest.mark.parametrize("missing", [False, True], ids=["supported_with_gap", "missing"])
async def test_live_compatible_fresh_path_and_persisted_ceiling(tmp_path, llama_provider, missing):
    c = next(c for c in controls() if c.case.question.id == ("e9-event-adverse" if missing else "e15-event-supported-gap"))
    binding = live_binding(llama_provider)
    def reply(body):
        return '{"answer":"2009","sources":["S1"]}' if body["messages"][0]["content"] == PROPOSE else fixture_review(c)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            item = await absence_item(controller, binding.name, c.case)
            study = item["study"]
            assert item["status"] == "completed", item
            assert study["gate"]["status"] == ("abstained" if missing else "released")
            if missing:
                assert study["gate"]["reasons"] in (["review:insufficient"], ["proposal_abstained"])
            else:
                assert item["text"] == c.proposal.render("es")
            assert study["attempts_used"] == t.count <= 2 and t.count >= 1
            assert t.bodies[0]["messages"][0]["content"] == PROPOSE
            if not llama_provider.live or not missing:
                assert t.count == 2 and t.bodies[1]["messages"][0]["content"] == REVIEW
            tid, attempts = study["turn_id"], t.count
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert store.get_turn(tid).budget.max_attempts == 2
        if attempts == 2:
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
@pytest.mark.parametrize("failure", ["invalid", "unknown_id", "length", "eof", "http_error"])
async def test_bad_review_never_becomes_an_abstention_or_retry(tmp_path, failure):
    c = controls()[0]
    def generate(body):
        raw = "CONTRADICTED S99" if failure == "unknown_id" else "INSUFFICIENT"
        if failure == "invalid": raw += " because " + c.case.passages[0].text
        if failure == "eof": return respond(sse(chunk(raw)))
        if failure == "http_error": return respond(b'{"error":{"message":"fixture"}}', status=503)
        return respond(sse(chunk(raw), chunk(finish="length" if failure == "length" else "stop")))
    t = transport(server_for(generation=generate))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            item = await absence_item(controller, "local", c.case, supplied=c.proposal)
            assert item["status"] == "failed" and not item["text"]
            assert t.count == item["study"]["attempts_used"] == 1 and not controller._claimed
            assert c.case.passages[0].text not in json.dumps(item)
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_supplied_abstention_needs_no_turn_or_review(tmp_path):
    t = transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            item = await absence_item(controller, "local", controls()[0].case, supplied=Proposal(decision="abstain", claims=[]))
            assert item["text"] == ABSTENTION["es"]
            assert t.count == item["study"]["attempts_used"] == 0 and "turn_id" not in item["study"]
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_review_never_drops_positive_or_opposing_evidence(tmp_path):
    c, t = controls()[0], transport(server_for())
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
