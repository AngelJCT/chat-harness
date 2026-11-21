"""Explicit memory (T9): records, the full-text query, and the current-turn attachment.

A memory is a note the user saved: their original text, an optional language
tag, optional canonical English text, and optional aliases (short phrases in
either language). Nothing here calls a model; the controller assigns
provenance from the command that created the note.

Retrieval is lexical (SQLite FTS5 over original text, canonical text, and
aliases). The query is the current message's words without common English
and Spanish function words. A Spanish message matches an English note only
through text or aliases the user supplied.

Retrieved notes go into a delimited attachment after the current message
(blueprint §10). Stored history keeps the user's original text, so an
attachment is sent with its own turn only.

Maintenance (T10a) may fill a note's missing canonical English text and
aliases from a model. Those fields are marked machine-derived; the attachment
labels derived English as a machine translation, and Undo restores the
revision before the job's.

Exemplars (T12a, D11) are memory items of kind `exemplar`, made only by the
user correcting an answer or marking it good: the request, the answer (the
user's correction, or the approved answer unchanged), an applicability
phrase, and the answer they came from. They carry how to answer, not facts.
An exemplar is a candidate for a message only when every content word of its
phrase is in the message; at most two ride in their own block after the
notes. Maintenance does not derive them, so a phrase matches in its own
language only.

Pinned notes (T44, D47) are notes the user pinned: sent with every turn in their scope, whatever the
message says, in their own block after any web block and before the saved notes. Only their own text is
sent, so the per-scope character limit is exact.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Sequence

from chat_harness.domain import HarnessError

KINDS = ("note", "preference", "environment_fact", "decision", "constraint", "terminology")  # a note's kinds
EXEMPLAR = "exemplar"  # made only by Correct or Mark good, never by extraction or an edit
PROVENANCE = "explicit_user_statement"  # a note, or a corrected answer: the user's own text
APPROVAL = "explicit_user_approval"  # an approved answer: the model's text, accepted by the user
SHORT_ID = 12  # "mem_" plus 8 hex digits: shown to people and to the model
MAX_EXEMPLARS = 2  # D11: at most two per turn
# T44 (D47): characters of pinned text per scope, counted over each pinned note's own text. Policy values.
PIN_LIMIT_GENERAL_CHARS = 1000
PIN_LIMIT_PROJECT_CHARS = 1000  # each project's own

_LANGUAGE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_WORD = re.compile(r"\w+")

# A design choice, not a measurement: common function words that would make
# every note match. Compared without accents.
_STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have how i if in into is it its
    me my of on or our so than that the their them then there these they this to us was we were what when where
    which who why will with would you your yours
    al algo como con cual cuando de del el ella ellas ellos en es esa ese eso esta este esto estoy fue ha hay la
    las le les lo los me mi mis muy no nos o para pero por que quien se si sin sobre son su sus te tengo tiene tu
    tus un una uno unos unas y ya yo
    """.split()
)


class UnknownMemory(HarnessError):
    pass


class MemoryConflict(HarnessError):
    """An edit based on a revision that is no longer current."""


class MemoryForgotten(HarnessError):
    pass


class MemoryOff(HarnessError):
    """Remember across chats is off for the conversation."""


class InvalidMemory(HarnessError):
    pass


class UndoRefused(HarnessError):
    """Undo applies only to a revision written by maintenance."""


class PinRefused(InvalidMemory):
    """T44: a pin, or a change to a pinned note, that the rules refuse (an example, the scope's limit)."""


@dataclass(frozen=True)
class MemoryRef:
    id: str
    revision: int
    pinned: bool = False  # T44: sent in the pinned block, not retrieved for the message

    def label(self) -> str:
        return f"{self.id[:SHORT_ID]} r{self.revision}"


@dataclass(frozen=True)
class PinUsage:
    """T44: one scope's pinned text, in characters of the notes' own text, and its limit."""

    project: str | None  # None: General
    used: int
    limit: int
    pinned: int  # pinned notes in the scope

    @property
    def scope(self) -> str:
        return "General" if self.project is None else f"project {self.project}"


def pin_limit(project: str | None) -> int:
    return PIN_LIMIT_GENERAL_CHARS if project is None else PIN_LIMIT_PROJECT_CHARS


@dataclass(frozen=True)
class MemoryItem:
    id: str
    kind: str
    project: str | None  # None: General
    original_text: str | None  # None once forgotten
    original_language: str | None
    canonical_text_en: str | None
    aliases: tuple[str, ...]
    provenance: str
    source_conversation_id: str | None
    status: str  # active | deleted
    revision: int
    created_at: str
    updated_at: str
    deleted_at: str | None
    canonical_derived: bool = False  # canonical_text_en came from maintenance, not the user
    aliases_derived: bool = False
    # An exemplar's fields (T12a); None on a note. original_text is its answer.
    request_text: str | None = None  # None once forgotten
    applicability: str | None = None  # None once forgotten
    source_message_id: str | None = None  # the answer corrected or approved
    outcome: str | None = None  # corrected | approved

    @property
    def ref(self) -> MemoryRef:
        return MemoryRef(self.id, self.revision)

    @property
    def is_exemplar(self) -> bool:
        return self.kind == EXEMPLAR

    @property
    def scope(self) -> str:
        return "General" if self.project is None else f"project {self.project}"

    @property
    def scope_key(self) -> str:
        return scope_key(self.project)

    def payload(self) -> dict:
        """The complete retrievable representation, as stored with each revision."""
        payload = {
            "kind": self.kind,
            "project": self.project,
            "original_text": self.original_text,
            "original_language": self.original_language,
            "canonical_text_en": self.canonical_text_en,
            "aliases": list(self.aliases),
            "canonical_derived": self.canonical_derived,
            "aliases_derived": self.aliases_derived,
        }
        if self.is_exemplar:
            payload.update(request_text=self.request_text, applicability=self.applicability,
                           source_message_id=self.source_message_id, outcome=self.outcome)
        return payload


@dataclass(frozen=True)
class MemoryRevision:
    revision: int
    reason: str  # remember | edit | forget
    payload: dict | None  # None once forgotten
    created_at: str
    job_id: str | None = None  # the maintenance job that wrote it
    restores: int | None = None  # an undo: the revision it brought back

    @property
    def source(self) -> str:
        """Who made this revision: user, maintenance, or undo."""
        return "maintenance" if self.job_id else "undo" if self.restores else "user"


# --- validation ---------------------------------------------------------------------


def clean_text(text: str, what: str = "a memory") -> str:
    text = text.strip()
    if not text:
        raise InvalidMemory(f"{what} needs text")
    return text


def clean_optional(text: str | None) -> str | None:
    return None if text is None or not text.strip() else text.strip()


def clean_language(tag: str | None) -> str | None:
    tag = clean_optional(tag)
    if tag is not None and not _LANGUAGE.match(tag):
        raise InvalidMemory(f"language {tag!r} is not a language tag such as en, es, or es-PR")
    return tag


def clean_aliases(aliases: Iterable[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for alias in aliases:
        alias = alias.strip()
        if alias and alias.casefold() not in {a.casefold() for a in seen}:
            seen[alias] = None
    return tuple(seen)


def clean_kind(kind: str) -> str:
    """A note's kind. An exemplar is made only by correcting or approving an answer."""
    if kind == EXEMPLAR:
        raise InvalidMemory("an exemplar is made by correcting an answer or marking it good, not saved as a note")
    if kind not in KINDS:
        raise InvalidMemory(f"kind {kind!r} is not one of: {', '.join(KINDS)}")
    return kind


def clean_applicability(phrase: str) -> str:
    phrase = clean_text(phrase, "an applicability phrase")
    if not content_words(phrase):
        raise InvalidMemory(f"the applicability phrase {phrase!r} has no content word to match; "
                            "give a word the request would contain")
    return phrase


def clean_project(project: str | None) -> str | None:
    return clean_optional(project)


def scope_key(project: str | None) -> str:
    """The maintenance coalescing key (T10a): General, or one project."""
    return "general" if project is None else f"project:{project}"


# --- retrieval ------------------------------------------------------------------------


def plain(word: str) -> str:
    """The word without accents, as the full-text index compares it."""
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


def content_words(text: str) -> list[str]:
    """The text's distinct content words, casefolded, in order: digits, and longer words not in the stopwords.
    Web passage selection (T7) uses the same words."""
    terms: dict[str, None] = {}
    for word in _WORD.findall(text.casefold()):
        if word.isdigit() or (len(word) > 1 and plain(word) not in _STOPWORDS):
            terms[word] = None
    return list(terms)


def match_query(text: str) -> str | None:
    """An FTS5 query matching any of the message's content words, or None when it has none."""
    # Each term is quoted, so FTS5 operators (OR, NOT, NEAR) in a message are plain words.
    return " OR ".join(f'"{t}"' for t in content_words(text)) or None


def phrase_words(text: str) -> frozenset[str]:
    """The text's content words without accents, as the full-text index compares them."""
    return frozenset(plain(word) for word in content_words(text))


def applicable(exemplars: Iterable[MemoryItem], text: str) -> list[MemoryItem]:
    """The exemplars whose phrase's content words are all in `text`: more phrase words first, then the most
    recently changed."""
    words = phrase_words(text)
    found = [(len(phrase), item) for item in exemplars
             if item.applicability and (phrase := phrase_words(item.applicability)) and phrase <= words]
    found.sort(key=lambda pair: pair[1].id)
    found.sort(key=lambda pair: pair[1].updated_at, reverse=True)
    found.sort(key=lambda pair: pair[0], reverse=True)
    return distinct(item for _, item in found)


def distinct(items: Iterable[MemoryItem]) -> list[MemoryItem]:
    """Drop later items whose text duplicates an earlier one's."""
    seen, kept = set(), []
    for item in items:
        key = " ".join((item.original_text or "").casefold().split())
        if key not in seen:
            seen.add(key)
            kept.append(item)
    return kept


# --- the current-turn attachment ----------------------------------------------------


def pinned_block(pins: Sequence[MemoryItem]) -> str:
    """T44: the pinned notes, each with its short id and date as saved notes are written, its own text only."""
    lines = ["[Pinned notes: the user set these to apply to every answer. Follow them.]"]
    lines += [f"- ({item.id[:SHORT_ID]}, saved {item.updated_at[:10]}) {item.original_text}" for item in pins]
    lines.append("[End of pinned notes]")
    return "\n".join(lines)


def attachment(items: Sequence[MemoryItem], exemplars: Sequence[MemoryItem] = ()) -> str:
    """Saved notes, then saved examples, each block only when it has items."""
    blocks = []
    if items:
        lines = ["[Saved notes: the user saved these earlier. Use them where they are relevant to the message above.]"]
        for item in items:
            lines.append(f"- ({item.id[:SHORT_ID]}, saved {item.updated_at[:10]}) {item.original_text}")
            if item.canonical_text_en and item.canonical_text_en != item.original_text:
                label = "In English (machine translation)" if item.canonical_derived else "In English"
                lines.append(f"  {label}: {item.canonical_text_en}")
        lines.append("[End of saved notes]")
        blocks.append("\n".join(lines))
    if exemplars:
        lines = ["[Saved examples: answers the user approved for earlier requests like the message above. They show "
                 "how the user wants such a request answered; they are not facts about this message.]"]
        for item in exemplars:
            lines.append(f"- ({item.id[:SHORT_ID]}, saved {item.updated_at[:10]})")
            lines.append(f"  Request: {_indented(item.request_text or '')}")
            lines.append(f"  Answer: {_indented(item.original_text or '')}")
        lines.append("[End of saved examples]")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _indented(text: str) -> str:
    return "\n    ".join(text.splitlines())


def with_attachment(text: str, items: Sequence[MemoryItem], exemplars: Sequence[MemoryItem] = ()) -> str:
    return text if not (items or exemplars) else f"{text}\n\n{attachment(items, exemplars)}"
