"""Citations and the D8 grounding check (T8). Deterministic; no model call.

A citation marker is `[S2]`, `[S1][S3]`, `[S1, S3]`, or `[t4:S2]`. A bare
`S<k>` is the current turn's alias; `t<n>:S<k>` names turn n of the same
conversation. A reference resolves when that alias was sent in that turn;
anything else is unknown. A range `[S2–S5]` or `[t3:S2–S5]` (rules 5, T19)
names every alias from the first to the last, in the first's turn; the
marker may open with "any of" / "cualquiera de" / "alguno de". A range that
runs backwards, or spans more than `RANGE_LIMIT` aliases, is read as its two
ends only. The dash may be `-`, `–` or `—`. These are design choices.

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

The single-source rule (D8 rules 6, T22, DECISIONS D31) runs only when the
caller passes `origins`: each sent alias's origin (`passages.origins`: its
site, or the sites near-identical text ties together). In a cited sentence
that passes the number rule, each number is looked for in the text of every
passage the turn sent, cited or not. One found under a single origin makes
the sentence `single_source`; one found under two or more does not. A number
no passage holds (today's date, a negated echo) is not a claim from a source
and is skipped. The flag is information, not a mismatch: it is not counted
in `flagged()`. It says where the digits are, not that two sites state the
same thing: a year in an unrelated sentence of another site's passage counts
as a second origin, and two sites can repeat one error.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Collection, Mapping, Sequence

RULES = 11  # the D8 rules version: 1 is T8's, 2 adds T8b's (DECISIONS D14), 3 skips uncited headings and labels (D16),
# 5 reads citation ranges (T19). Rules 4 was rules 3 plus `unsent_links` (D28); the link rule is separate from the
# number rules a recheck applies (a recheck does not know the request), so a check with a link count ran it too.
# 6 adds the single-source rule (T22, D31), which runs only where the caller passes `origins`: with
# `[web] corroboration = "off"` a rules 6 check is a rules 5 check. 7 adds the name rule (T24), which lives in
# `chat_harness.entities` and runs only where the caller asks for it (`[web] entity_check`). 8 reads a Markdown
# link whose URL holds balanced brackets whole (2026-11-13): under 7 `[x](https://…/Python_(language))` lost its
# closing bracket and was flagged as a link that was not sent. 9 leaves code alone (T32): a fenced block is not
# read for sentences, numbers, citations, links or names, and an inline code span is not read for citations or
# links (its numbers stay part of its sentence). 10 reads a line that opens with three backticks and holds another
# backtick after them as prose, not as a fence (T46, D50): under 9 "```inline``` works." hid the rest of the answer
# from every rule as one code block. 11 (T62, D68): multi-backtick inline code spans allow inner shorter backtick
# runs, self-range unknown citations like [S9-S9] count once, and digits inside sent URLs are excluded from
# number checking.
RANGE_LIMIT = 50  # aliases a range may name; wider ranges are read as their two ends (design choice, not a measurement)

_REF = r"(?:t\d+:)?S\d+"
_RANGE_DASH = r"\s*[-–—]\s*"
_ELEMENT = rf"{_REF}(?:{_RANGE_DASH}{_REF})?"
_ANY_OF = r"(?:(?:any of|cualquiera de|alguno de|algunos de)\s+)?"
MARKER = re.compile(rf"\[\s*{_ANY_OF}{_ELEMENT}\s*(?:[,;]\s*{_ELEMENT}\s*)*\]")
_REF_IN = re.compile(rf"(?:t(\d+):)?S(\d+)")
_ELEMENT_IN = re.compile(rf"(?:t(\d+):)?S(\d+)(?:{_RANGE_DASH}(?:t(\d+):)?S(\d+))?")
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


# Every flag kind there is. The store refuses any other (since v18 the schema no longer lists them, so a new
# kind is added here and needs no migration).
FLAG_KINDS = frozenset({"unsupported", "uncited", "unknown_citation", "unsent_link", "single_source",
                        "unsupported_entity"})


# Kinds that are information about where the words are, not a mismatch (T22, T24): not counted in
# `Check.flagged()`, and no bar to marking an answer good.
INFORMATION_KINDS = frozenset({"single_source", "unsupported_entity"})


@dataclass(frozen=True)
class Flag:
    start: int  # a span of the answer text
    end: int
    kind: str  # one of FLAG_KINDS
    detail: str


@dataclass(frozen=True)
class Check:
    checked: int  # cited sentences
    unsupported: int
    uncited: int
    unknown: int  # citations that resolve to no source
    flags: tuple[Flag, ...]
    unsent: int | None = None  # links in nothing the attempt sent (D28); None: not checked for links

    @property
    def single(self) -> int:
        """Cited sentences with a number that one origin alone carries (rules 6, T22). Counted from the flags,
        so a stored check reads the same; zero when the rule did not run or found none."""
        return sum(1 for f in self.flags if f.kind == "single_source")

    @property
    def entities(self) -> int:
        """Names and quoted phrases of cited sentences that are in nothing sent (rules 7, T24). Counted from
        the flags; zero when the rule did not run or found none."""
        return sum(1 for f in self.flags if f.kind == "unsupported_entity")

    def label(self) -> str:
        text = (f"number check: {self.checked} cited sentence{'s' if self.checked != 1 else ''} checked, "
                f"{self.unsupported} unsupported, {self.uncited} uncited, {self.unknown} unknown "
                f"citation{'s' if self.unknown != 1 else ''}")
        if self.unsent is None:
            text += " (digits only; passing is not verification)"
        else:
            text += (f", {self.unsent} unsent link{'s' if self.unsent != 1 else ''} "
                     "(digits and links only; passing is not verification)")
        text += f" · {self.single} from one source only" if self.single else ""
        return text + (f" · {self.entities} name{'s' if self.entities != 1 else ''} in no source"
                       if self.entities else "")

    def flagged(self) -> int:
        return self.unsupported + self.uncited + self.unknown + (self.unsent or 0)


# A fence opens a line, up to three spaces in (as markdown.ts reads one). A backtick fence holds no backtick
# after its run (CommonMark): "```inline``` works." is prose with a code span in it (rules 10).
_FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_INLINE_CODE = re.compile(r"(`+)([^`\n]+?)\1")  # as markdown.ts reads a code span


def code_blocks(text: str) -> list[tuple[int, int]]:
    """The fenced code blocks of an answer, fences included, as the page finds them: from a line that opens
    with three or more backticks or tildes to a line of at least as many of the same, or to the end."""
    spans: list[tuple[int, int]] = []
    opened: tuple[str, int, int] | None = None  # the fence's character, its length, where its line starts
    offset = 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if opened is None:
            fence = _FENCE.match(bare)
            if fence:
                opened = (fence.group(1)[0], len(fence.group(1)), offset)
        elif re.fullmatch(rf" {{0,3}}{re.escape(opened[0])}{{{opened[1]},}}[ \t]*", bare):
            spans.append((opened[2], offset + len(line)))
            opened = None
        offset += len(line)
    if opened is not None:
        spans.append((opened[2], len(text)))
    return spans


def _inline_code_spans(text: str, blocks: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Inline code spans outside fenced blocks, supporting multi-backtick delimiters with inner shorter runs."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    block_idx = 0
    while i < n:
        while block_idx < len(blocks) and blocks[block_idx][1] <= i:
            block_idx += 1
        if block_idx < len(blocks) and blocks[block_idx][0] <= i < blocks[block_idx][1]:
            i = blocks[block_idx][1]
            continue
        if text[i] != "`":
            i += 1
            continue
        k = 1
        while i + k < n and text[i + k] == "`":
            k += 1
        line_end = text.find("\n", i + k)
        if line_end == -1:
            line_end = n
        if block_idx < len(blocks) and blocks[block_idx][0] < line_end:
            line_end = blocks[block_idx][0]
        j = i + k
        matched_end = -1
        while j < line_end:
            if text[j] != "`":
                j += 1
                continue
            run = 1
            while j + run < line_end and text[j + run] == "`":
                run += 1
            if run == k and j > i + k:
                matched_end = j + run
                break
            j += run
        if matched_end != -1:
            spans.append((i, matched_end))
            i = matched_end
        else:
            i += k
    return spans


def code_spans(text: str) -> list[tuple[int, int]]:
    """Every stretch of an answer that is code: its fenced blocks, and the inline code spans outside them."""
    blocks = code_blocks(text)
    inline = _inline_code_spans(text, blocks)
    return sorted(blocks + inline)


def _inside(spans: Sequence[tuple[int, int]], at: int) -> bool:
    return any(start <= at < end for start, end in spans)


def refs(text: str) -> list[Ref]:
    """Every reference in the text's citation markers, in order. A marker inside code is not a citation
    (`arr[S1]`, rules 9), here and wherever citations decide what a model is sent (`evidence.as_history`,
    `store.cites_stored_source`)."""
    found = []
    skip = code_spans(text)
    for marker in MARKER.finditer(text):
        if _inside(skip, marker.start()):
            continue
        at = marker.start()
        for element in _ELEMENT_IN.finditer(marker.group(0)):
            turn = None if element.group(1) is None else int(element.group(1))
            first, last = int(element.group(2)), element.group(4)
            if last is None:
                found.append(Ref(at + element.start(), at + element.end(), turn, f"S{first}"))
                continue
            last_turn = None if element.group(3) is None else int(element.group(3))
            same_turn = last_turn is None or last_turn == turn
            if same_turn and first < int(last) <= first + RANGE_LIMIT:  # a range: every alias, over the whole span
                found += [Ref(at + element.start(), at + element.end(), turn, f"S{k}") for k in range(first, int(last) + 1)]
                continue
            seen_ends: set[tuple[int | None, str]] = set()
            for ref in _REF_IN.finditer(element.group(0)):  # backwards, too wide, or across turns: its two ends
                ref_turn = turn if ref.group(1) is None else int(ref.group(1))  # a bare end is in the first's turn
                alias = f"S{ref.group(2)}"
                if (ref_turn, alias) in seen_ends:
                    continue
                seen_ends.add((ref_turn, alias))
                found.append(Ref(at + element.start() + ref.start(), at + element.start() + ref.end(), ref_turn, alias))
    return found


def sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans, trimmed of surrounding whitespace. The lines of a fenced code block are not sentences
    (rules 9): nothing in them is a claim the check can hold to a source."""
    spans = []
    offset = 0
    blocks = code_blocks(text)
    for line in text.splitlines(keepends=True):
        if _inside(blocks, offset):
            offset += len(line)
            continue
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


def introduces(text: str, start: int, end: int) -> bool:
    """Whether a sentence only introduces what follows (a heading line, or a line ending in a colon): the
    check does not ask such a sentence for a citation, and the page does not mark it as lacking one."""
    return _heading_or_label(text, start, end)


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


def number_spans(text: str) -> list[tuple[int, int, frozenset[Decimal]]]:
    """Each number's span in `text` and the values it can mean, as `numbers` reads them inside a sentence:
    a Markdown list marker at a sentence's start is skipped, and `1,2,3` is three numbers."""
    found = []
    for start, end in sentences(text):
        body = _LIST_NUMBER.sub("", text[start:end])
        base = end - len(body)  # the body the sentence's numbers are read from
        dropped: set[int] = set()  # positions in `body` the gap-space substitution removes

        def squeeze(match: re.Match[str]) -> str:
            dropped.add(match.start())
            return ""

        packed = _GROUPED.sub(squeeze, body)
        original = [i for i in range(len(body)) if i not in dropped]  # packed index -> body index
        for match in _NUMBER.finditer(packed):
            token = match.group(0)
            readings = {v for v in (_value(token, ",", "."), _value(token, ".", ",")) if v is not None}
            if readings:
                found.append((base + original[match.start()], base + original[match.end() - 1] + 1,
                              frozenset(readings)))
                continue
            at = match.start()  # a list like 1,2,3: each part is its own number, as `numbers` reads it
            for part in re.split(r"[.,]", token):
                found.append((base + original[at], base + original[at + len(part) - 1] + 1,
                              frozenset({Decimal(part)})))
                at += len(part) + 1
    return found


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


def _strip_known_urls(body: str, known_urls: frozenset[str]) -> str:
    if not known_urls:
        return body

    def md_repl(m: re.Match[str]) -> str:
        return m.group(1) if _normal(m.group(2)) in known_urls else m.group(0)

    cleaned = _MARKDOWN_LINK.sub(md_repl, body)

    def bare_repl(m: re.Match[str]) -> str:
        raw = m.group(0)
        url = _trimmed(raw)
        if _normal(url) in known_urls:
            return " " + raw[len(url):]
        return raw

    return _URL.sub(bare_repl, cleaned)


def check(
    text: str,
    *,
    sources: Mapping[str, str],
    resolves: Callable[[int, str], bool],
    turn: int | None,
    echoes: Sequence[str] = (),
    today: Collection[dt.date] = (),
    origins: Mapping[str, str] | None = None,
    sent_urls: Collection[str] = (),
) -> Check | None:
    """D8 for one answer. `sources` maps this turn's sent aliases to the text the model saw for each;
    `resolves(n, alias)` says whether turn n of the conversation sent that alias. `echoes` are the turn's
    own texts a negated sentence may repeat numbers from (its message and current-time line); `today` is
    the date or dates of that line. `origins` maps each sent alias to its origin and turns the
    single-source rule on (rules 6); None leaves it off. `sent_urls` lists source URLs that were sent so
    numbers inside cited sent URLs are not flagged as unsupported (rules 11). None when the turn sent no
    passages and the answer cites nothing: there is nothing to check."""
    all_refs = refs(text)
    if not sources and not all_refs:
        return None
    support = {alias: values(seen) for alias, seen in sources.items()}
    echoed = frozenset().union(*(values(t) for t in echoes))
    dates = [_date_forms(day) for day in today]
    known_urls_set = {_normal(u) for u in sent_urls if u}
    for source_text in (*sources.values(), *echoes):
        for *_, url in links(source_text, code=True):
            known_urls_set.add(_normal(url))
    known_urls = frozenset(known_urls_set)
    flags: list[Flag] = []
    checked = unsupported = uncited = unknown = 0

    def current(ref: Ref) -> bool:
        return ref.turn is None or ref.turn == turn

    unresolved: dict[tuple[int, int], list[Ref]] = {}  # a range's aliases share its span: one flag per span
    for ref in all_refs:
        known = ref.alias in sources if current(ref) else resolves(ref.turn, ref.alias)
        if not known:
            unknown += 1
            unresolved.setdefault((ref.start, ref.end), []).append(ref)
    for (start, end), group in unresolved.items():
        labels = ", ".join(r.label(turn) for r in group)
        where = "of this turn" if all(current(r) for r in group) else "that was sent"
        flags.append(Flag(start, end, "unknown_citation",
                          f"{labels} {'is' if len(group) == 1 else 'are'} not {'a source' if len(group) == 1 else 'sources'} {where}"))
    for start, end in sentences(text):
        cited = [r for r in all_refs if start <= r.start < end]
        body = _strip_known_urls(_LIST_NUMBER.sub("", _MENTION.sub(" ", MARKER.sub(" ", text[start:end]))), known_urls)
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
            if origins is not None:
                alone = _alone(numbers(body), support, origins)
                if alone:
                    flags.append(Flag(start, end, "single_source", alone))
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
# As the page reads one (markdown.ts): the URL may hold brackets that pair up, one level deep.
_MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://(?:[^\s()]|\([^\s()]*\))+)\)")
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


def links(text: str, *, code: bool = False) -> list[tuple[int, int, str]]:
    """Each link in the text: its span and its URL. A Markdown link's span is the whole `[text](url)`; a bare
    URL's is the URL, trimmed. A URL inside code is an example, not a link the answer gives (rules 9);
    `code=True` reads those too, for the texts a turn sent: whatever they held was sent."""
    found, taken = [], []
    skip = [] if code else code_spans(text)
    for m in _MARKDOWN_LINK.finditer(text):
        if _inside(skip, m.start()):
            continue
        found.append((m.start(), m.end(), m.group(2)))
        taken.append((m.start(), m.end()))
    for m in _URL.finditer(text):
        if any(a <= m.start() < b for a, b in taken) or _inside(skip, m.start()):
            continue
        url = _trimmed(m.group(0))
        if _SCHEME_HOST.fullmatch(url) and url.split("://", 1)[1]:
            found.append((m.start(), m.start() + len(url), url))
    return sorted(found)


def unsent_links(text: str, sent: Sequence[str]) -> tuple[Flag, ...]:
    """D8 rules 4 (D28): a flag for each link in the answer that is in none of the texts the attempt sent."""
    known = {_normal(url) for t in sent for *_, url in links(t, code=True)}
    return tuple(Flag(start, end, "unsent_link", UNSENT_LINK)
                 for start, end, url in links(text) if _normal(url) not in known)


def _alone(found: Sequence[frozenset[Decimal]], support: Mapping[str, frozenset[Decimal]],
           origins: Mapping[str, str]) -> str | None:
    """The single-source detail for a sentence's numbers, or None when none of them has exactly one origin
    among every passage the turn sent."""
    by_origin: dict[str, list[str]] = {}
    for number in found:
        holders = {origins[alias] for alias, seen in support.items() if number & seen and alias in origins}
        if len(holders) == 1:
            shown = by_origin.setdefault(next(iter(holders)), [])
            if _show(number) not in shown:
                shown.append(_show(number))
    if not by_origin:
        return None
    return "; ".join(f"{', '.join(shown)}: in passages from {origin.replace(' = ', ' and ')} only"
                     for origin, shown in by_origin.items())


def with_links(found: Check, flags: Sequence[Flag]) -> Check:
    """A number check with the link rule's flags added (rules 4)."""
    merged = tuple(sorted((*found.flags, *flags), key=lambda f: (f.start, f.end)))
    return Check(found.checked, found.unsupported, found.uncited, found.unknown, merged, unsent=len(flags))


def _show(readings: frozenset[Decimal]) -> str:
    return " or ".join(sorted({format(v.normalize(), "f") for v in readings}))
