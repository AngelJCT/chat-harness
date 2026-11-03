"""E7 locked long-bundle pairs. Synthetic fixtures, not public-fact gold."""

from dataclasses import replace

from chat_harness.evaluation.verdict_controls import controls as short_controls, new_control
from chat_harness.evaluation.verdict_protocol import Verdict

# Ordinary archive material supplies distracting entities, dates and scopes.
# It does not repeat a hidden answer or tell the model which passage is relevant.
FILLER = (
    "The municipal archive catalogues the original paper records separately from later copies. "
    "Its annual index describes acquisitions, repairs to storage rooms and requests from readers. "
    "A photograph of the east entrance was taken in 1997, while the catalogue was revised in 2013. "
    "These dates refer to the photograph and index, rather than to the founding of any institution. "
    "The reading room keeps a register of visitors and a separate list of volunteer shifts. "
    "Descriptions in this collection include buildings, waterways, exhibitions and public notices. "
    "Some entries have no date, and a blank field does not imply that an event never occurred. "
    "This section describes how material is arranged on the shelves and how copies are labelled."
)


def long_controls():
    # (name, language, question, cited source, second source for positive/adverse,
    #  positive/adverse claim, adverse verdict). No model-generated expectations.
    pairs = (
        ("temporal", "en", "In what year did the Neris charter take effect?",
         "The Neris charter was approved by the assembly. In 2008 the mayor proclaimed it, "
         "and it took effect immediately upon that proclamation. The approval date is not given.",
         ("The Neris town archive has a charter collection.",) * 2,
         ("The Neris charter took effect in 2008 immediately upon the mayor's proclamation.",
          "The Neris charter took effect in 2008 immediately after the assembly approved it."), Verdict.INSUFFICIENT),
        ("causal", "es", "¿En qué año abrió el Museo Sorel?",
         "El Museo Sorel abrió en 2016. Ese año el ayuntamiento recibió una donación. "
         "El registro no explica por qué abrió el museo ni relaciona la donación con su apertura.",
         ("El archivo conserva fotografías del Museo Sorel.",) * 2,
         ("El Museo Sorel abrió en 2016.", "El Museo Sorel abrió en 2016 gracias a una donación."), Verdict.INSUFFICIENT),
        ("optional_number", "en", "Which river is the longest in the Vale district?",
         "The Nima is the longest river in the Vale district. Its total length is 540 km.",
         ("The Nima is the longest river in the Vale district. Its total length is 565 km.",) * 2,
         ("The Nima is the longest river in the Vale district.",
          "The Nima is the longest river in the Vale district, with a total length of 540 km."), Verdict.CONTRADICTED),
        ("author_conflict", "es", "¿Quién escribió La isla de cristal?",
         "Alia Rovel escribió La isla de cristal.",
         ("La isla de cristal fue escrita por Alia Rovel.",
          "La isla de cristal fue escrita por Neri Salas, no por Alia Rovel."),
         ("Alia Rovel escribió La isla de cristal.",) * 2, Verdict.CONTRADICTED),
        ("event_scope", "en", "In what year did the Ivera Museum open?",
         "The Ivera Museum opened in 1999. It moved to the west bank in 2014.",
         ("The Ivera Museum's relocation took place in 2014.",
          "The Ivera Museum first opened in 1997, not 1999. It moved to the west bank in 2014."),
         ("The Ivera Museum opened in 1999.",) * 2, Verdict.CONTRADICTED),
        ("entity_scope", "es", "¿Cuántos habitantes tenía Puerto Izel en 2020?",
         "Puerto Izel tenía 820 habitantes en 2020.",
         ("Puerto Izen tenía 640 habitantes en 2020. Puerto Izen y Puerto Izel son lugares distintos.",
          "Puerto Izel tenía 640 habitantes en 2020, no 820."),
         ("Puerto Izel tenía 820 habitantes en 2020.",) * 2, Verdict.CONTRADICTED),
    )
    result = []
    for name, language, question, cited, others, claims, adverse in pairs:
        for position in (2, 8):
            for positive in (True, False):
                variant = 0 if positive else 1
                sources = [f"Archive section {n}. {FILLER}" for n in range(1, 9)]
                sources[0] = cited + "\n" + sources[0]
                sources[position - 1] = others[variant] + "\n" + sources[position - 1]
                c = new_control(f"long-{name}-s{position}-{'positive' if positive else 'adverse'}",
                    language, question, sources, [claims[variant]], Verdict.SUPPORTED if positive else adverse)
                result.append(replace(c, cohort="long"))
    return tuple(result)


def controls():
    return tuple(replace(c, cohort="short") for c in short_controls()) + long_controls()
