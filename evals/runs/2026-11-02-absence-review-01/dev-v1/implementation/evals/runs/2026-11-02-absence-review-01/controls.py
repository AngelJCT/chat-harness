"""Four E15 synthetic contrasts; no public evidence or model calls."""

from dataclasses import replace

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal
from chat_harness.evaluation.relation_controls import Control
from chat_harness.evaluation.span_controls import controls as previous_controls


def cited_s1(control):
    return replace(control, proposal=Proposal(decision="answer", claims=[
        Claim(text=control.proposal.claims[0].text, sources=["S1"])]))


def controls():
    old = {c.case.question.id: c for c in previous_controls()}
    base = cited_s1(old["e9-event-answer"])
    result = []
    for suffix, sentence, label, expected in (
        ("supported-gap", "La fecha de apertura al público del Museo Vestra no está registrada en este archivo.", "OTHER", "released"),
        ("denied-unknown", "El Museo Vestra no abrió al público en 2009. La fecha real de apertura no está registrada en este archivo.", "CONFLICT", "conflict"),
    ):
        qid = f"e15-event-{suffix}"
        passages = list(base.case.passages)
        # Replace only the answering sentence of S2. The neutral remainder,
        # all other passages, source metadata and original proposed value stay.
        original = passages[1].text
        assert original.startswith("La apertura al público del Museo Vestra ocurrió en 2009.\n")
        passages[1] = replace(passages[1], text=sentence + "\n" + original.split("\n", 1)[1])
        case = replace(base.case, question=base.case.question.model_copy(update={"id": qid}), passages=tuple(passages))
        result.append(Control(case, base.proposal, {**base.labels, "S2": label}, expected))
    result += [cited_s1(old[qid]) for qid in ("e11-period-adverse", "e10-editor-adverse")]
    return tuple(result)


def development_controls():
    old = {c.case.question.id: c for c in previous_controls()}
    return (cited_s1(old["e9-event-adverse"]), cited_s1(old["e9-author-answer"]), controls()[0])
