"""Citations and the D8 grounding check (T8). Deterministic; no model call.

A citation marker is `[S2]`, `[S1][S3]`, `[S1, S3]`, or `[t4:S2]`. A bare
`S<k>` is the current turn's alias; `t<n>:S<k>` names turn n of the same
conversation. A reference resolves when that alias was sent in that turn;
anything else is unknown.

The check splits an answer into sentences at line breaks and at `.`, `!`, or
`?` followed by space; citation markers right after a sentence's end belong to
it, and a citation covers only its own sentence. A `.` right after a single
letter (one not part of a longer word: "a.m.", "p. m.", "U.S.", "«I.") ends no
sentence unless a citation marker follows it (T8b).

Every number in a sentence (digits with `.` or `,` between them; the parts of
times and dates count separately; a Markdown list number does not, and neither
does a source mention like `S4` or `t3:S2` outside a marker) is compared by
value under both English and Spanish separators, so 1,009 matches 1.009 and
7.25 matches 7,25, but 3.15 does not match 315.

- A cited sentence is checked. It is unsupported when one of its numbers is in
  none of the texts the model saw for the current-turn sources it cites
  (title, stated dates, passage). An earlier turn's source or an unknown id
  has no text in this prompt, so it never supports anything. Two exceptions
  (DECISIONS D14): in a sentence with a negation word, a number from the
  turn's message or current-time line is supported, since such a sentence
  states what a source lacks; and today's date written as a date supports its
  own numbers in any sentence.
- A sentence with a number and no citation is uncited, unless it is a
  heading or a label (DECISIONS D16). A heading is a sentence on a line that
  starts with one to six `#` and a space. A label is a sentence that ends its
  line with a colon, before any closing `*` or `_` ("**Top 3 picks:**",
  "Here are the top tools for 2026:"). A cited heading or label is checked.

Passing means "no mismatched numbers", never "verified". The splitter, the
negation words, and the matching are design choices, not measurements: a
sentence that really ends in a single letter joins the next, the order of a
time's parts is not compared, and a number in an uncited heading or label is
never checked.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Collection, Mapping, Sequence

RULES = 3  # the D8 rules version: 1 is T8's, 2 adds T8b's (DECISIONS D14), 3 skips uncited headings and labels (D16)

_REF = r"(?:t\d+:)?S\d+"
MARKER = re.compile(rf"\[\s*{_REF}\s*(?:[,;]\s*{_REF}\s*)*\]")
_REF_IN = re.compile(rf"(?:t(\d+):)?S(\d+)")
_MENTION = re.compile(rf"(?<!\w){_REF}(?!\w)")  # a source named in prose: not a number
_SENTENCE_END = re.compile(rf"[.!?]+[\"'”’»)]*(?:\s*{MARKER.pattern})*(?=\s|$)")
_LIST_NUMBER = re.compile(r"^\s*(?:[-*+]\s+)?\d+[.)]\s+")
_HEADING = re.compile(r"[ \t]{0,3}#{1,6}[ \t]")  # a Markdown heading line opens with this
_LABEL_END = re.compile(r":[*_]*$")  # a label ends its line with a colon, before any closing emphasis
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_GROUPED = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")  # 1 000 000 with no-break or thin spaces
_LETTER = re.compile(r"[^\W\d_]")
_NEGATION = re.compile(
    r"(?<!\w)(?:not|no|never|none|nor|neither|without|cannot|\w+n['’]t"  # English
    r"|ni|nunca|jamás|ningún|ninguno|ninguna|sin|tampoco|nada)(?!\w)",  # Spanish
    re.IGNORECASE,
)
_MONTHS = {
    1: ("january", "enero"), 2: ("february", "febrero"), 3: ("march", "marzo"), 4: ("april", "abril"),
    5: ("may", "mayo"), 6: ("june", "junio"), 7: ("july", "julio"), 8: ("august", "agosto"),
    9: ("september", "septiembre", "setiembre"), 10: ("october", "octubre"), 11: ("november", "noviembre"),
    12: ("december", "diciembre"),
}


@dataclass(frozen=True)
class Ref:
    """One reference inside a marker: its span in the answer, the turn it names, and its alias."""

    start: int
    end: int
    turn: int | None  # None: the current turn
    alias: str  # S<k>

    def label(self, current: int | None = None) -> str:
        return self.alias if self.turn is None or self.turn == current else f"t{self.turn}:{self.alias}"


@dataclass(frozen=True)
class Flag:
    start: int  # a span of the answer text
    end: int
    kind: str  # unsupported | uncited | unknown_citation
    detail: str


@dataclass(frozen=True)
class Check:
    checked: int  # cited sentences
    unsupported: int
    uncited: int
    unknown: int  # citations that resolve to no source
    flags: tuple[Flag, ...]

    def label(self) -> str:
        return (f"number check: {self.checked} cited sentence{'s' if self.checked != 1 else ''} checked, "
                f"{self.unsupported} unsupported, {self.uncited} uncited, {self.unknown} unknown "
                f"citation{'s' if self.unknown != 1 else ''} (digits only; passing is not verification)")


def refs(text: str) -> list[Ref]:
    """Every reference in the text's citation markers, in order."""
    found = []
    for marker in MARKER.finditer(text):
        for ref in _REF_IN.finditer(marker.group(0)):
            turn = None if ref.group(1) is None else int(ref.group(1))
            found.append(Ref(marker.start() + ref.start(), marker.start() + ref.end(), turn, f"S{ref.group(2)}"))
    return found


def sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans, trimmed of surrounding whitespace."""
    spans = []
    offset = 0
    for line in text.splitlines(keepends=True):
        start = 0
        listed = _LIST_NUMBER.match(line)  # "1. " opens a list item; it does not end a sentence
        for end in _SENTENCE_END.finditer(line, listed.end() if listed else 0):
            if _after_single_letter(line, end):
                continue
            spans.append((offset + start, offset + end.end()))
            start = end.end()
        spans.append((offset + start, offset + len(line)))
        offset += len(line)
    trimmed = []
    for start, end in spans:
        piece = text[start:end]
        if piece.strip():
            lead = len(piece) - len(piece.lstrip())
            trimmed.append((start + lead, start + len(piece.rstrip())))
    return trimmed


def _heading_or_label(text: str, start: int, end: int) -> bool:
    """The sentence is on a Markdown heading line, or ends its line with a colon: it introduces what follows."""
    line_start = text.rfind("\n", 0, start) + 1
    return bool(_HEADING.match(text, line_start) or _LABEL_END.search(text[start:end]))


def _after_single_letter(line: str, end: re.Match[str]) -> bool:
    """A bare `.` after a letter that no word character precedes ("a.m.", "p. m.", "U.S.", "«I."): no end."""
    at = end.start()
    return (end.group(0) == "." and at >= 1 and bool(_LETTER.fullmatch(line[at - 1]))
            and (at < 2 or not re.match(r"\w", line[at - 2])))


def numbers(text: str) -> list[frozenset[Decimal]]:
    """Each number in the text, as the set of values it can mean."""
    found = []
    for token in _NUMBER.findall(_GROUPED.sub("", text)):
        values = {v for v in (_value(token, ",", "."), _value(token, ".", ",")) if v is not None}
        if values:
            found.append(frozenset(values))
        else:  # a list like 1,2,3: each part is its own number
            found += [frozenset({Decimal(part)}) for part in re.split(r"[.,]", token)]
    return found


def _value(token: str, thousands: str, decimal: str) -> Decimal | None:
    whole, _, fraction = token.partition(decimal)
    if decimal in fraction or thousands in fraction:
        return None
    if thousands in whole:
        groups = whole.split(thousands)
        if not (1 <= len(groups[0]) <= 3 and all(len(g) == 3 for g in groups[1:])):
            return None
        whole = "".join(groups)
    return Decimal(f"{whole}.{fraction}" if fraction else whole)


def values(text: str) -> frozenset[Decimal]:
    return frozenset(v for n in numbers(text) for v in n)


def _date_forms(day: dt.date) -> re.Pattern[str]:
    """The day written as a date: day, month name, and year in English or Spanish order, ISO, or slashes."""
    names = "|".join(_MONTHS[day.month])
    d, m, y = rf"0?{day.day}", rf"0?{day.month}", str(day.year)
    ordinal = rf"{d}(?:st|nd|rd|th|º|°)?"
    forms = (
        rf"{ordinal}\s+(?:de\s+)?(?:{names}),?\s+(?:del?\s+)?{y}",  # 27 October 2026, 27 de octubre de 2026
        rf"(?:{names})\s+{ordinal},?\s+{y}",  # October 27, 2026
        rf"{y}-{day.month:02d}-{day.day:02d}",
        rf"{d}/{m}/{y}",
        rf"{m}/{d}/{y}",
    )
    return re.compile(rf"(?<!\w)(?:{'|'.join(forms)})(?!\w)", re.IGNORECASE)


def check(
    text: str,
    *,
    sources: Mapping[str, str],
    resolves: Callable[[int, str], bool],
    turn: int | None,
    echoes: Sequence[str] = (),
    today: Collection[dt.date] = (),
) -> Check | None:
    """D8 for one answer. `sources` maps this turn's sent aliases to the text the model saw for each;
    `resolves(n, alias)` says whether turn n of the conversation sent that alias. `echoes` are the turn's
    own texts a negated sentence may repeat numbers from (its message and current-time line); `today` is
    the date or dates of that line. None when the turn sent no passages and the answer cites nothing:
    there is nothing to check."""
    all_refs = refs(text)
    if not sources and not all_refs:
        return None
    support = {alias: values(seen) for alias, seen in sources.items()}
    echoed = frozenset().union(*(values(t) for t in echoes))
    dates = [_date_forms(day) for day in today]
    flags: list[Flag] = []
    checked = unsupported = uncited = unknown = 0

    def current(ref: Ref) -> bool:
        return ref.turn is None or ref.turn == turn

    for ref in all_refs:
        known = ref.alias in sources if current(ref) else resolves(ref.turn, ref.alias)
        if not known:
            unknown += 1
            flags.append(Flag(ref.start, ref.end, "unknown_citation",
                              f"{ref.label(turn)} is not a source {'of this turn' if current(ref) else 'that was sent'}"))
    for start, end in sentences(text):
        cited = [r for r in all_refs if start <= r.start < end]
        body = _LIST_NUMBER.sub("", _MENTION.sub(" ", MARKER.sub(" ", text[start:end])))
        if not cited:
            if _heading_or_label(text, start, end):
                continue
            if numbers(body):
                uncited += 1
                flags.append(Flag(start, end, "uncited", "has a number and no citation"))
            continue
        checked += 1
        for pattern in dates:  # today's date supports its own numbers
            body = pattern.sub(" ", body)
        usable = [r.alias for r in cited if current(r) and r.alias in sources]
        seen = frozenset().union(*(support[a] for a in usable))
        missing = [n for n in numbers(body) if not n & seen]
        if missing and _NEGATION.search(body):  # it states what a source lacks; echoes are not claims from it
            missing = [n for n in missing if not n & echoed]
        if not missing:
            continue
        unsupported += 1
        if not usable:
            flags.append(Flag(start, end, "unsupported",
                              "cites no passage of this turn, so nothing in its prompt supports its numbers"))
        else:
            shown = ", ".join(_show(n) for n in missing)
            flags.append(Flag(start, end, "unsupported", f"not in {', '.join(dict.fromkeys(usable))}: {shown}"))
    flags.sort(key=lambda f: (f.start, f.end))
    return Check(checked, unsupported, uncited, unknown, tuple(flags))


def _show(readings: frozenset[Decimal]) -> str:
    return " or ".join(sorted({format(v.normalize(), "f") for v in readings}))
