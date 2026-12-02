"""Key-term coverage (T19 Stage A): which of the message's key terms the sent passages contain.

All fixtures are synthetic: made-up titles, names and places.
"""

from __future__ import annotations

import pytest

from chat_harness.search.coverage import RULE, Coverage, Trigger, coverage, fires, key_terms, reason
from chat_harness.search.passages import Passage


def passage(text: str, title: str | None = "Synthetic page", **fields) -> Passage:
    return Passage("https://fixture.invalid/page", title, text, fields.pop("snippet", False),
                   fields.pop("fetched_at", "2026-10-25T00:00:00+00:00"),
                   fields.pop("published", None), fields.pop("modified", None), **fields)


def terms(message: str) -> dict[str, str]:
    return dict(key_terms(message))


def by_text(found: Coverage) -> dict:
    return {t.text: t for t in found.terms}


# --- quoted phrases ---------------------------------------------------------------------


@pytest.mark.parametrize("marks", ['""', "“”", "«»", "‘’", "''"])
def test_quoted_phrases_in_each_quote_style(marks):
    message = f"tell me about {marks[0]}Recursive folding in sparse arrays{marks[1]} please"
    assert ("Recursive folding in sparse arrays", "quoted") in key_terms(message)


def test_apostrophes_open_no_quoted_phrase():
    assert [t for t in key_terms("i'm searching for it and don't find it") if t[1] == "quoted"] == []
    found = key_terms("i'm still searching for 'recursive folding in sparse arrays' and don't find it")
    assert ("recursive folding in sparse arrays", "quoted") in found


def test_a_one_word_quote_is_not_a_phrase():
    got = terms("the author calls it 'zintral' in passing")
    assert ("zintral", "quoted") not in key_terms("the author calls it 'zintral' in passing")
    assert got["zintral"] == "word"  # its word is still a term


# --- names ------------------------------------------------------------------------------


def test_a_name_run_is_a_term_and_each_of_its_content_tokens_too():
    assert terms("Who wrote One Hundred Years of Solitude and when was it published?") == {
        "wrote": "word",
        "One Hundred Years of Solitude": "name",
        "One": "name",
        "Hundred": "name",
        "Years": "name",
        "Solitude": "name",
        "published": "word",
    }


def test_particles_sit_inside_a_name_run_never_at_its_ends():
    got = terms("the Vientos de la Llanura festival")
    assert ("Vientos de la Llanura", "name") in key_terms("the Vientos de la Llanura festival")
    assert got["Vientos"] == got["Llanura"] == "name"
    assert "de" not in got and "la" not in got


def test_a_sentences_first_token_is_not_a_name_on_capitalization_alone():
    got = terms("What's the population of Zorvale, Kestrel Province?")
    assert "What's" not in got
    assert ("Kestrel Province", "name") in key_terms("What's the population of Zorvale, Kestrel Province?")
    got = terms("Kestrel is a quiet town")
    assert got["Kestrel"] == "word"


def test_a_name_run_breaks_at_punctuation():
    names = [text for text, kind in key_terms("What's the population of Zorvale, Kestrel Province?") if kind == "name"]
    assert names == ["Zorvale", "Kestrel Province", "Kestrel", "Province"]
    names = [text for text, kind in key_terms("¿Cuál es la capital de Zorvale, Kestrel o Ardent?") if kind == "name"]
    assert names == ["Zorvale", "Kestrel", "Ardent"]
    names = [text for text, kind in key_terms("Summarize the paper by Dr. Mara Quill-Vance (Ardent Institute).")
             if kind == "name"]
    assert names == ["Dr", "Mara Quill-Vance", "Mara", "Quill-Vance", "Ardent Institute", "Ardent", "Institute"]


def test_a_sentence_first_token_joins_a_run_the_next_token_continues():
    assert ("Puerto Kestrel", "name") in key_terms("Puerto Kestrel tiene pocos habitantes")


def test_i_is_never_a_name():
    got = terms("I asked about NASA yesterday")
    assert "I" not in got and got["NASA"] == "name"
    assert "I Zorvale" not in terms("I Zorvale visited once")


def test_acronyms_and_mixed_case_are_names_even_sentence_first():
    got = terms("NASA launched the iPhone ProbeX yesterday")
    assert got["NASA"] == got["iPhone"] == got["ProbeX"] == "name"


def test_spanish_names_behave_the_same():
    got = terms("¿Cuál es la población de la ciudad de Zorvale?")
    assert "Cuál" not in got and got["Zorvale"] == "name"


# --- numbers ----------------------------------------------------------------------------


def test_numbers_match_by_value_under_either_separator():
    pages = [passage("a count of 13500"), passage("a count of 13.500"), passage("a count of 40")]
    found = by_text(coverage("the town had 13,500 people", pages))
    assert found["13,500"].hits == 2 and found["13,500"].aliases == ("S1", "S2")


def test_a_number_matches_only_by_value_not_by_prefix():
    found = by_text(coverage("what happened in 2019", [passage("the year 20190 census")]))
    assert found["2019"].hits == 0


def test_markdown_list_markers_are_not_numbers():
    assert [t for t in key_terms("steps:\n1. ventrose\n2. callorix") if t[1] == "number"] == []


# --- matching ----------------------------------------------------------------------------


def test_accents_match_in_both_directions():
    found = by_text(coverage("did Márquez write columns?", [passage("marquez wrote many columns")]))
    assert found["Márquez"].hits == 1
    found = by_text(coverage("did marquez write columns?", [passage("Gabriel Márquez was here")]))
    assert found["marquez"].hits == 1


def test_a_url_in_the_message_contributes_no_terms():
    got = key_terms("look at https://fixture.invalid/zorvale-x7?q=kestrel and tell me about Zorvale")
    assert not any("zorvale-x7" in text or "fixture" in text for text, _ in got)
    assert ("Zorvale", "name") in got


def test_hits_count_the_title_the_dates_line_and_the_text():
    titled = passage("a body without the word", title="Zorvale herald")
    dated = passage("plain body", snippet=True, fetched_at=None, published="2031-05-02")
    found = by_text(coverage("Zorvale and the year 2031", [titled, dated, passage("nothing relevant")]))
    assert found["Zorvale"].aliases == ("S1",)  # the title, not the body
    assert found["2031"].aliases == ("S2",)  # the dates line: "published 2031-05-02"


def test_a_repeated_term_counts_once_and_unsent_passages_do_not_count():
    found = by_text(coverage("the Kestrel Province region",
                             [passage("Kestrel\nProvince, Kestrel Province, Kestrel Province")]))
    assert found["Kestrel Province"].hits == 1  # one passage however often it repeats
    found = by_text(coverage("a note on Zorvale", [passage("nothing")]))
    assert found["Zorvale"].hits == 0  # a passage that was not sent cannot hit


def test_a_word_matches_whole_words_only():
    found = by_text(coverage("about kestrel keeping", [passage("kestrels nest high")]))
    assert found["kestrel"].hits == 0


# --- the record -------------------------------------------------------------------------


def test_lines_list_anchors_fewest_hits_first_stable_by_message_order():
    message = "the paper 'Gradient folding' by Nyla Kostrell in Zorvale"
    pages = [passage("Nyla Kostrell and Zorvale"), passage("nothing of it")]
    found = coverage(message, pages)
    assert found.lines() == [
        "'Gradient folding' in 0 of 2 passages",
        "'Gradient' in 0 of 2 passages",
        "'Nyla Kostrell' in 1 of 2 passages",
        "'Nyla' in 1 of 2 passages",
        "'Kostrell' in 1 of 2 passages",
        "'Zorvale' in 1 of 2 passages",
    ]


def test_lines_order_check():
    message = "about Zorvale and 'lost folding' and Kestrel"
    pages = [passage("Zorvale and Kestrel"), passage("nothing of it")]
    assert coverage(message, pages).lines() == [
        "'lost folding' in 0 of 2 passages",
        "'Zorvale' in 1 of 2 passages",
        "'Kestrel' in 1 of 2 passages",
    ]


def test_to_dict_round_trips():
    found = coverage("Zorvale and 'lost folding' and 13,500", [passage("Zorvale 13500"), passage("x")])
    restored = Coverage.from_dict(found.to_dict())
    assert restored == found
    import json
    json.dumps(found.to_dict(), ensure_ascii=False)  # the stored shape is JSON-serializable


def test_a_turn_with_no_passages_records_them_all_missing():
    found = coverage("What's the population of Zorvale, Kestrel?", [])
    assert found.passages == 0
    assert all(t.hits == 0 and t.aliases == () for t in found.terms)
    assert found.anchors == found.anchors_missing and found.anchors > 0
    assert found.lines() == ["'Zorvale' in 0 of 0 passages", "'Kestrel' in 0 of 0 passages"]


# --- T19 Stage B: the rule, the reason, the record (DECISIONS D29) -----------------------------


def test_r1_is_any_anchor_missing_over_at_least_one_passage():
    # T62: the rule in force is r6; r1 and r5 stay available by name.
    assert RULE == "r6"
    seen = passage("Kestrel Province has towns.")
    for rule in ("r1", None):
        assert fires(coverage("What is the population of Zorvale, Kestrel Province?", [seen]), rule)
        assert not fires(coverage("What is the population of Kestrel Province?", [seen]), rule)
        assert not fires(coverage("What is the population of Zorvale?", []), rule)  # zero passages: trigger 1
        assert not fires(coverage("tell me about towns", [seen]), rule)  # no anchors: nothing to miss


def test_missing_names_the_longest_anchor_once():
    found = coverage("Summarize the 2019 paper 'Gradient Folding in Sparse Arrays' by Dr. Nyla Kostrell",
                     [passage("Dr. Nyla Kostrell keeps seedlings.")])
    assert found.missing() == ["2019", "Gradient Folding in Sparse Arrays"]
    found = coverage("Is Zorvale in Kestrel Province or in Ardent?", [passage("Ardent is a county.")])
    assert found.missing() == ["Zorvale", "Kestrel Province"]


@pytest.mark.parametrize("message, named", [
    ("¿Dónde queda Verlandía? Mi amigo dice que Verlandia tiene playa.", "Verlandía"),
    ("Is the rate 7.25 or 7,25 this year?", "7.25"),
    ('Tell me about "Zorvale-Institute" and the Zorvale Institute founder.', "Zorvale-Institute"),
])
def test_anchors_that_fold_to_the_same_words_leave_the_first_to_name(message, named):
    # Each used to stand for the other, so none was named and the reason raised IndexError inside admission.
    found = coverage(message, [passage("Seedlings need light.")])
    assert fires(found)
    assert found.missing() == [named]
    assert reason(found, 240) == f"none of the 1 passage read mentions '{named}'"


def test_the_reason_names_the_missing_anchors_within_the_limit():
    found = coverage("Who founded the Halvorsen-Okafor Institute of Tidal Botany in Zorvale in 1931?",
                     [passage("Botany in Lisbon."), passage("Tidal charts.")])
    assert reason(found, 240) == ("none of the 2 passages read mentions 'Halvorsen-Okafor Institute of Tidal "
                                  "Botany', 'Zorvale' or '1931'")
    assert reason(found, 100) == "none of the 2 passages read mentions 'Halvorsen-Okafor Institute of Tidal Botany' or 2 other terms"
    assert len(reason(found, 50)) <= 50 and reason(found, 50).endswith("…")


def test_a_trigger_round_trips_and_old_records_read_without_one():
    found = Coverage(3, (), Trigger("r1", "no_passages", "none of the 3 passages read mentions 'Zorvale'"))
    assert Coverage.from_dict(found.to_dict()) == found
    assert "trigger" in found.to_dict() and "trigger" not in Coverage(3, ()).to_dict()
    assert Coverage.from_dict({"passages": 2, "terms": []}).trigger is None


def test_t62_r6_excludes_fetched_stamp_and_preserves_dotted_acronyms_and_titles():
    from chat_harness.search.coverage import seen_text

    assert RULE == "r6"
    p = passage("Report text.", title="Old report", fetched_at="2026-11-30T14:22:00+00:00",
                published="2024-05-01T00:00:00Z")
    seen = seen_text(p)
    assert "2026" not in seen and "UTC" not in seen and "Fetched" not in seen and "2024-05-01" in seen
    cov = coverage("What happened in 2026 UTC?", [p])
    assert {t.text: t.hits for t in cov.terms}["2026"] == 0

    us_cov = coverage("Explain the U.S. Constitution", [passage("The US Constitution establishes...")])
    us_terms = by_text(us_cov)
    assert "U.S" in us_terms and us_terms["U.S"].also_in == ("S1",)
    assert us_terms["Constitution"].hits == 1 and us_cov.absent() == []

    assert ("Verlanda", "name") in key_terms("Tell me about Dr. Verlanda.")
    items = key_terms("Summarize the paper by Dr. Mara Quill-Vance.")
    assert ("Dr", "name") in items and ("Mara Quill-Vance", "name") in items
