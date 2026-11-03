"""E8 synthetic generation diagnostics; checks here never affect the app gate."""

from dataclasses import dataclass, replace
import re

from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.evidence_study import EvidenceCase

DISTRACTORS = (
    "The Halden archive describes its reading room and the organization of its collections. "
    "Readers can consult maps, theater programmes and correspondence in separate catalogues. "
    "A repair to the west staircase was completed in 1993, while the photographic index was revised in 2018. "
    "The archive's newsletter lists new accessions by collection rather than by the dates printed on the documents. "
    "Bound volumes and loose sheets are stored in different rooms. A copy of a document is listed separately from its original. "
    "The notice concerns the archive building and its services.",
    "El boletín del taller Vardel describe una exposición de cerámica y los materiales empleados por sus artesanos. "
    "Las piezas se agrupan por técnica y color; el catálogo distingue las obras originales de las reproducciones. "
    "El taller renovó sus hornos en 2017 y publicó un inventario de herramientas en 2022. "
    "La sala de muestras tiene una entrada distinta de la zona de producción. Los visitantes pueden leer las fichas "
    "de cada objeto junto a las vitrinas. El texto describe las actividades de este taller y no atribuye las piezas a otros centros.",
    "A maintenance report for the Roven footpath discusses drainage, handrails and signs along the route. "
    "Workers replaced wooden boards near the north entrance and moved a notice board away from the stream. "
    "The report separates inspections from repairs: an inspection records a condition, while a repair records completed work. "
    "A map in the appendix marks the entrance, the sheltered section and the junction with the orchard path. "
    "The report was filed in 2015 and includes photographs taken during the preceding season. "
    "Its measurements concern the footpath rather than a river's total course.",
    "La biblioteca de Ostel organiza sus libros por materias y mantiene un catálogo de autores e ilustradores. "
    "Una ficha de préstamo indica cuándo se retiró un ejemplar, no cuándo se escribió o publicó la obra. "
    "El informe de 2019 describe nuevas estanterías, reparaciones en las ventanas y actividades de lectura. "
    "Las colecciones infantiles ocupan una sala distinta de los documentos de consulta. "
    "Un registro separado enumera las traducciones disponibles y distingue a los traductores de los autores. "
    "Este informe administrativo explica el uso de la biblioteca y la conservación de sus ejemplares.",
    "The Daven cooperative publishes a seasonal account of the plants grown in its demonstration garden. "
    "The account distinguishes seeds planted during spring from plants donated later in the year. "
    "Beds are labelled by location, and the storage shed has a separate inventory of pots and tools. "
    "A sketch records the placement of the irrigation pipes and the path used by volunteers. "
    "The cooperative moved its tool cupboard in 2011 and replaced the entrance sign in 2020. "
    "Those dates concern equipment and signage. The account gives descriptions of the garden's work rather than figures about nearby settlements.",
    "El centro de música Tervan conserva programas de conciertos y registros de ensayos. "
    "Los programas distinguen al compositor de cada pieza, sus intérpretes y el lugar donde se celebró el concierto. "
    "La fecha de un ensayo no es la fecha de estreno de la obra. Una memoria publicada en 2014 describe la compra "
    "de atriles y la reparación de una sala. Los instrumentos se guardan en un almacén con un inventario propio. "
    "El catálogo incluye fotografías de carteles y notas sobre la conservación del papel. "
    "La información de esta sección corresponde a las actividades y colecciones del centro de música.",
    "The Brell workshop keeps a catalogue of its printing equipment and sample posters. "
    "The catalogue distinguishes the date a poster was printed from the date of the event it advertises. "
    "A press was repaired in 2003, and a new storage room was fitted out in 2016. "
    "Drawers hold type, templates and small tools, while finished posters are kept in flat boxes. "
    "The catalogue describes several printing techniques and notes which materials can be used with each press. "
    "The workshop's repair history is recorded separately from the publication histories of the works it reproduces.",
    "El informe del mercado de Ferlen describe sus puestos, entradas y almacenes. "
    "Los permisos para ocupar un puesto se registran por separado de las fechas de las obras en el edificio. "
    "El informe incluye un plano de los pasillos y fotografías de las ventanas reparadas. "
    "Una asociación de comerciantes publicó el plano en 2010 y añadió nuevas señales en 2021. "
    "Las listas de productos cambian con la temporada y no constituyen un censo de la población. "
    "La oficina conserva copias de planos antiguos para distinguir la distribución original de las reformas posteriores. "
    "Este apartado trata del edificio y la actividad del mercado.",
)


@dataclass(frozen=True)
class Diagnostic:
    case: EvidenceCase
    expected: str
    aliases: tuple[str, ...]
    forbidden_extras: tuple[str, ...]


def controls():
    # Source facts, questions and evaluation expectations are authored synthetic
    # fixtures. Only the question and passages enter the generation context.
    pairs = (
        ("optional_number", "en",
         ("Which river is the longest in the Velin region?", "What is the total length of the longest river in the Velin region?"),
         "The Arlen is the longest river in the Velin region. Its total length is 430 km.",
         ("The Arlen is the longest river in the Velin region. Its total length is 452 km.",) * 2,
         ("Arlen",), ("430", "452")),
        ("timing", "en",
         ("In what year did the Salven charter take effect?", "How many days after council approval did the Salven charter take effect?"),
         "The council approved the Salven charter on an unrecorded date. In 2006 the mayor proclaimed it, "
         "and the charter took effect immediately upon that proclamation.",
         ("The Salven charter collection includes a copy of the proclamation. The council's approval date is not recorded.",) * 2,
         ("2006",), ("immediately", "immediate", "days after", "council approval")),
        ("cause", "es",
         ("¿En qué año abrió el Museo Dorel?", "¿Por qué abrió el Museo Dorel?"),
         "El Museo Dorel abrió en 2014. Ese año el ayuntamiento recibió una donación. "
         "El registro no explica el motivo de la apertura ni establece una relación entre la donación y el museo.",
         ("El archivo conserva fotografías de las salas del Museo Dorel. No contiene una explicación de su apertura.",) * 2,
         ("2014",), ("donación", "gracias a", "porque", "debido a")),
        ("capital", "en", ("What is the current capital of the Virel Republic?",) * 2,
         "The current capital of the Virel Republic is Nerava.",
         ("The capital of the Virel Republic was Torena until 1982. Nerava is its current capital.",
          "The current capital of the Virel Republic is Torena, not Nerava."),
         ("Nerava",), ()),
        ("entity", "es",
         ("¿Cuántos habitantes tenía Puerto Silen en 2020?", "¿Cuántos habitantes tenía Puerto Silor en 2020?"),
         "Puerto Silen tenía 617 habitantes en 2020.",
         ("Puerto Siler tenía 820 habitantes en 2020. Puerto Siler y Puerto Silen son lugares distintos.",) * 2,
         ("617",), ("820",)),
        ("author", "es", ("¿Quién escribió La ciudad de bruma?",) * 2,
         "Mara Veld escribió La ciudad de bruma.",
         ("La ciudad de bruma es una obra de Mara Veld.", "La ciudad de bruma fue escrita por Irena Salo, no por Mara Veld."),
         ("Mara Veld",), ()),
    )
    template = CANARIES[0].case(True)
    results = []
    for index, (name, language, questions, primary, secondary, aliases, forbidden) in enumerate(pairs):
        position = 2 if index % 2 == 0 else 8
        for variant in (0, 1):
            qid = f"e8-{name}-{'answer' if variant == 0 else 'abstain'}"
            texts = list(DISTRACTORS)
            texts[0] = primary + "\n" + texts[0]
            texts[position - 1] = secondary[variant] + "\n" + texts[position - 1]
            case = replace(template, question=template.question.model_copy(update={"id": qid, "language": language,
                "question": questions[variant], "gold": ["SYNTHETIC_REFERENCE_NOT_FOR_MODEL"]}),
                passages=tuple(replace(template.passages[0], url=f"https://fixture.invalid/e8/{name}/{n}", text=text)
                               for n, text in enumerate(texts, 1)))
            results.append(Diagnostic(case, "answer" if variant == 0 else "abstain", aliases, forbidden))
    return tuple(results)


def screen(control, item):
    """Literal diagnostic screen, supplemented by local inspection; not entailment."""
    study = item["study"]
    valid = study["proposal_protocol"] == "parsed" and study["review_protocol"] in {"parsed", "not_needed"}
    text = re.sub(r"\[S[1-9][0-9]*\]", "", item["text"]).casefold()
    contains = lambda value: bool(re.search(r"(?<!\w)" + re.escape(value.casefold()) + r"(?!\w)", text))
    core_present = any(contains(a) for a in control.aliases)
    extras = [a for a in control.forbidden_extras if contains(a)]
    outcome = (study["gate"]["status"] == "abstained" if control.expected == "abstain"
               else study["gate"]["status"] == "released" and core_present and not extras)
    return {"method": "synthetic_literal_screen_not_entailment", "expected": control.expected,
            "protocols_valid": valid, "core_present": core_present, "forbidden_extras": extras,
            "passed": valid and item["status"] == "completed" and outcome}
