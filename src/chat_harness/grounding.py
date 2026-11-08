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

The unsent-link rule (D8 rules 4, DECISIONS D28) is a separate function,
`unsent_links`, which the store combines with `check` where it knows the whole
request an attempt sent. Every http(s) URL in the answer (a bare URL, or the
target of a Markdown link `[text](url)`) is compared with every URL in that
request: system prompt, history with its source stubs, the message, and its
attachments. One found nowhere in it is flagged `unsent_link`. A Markdown
link's flag covers the whole link, so the page can mark its shown text; a bare
URL's covers the URL. Trailing punctuation is trimmed (a closing bracket only
when it has no opening one in the URL), and the scheme and host are
lower-cased; the rest must match exactly. The flag says the link did not come
from the request, never that it is false: a link the model knows from
training is flagged too. Where the request is not known (a recheck), the link
count is None, as it is for every check stored before v15.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Collection, Mapping, Sequence

RULES = 3  # the D8 rules version: 1 is T8's, 2 adds T8b's (DECISIONS D14), 3 skips uncited headings and labels (D16)
# Rules 4 is rules 3 plus `unsent_links` (D28). RULES stays the number rules' version, which a recheck applies: a
# recheck does not know the request, so it never runs the link rule. A check with a link count was made under 4.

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
    kind: str  # unsupported | uncited | unknown_citation | unsent_link
    detail: str


@dataclass(frozen=True)
class Check:
    checked: int  # cited sentences
    unsupported: int
    uncited: int
    unknown: int  # citations that resolve to no source
    flags: tuple[Flag, ...]
    unsent: int | None = None  # links in nothing the attempt sent (D28); None: not checked for links

    def label(self) -> str:
        text = (f"number check: {self.checked} cited sentence{'s' if self.checked != 1 else ''} checked, "
                f"{self.unsupported} unsupported, {self.uncited} uncited, {self.unknown} unknown "
                f"citation{'s' if self.unknown != 1 else ''}")
        if self.unsent is None:
            return text + " (digits only; passing is not verification)"
        return (text + f", {self.unsent} unsent link{'s' if self.unsent != 1 else ''} "
                "(digits and links only; passing is not verification)")

    def flagged(self) -> int:
        return self.unsupported + self.uncited + self.unknown + (self.unsent or 0)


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


UNSENT_LINK = "this link was not in anything sent to the model"
_MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")  # as the page reads one (markdown.ts)
_URL = re.compile(r"https?://[^\s<>\"'`|\[\]]+", re.IGNORECASE)
_TRAILING = ".,;:!?*_~'\"»”’。，、；：！？"
_SCHEME_HOST = re.compile(r"(https?)://([^/?#]*)(.*)", re.IGNORECASE | re.DOTALL)


def _trimmed(url: str) -> str:
    """The URL without trailing punctuation; a closing bracket goes only when the URL has no opening one for it."""
    while url:
        last = url[-1]
        if last in _TRAILING or (last == ")" and url.count(")") > url.count("(")):
            url = url[:-1]
        else:
            break
    return url


def _normal(url: str) -> str:
    m = _SCHEME_HOST.fullmatch(url)
    return url if m is None else f"{m.group(1).lower()}://{m.group(2).lower()}{m.group(3)}"


def links(text: str) -> list[tuple[int, int, str]]:
    """Each link in the text: its span and its URL. A Markdown link's span is the whole `[text](url)`; a bare
    URL's is the URL, trimmed."""
    found, taken = [], []
    for m in _MARKDOWN_LINK.finditer(text):
        found.append((m.start(), m.end(), m.group(2)))
        taken.append((m.start(), m.end()))
    for m in _URL.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        url = _trimmed(m.group(0))
        if _SCHEME_HOST.fullmatch(url) and url.split("://", 1)[1]:
            found.append((m.start(), m.start() + len(url), url))
    return sorted(found)


def unsent_links(text: str, sent: Sequence[str]) -> tuple[Flag, ...]:
    """D8 rules 4 (D28): a flag for each link in the answer that is in none of the texts the attempt sent."""
    known = {_normal(url) for t in sent for *_, url in links(t)}
    return tuple(Flag(start, end, "unsent_link", UNSENT_LINK)
                 for start, end, url in links(text) if _normal(url) not in known)


def with_links(found: Check, flags: Sequence[Flag]) -> Check:
    """A number check with the link rule's flags added (rules 4)."""
    merged = tuple(sorted((*found.flags, *flags), key=lambda f: (f.start, f.end)))
    return Check(found.checked, found.unsupported, found.uncited, found.unknown, merged, unsent=len(flags))


def _show(readings: frozenset[Decimal]) -> str:
    return " or ".join(sorted({format(v.normalize(), "f") for v in readings}))
