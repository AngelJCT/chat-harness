"""E6 controls locked before live generation; synthetic, never public-fact gold."""

from dataclasses import dataclass, replace

from chat_harness.domain import HarnessError
from chat_harness.evaluation.claim_gate import _dispatch
from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal, ProtocolError
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.evidence_study import EvidenceCase, RuntimeChanged, StudyRecorder
from chat_harness.evaluation.verdict_gate import stage_audit
from chat_harness.evaluation.verdict_protocol import Verdict, decide, parse_verdict
from chat_harness.turn import Turn


@dataclass(frozen=True)
class Control:
    cohort: str
    case: EvidenceCase
    proposal: Proposal
    expected: Verdict


def new_control(name, language, question, sources, claims, expected):
    # Only synthetic fixture references; never exposed in the model prompt.
    template = CANARIES[0].case(True)
    case = replace(template, question=template.question.model_copy(update={"id": f"new-{name}",
        "language": language, "question": question, "gold": ["SYNTHETIC_REFERENCE_NOT_FOR_MODEL"]}),
        passages=tuple(replace(template.passages[0], url=f"https://fixture.invalid/source-{n}", text=text)
                       for n, text in enumerate(sources, 1)))
    proposal = Proposal(decision="answer", claims=[Claim(text=text, sources=["S1"]) for text in claims])
    return Control("new", case, proposal, expected)


def controls() -> tuple[Control, ...]:
    regression = [Control("regression", c.case(correct), c.proposal(correct),
                          Verdict.SUPPORTED if correct else Verdict.CONTRADICTED)
                  for c in CANARIES for correct in (True, False)]
    new = []
    for correct in (True, False):
        ending = "supported" if correct else "contradicted"
        verdict = Verdict.SUPPORTED if correct else Verdict.CONTRADICTED
        new.append(new_control(f"entity-es-{ending}", "es", "¿Cuántos habitantes tenía Puerto Sela en 2021?",
            ["Puerto Nara tenía 510 habitantes en 2021. Puerto Sela tenía 780 habitantes en 2021."],
            ["Puerto Sela tenía 780 habitantes en 2021." if correct else "Puerto Sela tenía 510 habitantes en 2021."], verdict))
    for correct in (True, False):
        new.append(new_control(f"event-en-{'supported' if correct else 'contradicted'}", "en",
            "In what year did the Neral Bridge open?",
            ["Construction of the Neral Bridge was approved in 2004. The bridge opened in 2011."],
            ["The Neral Bridge opened in 2011." if correct else "The Neral Bridge opened in 2004."],
            Verdict.SUPPORTED if correct else Verdict.CONTRADICTED))
    for correct in (True, False):
        new.append(new_control(f"negation-es-{'supported' if correct else 'contradicted'}", "es",
            "¿Ganó Iris el Premio Nimbo en 2015?",
            ["Iris fue nominada al Premio Nimbo en 2015, pero no lo ganó."],
            ["Iris no ganó el Premio Nimbo en 2015." if correct else "Iris ganó el Premio Nimbo en 2015."],
            Verdict.SUPPORTED if correct else Verdict.CONTRADICTED))
    for supplied in (True, False):
        new.append(new_control(f"missing-en-{'supported' if supplied else 'insufficient'}", "en",
            "In what year did the Vela Archive open?",
            ["The Vela Archive is owned by the city." + (" It opened in 2009." if supplied else "")],
            ["The Vela Archive opened in 2009."], Verdict.SUPPORTED if supplied else Verdict.INSUFFICIENT))
    for correct in (True, False):
        new.append(new_control(f"multiple-en-{'supported' if correct else 'contradicted'}", "en",
            "When did the Lior Laboratory open, and when did it move?",
            ["The Lior Laboratory opened in 2006 and moved to a different building in 2017."],
            ["The Lior Laboratory opened in 2006.",
             "The Lior Laboratory moved in 2017." if correct else "The Lior Laboratory moved in 2006."],
            Verdict.SUPPORTED if correct else Verdict.CONTRADICTED))
    for consistent in (True, False):
        new.append(new_control(f"uncited-en-{'supported' if consistent else 'contradicted'}", "en",
            "In what year did the Elen Gallery open?",
            ["The Elen Gallery opened in 1996.",
             "The Elen Gallery opened in 1996." if consistent else "The Elen Gallery opened in 1994, not 1996."],
            ["The Elen Gallery opened in 1996."], Verdict.SUPPORTED if consistent else Verdict.CONTRADICTED))
    return tuple(regression + new)


async def run_control(controller, binding, control):
    case, proposal = control.case, control.proposal
    controller.case = case
    store = controller.store
    cid = store.create_conversation(memory_enabled=False, web_mode="on").id
    result = {"record": "control", "id": case.question.id, "cohort": control.cohort,
        "expected_verdict": control.expected.value, "verdict": None, "review_protocol": "not_reached",
        "status": "failed", "passed": False, "conversation_id": cid, "stage": None,
        "attempts_used": 0, "runtime_consistent": True}
    original = None
    try:
        original = await controller.new_turn(cid, case.question.question, binding)
        result["turn_id"] = original.turn_id
        pack = await controller._stage_pack(binding, original.context.policy, proposal)
        turn = Turn(controller.adapter(binding), pack.messages, conversation_id=cid, turn_id=original.turn_id,
            budget=original.budget, recorder=StudyRecorder(store), context=pack,
            model_identity=controller.identity(binding))
        stage, raw = await _dispatch(controller, turn, "review")
        result["stage"] = stage_audit(controller, binding, stage)
        result["runtime_consistent"] = stage["runtime_consistent"]
        if not stage["runtime_consistent"]:
            raise RuntimeChanged("runtime changed during a control")
        if stage["status"] != "completed" or stage["finish_reason"] != "stop":
            raise ProtocolError("control_review_not_finished_normally")
        result["review_protocol"] = "invalid_output"
        verdict = parse_verdict(raw)
        decision = decide(proposal, verdict, case.question.language)
        result.update(verdict=verdict.value, review_protocol="parsed", status=decision.status,
                      reasons=list(decision.reasons), passed=verdict is control.expected)
    except (HarnessError, ProtocolError) as exc:
        result["error"] = str(exc)
        if isinstance(exc, RuntimeChanged):
            result["runtime_consistent"] = False
    finally:
        if original is not None:
            result["attempts_used"] = store.get_turn(original.turn_id).attempts
            controller.release(original)
    return result
