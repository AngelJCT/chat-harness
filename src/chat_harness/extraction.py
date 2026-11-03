"""Candidate extraction (T10b): cue rules, the call, its reply, and the checks on each candidate.

Only the user's own messages are read. When a message is stored in a
conversation with Remember across chats on, deterministic cue rules (English
and Spanish, case and accents folded, whole words) decide whether it is
queued; Suggest notes queues the rest of a conversation. The extractor sees
the message alone: no answer, no history, no memory.

The reply is the line `None`, or blocks of `Note:` and `Kind:` lines,
validated here. It has no provenance, scope, or confidence field: the
controller assigns those from where the text came from, and a candidate
becomes a note only when the user accepts it. A candidate with a number that
is not in the message is dropped (D8's digit rule), and so are exact
duplicates of notes or candidates and copies of rejected text (checked when
the job commits, in storage/extraction.py).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from chat_harness.domain import FinishReason, Message, Role
from chat_harness.grounding import numbers, values
from chat_harness.memory import KINDS

# Design choices, not measurements: what a valid reply may hold.
MAX_NOTE_CHARS = 500

# UNVERIFIED: how many of the messages worth a note these phrases catch (recall), and how many they
# queue for nothing. A policy list: each category covers at least the phrases in the T10b brief.
# Matched against the message with case and accents folded and straight apostrophes; `…` in a
# phrase is one to four words.
CUES: dict[str, tuple[str, ...]] = {
    "remember": (
        "remember", "don't forget", "do not forget", "keep in mind", "note that",
        "recuerda", "recuerdame", "acuerdate", "no olvides", "ten en cuenta", "toma nota",
    ),
    "preference": (
        "from now on", "always", "never", "i prefer", "i'd rather", "i like", "i don't like", "i do not like",
        "i hate", "de ahora en adelante", "a partir de ahora", "siempre", "nunca", "prefiero", "me gusta",
        "no me gusta", "odio",
    ),
    "self_fact": (
        "my … is", "my … are", "i live", "i work", "i use", "mi … es", "mis … son", "vivo", "trabajo", "uso",
    ),
    "correction": (
        "actually", "that's wrong", "that is wrong", "i meant", "en realidad", "eso no es", "me referia",
    ),
    "decision": (
        "let's go with", "let us go with", "we'll use", "we will use", "we decided", "i've decided",
        "i have decided", "vamos con", "usaremos", "decidimos", "he decidido",
    ),
}


def _fold(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return plain.casefold().replace("’", "'").replace("‘", "'")


def _phrase(phrase: str) -> str:
    words = [r"[\w']+(?:\s+[\w']+){0,3}" if w == "…" else re.escape(w) for w in phrase.split()]
    return r"(?<![\w'])" + r"\s+".join(words) + r"(?![\w'])"


_CUE_PATTERNS = {category: re.compile("|".join(_phrase(p) for p in phrases)) for category, phrases in CUES.items()}


def cue(text: str) -> str | None:
    """The first cue category the message matches, or None."""
    folded = _fold(text)
    return next((category for category, pattern in _CUE_PATTERNS.items() if pattern.search(folded)), None)


# --- the call -----------------------------------------------------------------------------------

# UNVERIFIED: that a ~9B model follows this format and leaves out tentative statements.
SYSTEM = (
    "You read one message that a person wrote to an assistant, and list what in it is worth remembering "
    "about that person for later conversations: facts about themselves or their setup, preferences, standing "
    "instructions, and decisions they state as settled. Write each one close to their own words, in the "
    "language of the message, as a short sentence that makes sense on its own. Leave out questions, requests "
    "for a one-off task, things they are only considering or might do, and anything that is not about them or "
    "their work. List at most {limit}.\n"
    "If nothing qualifies, reply with the single line: None\n"
    "Otherwise reply with one block of two lines per item, and nothing else:\n"
    "Note: <the item>\n"
    "Kind: <one of " + ", ".join(KINDS) + ">"
)


def prompt(text: str, *, limit: int) -> tuple[Message, ...]:
    return Message(Role.SYSTEM, SYSTEM.format(limit=limit)), Message(Role.USER, f"Message:\n{text}")


# --- the reply ----------------------------------------------------------------------------------


class InvalidReply(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Proposal:
    text: str
    kind: str


@dataclass(frozen=True)
class Reply:
    proposals: tuple[Proposal, ...]  # at most the limit, in the reply's order
    over_limit: int  # blocks after the limit, dropped


_DECOR = r"[\s*_#>\-•]*"
_TAG_LINE = re.compile(rf"^{_DECOR}([A-Za-z][A-Za-z _-]{{0,30}}?)[\s*_]*:[\s*_]*(.*?)[\s*_]*$")
_NONE = re.compile(rf"^{_DECOR}none[\s*_.]*$", re.IGNORECASE)
_FENCE = re.compile(r"^\s*```\w*\s*$")
_QUOTES = "\"'“”‘’«»`"


def parse(text: str, finish_reason: FinishReason | None = None, *, limit: int) -> Reply:
    """The reply's blocks. Blank lines and code fences are ignored; any other line must be a `Note:` or a
    `Kind:` line, each note followed by its kind, or the reply is the single line `None`."""
    if finish_reason is FinishReason.LENGTH:
        raise InvalidReply("cut off at max_output_tokens")
    lines = [line for line in text.splitlines() if line.strip() and not _FENCE.match(line)]
    if not lines:
        raise InvalidReply("the reply is empty")
    if len(lines) == 1 and _NONE.match(lines[0]):
        return Reply((), 0)
    blocks: list[Proposal] = []
    note: str | None = None
    for line in lines:
        match = _TAG_LINE.match(line)
        if match is None:
            raise InvalidReply("a line that is not a Note: or Kind: line" if not _NONE.match(line)
                               else "None given together with notes")
        tag, value = match.group(1).strip().lower(), match.group(2).strip()
        if tag == "note":
            if note is not None:
                raise InvalidReply("a Note: line without its Kind: line")
            note = value.strip(_QUOTES + " ")
            if not normalize(note):
                raise InvalidReply("an empty Note: line")
            if len(note) > MAX_NOTE_CHARS:
                raise InvalidReply(f"a Note: line over {MAX_NOTE_CHARS} characters")
        elif tag == "kind":
            if note is None:
                raise InvalidReply("a Kind: line without a Note: line")
            kind = "_".join(value.strip(_QUOTES + " .").lower().replace("-", " ").split())
            if kind not in KINDS:
                raise InvalidReply("a Kind: line that is not one of the memory kinds")
            blocks.append(Proposal(note, kind))
            note = None
        else:
            raise InvalidReply(f"a {tag.capitalize()}: line; only Note: and Kind: lines are allowed")
    if note is not None:
        raise InvalidReply("a Note: line without its Kind: line")
    return Reply(tuple(blocks[:limit]), max(0, len(blocks) - limit))


# --- checks on each candidate -------------------------------------------------------------------


def grounded(note: str, message: str) -> bool:
    """Every number in the note can be read as a number in the message (D8's digit rule)."""
    found = values(message)
    return all(readings & found for readings in numbers(note))


_TRAILING = ".,;:!?…。" + _QUOTES


def normalize(text: str) -> str:
    """The form compared for exact duplicates: NFKC, case folded, whitespace collapsed, trailing
    punctuation removed."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(_TRAILING + " ")
