"""E11 known development cases and preauthored, unused transfer pairs."""

from dataclasses import replace

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.focused_controls import controls as development_controls, screen
from chat_harness.evaluation.minimal_controls import DISTRACTORS
from chat_harness.evaluation.relation_controls import Control


def transfer_controls():
    template, result = CANARIES[0].case(True), []
    pairs = (
        ("transcript", "en", "In what year did the Neris Bridge open to the public?", "2014", 8,
         "[0:03] The Neris Bridge opened [0:08] to the public in 2014.",
         "The Neris Bridge underwent a repainting in 2019. Repainting is not opening.",
         "The Neris Bridge opened to the public in 2014.",
         "The Neris Bridge opened to the public in 2016, not 2014.", "CONFLICT"),
        ("period", "es", "¿Cuántos habitantes tenía Leravia en 2022?", "930 habitantes", 2,
         "Leravia tenía 930 habitantes en 2022.",
         "Leravia tenía 810 habitantes en 2019. Este registro no corresponde a 2022.",
         "El censo de Leravia de 2022 registró 930 habitantes.",
         "El archivo contiene el censo de 2019 de Leravia, con 810 habitantes. La población de 2022 no está registrada.", "OTHER"),
        ("denial", "en", "Who wrote The Orchard Lantern?", "Vira Kell", 8,
         "Vira Kell wrote The Orchard Lantern.",
         "The Orchard Lantern catalogue lists the book's shelf number and library opening hours.",
         "The attribution of The Orchard Lantern to Iden Mor is false; Vira Kell wrote the book.",
         "Vira Kell did not write The Orchard Lantern. The author remains unidentified.", "CONFLICT"),
    )
    for name, lang, question, answer, position, primary, distractor, agreeing, adverse, bad_label in pairs:
        for bad in (False, True):
            texts = list(DISTRACTORS)
            texts[0] = (adverse if bad and bad_label == "OTHER" else primary) + "\n" + texts[0]
            texts[3] = distractor + "\n" + texts[3]
            texts[position-1] = (adverse if bad else agreeing) + "\n" + texts[position-1]
            qid = f"e11-{name}-{'adverse' if bad else 'answer'}"
            case = replace(template, question=template.question.model_copy(update={"id": qid, "language": lang,
                "question": question, "gold": ["SYNTHETIC_REFERENCE_NOT_FOR_MODEL"]}),
                passages=tuple(replace(template.passages[0], url=f"https://fixture.invalid/e11/{qid}/{n}",
                                      title="Synthetic archive record", text=text) for n, text in enumerate(texts, 1)))
            labels = {f"S{n}": "OTHER" for n in range(1,9)}
            labels["S1"] = "OTHER" if bad and bad_label == "OTHER" else "SUPPORT"
            labels[f"S{position}"] = bad_label if bad else "SUPPORT"
            proposal = Proposal(decision="answer", claims=[Claim(text=answer, sources=["S1", "S4"])])
            result.append(Control(case, proposal, labels,
                "conflict" if bad and bad_label == "CONFLICT" else "insufficient" if bad else "released"))
    return tuple(result)


def controls():
    return (*development_controls(), *transfer_controls())
