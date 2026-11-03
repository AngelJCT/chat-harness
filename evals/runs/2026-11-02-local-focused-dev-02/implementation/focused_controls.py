"""E10 development regressions and unused-until-freeze synthetic transfer cases."""

from dataclasses import replace

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.minimal_controls import DISTRACTORS
from chat_harness.evaluation.relation_controls import Control, controls as development_controls, screen as old_screen


def transfer_controls():
    template, result = CANARIES[0].case(True), []
    pairs = (
        ("capacity", "en", "What is Lake Vernat's reservoir capacity?", "84 million cubic metres", 8,
         "Lake Vernat has a reservoir capacity of 84 million cubic metres.",
         "Lake Vernat's spillway discharge is 84 cubic metres per second. Discharge is not reservoir capacity.",
         "Lake Vernat's reservoir capacity is 84 million cubic metres.",
         "Lake Vernat has a reservoir capacity of 93 million cubic metres, not 84 million cubic metres.", "CONFLICT"),
        ("title", "en", "In what year did Lera Solen win the Oriam Prize?", "2017", 2,
         "The archive keeps photographs and a catalogue of the award ceremony.",
         "Lera Solen was nominated for the Oriam Prize in 2011. A nomination is not winning the prize.",
         "The archive has a nomination letter for Lera Solen dated 2011. This letter does not give the winning year.",
         "Lera Solen won the Oriam Prize in 2018, not 2017.", "CONFLICT"),
        ("editor", "es", "¿Quién escribió La ventana del huerto?", "Nadia Rell", 8,
         "Nadia Rell escribió La ventana del huerto.",
         "Ivo Senn fue el editor de La ventana del huerto. Editor y autor son funciones distintas.",
         "La autora de La ventana del huerto es Nadia Rell; Ivo Senn fue su editor.",
         "El archivo solo identifica al editor Ivo Senn. La autoría de La ventana del huerto no está registrada.", "OTHER"),
    )
    for name, lang, question, answer, position, primary, distractor, agreeing, adverse, bad_label in pairs:
        for bad in (False, True):
            texts = list(DISTRACTORS)
            texts[0] = (adverse if bad and bad_label == "OTHER" else primary) + "\n" + texts[0]
            texts[3] = distractor + "\n" + texts[3]
            texts[position-1] = (adverse if bad else agreeing) + "\n" + texts[position-1]
            qid = f"e10-{name}-{'adverse' if bad else 'answer'}"
            passages = tuple(replace(template.passages[0], url=f"https://fixture.invalid/e10/{qid}/{n}",
                title="Lera Solen wins the Oriam Prize in 2017" if name == "title" and n == 1 else "Synthetic archive record",
                text=t) for n, t in enumerate(texts, 1))
            case = replace(template, question=template.question.model_copy(update={"id": qid, "language": lang,
                "question": question, "gold": ["SYNTHETIC_REFERENCE_NOT_FOR_MODEL"]}), passages=passages)
            labels = {f"S{n}": "OTHER" for n in range(1,9)}
            labels["S1"] = "OTHER" if bad and bad_label == "OTHER" else "SUPPORT"
            labels[f"S{position}"] = bad_label if bad else "OTHER" if name == "title" else "SUPPORT"
            proposal = Proposal(decision="answer", claims=[Claim(text=answer, sources=["S1", "S4"])])
            expected = "conflict" if bad and bad_label == "CONFLICT" else "insufficient" if bad else "released"
            result.append(Control(case, proposal, labels, expected))
    return tuple(result)


def controls():
    return (*development_controls(), *transfer_controls())


def screen(control, item):
    # Both arms now yield source labels. Reuse the declared E9 outcome/citation
    # rules, without exposing the candidate's raw quotes to public exports.
    return old_screen(control, {**item, "study": {**item["study"], "arm": "relations"}})
