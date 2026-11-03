"""Factual question sets (D12), loaded from TOML.

Only Angel confirms a question. A confirmed answerable question needs gold, and
a confirmed time-sensitive one needs the date its gold was checked.
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import tomllib
from pathlib import Path
from typing import Literal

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


def parse_question_set(text: str) -> QuestionSet:
    try:
        return QuestionSet.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"question set is not valid TOML: {exc}") from None
    except ValidationError as exc:
        raise ConfigError(f"invalid question set:\n{exc}") from None


def load_question_set(path: str | Path) -> tuple[QuestionSet, str]:
    """The set and the SHA-256 of the file it came from (its fixture revision)."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"question set not found: {path}") from None
    return parse_question_set(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()
