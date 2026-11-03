"""E11 fresh minimal proposal or supplied-proposal review, with counted dispatches."""

import time

from chat_harness.context import pack_context
from chat_harness.domain import ConfigError, ContextRefused, HarnessError
from chat_harness.evaluation.claim_gate import GateWebTurn, _dispatch
from chat_harness.evaluation.claim_gate_protocol import ProtocolError
from chat_harness.evaluation.completion_adapter import policy
from chat_harness.evaluation.completion_canaries import annotate_stage
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, StudyRecorder
from chat_harness.evaluation.minimal_gate import MinimalController
from chat_harness.evaluation.minimal_protocol import parse_minimal, protocol as proposal_protocol
from chat_harness.evaluation.records import question_snapshot, refused_fields
from chat_harness.evaluation import span_protocol as candidate, relation_protocol as baseline
from chat_harness.evaluation.span_evidence import SpanWebTurn, catalog_hash
from chat_harness.search.passages import Source
from chat_harness.search.routing import Route, WebMode
from chat_harness.turn import Turn

ARMS = ("baseline", "spans")


def review_protocol(arm):
    if arm not in ARMS:
        raise ConfigError("unknown source-review arm")
    return candidate.protocol() if arm == "spans" else baseline.protocol()


def parse_review(arm, raw, passages, *, question=None, proposal=None):
    review_protocol(arm)
    return (candidate.parse_review(raw, passages, question=question, proposal=proposal) if arm == "spans" else
            baseline.parse_relations(raw, [f"S{n}" for n in range(1, len(passages)+1)]))


def decide(arm, proposal, review, passages, language, *, question=None):
    review_protocol(arm)
    sources = [f"S{n}" for n in range(1, len(passages)+1)]
    baseline.validate_proposal(proposal, sources)
    return (candidate.decide(proposal, review, passages, language, question=question) if arm == "spans"
            else baseline.decide(proposal, review, sources, language))


class SpanController(MinimalController):
    def __init__(self, *args, review_arm, **kwargs):
        review_protocol(review_arm)
        self.review_arm = review_arm
        super().__init__(*args, arm="minimal", **kwargs)

    async def _stage_pack(self, name, policy, proposal=None):
        if proposal is None:
            return await super()._stage_pack(name, policy, proposal)
        assert self.case is not None
        case = self.case
        web = (SpanWebTurn if self.review_arm == "spans" else GateWebTurn)(Route(WebMode.ON, True, "replaying frozen evidence; no new search"),
            case.as_of, case.timezone, candidates=case.passages,
            sources=tuple(Source(p.url, (p,)) for p in case.passages), restored=True)
        pack = await pack_context(self.adapter(name).count_input, policy, system=candidate.REVIEW if self.review_arm == "spans" else baseline.REVIEW,
            history=(), current=proposal.for_review(case.question.question), web=web)
        if pack.evidence != case.passages:
            raise ContextRefused("all frozen passages must fit source review; refusing changed evidence")
        return pack


async def span_item(controller, binding, case, *, supplied=None, on_stage=None):
    """Supplied proposals cost zero new calls; fresh proposals use the same two-stage ledger."""
    controller.case = case
    arm, sources = controller.review_arm, [f"S{n}" for n in range(1, len(case.passages) + 1)]
    started = time.monotonic()
    study = {"arm": arm, "source_turn_id": case.source_turn_id, "source_evidence_sha256": case.evidence_hash,
        "new_search": False, "runtime_consistent": True, "stages": [], "semantic_support": "model_assessed_not_verified",
        "supplied_proposal": supplied is not None, "proposal_protocol": "not_reached", "review_protocol": "not_reached",
        "inference_policy": policy(), "proposal_protocol_definition": proposal_protocol(),
        "review_protocol_definition": review_protocol(arm)}
    if arm == "spans":
        study["span_catalog_sha256"] = catalog_hash(case.passages)
    original = proposal = None
    proposal_text = final_text = ""
    gate = {"status": "failed", "reasons": []}

    def remember_proposal(value):
        study.update(proposal_protocol="parsed", proposal_decision=value.decision,
                     proposal_object_sha256=digest(value.model_dump_json()))
        return value.render(case.question.language)

    def keep(stage):
        stage = {**annotate_stage(controller.adapter(binding), stage),
            "proposal_protocol_definition": proposal_protocol(), "review_protocol_definition": review_protocol(arm)}
        study["stages"].append(stage)
        study["runtime_consistent"] &= stage["runtime_consistent"]
        if on_stage:
            on_stage({"record": "stage", "arm": arm, "question_id": case.question.id, **stage})
        if not study["runtime_consistent"]:
            raise RuntimeChanged("runtime changed during source-review item")
        if stage["status"] != "completed" or stage["finish_reason"] != "stop":
            raise ProtocolError(f"{stage['phase']}_not_finished_normally")

    try:
        if supplied is not None:
            proposal = baseline.validate_proposal(supplied, sources)
            proposal_text = remember_proposal(proposal)
        if proposal is None or proposal.decision == "answer":
            cid = controller.store.create_conversation(memory_enabled=False, web_mode="on").id
            study["conversation_id"] = cid
            original = await controller.new_turn(cid, case.question.question, binding)
            study["turn_id"] = original.turn_id
        if proposal is None:
            stage, raw = await _dispatch(controller, original, "proposal")
            keep(stage)
            study["proposal_protocol"] = "invalid_output"
            proposal = parse_minimal(raw, sources)
        proposal_text = remember_proposal(proposal)
        review = None
        if proposal.decision == "answer":
            if supplied is None:
                turn = await controller.review_turn(original, proposal)
            else:
                pack = await controller._stage_pack(binding, original.context.policy, proposal)
                turn = Turn(controller.adapter(binding), pack.messages, conversation_id=original.conversation_id,
                    turn_id=original.turn_id, budget=original.budget, recorder=StudyRecorder(controller.store),
                    context=pack, model_identity=controller.identity(binding))
            stage, raw = await _dispatch(controller, turn, "review")
            keep(stage)
            study["review_protocol"] = "invalid_output"
            review = parse_review(arm, raw, case.passages, question=case.question.question, proposal=proposal)
            study["review_protocol"] = "parsed"
            study["review_result"] = candidate.resolve(review, case.passages).labels if arm == "spans" else review.model_dump()
            if arm == "spans":
                resolved = candidate.resolve(review, case.passages)
                study["rejected_support"] = list(resolved.rejected_support)
                study["selected_spans"] = resolved.selected
        else:
            study["review_protocol"] = "not_needed"
        decision = decide(arm, proposal, review, case.passages, case.question.language, question=case.question.question)
        gate = {"status": decision.status, "reasons": list(decision.reasons)}
        final_text = decision.text
    except (HarnessError, ProtocolError) as exc:
        gate = {"status": "failed", "reasons": [str(exc)]}
        if isinstance(exc, RuntimeChanged):
            study["runtime_consistent"] = False
    finally:
        if original is not None:
            controller.release(original)
    study.update(attempts_used=controller.store.get_turn(original.turn_id).attempts if original else 0,
        proposal_text=proposal_text, proposal_sha256=digest(proposal_text), gate=gate)
    return {"record": "item", "question": question_snapshot(case.question), **refused_fields(ConfigError("review failed")),
        "status": "completed" if final_text else "failed", "text": final_text,
        "error": None if final_text else {"kind": "gate_failed", "message": "; ".join(gate["reasons"]), "http_status": None},
        "wall_time_s": round(time.monotonic() - started, 3), "usage": None, "attempt_id": None,
        "finish_reason": None, "reported_model": None, "reasoning_chars": None, "warnings": [],
        "interrupted": any(s["interrupted"] for s in study["stages"]), "study": study}
