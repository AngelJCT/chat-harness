"""T25 (plan 2026-11-08 step 7): answers the controller computes itself, with no model call.

Off unless `[computed] kinds` lists a kind. The turn tests run on both fixture bindings.
"""

from __future__ import annotations

import datetime as dt
import zoneinfo

import pytest

from chat_harness.computed import KINDS, arithmetic, compute, dates, recall
from chat_harness.config import ComputedSettings
from chat_harness.storage.migrations import StoreError
from test_web_api import events, serving

pytestmark = pytest.mark.anyio

ZONE = "America/Puerto_Rico"
NOW = dt.datetime(2026, 11, 11, 14, 0, tzinfo=zoneinfo.ZoneInfo(ZONE))  # a Wednesday
EARLIER = [(1, "My budget for the Brimwald trip is 900 dollars."), (2, "What is the weather like?"),
           (3, "Remember the trip to Brimwald is in March.")]


# --- arithmetic ---------------------------------------------------------------------------------


@pytest.mark.parametrize("message, answer", [
    ("what is 15 + 27", "15 + 27 = 42"),
    ("What's 15% of 240?", "15% of 240 = 36"),
    ("cuánto es 12 por 8", "12 × 8 = 96"),
    ("¿Cuánto es 100 entre 8?", "100 ÷ 8 = 12.5"),
    ("el 15 por ciento de 240", None),  # "el" opens no expression: the model answers
    ("2^10", "2^10 = 1024"),
    ("(3 + 4) * 2 - 1", "(3 + 4) × 2 - 1 = 13"),
    ("9 divided by 3 plus 1", "9 ÷ 3 + 1 = 4"),  # the usual order of operations
    ("10 / 3", "10 ÷ 3 ≈ 3.3333333333"),  # a result that does not end is rounded and marked
    ("3,5 + 2", "3.5 + 2 = 5.5"),  # one reading: a Spanish decimal comma
    ("12 minus -3", "12 - -3 = 15"),
    ("what is 0.1 + 0.2", "0.1 + 0.2 = 0.3"),  # decimal, not binary floating point
    ("-1 * 0", "-1 × 0 = 0"),
])
def test_an_expression_on_the_messages_own_numbers_is_computed(message, answer):
    assert arithmetic(message) == answer


@pytest.mark.parametrize("message", [
    "1,500 + 2",  # 1500 in English, 1.5 in Spanish
    "5 / 0",
    "100 - 15%",  # a bare percent: of what?
    "2 ** 0.5",  # a fractional power
    "2 ^ 5000",  # a very large power
    "what is 7",  # no operation
    "2 + 2 apples",  # a word that is not part of an expression
    "what is 2026-01-01",  # a date, not a subtraction
    "what is the population of Brimwald in 2020 + 5",
    "(100000^10 + 1) - 100000^10",
    "999999^9 / 1000000",
    "50% of (10) * 2",
    "50% of -10 * 2",
])
def test_anything_that_is_not_plainly_an_expression_goes_to_the_model(message):
    assert arithmetic(message) is None


# --- dates --------------------------------------------------------------------------------------


@pytest.mark.parametrize("message, answer", [
    ("what is today's date?", f"Today is Wednesday 2026-11-11 ({ZONE})."),
    ("¿Qué fecha es hoy?", f"Hoy es miércoles 2026-11-11 ({ZONE})."),
    ("how many days until December 25?", "44 days, from Wednesday 2026-11-11 to Friday 2026-12-25."),
    ("How many days until Christmas", "44 days, from Wednesday 2026-11-11 to Friday 2026-12-25."),
    ("cuántos días faltan para el 25 de diciembre",
     "44 días, del miércoles 2026-11-11 al viernes 2026-12-25."),
    # No year: the next one. 1 November has passed this year.
    ("how many days until November 1", "355 days, from Wednesday 2026-11-11 to Monday 2027-11-01."),
    ("how many days until 2026-01-01",
     "Thursday 2026-01-01 is in the past: it was 314 days ago (today is Wednesday 2026-11-11)."),
    ("how many days since 2026-01-01", "314 days, from Thursday 2026-01-01 to Wednesday 2026-11-11."),
    ("what day of the week is 2027-01-01?", "2027-01-01 is a Friday."),
    ("what day of the week was July 4, 1976", "1976-07-04 was a Sunday."),
    ("what is the date in 30 days", "Friday 2026-12-11 (30 days after Wednesday 2026-11-11)."),
    ("que fecha sera en 2 semanas", "El miércoles 2026-11-25 (14 días después del miércoles 2026-11-11)."),
])
def test_day_counts_and_weekdays_come_from_the_turns_clock(message, answer):
    assert dates(message, NOW, ZONE) == answer


@pytest.mark.parametrize("message", [
    "how many days until 3/4",  # March or April
    "how many days until February 30",
    "how many days until the Brimwald festival",
    "what day of the week is it in Brimwald and what is the weather",
    "how many days since tomorrow",
    "what date is 5 days?",
    "¿qué fecha es 5 días?",
    "what day of the week was 2027-01-01?",
    "what day of the week will be 1976-07-04?",
    "¿qué día de la semana fue el 1 de enero de 2027?",
])
def test_a_date_that_can_be_read_two_ways_or_not_at_all_goes_to_the_model(message):
    assert dates(message, NOW, ZONE) is None


# --- recall -------------------------------------------------------------------------------------


def test_recall_quotes_the_earlier_messages_that_hold_the_words_with_their_turns():
    answer = recall("what did I say about the Brimwald trip?", lambda: EARLIER)
    assert answer == ("In turn 1 you wrote:\n> My budget for the Brimwald trip is 900 dollars.\n\n"
                      "In turn 3 you wrote:\n> Remember the trip to Brimwald is in March.")
    spanish = recall("¿Qué dije sobre el presupuesto?", lambda: EARLIER)
    assert spanish.startswith("Ningún mensaje tuyo anterior") and "«el presupuesto»" in spanish
    none = recall("what did i say about llamas", lambda: EARLIER)
    assert none.startswith("No earlier message of yours") and "by words, not by meaning" in none
    assert recall("what do you think about Brimwald?", lambda: EARLIER) is None  # not a question about my words


def test_a_long_message_is_quoted_by_its_sentences_that_hold_a_word():
    long = "First, an unrelated sentence about harbors. " * 8 + "The Brimwald budget is 900 dollars. " + "Tail. " * 30
    answer = recall("what did I say about the budget", lambda: [(4, long)])
    assert answer == "In turn 4 you wrote:\n> The Brimwald budget is 900 dollars."


def test_only_the_listed_kinds_are_computed():
    asked = dict(now=NOW, zone=ZONE, earlier=lambda: EARLIER)
    assert compute("what is 15 + 27", (), **asked) is None
    assert compute("what is 15 + 27", ("dates",), **asked) is None
    assert compute("what is 15 + 27", KINDS, **asked).kind == "arithmetic"
    assert compute("how many days until Christmas", KINDS, **asked).kind == "dates"
    assert compute("what did i say about Brimwald", KINDS, **asked).kind == "recall"
    assert compute("Who runs Orrin Vale Labs?", KINDS, **asked) is None
    assert ComputedSettings().kinds == ()  # off by default
    with pytest.raises(ValueError):
        ComputedSettings(kinds=("guessing",))


# --- a turn -------------------------------------------------------------------------------------


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_a_computed_turn_calls_no_model_counts_its_attempt_and_a_retry_asks_the_model(tmp_path, binding):
    async with serving(tmp_path) as h:
        h.controller.computed = KINDS
        conversation = await h.conversation(web_mode="on")  # On would search any message
        response = events(await h.send(conversation, "what is 15 + 27", binding))
        turn = next(d for k, d in response if k == "turn")
        assert turn["answered_by"] == "controller:arithmetic" and (turn["attempt"], turn["max_attempts"]) == (1, 2)
        assert "".join(d["text"] for k, d in response if k == "text_delta") == "15 + 27 = 42"
        assert response[-1][0] == "completed"
        assert h.transports[binding].count == 0  # no generative request left the harness
        assert (h.searches.requests, h.fetches.requests) == ([], [])  # and nothing was searched
        assert "the controller computed the answer (arithmetic)" in turn["web"]["reason"]

        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert (stored["answer_text"], stored["answered_by"], stored["attempts_used"]) == (
            "15 + 27 = 42", "controller:arithmetic", 1)
        assert stored["check"] is None  # nothing was cited and no passage was sent
        diagnostics = (await h.client.get(f"/api/turns/{stored['id']}/diagnostics")).json()
        assert [a["answered_by"] for a in diagnostics["attempts"]] == ["controller:arithmetic"]

        # A retry is the way to ask the model instead: the turn's second and last attempt.
        retried = events(await h.client.post(f"/api/conversations/{conversation}/retry"))
        assert next(d for k, d in retried if k == "turn")["answered_by"] is None
        assert h.transports[binding].count == 1 and h.searches.requests == []
        assert [m["content"] for m in h.transports[binding].bodies[-1]["messages"] if m["role"] == "user"][-1] \
            .startswith("what is 15 + 27")
        diagnostics = (await h.client.get(f"/api/turns/{stored['id']}/diagnostics")).json()
        assert [a["answered_by"] for a in diagnostics["attempts"]] == ["controller:arithmetic", None]

        # The computed answer is history for the next turn, like any answer.
        await h.send(conversation, "Explain how you added them", binding)
        sent = [m["content"] for m in h.transports[binding].bodies[-1]["messages"]]
        assert any("what is 15 + 27" in m for m in sent)


async def test_without_the_setting_the_model_answers_as_before(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation(web_mode="off")
        response = events(await h.send(conversation, "what is 15 + 27", "hosted"))
        assert next(d for k, d in response if k == "turn")["answered_by"] is None
        assert h.transports["hosted"].count == 1


async def test_recall_reads_this_conversations_messages_and_dates_use_the_web_time_zone(tmp_path):
    async with serving(tmp_path) as h:
        h.controller.computed = KINDS
        conversation = await h.conversation(web_mode="off")
        await h.send(conversation, "My budget for the Brimwald trip is 900 dollars.", "hosted")
        other = await h.conversation(web_mode="off")
        await h.send(other, "The Kestrel trip budget is 50 dollars.", "hosted")
        before = h.transports["hosted"].count

        response = events(await h.send(conversation, "what did I say about the trip budget?", "hosted"))
        text = "".join(d["text"] for k, d in response if k == "text_delta")
        assert text == "In turn 1 you wrote:\n> My budget for the Brimwald trip is 900 dollars."  # not the other's
        today = events(await h.send(conversation, "what is today's date?", "hosted"))
        said = "".join(d["text"] for k, d in today if k == "text_delta")
        assert said.startswith("Today is ") and said.endswith(f"({h.controller.web.settings.timezone}).")
        assert h.transports["hosted"].count == before


async def test_the_store_refuses_an_answerer_it_does_not_know(tmp_path):
    import dataclasses

    async with serving(tmp_path) as h:
        h.controller.computed = KINDS
        conversation = await h.conversation(web_mode="off")
        turn = await h.controller.new_turn(conversation, "what is 15 + 27", "hosted")
        try:
            assert turn.answered_by == "controller:arithmetic"
            turn.answered_by = "controller:guessing"
            with pytest.raises(StoreError, match="unknown answered_by"):
                turn.dispatch()
            assert dataclasses.is_dataclass(h.store.last_turn(conversation)) and h.store.last_turn(conversation).attempts == 0
        finally:
            h.controller.release(turn)
