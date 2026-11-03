"""E4 lifecycle tests. Happy provider path is opt-in live with --binding.

Faults and false review assessments use fixtures, not claims about real model
accuracy. The held-out pilot measures that separately.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from chat_harness.domain import AttemptCeilingReached, ConfigError
from chat_harness.evaluation.claim_gate import GateController, _dispatch, gate_binding, gate_item
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, ProtocolError, decide, parse_proposal, parse_review
from chat_harness.evaluation.claim_gate_study import comparison, main
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import EvidenceCase, StudyManifest, StudyRecorder
from chat_harness.evaluation.judge import judge_prompt
from chat_harness.evaluation.questions import Category, Question, Status
from chat_harness.evaluation.records import question_snapshot
from chat_harness.search.passages import Passage
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from support import Served, adapter_for, chunk, fake_llama_server, make_binding, respond, sse, transport
from test_evidence_study import source_fixture

TEXT = "Molybdenum has atomic number 42. Tungsten has atomic number 74."
Q = Question(id="q1", language="en", category=Category.STABLE,
    question="What is the atomic number of molybdenum?", gold=["42"], status=Status.CONFIRMED)
CASE = EvidenceCase(Q, (Passage("https://fixture.invalid/elements", "Elements", TEXT, False,
    "2026-10-27T00:00:00+00:00", None, None),), dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC", "source")
PROPOSAL = {"decision": "answer", "claims": [{"text": "Molybdenum has atomic number 42.", "sources": ["S1"]}]}
REVIEW = {"sufficient": True, "answers_question": True, "consistent_with_all_sources": True,
    "claims": [{"id": "C1", "same_entity": True, "same_event": True, "qualifiers_preserved": True, "supported": True}]}


def reply(body):
    return json.dumps(REVIEW if "Review a proposed answer" in body["messages"][0]["content"] else PROPOSAL)


def controller_for(store, *, responder=reply, execution=None, server=None, detects=False):
    binding = make_binding("local", connection={"base_url": "http://fixture.invalid/v1"},
        model={"detect": True, "model_id": None, "context_limit_tokens": None} if detects else {},
        llama_server={"base_url": "http://fixture.invalid"},
        execution={"max_attempts_per_turn": 2, "evidence_limit_tokens": 4096, **(execution or {})})
    t = transport(server or fake_llama_server(reply=responder))
    return GateController(store, {binding.name: binding}, make=lambda b: adapter_for(b, t)), t


@pytest.mark.parametrize("field", ["sufficient", "answers_question", "consistent_with_all_sources",
    "same_entity", "same_event", "qualifiers_preserved", "supported"])
def test_each_explicit_failed_check_withholds_the_entire_answer(field):
    proposal = parse_proposal(json.dumps(PROPOSAL), ["S1"])
    data = copy.deepcopy(REVIEW)
    (data if field in data else data["claims"][0])[field] = False
    decision = decide(proposal, parse_review(json.dumps(data), proposal), "es")
    assert decision.status == "abstained" and decision.text == ABSTENTION["es"]
    assert "42" not in decision.text
    assert any(field in reason for reason in decision.reasons)


@pytest.mark.parametrize("raw", ["", "not json", json.dumps({**PROPOSAL, "answer": "unreviewed assertion"}),
    '{"decision":"abstain","decision":"answer","claims":[]}',
    json.dumps({"decision": "abstain", "claims": PROPOSAL["claims"]}),
    json.dumps({"decision": "answer", "claims": []}),
    *[json.dumps({"decision": "answer", "claims": [c]}) for c in [
        {"text": " ", "sources": ["S1"]}, {"text": "42 [S9]", "sources": ["S1"]},
        {"text": "42", "sources": ["S9"]}, {"text": "42", "sources": ["S1", "S1"]},
        {"text": "42", "sources": []}]]])
def test_invalid_proposal_never_becomes_an_answer(raw):
    with pytest.raises(ProtocolError):
        parse_proposal(raw, ["S1"])


@pytest.mark.parametrize("change", ["missing", "duplicate", "unknown", "extra", "non_boolean", "missing_check"])
def test_incomplete_or_ambiguous_review_is_failure_not_abstention(change):
    proposal = parse_proposal(json.dumps(PROPOSAL), ["S1"])
    data = copy.deepcopy(REVIEW)
    if change == "missing":
        data["claims"] = []
    elif change == "duplicate":
        data["claims"] *= 2
    elif change == "unknown":
        data["claims"][0]["id"] = "C2"
    elif change == "extra":
        data["rationale"] = "unreviewed explanation"
    elif change == "non_boolean":
        data["sufficient"] = "true"
    else:
        del data["claims"][0]["same_event"]
    with pytest.raises(ProtocolError):
        parse_review(json.dumps(data), proposal)
    with pytest.raises(ProtocolError, match="missing_review"):
        decide(proposal, None, "en")


@pytest.mark.anyio
async def test_live_compatible_provider_path_counts_both_stages_and_renders_only_claims(tmp_path, llama_provider):
    spec = StudyManifest(source_run=Path("unused"), question_set=Path("unused"), question_ids=["q1"])
    binding = gate_binding(llama_provider.adapter.binding, spec)
    if not llama_provider.live:
        binding = make_binding("local", connection={"base_url": "http://fixture.invalid/v1"},
            llama_server={"base_url": "http://fixture.invalid"},
            execution={"max_attempts_per_turn": 2, "evidence_limit_tokens": 4096})
        llama_provider.transport = transport(fake_llama_server(reply=reply))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = GateController(store, {binding.name: binding}, make=lambda b: adapter_for(b, llama_provider.transport))
        case = replace(CASE, question=Q.model_copy(update={"gold": ["GOLD_SECRET"], "notes": "NOTE_SECRET"}))
        stages = []
        pair = await gate_item(controller, binding.name, case, stages.append)
        guarded = pair["guarded"]
        assert guarded["study"]["gate"]["status"] == "released", guarded
        assert guarded["text"] == pair["proposal"]["text"]
        assert "42" in guarded["text"] and "[S1]" in guarded["text"]
        turn = store.get_turn(guarded["study"]["turn_id"])
        assert turn.attempts == turn.budget.max_attempts == 2
        assert not store.get_conversation(turn.conversation_id).memory_enabled
        assert turn.web is None and not controller._claimed
        assert [s["phase"] for s in stages] == ["proposal", "review"]
        assert all(s["input_count"]["exactness"] in {"estimate", "exact"} for s in stages)
        assert len({s["sent_evidence_sha256"] for s in stages}) == 1
        assert len({s["attempt_id"] for s in stages}) == 2
        for body in llama_provider.transport.bodies:
            assert TEXT in body["messages"][-1]["content"]
            assert "GOLD_SECRET" not in json.dumps(body) and "NOTE_SECRET" not in json.dumps(body)
        assert "proposed_claims" in llama_provider.transport.bodies[-1]["messages"][-1]["content"]
        assert TEXT not in json.dumps(stages)
        assert TEXT not in judge_prompt(guarded)  # hosted evaluation remains final-answer-only
        with pytest.raises(AttemptCeilingReached):
            await controller.retry_turn(turn.conversation_id, binding.name)
        await controller.shutdown()
    # Ceiling remains frozen across process restarts and a larger current profile.
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        data = binding.model_dump()
        data["execution"]["max_attempts_per_turn"] = 9
        resumed_binding = type(binding).model_validate(data)
        t = transport(fake_llama_server())
        resumed = GateController(store, {binding.name: resumed_binding}, make=lambda b: adapter_for(b, t))
        with pytest.raises(AttemptCeilingReached):
            await resumed.retry_turn(turn.conversation_id, binding.name)
        assert t.count == 0
        await resumed.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["proposal_abstain", "bad_proposal", "bad_review", "review_eof", "unsupported"])
async def test_stop_conditions_never_retry_or_leak_rejected_text(tmp_path, failure):
    def response(body):
        reviewing = "Review a proposed answer" in body["messages"][0]["content"]
        if not reviewing and failure == "proposal_abstain":
            return '{"decision":"abstain","claims":[]}'
        if (not reviewing and failure == "bad_proposal") or (reviewing and failure == "bad_review"):
            return "malformed output with private source text " + TEXT
        review = copy.deepcopy(REVIEW)
        if failure == "unsupported":
            review["sufficient"] = False
            review["claims"][0]["same_event"] = False
        return json.dumps(review if reviewing else PROPOSAL)
    base_server = fake_llama_server(reply=response)
    async def server(request):
        if failure == "review_eof" and request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content)
            if "Review a proposed answer" in body["messages"][0]["content"]:
                return respond(sse(chunk("private partial " + TEXT)))
        return await base_server(request)
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller, t = controller_for(store, server=server)
        pair = await gate_item(controller, "local", CASE)
        item = pair["guarded"]
        expected_abstain = failure in {"proposal_abstain", "unsupported"}
        assert item["text"] == (ABSTENTION["en"] if expected_abstain else "")
        assert item["study"]["gate"]["status"] == ("abstained" if expected_abstain else "failed")
        assert item["status"] == ("completed" if expected_abstain else "failed")
        assert t.count == (1 if failure in {"proposal_abstain", "bad_proposal"} else 2)
        assert item["study"]["attempts_used"] == t.count
        assert item["usage"] is None and item["reasoning_chars"] is None
        if failure in {"bad_proposal", "bad_review"}:
            assert item["study"]["proposal_protocol" if failure == "bad_proposal" else "review_protocol"] == "invalid_output"
        if failure == "review_eof":
            assert item["study"]["stages"][-1]["raw_output_location"] is None
            assert store.get_turn(item["study"]["turn_id"]).answer_attempt_id == item["study"]["stages"][0]["attempt_id"]
        assert TEXT not in json.dumps(pair)
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_wrong_entity_event_and_uncited_contradiction_are_sent_for_review(tmp_path):
    passages = (replace(CASE.passages[0], text="Orion appointed Ada its curator in 2001."),
                replace(CASE.passages[0], url="https://fixture.invalid/other", text="The Lyra Institute opened in 1997, not 2001."))
    case = replace(CASE, passages=passages, question=Q.model_copy(update={"question": "When did the Lyra Institute open?"}))
    proposal = {"decision": "answer", "claims": [{"text": "The Lyra Institute opened in 2001.", "sources": ["S1"]}]}
    def response(body):
        if "Review a proposed answer" not in body["messages"][0]["content"]:
            return json.dumps(proposal)
        assert all(p.text in body["messages"][-1]["content"] for p in passages)
        review = copy.deepcopy(REVIEW)
        review["consistent_with_all_sources"] = False
        review["claims"][0].update(same_entity=False, same_event=False, supported=False)
        return json.dumps(review)
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller, t = controller_for(store, responder=response)
        pair = await gate_item(controller, "local", case)
        assert "2001" in pair["proposal"]["text"]
        assert "2001" not in pair["guarded"]["text"]
        assert pair["guarded"]["study"]["gate"]["reasons"] == [
            "consistent_with_all_sources", "C1:same_entity", "C1:same_event", "C1:supported"]
        assert t.count == 2
        await controller.shutdown()


@pytest.mark.anyio
async def test_frozen_evidence_must_fit_before_any_dispatch(tmp_path):
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller, t = controller_for(store, execution={"evidence_limit_tokens": 1})
        pair = await gate_item(controller, "local", CASE)
        assert pair["proposal"]["status"] == "refused"
        assert pair["guarded"]["text"] == "" and t.count == 0
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_review_cannot_drop_passages_to_fit_its_larger_prompt(tmp_path):
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller, t = controller_for(store)
        adapter = controller.adapter("local")
        count = adapter.count_input
        async def smaller_review_capacity(messages):
            result = await count(messages)
            if "Review a proposed answer" in messages[0].content and TEXT in messages[-1].content:
                return replace(result, value=50000)  # fixture: the full review cannot fit
            return result
        adapter.count_input = smaller_review_capacity
        pair = await gate_item(controller, "local", CASE)
        assert pair["proposal"]["text"]
        assert pair["guarded"]["text"] == ""
        assert "all frozen passages" in pair["guarded"]["error"]["message"]
        assert t.count == pair["guarded"]["study"]["attempts_used"] == 1
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_review_refuses_an_old_one_attempt_turn_without_extending_it(tmp_path):
    from chat_harness.evaluation.evidence_study import StudyController
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        gate, t = controller_for(store)
        data = gate.binding("local").model_dump()
        data["execution"]["max_attempts_per_turn"] = 1
        old_binding = type(gate.binding("local")).model_validate(data)
        old = StudyController(store, {"local": old_binding}, make=lambda b: adapter_for(b, t))
        old.case = CASE
        cid = store.create_conversation(memory_enabled=False).id
        turn = await old.new_turn(cid, Q.question, "local")
        stream = turn.dispatch()
        async for _ in stream:
            pass
        old.release(turn)
        gate.case = CASE
        await gate._claim(cid, gate.binding("local"))
        try:
            with pytest.raises(ConfigError, match="exactly one recorded attempt"):
                await gate.review_turn(turn, parse_proposal(json.dumps(PROPOSAL), ["S1"]))
            assert t.count == store.get_turn(turn.turn_id).attempts == store.get_turn(turn.turn_id).budget.max_attempts == 1
        finally:
            gate.release(turn)
            await gate.shutdown()
            await old.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("when", ["before", "proposal", "review"])
async def test_runtime_change_stops_and_preserves_partial_records(tmp_path, when):
    served = Served()
    def response(body):
        phase = "review" if "Review a proposed answer" in body["messages"][0]["content"] else "proposal"
        if phase == when:
            served.swap("/models/fixture/B-Q4_K_M.gguf")
        return reply(body)
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller, t = controller_for(store, server=fake_llama_server(served=served, reply=response), detects=True)
        await controller.prepare("local")
        controller.expected_identity = controller.identity("local")
        if when == "before":
            served.swap("/models/fixture/B-Q4_K_M.gguf")
        stages = []
        pair = await gate_item(controller, "local", CASE, stages.append)
        assert not pair["guarded"]["study"]["runtime_consistent"]
        assert pair["guarded"]["text"] == ""
        assert t.count == len(stages) == {"before": 0, "proposal": 1, "review": 2}[when]
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_programmatic_controller_freezes_identity_without_cli_setup(tmp_path):
    served = Served()
    def response(body):
        served.swap("/models/fixture/B-Q4_K_M.gguf")
        return reply(body)
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller, t = controller_for(store, server=fake_llama_server(served=served, reply=response), detects=True)
        # The CLI already initializes expected_identity. Library callers must
        # receive the same same-model guarantee without this extra setup.
        pair = await gate_item(controller, "local", CASE)
        assert not pair["guarded"]["study"]["runtime_consistent"]
        assert pair["guarded"]["text"] == "" and t.count == 1
        assert not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("question,source,wrong_claim,check", [
    ("When did Luma Observatory open?",
     "Luma Observatory opened in 1998. It hired Mira Solis as curator in 2012.",
     "Luma Observatory opened in 2012.", "same_event"),
    ("How many residents did Luma Harbor have in 2020?",
     "Orion Harbor had 420 residents in 2020. Luma Harbor had 610 residents in 2020.",
     "Luma Harbor had 420 residents in 2020.", "same_entity"),
    ("Did Ada receive the Vega Medal in 2007?",
     "Ada declined the Vega Medal in 2007 and did not receive it.",
     "Ada received the Vega Medal in 2007.", "qualifiers_preserved"),
])
async def test_live_compatible_review_rejects_controlled_wrong_claims(
        tmp_path, llama_provider, question, source, wrong_claim, check):
    """Synthetic reviewer compatibility probe, not a self-generated factual pair.

    Deliberately supply a wrong proposal and count the one actual review call.
    There is no fake proposal dispatch or implicit extra budget.
    """
    spec = StudyManifest(source_run=Path("unused"), question_set=Path("unused"), question_ids=["q1"])
    binding = gate_binding(llama_provider.adapter.binding, spec)
    if not llama_provider.live:
        binding = make_binding("local", connection={"base_url": "http://fixture.invalid/v1"},
            llama_server={"base_url": "http://fixture.invalid"},
            execution={"max_attempts_per_turn": 2, "evidence_limit_tokens": 4096})
        def response(body):
            review = copy.deepcopy(REVIEW)
            review["claims"][0][check] = False
            review["claims"][0]["supported"] = False
            return json.dumps(review)
        llama_provider.transport = transport(fake_llama_server(reply=response))
    case = replace(CASE, question=Q.model_copy(update={"question": question}),
                   passages=(replace(CASE.passages[0], text=source),))
    proposal = parse_proposal(json.dumps({"decision": "answer", "claims": [
        {"text": wrong_claim, "sources": ["S1"]}]}), ["S1"])
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = GateController(store, {binding.name: binding}, make=lambda b: adapter_for(b, llama_provider.transport))
        controller.case = case
        cid = store.create_conversation(memory_enabled=False).id
        original = await controller.new_turn(cid, question, binding.name)
        try:
            pack = await controller._stage_pack(binding.name, original.context.policy, proposal)
            review_turn = Turn(controller.adapter(binding.name), pack.messages,
                conversation_id=cid, turn_id=original.turn_id, budget=original.budget,
                recorder=StudyRecorder(store), context=pack, model_identity=controller.identity(binding.name))
            stage, raw = await _dispatch(controller, review_turn, "review")
            assert stage["status"] == "completed" and stage["runtime_consistent"]
            review = parse_review(raw, proposal)
            assert decide(proposal, review, "en").status == "abstained", review
            assert store.get_turn(original.turn_id).attempts == 1
            assert llama_provider.transport.count == 1
            assert store.get_turn(original.turn_id).budget.max_attempts == 2
        finally:
            controller.release(original)
            await controller.shutdown()


def test_cli_does_not_overwrite_existing_results(tmp_path, monkeypatch):
    import chat_harness.evaluation.claim_gate_study as command
    manifest = source_fixture(tmp_path)
    binding = make_binding("local", model={"detect": True, "model_id": None, "context_limit_tokens": None},
        connection={"base_url": "http://127.0.0.1:8080/v1"}, llama_server={"base_url": "http://127.0.0.1:8080"},
        execution={"evidence_limit_tokens": 4096})
    monkeypatch.setattr(command, "load_config", lambda _: SimpleNamespace(binding=lambda _: binding))
    out = tmp_path / "keep"; out.mkdir(); (out / "marker").write_text("unchanged")
    assert main(["run", "--manifest", str(manifest), "--binding", "local", "--out", str(out)]) == 2
    assert (out / "marker").read_text() == "unchanged"


def test_report_uses_all_planned_denominator_and_distinguishes_failure_from_abstention():
    header = {"study_id": "fixture", "question_ids": ["q1", "q2", "q3"], "model_name": "fixture",
              "model_identity": {"build": "fixture"}}
    def item(qid, label, text="42", status="completed"):
        return {"question": {**question_snapshot(Q), "id": qid}, "status": status, "text": text,
            "wall_time_s": 1, "judge": {"status": "judged", "label": label},
            "study": {"runtime_consistent": True, "stages": [], "proposal_sha256": digest("42"),
                      "gate": {"status": "abstained"}, "attempts_used": 2}}
    proposals = [item("q1", "correct"), item("q2", "incorrect")]
    guarded = [item("q1", "abstained", ABSTENTION["en"]), item("q2", "unclear", "", "failed")]
    guarded[1]["judge"] = {"status": "not_judged"}
    runs = {"proposal": (header, proposals), "guarded": (header, guarded)}
    report = comparison(runs)
    assert "Complete pairs: 2/3" in report
    assert "| proposal | 1/3 |" in report and "| guarded | 0/3 |" in report
    assert "generation_failed" in report and "| q3 | missing | missing |" in report
    assert "Correct proposals lost to abstention: 1." in report
    bad = copy.deepcopy(runs)
    bad["guarded"][1][0]["study"]["proposal_sha256"] = "changed"
    with pytest.raises(ConfigError, match="same turn"):
        comparison(bad)
