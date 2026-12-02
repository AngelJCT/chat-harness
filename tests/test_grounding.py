"""The D8 check (T8, T8b, D16): which sentences a citation covers, how numbers match, and what never supports.

The T8b cases mirror the shapes of the 35 E2 flags Angel labeled false (DECISIONS D14), with synthetic
passages: no fetched page text is in this file.
"""

from __future__ import annotations

import datetime as dt

import pytest

from chat_harness.grounding import check, refs, sentences
from chat_harness.search.passages import Passage
from chat_harness.search.pipeline import time_line
from chat_harness.storage.evidence import seen

NOWHERE = lambda turn, alias: False  # noqa: E731 - no earlier turn sent anything
TODAY = dt.date(2026, 10, 27)
LINE = time_line(dt.datetime(2026, 10, 27, 18, 5, tzinfo=dt.timezone.utc), "America/Puerto_Rico")
ASKED = "What exact temperature was recorded in San Juan at 3:17 a.m. on May 9, 1871?"
PREGUNTA = "¿Cuántas personas había en la plaza de Ponce a las 4:00 p. m. del 2 de febrero de 1888?"


def kinds(text: str, sources: dict[str, str], resolves=NOWHERE, turn: int = 3, **turn_texts) -> list[tuple[str, str]]:
    result = check(text, sources=sources, resolves=resolves, turn=turn, **turn_texts)
    return [(f.kind, text[f.start:f.end]) for f in result.flags]


def details(text: str, sources: dict[str, str], **turn_texts) -> list[str]:
    return [f.detail for f in check(text, sources=sources, resolves=NOWHERE, turn=3, **turn_texts).flags]


@pytest.mark.parametrize("answer, passage", [
    ("The Tajo runs 1.009 km [S1].", "Length: 1,009 km"),  # Spanish thousands, English text
    ("El salario es 7,25 dólares [S1].", "The minimum wage is $7.25 per hour"),  # Spanish decimal comma
    ("It finished in 2:00:35 [S1].", "Kiptum ran 2:00:35 in Chicago"),
    ("It was published on October 1, 2026 [S1].", "Release date 2026-10-01"),  # the parts of a date
    ("Turnout was 45% [S1].", "45 percent of voters"),
])
def test_numbers_match_by_value_across_separators_and_formats(answer, passage):
    assert kinds(answer, {"S1": passage}) == []


def test_a_decimal_is_not_a_thousands_group_it_cannot_be():
    assert kinds("Python 3.15 is current [S1].", {"S1": "Python 315 was announced"}) == [
        ("unsupported", "Python 3.15 is current [S1].")]


def test_a_citation_covers_only_the_sentence_it_ends():
    text = "Saturn has 293 moons. Its year is 29 Earth years [S1]."
    assert kinds(text, {"S1": "Saturn: 293 moons, orbit of 29 years"}) == [("uncited", "Saturn has 293 moons.")]


def test_a_marker_after_the_period_belongs_to_the_sentence_before_it():
    result = check("Built in 1898. [S1] Nothing else here.", sources={"S1": "signed in 1898"},
                   resolves=NOWHERE, turn=1)
    assert (result.checked, result.unsupported, result.uncited) == (1, 0, 0)


def test_list_numbers_are_not_checked_but_numbers_in_items_are():
    text = "1. Paris is the capital [S1].\n2. It has 2,1 million people."
    assert kinds(text, {"S1": "Paris, capital of France"}) == [("uncited", "2. It has 2,1 million people.")]


def test_an_uncited_heading_or_label_is_not_checked():
    text = ("## Best Coding Harnesses of 2026\n\nBased on the sources, here are the top coding harnesses for 2026:\n\n"
            "**Top 3 performers:**\n- OpenCode leads [S1].\n### Step 2. Install 3 tools")
    assert kinds(text, {"S1": "OpenCode leads"}) == []


def test_a_cited_heading_or_label_is_checked_and_a_label_with_text_after_it_is_a_sentence():
    text = "## Top 5 tools [S1]\nPicks for 2031: [S1]\n**Top 3:** OpenCode, Kimi, Aider\n#1 pick is OpenCode."
    assert kinds(text, {"S1": "the top tools"}) == [
        ("unsupported", "## Top 5 tools [S1]"), ("unsupported", "Picks for 2031: [S1]"),
        ("uncited", "**Top 3:** OpenCode, Kimi, Aider"), ("uncited", "#1 pick is OpenCode.")]


def test_an_earlier_turns_source_resolves_but_never_supports():
    text = "The record is 1:59:30 [t1:S2]."
    earlier = lambda turn, alias: (turn, alias) == (1, "S2")  # noqa: E731
    result = check(text, sources={"S1": "1:59:30 by Sawe"}, resolves=earlier, turn=3)
    assert (result.unknown, result.unsupported) == (0, 1)
    assert "cites no passage of this turn" in result.flags[0].detail


def test_an_unknown_id_is_flagged_and_supports_nothing():
    text = "There are 12 moons [S7]. Another [t2:S1]."
    result = check(text, sources={"S1": "12 moons"}, resolves=NOWHERE, turn=3)
    assert result.unknown == 2
    assert [(f.kind, text[f.start:f.end]) for f in result.flags] == [
        ("unsupported", "There are 12 moons [S7]."), ("unknown_citation", "S7"), ("unknown_citation", "t2:S1")]


def test_the_current_turn_can_be_named_explicitly():
    assert kinds("It has 12 moons [t3:S1].", {"S1": "12 moons"}, turn=3) == []


def test_nothing_is_checked_without_sources_or_citations():
    assert check("It has 12 moons.", sources={}, resolves=NOWHERE, turn=1) is None
    assert check("It has 12 moons [S1].", sources={}, resolves=NOWHERE, turn=1).unknown == 1


def test_the_title_and_stated_dates_support_but_the_url_and_fetch_time_do_not():
    passage = Passage("https://example.org/2031/report", "Report 2029", "No numbers in the body.", False,
                      "2026-10-27T15:00:00+00:00", "2026-10-01", None)
    support = {"S1": seen(passage)}
    assert kinds("The report is from 2029 [S1].", support) == []
    assert kinds("Published 2026-10-01 [S1].", support) == []
    assert kinds("The report is from 2031 [S1].", support) == [("unsupported", "The report is from 2031 [S1].")]
    assert kinds("It was fetched at 15:00 [S1].", support) == [("unsupported", "It was fetched at 15:00 [S1].")]


def test_marker_forms():
    found = refs("a [S1][S2] b [S1, S3] c [t4:S2] d [Source 1] e [S]")
    assert [(r.turn, r.alias) for r in found] == [(None, "S1"), (None, "S2"), (None, "S1"), (None, "S3"), (4, "S2")]


# --- T19 (rules 5): citation ranges ---------------------------------------------------------------


def test_a_range_names_every_alias_in_the_firsts_turn_over_the_whole_span():
    text = "a [S2–S4] b [t3:S1-S2] c [any of S2—S3, S6] d"
    found = refs(text)
    assert [(r.turn, r.alias) for r in found] == [
        (None, "S2"), (None, "S3"), (None, "S4"), (3, "S1"), (3, "S2"), (None, "S2"), (None, "S3"), (None, "S6")]
    assert {text[r.start:r.end] for r in found[:3]} == {"S2–S4"}
    assert {text[r.start:r.end] for r in found[3:5]} == {"t3:S1-S2"}
    assert text[found[7].start:found[7].end] == "S6"


def test_a_backwards_too_wide_or_cross_turn_range_is_read_as_its_two_ends():
    text = "a [S5–S2] b [S1–S99] c [t2:S1–t4:S3] d [t2:S3–S1]"
    found = refs(text)
    assert [(r.turn, r.alias, text[r.start:r.end]) for r in found] == [
        (None, "S5", "S5"), (None, "S2", "S2"), (None, "S1", "S1"), (None, "S99", "S99"),
        (2, "S1", "t2:S1"), (4, "S3", "t4:S3"), (2, "S3", "t2:S3"), (2, "S1", "S1")]


def test_a_range_cites_its_sentence_and_its_unknown_aliases_make_one_flag():
    text = "There are 12 moons [S1–S3]. Also 7 rings [any of S2–S12]."
    result = check(text, sources={"S1": "12 moons", "S2": "seven rings", "S3": "7 rings"}, resolves=NOWHERE, turn=3)
    assert result.checked == 2 and result.unsupported == 0 and result.uncited == 0
    assert result.unknown == 9  # S4..S12
    assert [(f.kind, text[f.start:f.end], f.detail) for f in result.flags] == [
        ("unknown_citation", "S2–S12", "S4, S5, S6, S7, S8, S9, S10, S11, S12 are not sources of this turn")]


def test_a_range_in_a_sentence_end_keeps_the_sentence_whole():
    text = "It has 12 moons [S1–S2]. Next sentence."
    assert sentences(text)[0] == (0, len("It has 12 moons [S1–S2]."))


def test_a_passing_check_never_says_verified():
    result = check("It has 12 moons [S1].", sources={"S1": "12 moons"}, resolves=NOWHERE, turn=1)
    assert "verified" not in result.label().replace("is not verification", "")


# --- T8b: source mentions, abbreviation splits, echoes, today's date (DECISIONS D14) ---------------


@pytest.mark.parametrize("answer, sources", [
    ("Source S4 covers herbaria and a garden created in 1906, not that institute [S4].", {"S4": "garden of 1906"}),
    ("S1 says Saturn has the most moons but gives no count [S1].", {"S1": "Saturn has the most moons"}),
    ("Las fuentes S1 y S5 no cubren la autoría de la obra [S1][S5].", {"S1": "recepción", "S5": "influencia"}),
    ("Per t2:S1 and S3, the plaza is in Ponce [S3].", {"S3": "la plaza de Ponce"}),
])
def test_a_source_named_in_prose_is_not_a_number(answer, sources):
    assert kinds(answer, sources, resolves=lambda turn, alias: True) == []


def test_a_source_mention_neither_makes_a_sentence_uncited_nor_hides_its_other_numbers():
    assert kinds("S2 covers conifer botanists.", {"S2": "botanists"}) == []
    assert details("Source S2 says it has 12 moons [S2].", {"S2": "it has 14 moons"}) == ["not in S2: 12"]


@pytest.mark.parametrize("answer", [
    "The sources do not give the temperature at 3:17 a.m. on May 9, 1871 [S1].",
    "No cubren cuántas personas había a las 4:00 p. m. del 2 de febrero de 1888 [S1].",
    "They do not report Puerto Rico becoming the 51st U.S. state [S1].",
    "El artículo 6 establece textualmente: «I. Sucre es la Capital de Bolivia» [S1].",
    "Use a format, e.g. ISO 8601, i.e. a standard one [S1].",
])
def test_a_period_after_a_single_letter_ends_no_sentence(answer):
    assert sentences(answer) == [(0, len(answer))]


def test_the_joined_sentence_is_still_checked_against_what_it_cites():
    answer = "It opens at 9 a.m. The hall has 42 rooms [S1]."
    assert details(answer, {"S1": "The hall has 42 rooms"}) == ["not in S1: 9"]


def test_a_citation_after_a_single_letter_still_ends_its_sentence():
    assert kinds("It opens at 9 a.m. [S1] It has 42 rooms.", {"S1": "opens at 9 a.m."}) == [
        ("uncited", "It has 42 rooms.")]


@pytest.mark.parametrize("answer, asked", [
    ("The provided sources do not contain the temperature at 3:17 a.m. on May 9, 1871 [S1][S2].", ASKED),
    ("S2 covers monthly average temperatures, not a specific 1871 hourly observation. [S2]", ASKED),
    ("S1 doesn't give the 1871 value [S1].", ASKED),
    ("Las fuentes no permiten determinar cuántas personas había a las 4:00 p. m. del 2 de febrero de 1888 [S1].",
     PREGUNTA),
    ("Solo hablan de 1898, sin datos del 2 de febrero de 1888 [S1].", PREGUNTA),
])
def test_a_negated_sentence_may_echo_the_numbers_of_the_question(answer, asked):
    sources = {"S1": "Plaza Las Delicias, 1898 events", "S2": "Average high 88°F"}
    assert kinds(answer, sources, echoes=[asked]) == []
    assert kinds(answer, sources)  # without the question, the same sentence is flagged


def test_a_negated_sentence_may_echo_the_current_time_line():
    answer = "The uv source does not answer the question for October 2026; it shows Python 3.13.5 [S3]."
    assert kinds(answer, {"S3": "Installed Python 3.13.5"}, echoes=[LINE]) == []


@pytest.mark.parametrize("answer, missing", [
    ("It was recorded on May 9, 1871 [S1].", "not in S1: 9, 1871"),  # a positive claim from the question
    ("It did not reach 1872 [S1].", "not in S1: 1872"),  # negated, but not an echo
    ("It had 14 readings that day [S1].", "not in S1: 14"),  # 14 is the time line's hour; no negation
])
def test_echoes_never_support_a_positive_claim_or_a_number_nobody_gave(answer, missing):
    assert details(answer, {"S1": "San Juan climate normals"}, echoes=[ASKED, LINE]) == [missing]


@pytest.mark.parametrize("written", [
    "27 October 2026", "October 27, 2026", "27th October 2026", "27 de octubre de 2026", "2026-10-27",
    "27/10/2026", "10/27/2026",
])
def test_todays_date_written_as_a_date_supports_its_own_numbers(written):
    answer = f"As of {written}, the current prime minister is Andy Burnham [S3]."
    assert kinds(answer, {"S3": "Current role holder: Andy Burnham"}, today=[TODAY]) == []


@pytest.mark.parametrize("answer, missing", [
    ("As of 26 October 2026, the prime minister is Andy Burnham [S3].", "not in S3: 26, 2026"),  # not today
    ("In October 2026 the prime minister is Andy Burnham [S3].", "not in S3: 2026"),  # no day: not a date
])
def test_another_date_or_a_month_and_year_alone_is_still_checked(answer, missing):
    assert details(answer, {"S3": "Current role holder: Andy Burnham"}, today=[TODAY]) == [missing]


def test_rules_11_sent_url_digits_self_range_and_multibacktick_code_spans():
    from chat_harness.grounding import RULES, code_spans

    assert RULES == 11
    answer = "See the [report](https://example.com/articles/98765) [S1]."
    without_sent = check(answer, sources={"S1": "The report covers tea."}, resolves=NOWHERE, turn=3)
    with_sent = check(answer, sources={"S1": "The report covers tea."}, resolves=NOWHERE, turn=3,
                      sent_urls=["https://example.com/articles/98765"])
    assert any(f.kind == "unsupported" for f in without_sent.flags)
    assert with_sent.flags == ()

    # Self-range unknown citation [S9-S9] increments unknown once, not twice.
    self_range = check("Value [S9-S9].", sources={"S1": "None."}, resolves=NOWHERE, turn=3)
    assert self_range.unknown == 1
    assert [f.kind for f in self_range.flags] == ["unknown_citation"]

    # CommonMark multi-backtick inline code spans allow inner shorter backtick runs.
    text = "Run ``code ` [S9]`` and [S1]."
    spans = code_spans(text)
    assert len(spans) == 1 and text[spans[0][0]:spans[0][1]] == "``code ` [S9]``"
    assert [r.alias for r in refs(text)] == ["S1"]
