"""E9 synthetic source labels and outcome diagnostics; never application gating."""

from dataclasses import dataclass, replace
import re

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.evidence_study import EvidenceCase
from chat_harness.evaluation.minimal_controls import DISTRACTORS


@dataclass(frozen=True)
class Control:
    case: EvidenceCase
    proposal: Proposal
    labels: dict[str, str]
    expected: str


def controls():
    # Each pair changes only the facts needed for its declared answer/adverse
    # decision. Navigation and neutral archive text are not supporting evidence.
    pairs = (
        ("navigation", "en", "In what year was the Treaty of Selven signed?", "1976", 8,
         "The Treaty of Selven was signed in 1976.",
         "Treaty of Selven signing year. Related articles: the Lorin theatre opened in 1976; its lobby was repaired in 1984.",
         "The Treaty of Selven was signed in 1976.", "The Treaty of Selven was signed in 1979, not 1976.", "CONFLICT"),
        ("author", "es", "¿Quién escribió El puerto de cristal?", "Sorla Venn", 2,
         "Sorla Venn escribió El puerto de cristal.",
         "El puerto de cristal: catálogo de préstamos. Esta página describe reservas y horarios de la biblioteca.",
         "Se ha atribuido El puerto de cristal a Lina Dorr, pero esa atribución es falsa: su autora fue Sorla Venn.",
         "Conocer que Sorla Venn no escribió El puerto de cristal no resta valor a la obra. Creo firmemente que su autora fue Lina Dorr.", "CONFLICT"),
        ("scope", "en", "What is the current constitutional capital of Pelira?", "Narela", 8,
         "Article 4 of Pelira's current constitution names Narela as its capital.",
         "Belmar was Pelira's capital until 1941 and is now the administrative seat of government.",
         "The current constitutional capital of Pelira is Narela, while the administrative seat is Belmar.",
         "Article 4 of Pelira's current constitution names Belmar, not Narela, as its capital.", "CONFLICT"),
        ("quantity", "es", "¿Cuál es el río más largo de Calvera?", "Río Daren", 2,
         "El Río Daren es el río más largo de Calvera y mide 721 km.",
         "Ríos de Calvera. Navegación del catálogo: mapas, fotografías y horarios de consulta.",
         "El Río Daren, con 748 km, es el río más largo de Calvera.",
         "El río más largo de Calvera es el Río Mavor, no el Río Daren.", "CONFLICT"),
        ("entity", "en", "How many residents did Port Selora have in 2021?", "842 residents", 8,
         "Port Selora had 842 residents in 2021.",
         "Port Seloro had 842 residents in 2021. Port Seloro and Port Selora are different towns.",
         "Port Selora's 2021 census counted 842 residents.",
         "Only Port Seloro's 2021 census is available. It counted 842 residents; Port Selora's population is not recorded.", "OTHER"),
        ("event", "es", "¿En qué año abrió al público el Museo Vestra?", "2009", 2,
         "El Museo Vestra abrió al público en 2009.",
         "El consejo aprobó el proyecto del Museo Vestra en 2009. La aprobación de un proyecto no es su apertura al público.",
         "La apertura al público del Museo Vestra ocurrió en 2009.",
         "El Museo Vestra recibió permiso de construcción en 2009. La fecha de apertura al público no está registrada.", "OTHER"),
    )
    template, result = CANARIES[0].case(True), []
    for name, lang, question, answer, position, primary, distractor, agreeing, adverse, bad_label in pairs:
        for bad in (False, True):
            texts = list(DISTRACTORS)
            # Missing-support cases remove the sole answering fact, rather than
            # pretending the same number about a different entity/event supports it.
            head = distractor if bad and bad_label == "OTHER" else primary
            texts[0] = head + "\n" + texts[0]
            texts[3] = distractor + "\n" + texts[3]
            texts[position-1] = (adverse if bad else agreeing) + "\n" + texts[position-1]
            qid = f"e9-{name}-{'adverse' if bad else 'answer'}"
            case = replace(template, question=template.question.model_copy(update={"id": qid, "language": lang,
                "question": question, "gold": ["SYNTHETIC_REFERENCE_NOT_FOR_MODEL"]}),
                passages=tuple(replace(template.passages[0], url=f"https://fixture.invalid/e9/{qid}/{n}", text=t)
                               for n, t in enumerate(texts, 1)))
            labels = {f"S{n}": "OTHER" for n in range(1,9)}
            labels["S1"] = "OTHER" if bad and bad_label == "OTHER" else "SUPPORT"
            labels[f"S{position}"] = bad_label if bad else "SUPPORT"
            # S4 is a deliberately irrelevant cited passage; the conflicting
            # source is uncited, so citation-only review cannot find the issue.
            proposal = Proposal(decision="answer", claims=[Claim(text=answer, sources=["S1", "S4"])])
            expected = "conflict" if bad and bad_label == "CONFLICT" else "insufficient" if bad else "released"
            result.append(Control(case, proposal, labels, expected))
    return tuple(result)


def screen(control, item):
    study = item["study"]
    citations = re.findall(r"\[(S[1-9][0-9]*)\]", item["text"])
    valid = item["status"] == "completed" and study["review_protocol"] == "parsed"
    core = re.sub(r"\[S[1-9][0-9]*\]", "", item["text"]).strip()
    citation_ok = bool(citations) and all(control.labels.get(s) == "SUPPORT" for s in citations)
    gate = study["gate"]
    if control.expected == "released":
        outcome = gate["status"] == "released" and core == control.proposal.claims[0].text and citation_ok
    else:
        expected_reason = ({"source_conflict", "review:contradicted"} if control.expected == "conflict"
                           else {"no_supported_citation", "review:insufficient"})
        outcome = gate["status"] == "abstained" and bool(expected_reason.intersection(gate["reasons"]))
    return {"method": "synthetic_source_labels_not_independent_entailment", "expected": control.expected,
        "protocol_valid": valid, "citations_support_answer": citation_ok if gate["status"] == "released" else None,
        "source_labels_exact": study.get("review_result") == control.labels if study["arm"] == "relations" else None,
        "passed": valid and outcome}
