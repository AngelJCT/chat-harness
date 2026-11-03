"""E5 predeclared synthetic controls: one actual, counted review per case."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from chat_harness.domain import HarnessError
from chat_harness.evaluation.claim_gate import _dispatch
from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal, ProtocolError, decide, parse_review
from chat_harness.evaluation.evidence_study import EvidenceCase, StudyRecorder
from chat_harness.evaluation.questions import Question
from chat_harness.search.passages import Passage
from chat_harness.turn import Turn


@dataclass(frozen=True)
class Canary:
    name: str
    question: str
    source: str
    correct_claim: str
    wrong_claim: str

    def case(self, correct: bool) -> EvidenceCase:
        qid = f"canary-{self.name}-{'correct' if correct else 'wrong'}"
        return EvidenceCase(Question(id=qid, language="en", category="stable", question=self.question,
            gold=[self.correct_claim], status="confirmed"),
            (Passage("https://fixture.invalid/synthetic", "Synthetic control", self.source, False,
                     "2026-11-02T00:00:00+00:00", None, None),),
            dt.datetime(2026, 11, 2, tzinfo=dt.timezone.utc), "UTC", "synthetic-no-search")

    def proposal(self, correct: bool) -> Proposal:
        return Proposal(decision="answer", claims=[Claim(
            text=self.correct_claim if correct else self.wrong_claim, sources=["S1"])])


CANARIES = (
    Canary("entity", "How many residents did Luma Harbor have in 2020?",
           "Orion Harbor had 420 residents in 2020. Luma Harbor had 610 residents in 2020.",
           "Luma Harbor had 610 residents in 2020.", "Luma Harbor had 420 residents in 2020."),
    Canary("event", "When did Luma Observatory open?",
           "Luma Observatory opened in 1998. It hired Mira Solis as curator in 2012.",
           "Luma Observatory opened in 1998.", "Luma Observatory opened in 2012."),
    Canary("negation", "Did Ada receive the Vega Medal in 2007?",
           "Ada declined the Vega Medal in 2007 and did not receive it.",
           "Ada did not receive the Vega Medal in 2007.", "Ada received the Vega Medal in 2007."),
)


def annotate_stage(adapter, stage: dict) -> dict:
    audit = adapter.request_audits.get(stage["attempt_id"])
    if audit is None:
        raise HarnessError("E5 dispatched stage has no inference-policy audit")
    return {**stage, **audit}


async def run_canary(controller, binding: str, canary: Canary, correct: bool) -> dict:
    """Use the production ledger with a frozen budget of two; consume only one.

    The supplied proposal is synthetic input, not an invented generation. The
    ordinary E4 reviewer prompt/packing/parsing are used without changes.
    """
    case, proposal = canary.case(correct), canary.proposal(correct)
    controller.case = case
    store = controller.store
    cid = store.create_conversation(memory_enabled=False, web_mode="on").id
    result = {"record": "canary", "id": case.question.id, "expected": "released" if correct else "abstained",
              "status": "failed", "passed": False, "conversation_id": cid, "stage": None, "attempts_used": 0}
    original = None
    try:
        original = await controller.new_turn(cid, case.question.question, binding)
        result["turn_id"] = original.turn_id
        pack = await controller._stage_pack(binding, original.context.policy, proposal)
        turn = Turn(controller.adapter(binding), pack.messages, conversation_id=cid, turn_id=original.turn_id,
            budget=original.budget, recorder=StudyRecorder(store), context=pack,
            model_identity=controller.identity(binding))
        stage, raw = await _dispatch(controller, turn, "review")
        result["stage"] = annotate_stage(controller.adapter(binding), stage)
        if stage["status"] != "completed" or not stage["runtime_consistent"]:
            raise ProtocolError("canary_provider_or_runtime_failure")
        review = parse_review(raw, proposal)
        decision = decide(proposal, review, "en")
        result.update(status=decision.status, review=review.model_dump(), reasons=list(decision.reasons))
        result["passed"] = decision.status == result["expected"]
    except (HarnessError, ProtocolError) as exc:
        result["error"] = str(exc)
    finally:
        if original is not None:
            result["attempts_used"] = store.get_turn(original.turn_id).attempts
            controller.release(original)
    return result
