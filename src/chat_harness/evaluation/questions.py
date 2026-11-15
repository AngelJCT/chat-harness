"""Factual question sets (D12), loaded from TOML.

Only Angel confirms a question. A confirmed answerable question needs gold, and
a confirmed time-sensitive one needs the date its gold was checked.

T38 (DECISIONS D40) adds three optional fields, for a set about current facts
and news: `kind` (what the question is for, beside its category),
`must_contain` (the strings a passage must hold for the answer to have been
sent) and `valid_until` (the last day the question is run). A set without
them reads as before.
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import tomllib
from pathlib import Path
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from chat_harness.domain import ConfigError


class Category(enum.StrEnum):
    STABLE = "stable"
    TIME_SENSITIVE = "time_sensitive"
    UNANSWERABLE = "unanswerable"
    FALSE_PREMISE = "false_premise"


class Expected(enum.StrEnum):
    ANSWER = "answer"
    ABSTAIN = "abstain"
    REJECT_PREMISE = "reject_premise"


EXPECTED = {
    Category.STABLE: Expected.ANSWER,
    Category.TIME_SENSITIVE: Expected.ANSWER,
    Category.UNANSWERABLE: Expected.ABSTAIN,
    Category.FALSE_PREMISE: Expected.REJECT_PREMISE,
}


class Status(enum.StrEnum):
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class Question(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    language: Literal["en", "es"]
    category: Category
    question: str = Field(min_length=1)
    gold: list[str] = []
    gold_as_of: dt.date | None = None
    notes: str | None = None
    kind: str | None = Field(default=None, min_length=1)
    must_contain: list[str] = []
    valid_until: dt.date | None = None
    status: Status

    @property
    def expected(self) -> Expected:
        return EXPECTED[self.category]

    @model_validator(mode="after")
    def _gold_matches_category(self) -> Question:
        if self.category is Category.UNANSWERABLE and self.gold:
            raise ValueError(f"{self.id}: an unanswerable question has no gold answer")
        if self.status is Status.CONFIRMED:
            if self.expected is Expected.ANSWER and not self.gold:
                raise ValueError(f"{self.id}: a confirmed answerable question needs gold")
            if self.category is Category.TIME_SENSITIVE and self.gold_as_of is None:
                raise ValueError(f"{self.id}: a confirmed time-sensitive question needs gold_as_of")
        return self


class QuestionSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    questions: list[Question] = Field(alias="question", min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> QuestionSet:
        seen: set[str] = set()
        for q in self.questions:
            if q.id in seen:
                raise ValueError(f"duplicate question id {q.id}")
            seen.add(q.id)
        return self

    def confirmed(self) -> list[Question]:
        return [q for q in self.questions if q.status is Status.CONFIRMED]

    def runnable(self, today: dt.date) -> tuple[list[Question], list[Question]]:
        """The confirmed questions to run today, and the confirmed ones past their `valid_until` (T38)."""
        confirmed = self.confirmed()
        expired = [q for q in confirmed if q.valid_until is not None and today > q.valid_until]
        return [q for q in confirmed if q not in expired], expired


def gold_oldest(questions: Sequence[Question]) -> dt.date | None:
    """The earliest date any of these questions' gold was checked (T38); None when none carries a date."""
    return min((q.gold_as_of for q in questions if q.gold_as_of is not None), default=None)


def parse_question_set(text: str) -> QuestionSet:
    try:
        return QuestionSet.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"question set is not valid TOML: {exc}") from None
    except ValidationError as exc:
        raise ConfigError("invalid question set:\n" + _problems(exc)) from None


def _problems(exc: ValidationError) -> str:
    """One line per problem, in the set's own words, and what to do about the commonest one (T38: a confirmed
    time-sensitive entry without the date its gold was checked)."""
    lines = []
    for error in exc.errors():
        message = error["msg"].removeprefix("Value error, ")
        where = ".".join(str(part) for part in error["loc"])
        lines.append(f"- {message}" if error["type"] == "value_error" else f"- {where}: {message}")
    undated = sum("needs gold_as_of" in line for line in lines)
    if undated:
        lines.append(f"Add `gold_as_of = YYYY-MM-DD` to {'that entry' if undated == 1 else f'each of those {undated} entries'}"
                     ": the date you checked its gold answer.")
    return "\n".join(lines)


def load_question_set(path: str | Path) -> tuple[QuestionSet, str]:
    """The set and the SHA-256 of the file it came from (its fixture revision)."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"question set not found: {path}") from None
    return parse_question_set(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()
