"""T24 (plan 2026-11-08 step 4, D8 rules 7): a name in a cited sentence that is in nothing the turn sent.

All names, pages and numbers are synthetic. The turn tests run on both fixture bindings.
"""

from __future__ import annotations

import pytest

from chat_harness.entities import entity_flags
from chat_harness.grounding import RULES
from chat_harness.search.coverage import coverage, key_terms
from chat_harness.search.passages import Passage
from support import fake_chat_server, fake_llama_server
from test_corroboration import ALPHA, ASKED, BETA, PAGES, SEARCH, alias_of
from test_web_api import events, serving
from web_support import settings

pytestmark = pytest.mark.anyio

SOURCES = {"S1": "Alpha harbour notes\nFetched 2026-11-11 18:00 UTC\nThe Zorvale ferry is run by Orrin Vale Lines "
                 "and was designed by Ileana Varkosi.",
           "S2": "Beta digest\nFetched 2026-11-11 18:00 UTC\nThe método Brimwald was first described in 1994."}


def flagged(answer: str, **texts) -> list[tuple[str, str]]:
    return [(answer[f.start:f.end], f.detail) for f in entity_flags(answer, sources=SOURCES, **texts)]


def test_a_name_in_no_source_is_flagged_over_its_own_span():
    assert RULES >= 7  # 8 since the link fix of 2026-11-13
    answer = 'The ferry was designed by Ileana Varkosi [S1]. She described it in "Recursive Lattice Folding" [S1].'
    assert flagged(answer) == [("Recursive Lattice Folding", "'Recursive Lattice Folding' is in no source sent")]
    invented = "The ferry was designed by Dorrin Halvek of Kestrel Yard [S1]."
    assert [text for text, _ in flagged(invented)] == ["Dorrin Halvek of Kestrel Yard"]


def test_a_name_from_any_sent_source_the_message_or_an_earlier_answer_is_not_flagged():
    assert flagged("Orrin Vale Lines runs it [S2].") == []  # in S1, which the sentence does not cite: still sent
    answer = "Dorrin Halvek asked about it [S1]."
    assert [text for text, _ in flagged(answer)] == ["Dorrin Halvek"]
    assert flagged(answer, known=["What did Dorrin Halvek ask?"]) == []
    assert flagged(answer, known=["Who?", "You mean dorrin halvek, the engineer."]) == []  # case does not matter


def test_a_sentence_without_a_citation_is_not_checked_and_each_name_is_flagged_once():
    answer = ("Dorrin Halvek is an engineer. Dorrin Halvek designed the ferry [S1]. "
              "Later, Dorrin Halvek retired [S1].")
    found = entity_flags(answer, sources=SOURCES)
    assert [(answer[f.start:f.end], f.kind) for f in found] == [("Dorrin Halvek", "unsupported_entity")]
    assert found[0].start == answer.index("Dorrin Halvek designed")  # the first cited sentence, not the first mention
    assert entity_flags("Dorrin Halvek designed it.", sources=SOURCES) == ()  # nothing is cited


def test_dates_possessives_accents_and_source_mentions_are_not_invented_names():
    assert flagged("It opened on Friday, 3 May 1994 [S2].") == []  # a date is checked as numbers
    assert flagged("Orrin Vale Lines' ferry and Varkosi's design are in S1 [S1].") == []
    assert flagged("El Metodo Brimwald es de 1994 [S2].") == []  # without the accent
    assert flagged("**Answer:** The ferry is run by **Orrin Vale Lines** [S1].") == []  # Markdown is not a name


async def test_possessive_names_in_a_question_match_their_owner():
    """The defect T24 fixed on the way: "Zorvale's" used to be a key term no passage could hold, so the
    default coverage trigger withheld every passage of such a question."""
    assert ("Zorvale", "name") in key_terms("What is Zorvale's population?")
    assert ("Zorvale’s", "name") not in key_terms("What is Zorvale’s population?")
    sent = [Passage("https://a.example", "Zorvale", "Zorvale has 4,210 residents.", False,
                    "2026-11-11T18:00:00+00:00", None, None)]
    found = coverage("What is Zorvale's population?", sent)
    assert found.anchors_missing == 0


# --- a turn -----------------------------------------------------------------------------------


def scripted(body: dict) -> str:
    a, b = alias_of(body, ALPHA), alias_of(body, BETA)
    return (f"The Zorvale ferry carried 4810 passengers [{a}]. Captain Dorrin Halvek commanded it [{b}]. "
            "Dorrin Halvek retired later.")


async def one_turn(tmp_path, binding: str, **web_settings):
    servers = {"hosted": fake_chat_server(reply=scripted), "local": fake_llama_server(reply=scripted)}
    async with serving(tmp_path, search=SEARCH, pages=PAGES, web_settings=web_settings, **servers) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, binding)
        done = next(d for k, d in events(response) if k == "completed")
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        record = h.store.last_turn(conversation)
        answer = stored["answer_text"]
        return h.last_user(binding), done, stored, (h.store.recheck_answer(record.id, answer),
                                                    h.store.recheck_answer(record.id, answer, entities=True))


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_setting_flags_an_invented_name_and_changes_no_request(tmp_path, binding):
    off_sent, off_done, _, (plain, rule) = await one_turn(tmp_path / "off", binding)
    sent, done, stored, _ = await one_turn(tmp_path / "on", binding, entity_check=True)
    strip = lambda text: "\n".join(line for line in text.splitlines() if not line.startswith("Current time:"))  # noqa: E731
    assert strip(sent) == strip(off_sent)  # the check runs after the answer; the request is the same

    answer = stored["answer_text"]
    names = [(answer[f["start"]:f["end"]], f["detail"]) for f in done["check"]["flags"]
             if f["kind"] == "unsupported_entity"]
    assert names == [("Captain Dorrin Halvek", "'Captain Dorrin Halvek' is in no source sent")]
    assert done["check"]["unsupported_entities"] == 1 and done["check"]["label"].endswith("· 1 name in no source")
    assert stored["check"] == done["check"]  # the store reads back what the stream reported
    # An information flag is no bar to marking the answer good; a mismatch still is (test_ui_fixtures).
    assert stored["feedback"]["mark_good_refused"] is None

    # Off: the rule did not run; a recheck of that stored turn can run it, and finds the same name.
    assert off_done["check"]["unsupported_entities"] == 0
    assert all(f["kind"] != "unsupported_entity" for f in off_done["check"]["flags"])
    assert plain.entities == 0 and rule.entities == 1


def test_the_setting_is_off_by_default():
    assert settings().entity_check is False


def test_names_joined_by_a_particle_and_a_quotation_with_an_elision_are_checked_by_their_parts():
    assert flagged("Orrin Vale Lines and Ileana Varkosi built it [S1].") == []
    assert flagged("Ileana Varkosi of Orrin Vale Lines built it [S1].") == []
    joined = "Ileana Varkosi and Dorrin Halvek built it [S1]."
    assert flagged(joined) == [("Ileana Varkosi and Dorrin Halvek", "'Dorrin Halvek' is in no source sent")]
    assert flagged('It says the ferry "is run by Orrin Vale Lines … designed by Ileana Varkosi" [S1].') == []
    assert [d for _, d in flagged('It says the ferry "is run by Orrin Vale Lines … sold to Kestrel Yard" [S1].')] \
        == ["'sold to Kestrel Yard' is in no source sent"]


def test_t62_entities_code_spans_emphasis_quotes_and_dotted_acronyms():
    # Inline code CamelCase is skipped; word-boundary _italic_ is stripped without breaking snake_case.
    assert flagged("Use `CamelCaseIdentifier` and _Orrin Vale Lines_ [S1].") == []
    assert [text for text, _ in flagged("The `snake_case` variable and _Dorrin Halvek_ [S1].")] == ["Dorrin Halvek"]
    # Quote-opening name should not produce duplicate overlapping flags.
    quote_flags = flagged('She wrote "Ardent Kestrel Project" [S1].')
    assert len(quote_flags) == 1
    # Dotted acronym in answer matches undotted acronym in source (and vice versa).
    assert entity_flags("The U.S. team shipped it [S1].", sources={"S1": "The US team shipped it."}) == ()
    assert entity_flags("The US team shipped it [S1].", sources={"S1": "The U.S. team shipped it."}) == ()
