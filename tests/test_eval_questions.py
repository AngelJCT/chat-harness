"""Question-set validation: confirmation rules and the committed candidate set."""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation.questions import load_question_set, parse_question_set

ROOT = Path(__file__).resolve().parent.parent


def entry(**fields) -> str:
    base = {"id": "en-x-01", "language": "en", "category": "stable", "question": "Q?", "status": "candidate"}
    base.update(fields)
    body = "\n".join(f"{k} = {_toml(v)}" for k, v in base.items())
    return f"[[question]]\n{body}\n"


def _toml(value) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(f'"{v}"' for v in value) + "]"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return f'"{value}"'


def test_committed_set_loads():
    # Who confirmed an entry is recorded in the file's comments, not checkable here (D12: Angel confirms).
    question_set, sha256 = load_question_set(ROOT / "evals/factual/questions.toml")

    assert len(question_set.questions) == 40
    assert {q.language for q in question_set.questions} == {"en", "es"}
    assert len(sha256) == 64


def test_confirmed_answerable_question_needs_gold():
    with pytest.raises(ConfigError, match="needs gold"):
        parse_question_set(entry(status="confirmed"))

    assert len(parse_question_set(entry(status="confirmed", gold=["W"])).confirmed()) == 1


def test_confirmed_time_sensitive_question_needs_the_date_its_gold_was_checked():
    import datetime as dt

    with pytest.raises(ConfigError, match="gold_as_of"):
        parse_question_set(entry(category="time_sensitive", status="confirmed", gold=["X"]))

    parse_question_set(entry(category="time_sensitive", status="confirmed", gold=["X"], gold_as_of=dt.date(2026, 10, 24)))


def test_unanswerable_question_cannot_carry_gold():
    with pytest.raises(ConfigError, match="no gold"):
        parse_question_set(entry(category="unanswerable", gold=["1901"]))


def test_duplicate_ids_and_unknown_keys_are_rejected():
    with pytest.raises(ConfigError, match="duplicate"):
        parse_question_set(entry() + entry())
    with pytest.raises(ConfigError, match="answer_key"):
        parse_question_set(entry(answer_key="W"))
