"""E8 one-variable proposal comparison under the unchanged E6 reviewer."""

import time

from chat_harness.context import pack_context
from chat_harness.domain import ConfigError, ContextRefused, HarnessError
from chat_harness.evaluation.claim_gate import GateWebTurn, _dispatch
from chat_harness.evaluation import claim_gate_protocol as legacy, minimal_protocol as minimal
from chat_harness.evaluation.completion_adapter import policy
from chat_harness.evaluation.completion_canaries import annotate_stage
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged
from chat_harness.evaluation.records import question_snapshot, refused_fields
from chat_harness.evaluation.verdict_gate import VerdictController
from chat_harness.evaluation import verdict_protocol as review
from chat_harness.search.passages import Source
from chat_harness.search.routing import Route, WebMode

ARMS = ("baseline", "minimal")


def proposal_protocol(arm):
    if arm not in ARMS:
        raise ConfigError("unknown E8 proposal arm")
    return minimal.protocol() if arm == "minimal" else {
        "name": "e4_claim_proposal_v1", "instruction_sha256": digest(legacy.PROPOSE)}


def parse(arm, raw, sources):
    proposal_protocol(arm)  # Refuse an unknown arm, including in offline auditing.
    return (minimal.parse_minimal if arm == "minimal" else legacy.parse_proposal)(raw, sources)


class MinimalController(VerdictController):
    def __init__(self, *args, arm, **kwargs):
        proposal_protocol(arm)
        self.arm = arm
        super().__init__(*args, **kwargs)

    async def _stage_pack(self, name, policy, proposal=None):
        if self.arm == "baseline" or proposal is not None:
            return await super()._stage_pack(name, policy, proposal)
        assert self.case is not None
        case = self.case
        web = GateWebTurn(Route(WebMode.ON, True, "replaying stored evidence; no new search"),
            case.as_of, case.timezone, candidates=case.passages,
            sources=tuple(Source(p.url, (p,)) for p in case.passages), restored=True)
        pack = await pack_context(self.adapter(name).count_input, policy,
            system=minimal.PROPOSE, history=(), current=case.question.question, web=web)
        if pack.evidence != case.passages:
            raise ContextRefused("all frozen passages must fit the minimal proposal; refusing changed evidence")
        return pack


async def minimal_item(controller, binding, case, on_stage=None):
    """Both arms share lifecycle, complete evidence and the same E6 decision rule."""
    controller.case = case
    cid = controller.store.create_conversation(memory_enabled=False, web_mode="on").id
    started = time.monotonic()
    arm = controller.arm
    study = {"arm": arm, "conversation_id": cid, "source_turn_id": case.source_turn_id,
        "source_evidence_sha256": case.evidence_hash, "new_search": False, "runtime_consistent": True,
        "stages": [], "semantic_support": "model_assessed_not_verified", "proposal_protocol": "not_reached",
        "review_protocol": "not_reached", "inference_policy": policy(),
        "proposal_protocol_definition": proposal_protocol(arm), "review_protocol_definition": review.protocol()}
    turn = proposal = None
    proposal_text = final_text = ""
    base = refused_fields(ConfigError("proposal not dispatched"))
    gate = {"status": "failed", "reasons": []}

    def keep(stage):
        stage = {**annotate_stage(controller.adapter(binding), stage),
                 "proposal_protocol_definition": proposal_protocol(arm), "review_protocol_definition": review.protocol()}
        study["stages"].append(stage)
        study["runtime_consistent"] &= stage["runtime_consistent"]
        if on_stage:
            on_stage({"record": "stage", "arm": arm, "question_id": case.question.id, **stage})

    try:
        turn = await controller.new_turn(cid, case.question.question, binding)
        study["turn_id"] = turn.turn_id
        stage, raw = await _dispatch(controller, turn, "proposal")
        keep(stage)
        base = {k: stage[k] for k in refused_fields(Exception()) if k != "text"}
        if not study["runtime_consistent"]:
            raise RuntimeChanged("runtime changed during proposal")
        if stage["status"] != "completed" or stage["finish_reason"] != "stop":
            raise legacy.ProtocolError("proposal_not_finished_normally")
        study["proposal_protocol"] = "invalid_output"
        proposal = parse(arm, raw, [f"S{n}" for n in range(1, len(case.passages) + 1)])
        proposal_text = proposal.render(case.question.language)
        study.update(proposal_protocol="parsed", proposal_decision=proposal.decision)
        verdict = None
        if proposal.decision == "answer":
            reviewing = await controller.review_turn(turn, proposal)
            stage, raw = await _dispatch(controller, reviewing, "review")
            keep(stage)
            if not study["runtime_consistent"]:
                raise RuntimeChanged("runtime changed during review")
            if stage["status"] != "completed" or stage["finish_reason"] != "stop":
                raise legacy.ProtocolError("review_not_finished_normally")
            study["review_protocol"] = "invalid_output"
            verdict = review.parse_verdict(raw)
            study.update(review_protocol="parsed", review_verdict=verdict.value)
        else:
            study["review_protocol"] = "not_needed"
        decision = review.decide(proposal, verdict, case.question.language)
        gate = {"status": decision.status, "reasons": list(decision.reasons)}
        final_text = decision.text
    except (HarnessError, legacy.ProtocolError) as exc:
        gate = {"status": "failed", "reasons": [str(exc)]}
        if isinstance(exc, RuntimeChanged):
            study["runtime_consistent"] = False
        if not study["stages"]:
            base = refused_fields(exc)
    finally:
        if turn is not None:
            controller.release(turn)
    study.update(attempts_used=controller.store.get_turn(turn.turn_id).attempts if turn else 0,
                 gate=gate, proposal_sha256=digest(proposal_text), proposal_text=proposal_text)
    # Raw JSON and model-internal commentary stay in the private ledger. Only
    # a parsed, mechanically rendered proposal and the actual gate result export.
    return {"record": "item", "question": question_snapshot(case.question), **base,
        "status": "completed" if final_text else "failed", "text": final_text,
        "error": None if final_text else {"kind": "gate_failed", "message": "; ".join(gate["reasons"]), "http_status": None},
        "wall_time_s": round(time.monotonic() - started, 3), "usage": None, "attempt_id": None,
        "finish_reason": None, "reported_model": None, "reasoning_chars": None, "warnings": [],
        "interrupted": any(s["interrupted"] for s in study["stages"]), "study": study}
