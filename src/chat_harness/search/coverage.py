"""Key-term coverage of a turn's sent passages (T19 Stage A, D9 trigger 2's data).

Every turn that does web work records which of the message's key terms its
*sent* passages contain — the passages the model saw, not the candidates
admission rejected. Nothing here changes what any model is sent: coverage is
computed after admission and only stored and shown.

Kinds of terms, all design choices, not measurements:

- **quoted**: text between matching ``"…"``, ``"…"``, ``«…»``, ``'…'`` or
  ``'…'`` with at least two content words (memory.content_words). A straight
  single quote opens only at the start of the text or after whitespace,
  ``(`` or ``[``, and closes only before the end, whitespace or punctuation,
  so apostrophes ("i'm", "don't") open nothing;
- **name**: within a sentence (routing's ``_SENTENCE`` split), a run of
  consecutive tokens that are capitalized (first letter upper, some lower),
  acronyms (all upper, at least two letters) or mixed case, with only
  whitespace between them ("Verlanda, Puerto Rico" is two names; "Dr. Elena
  Markovic" is "Dr" and "Elena Markovic"); particles (of, de, del, la, las,
  los, y, and, the, e, da, do, dos, das, von, van) may sit inside a run but
  never at its ends. A sentence's first token joins a run
  only when it is an acronym or mixed case, or the next token qualifies —
  sentence-initial capitalization alone is not evidence, and a stopword never
  opens one, so "What's the population" and "Is Zorvale…" yield no name from
  their first token while "Puerto Rico tiene…" keeps "Puerto Rico".
  Each run is one term, and each qualifying token of it that is a content
  word is also a term alone. "I" is never a name;
- **number**: each digit group, read by value as D8 reads it (13,500 = 13500
  = 13.500); a Markdown list marker is not a number;
- **word**: every other content word of the message, matched alone.

Quoted phrases, names and numbers are the *anchors*: the terms that make the
question this question. Words are recorded for the D9 trigger-2 table but
drive nothing.

Stage B (DECISIONS D29): `fires` is D9 trigger 2's rule — at least one
passage fit and some anchor is missing from all of them. `reason` is the text
the block and the label carry.

The rule in force is r5 (T43, DECISIONS D44, amending D29's r1). Under r1 an
anchor is missing when its stored `hits` is 0: no passage holds it as
written. Under r5 an anchor is missing when no passage *mentions* it, where a
term is mentioned by the passages in its `aliases` and in its `also_in`:

1. **A name of several words** with no passage holding it whole is
   mentioned by a passage that mentions every one of its own words: the
   words of its text that are one-word name terms of the same record, less
   its opener (2). With no such words it stays missing. Words spread over
   different passages, none holding them all, leave it missing.
2. **A sentence's first word.** A name run that opens its sentence with a
   token that is only capitalized (not an acronym, not mixed case) records
   that token as the term's `opener`. The opener is not required of the
   name, and a one-word name equal to some term's opener is not an anchor:
   "¿Cuántos Zorvale…" misses "Zorvale", not "Cuántos Zorvale". A term is
   marked only when every occurrence of its run opens its sentence.
3. **An acronym with or without dots.** A one-word name of more than one
   letter, all upper and alphabetic, is also mentioned by a passage that
   writes it with a dot between its letters, the final dot optional ("US":
   "U.S." and "U.S"). Those passages, when not already in `aliases`, are the
   term's `also_in`.

Numbers, quoted phrases and other one-word names are as under r1. A term's
`hits` and `in` keep their meaning under both rules: the passages holding it
as written. A stored turn keeps the rule it was decided under (its trigger
records it), and r1 stays available by name for old records and tables.

Which form the attachment then takes is the
`[web] coverage_trigger` setting; `pack_context` applies it and records a
`Trigger` on the turn's coverage. The rule itself is a decision, not a
setting. URLs are removed first. Identical texts are deduplicated
case-insensitively. Matching is on ``plain(casefold(...))`` of both sides —
a phrase term is its ``\\w+`` tokens joined by ``\\W+``, word-bounded at both
ends — so Spanish and English behave alike (accents compare away; Spanish
does not capitalize common nouns mid-sentence). A term counts once per
passage however often it occurs, against what the model saw for it: the
rendered title (or "(untitled)"), the source-dates line, and the passage
text — not its URL or the fetch stamp.

T22 (DECISIONS D31): the record also carries `sites`, the origins of the
passages the turn sent after any trigger acted (`passages.origins`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Callable, Sequence

from chat_harness.grounding import number_spans, values
from chat_harness.memory import content_words, plain
from chat_harness.search.passages import Passage
from chat_harness.search.pipeline import PROVIDER_DATE
from chat_harness.search.routing import _SENTENCE, _TOKEN, _URL

_WORD = re.compile(r"\w+")
_QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|«([^»\n]+)»|‘([^’\n]+)’')
_SINGLE_QUOTED = re.compile(r"(?<![^\s(\[])'([^'\n]+)'(?=$|\s|[^\w\s])")
_POSSESSIVE = re.compile(r"['’][sS]$")
_PARTICLES = frozenset("of de del la las los y and the e da do dos das von van".split())


@dataclass(frozen=True)
class Term:
    text: str  # as it appears in the message (original casing), whitespace-normalized
    kind: str  # quoted | name | number | word
    hits: int  # sent passages containing it
    aliases: tuple[str, ...]  # ("S1", "S3", ...) of the passages that contain it
    # T43 (r5, part 2): the run opens its sentence with this token, only capitalized; None otherwise.
    opener: str | None = None
    # T43 (r5, part 3): an acronym's passages that write it with dots ("U.S."), not already in `aliases`.
    also_in: tuple[str, ...] = ()


@dataclass(frozen=True)
class Trigger:
    """D9 trigger 2 fired on this turn (T19 Stage B, DECISIONS D29): the rule, the form the attachment took,
    and the reason as the model was given it."""

    rule: str  # RULE
    form: str  # no_passages | boundary
    reason: str


@dataclass(frozen=True)
class Coverage:
    passages: int  # the passages the terms were counted over: those that fit, before any trigger acted
    terms: tuple[Term, ...]  # in message order
    trigger: Trigger | None = None  # None: the rule did not fire, or the trigger is off
    # The origins of the passages sent, after any trigger acted (T22, DECISIONS D31): one name per site, or
    # sites joined with " = " where near-identical text ties them. None in records from before T22.
    sites: tuple[str, ...] | None = None
    # T22's second search, as `pipeline.SecondSearch.to_dict` records it; None when none was sent.
    second_search: dict | None = None
    # T30: the name the turn's query carried in a pronoun's place. The terms above are then the query's, not
    # the message's, so the name is an anchor. None: the terms are the message's.
    subject: str | None = None

    @property
    def anchors(self) -> int:
        return sum(1 for t in self.terms if t.kind != "word")

    @property
    def anchors_missing(self) -> int:
        return sum(1 for t in self.terms if t.kind != "word" and t.hits == 0)

    def to_dict(self) -> dict:
        record = {"passages": self.passages, "terms": [_term_record(t) for t in self.terms]}
        if self.trigger is not None:
            record["trigger"] = {"rule": self.trigger.rule, "form": self.trigger.form, "reason": self.trigger.reason}
        if self.sites is not None:
            record["sites"] = list(self.sites)
        if self.second_search is not None:
            record["second_search"] = self.second_search
        if self.subject is not None:
            record["subject"] = self.subject
        return record

    @classmethod
    def from_dict(cls, record: dict) -> Coverage:
        fired = record.get("trigger")  # absent in Stage A records
        return cls(record["passages"], tuple(
            Term(t["text"], t["kind"], t["hits"], tuple(t["in"]), t.get("opener"), tuple(t.get("also_in", ())))
            for t in record["terms"]),  # T43: both absent before r5
            None if fired is None else Trigger(fired["rule"], fired["form"], fired["reason"]),
            None if record.get("sites") is None else tuple(record["sites"]),  # absent before T22
            record.get("second_search"), record.get("subject"))

    def lines(self) -> list[str]:
        """One line per anchor, fewest hits first (message order settles ties)."""
        anchors = sorted((t for t in self.terms if t.kind != "word"), key=lambda t: t.hits)
        return [f"'{t.text}' in {t.hits} of {self.passages} passages" for t in anchors]

    def absent(self, rule: str | None = None, *, parts: frozenset[int] = frozenset({1, 2, 3})) -> list[Term]:
        """The anchors missing under `rule` (None: RULE, the rule in force), in message order. `parts`: which
        of r5/r6's parts apply; all of them is r5/r6. Fewer is only for T43's table, which counts them apart."""
        rule = RULE if rule is None else rule
        anchors = [t for t in self.terms if t.kind != "word"]
        if rule == "r1":
            return [t for t in anchors if t.hits == 0]
        if rule not in ("r5", "r6"):
            raise ValueError(f"unknown coverage rule {rule!r}")

        def mentioned_in(term: Term) -> frozenset[str]:
            return frozenset(term.aliases) | (frozenset(term.also_in) if 3 in parts else frozenset())

        single = {}
        for t in self.terms:
            if t.kind == "name" and " " not in t.text:
                single.setdefault(t.text.casefold(), t)
        openers = {t.opener.casefold() for t in self.terms if t.opener} if 2 in parts else set()
        out = []
        for t in anchors:
            if t.kind == "name" and " " not in t.text and t.text.casefold() in openers:
                continue  # part 2: a sentence's first word alone is not an anchor
            if mentioned_in(t):
                continue
            if 1 in parts and t.kind == "name" and " " in t.text:  # part 1: all its own words, in one passage
                skip = None if t.opener is None or 2 not in parts else t.opener.casefold()
                own = list(dict.fromkeys(w.casefold() for w in t.text.split()
                                         if w.casefold() in single and w.casefold() != skip))
                if own and frozenset.intersection(*(mentioned_in(single[w]) for w in own)):
                    continue
            out.append(t)
        return out

    def missing(self, rule: str | None = None) -> list[str]:
        """The anchors in no passage, in message order, without one that a longer missing anchor already
        names ("Zorvale Institute" stands for "Zorvale" and "Institute"; a quoted title for the names in it).
        Of anchors that fold to the same words ("Verlandía" and "Verlandia", "7.25" and "7,25"), the first
        stands for the others, so at least one anchor is always named when any is missing. Under r5 a name
        that opens its sentence is named without its opener: "¿Cuántos Zorvale…" names 'Zorvale'."""
        rule = RULE if rule is None else rule
        absent = [_without_opener(t) if rule in ("r5", "r6") else t.text for t in self.absent(rule)]
        folded = [" ".join(_WORD.findall(plain(text.casefold()))) for text in absent]

        def named_by_another(i: int) -> bool:
            return any(j != i and f" {folded[i]} " in f" {folded[j]} " and (folded[j] != folded[i] or j < i)
                       for j in range(len(absent)))

        return [text for i, text in enumerate(absent) if not named_by_another(i)]


RULE = "r6"  # T62 (D68), amending D44's r5: excludes Fetched stamp from seen_text and preserves dotted acronyms/titles.


def fires(found: Coverage, rule: str | None = None) -> bool:
    """D9 trigger 2: at least one passage fit and some anchor is missing from all of them under `rule`
    (None: RULE). Zero passages is trigger 1's case, not this one."""
    return found.passages > 0 and bool(found.absent(rule))


def reason(found: Coverage, limit: int, rule: str | None = None) -> str:
    """Why the trigger fired, for the block and the label: "none of the 12 passages read mentions 'Verlanda'",
    naming the missing anchors until `limit` characters would be passed (the rest are counted)."""
    names = found.missing(rule)
    head = f"none of the {found.passages} passage{'s' if found.passages != 1 else ''} read mentions "
    shown: list[str] = []
    for i, name in enumerate(names):
        candidate = shown + [f"'{name}'"]
        rest = len(names) - len(candidate)
        text = head + _join(candidate) + (f" or {rest} other term{'s' if rest != 1 else ''}" if rest else "")
        if len(text) > limit and shown:
            break
        shown = candidate
    rest = len(names) - len(shown)
    text = head + _join(shown) + (f" or {rest} other term{'s' if rest != 1 else ''}" if rest else "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _term_record(t: Term) -> dict:
    record = {"text": t.text, "kind": t.kind, "hits": t.hits, "in": list(t.aliases)}
    if t.opener is not None:  # T43: written only when set, so a record without r5's marks reads as before
        record["opener"] = t.opener
    if t.also_in:
        record["also_in"] = list(t.also_in)
    return record


def _without_opener(t: Term) -> str:
    """A name as r5 reads it: without its opener, nor a particle that then leads."""
    # UNVERIFIED: the reason names an opener's name this way ("Zorvale Institute announced…", both missing,
    # is named 'Institute'); the brief fixes only "¿Cuántos Zorvale…" naming 'Zorvale'.
    words = t.text.split()
    if t.opener is None or len(words) < 2 or words[0].casefold() != t.opener.casefold():
        return t.text
    words = words[1:]
    while len(words) > 1 and plain(words[0].casefold()) in _PARTICLES:
        words = words[1:]
    return " ".join(words)


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def key_terms(message: str) -> list[tuple[str, str]]:
    """The message's key terms as (text, kind), in message order."""
    return [(text, kind) for text, kind, _ in _terms(_without_urls(message))]


def seen_text(passage: Passage) -> str:
    """What the source itself states for coverage: title (or "(untitled)"), stated published/modified dates
    (never the local fetch timestamp), and passage text (T62/D68)."""
    stated = []
    if passage.published:
        pub = passage.published[:-len(PROVIDER_DATE)][:40] + PROVIDER_DATE if (
            passage.snippet and passage.published.endswith(PROVIDER_DATE)
        ) else passage.published[:40]
        stated.append(f"published {pub}")
    if passage.modified:
        stated.append(f"modified {passage.modified[:40]}")
    return "\n".join(x for x in (passage.title or "(untitled)", "; ".join(stated), passage.text) if x)


def coverage(message: str, passages: Sequence[Passage]) -> Coverage:
    """The message's key terms and which of the sent passages contain each."""
    text = _without_urls(message)
    seen = [seen_text(p) for p in passages]
    folded = [plain(s.casefold()) for s in seen]
    readings = [values(s) for s in seen]
    marks = openers(text)
    terms = []
    for term_text, kind, match in _terms(text):
        if kind == "number":
            inside = [i for i, values_ in enumerate(readings) if match & values_]
        else:
            inside = [i for i, haystack in enumerate(folded) if match.search(haystack)]
        opener, also = None, ()
        if kind == "name":
            opener = marks.get(term_text.casefold())
            dotted = _dotted(term_text)
            if dotted is not None:  # T43, r5 part 3
                also = tuple(f"S{i + 1}" for i, haystack in enumerate(folded)
                             if i not in inside and dotted.search(haystack))
        terms.append(Term(term_text, kind, len(inside), tuple(f"S{i + 1}" for i in inside), opener, also))
    return Coverage(len(passages), tuple(terms))


def openers(message: str) -> dict[str, str]:
    """T43 (r5, part 2): the name runs that open their sentence with a token that is only capitalized, as
    {the run's text, casefolded: that token}. A run whose text also occurs where it does not open its
    sentence is left out: there its first word is part of the name."""
    # UNVERIFIED: two readings of T43's part 2 the brief leaves open, chosen here: a run that occurs both at a
    # sentence's start and inside a sentence is not marked; a one-token run that opens its sentence (before a
    # comma: "Zorvale, Puerto Rico…") is marked, so that word alone is no anchor either.
    found: dict[str, str | None] = {}
    for tokens, run in _name_runs(_without_urls(message)):
        name = " ".join(tokens[i][1] for i in run).casefold()
        word = tokens[run[0]][1]
        strong = _is_strong_name(word)
        mark = word if run[0] == 0 and not strong else None
        found[name] = mark if found.get(name, mark) == mark else None
    return {name: word for name, word in found.items() if word is not None}


def with_openers(found: Coverage, message: str) -> Coverage:
    """A stored record with r5's opener marks recomputed from its message (T43's table, for records written
    before r5). Part 3's `also_in` needs the passages and is left as stored."""
    marks = openers(message)
    return replace(found, terms=tuple(replace(t, opener=marks.get(t.text.casefold())) if t.kind == "name" else t
                                      for t in found.terms))


def _dotted(name: str) -> re.Pattern[str] | None:
    """Alternation for acronyms written with vs without dots ("US" <-> "U.S."/"U.S") on folded text."""
    if " " in name or not _is_acronym(name):
        return None
    if "." in name:
        raw = plain(name.replace(".", "").casefold())
        return re.compile(r"(?<!\w)" + re.escape(raw) + r"(?!\w)")
    letters = [re.escape(c) for c in plain(name.casefold())]
    return re.compile(r"(?<![\w.])" + r"\.".join(letters) + r"(?:\.(?!\w)|(?![\w.]))")


def anchor_sets(message: str) -> Callable[[Passage], frozenset[str]]:
    """Which of the message's anchors a passage holds, for selection (T23, plan step 3.2): the same terms
    and the same matching as `coverage`, asked of one candidate at a time. A name of several words counts
    with each of its content words, so a passage with the whole name holds more than one with a part."""
    anchors = [(text, kind, match) for text, kind, match in _terms(_without_urls(message)) if kind != "word"]

    def held(passage: Passage) -> frozenset[str]:
        if not anchors:
            return frozenset()
        seen = seen_text(passage)
        folded, readings = plain(seen.casefold()), values(seen)
        return frozenset(text for text, kind, match in anchors
                         if (match & readings if kind == "number" else match.search(folded)))

    return held


def _without_urls(message: str) -> str:
    """The message without its URLs (routing's ``_URL``), line structure kept for sentences and lists."""
    return _URL.sub(" ", message)


_DOTTED_ACRONYM = re.compile(r"(?:[A-Z]{1,2}\.)+[A-Z]{1,2}")
_COVER_ABBREV = re.compile(
    r"(?:(?<!\w)(?:[A-Za-z]{1,2}\.){2,}|(?<!\w)(?:Dr|Mr|Mrs|Ms|Prof|Sr|Sra|Srta|St)\.)\Z",
    re.IGNORECASE,
)


def _is_acronym(word: str) -> bool:
    return (len(word) > 1 and word.isupper() and word.isalpha()) or bool(_DOTTED_ACRONYM.fullmatch(word))


def _is_strong_name(word: str) -> bool:
    return _is_acronym(word) or (any(c.isupper() for c in word[1:]) and any(c.islower() for c in word))


def _name_token(word: str) -> bool:
    """Whether a token can sit in a name run: capitalized, an acronym, dotted acronym, or mixed case."""
    capitalized = word[0].isupper() and any(c.islower() for c in word)
    return _is_strong_name(word) or capitalized


def _sentences(text: str) -> list[tuple[int, int]]:
    bounds, start = [], 0
    for mark in _SENTENCE.finditer(text):
        if mark.group(0)[0] != "\n" and _COVER_ABBREV.search(text, 0, mark.start()):
            continue
        bounds.append((start, mark.start()))
        start = mark.end()
    bounds.append((start, len(text)))
    return bounds


def _names(text: str) -> list[tuple[int, str]]:
    """Name runs and their qualifying content-word tokens, as (position, text) pairs."""
    found = []
    for tokens, run in _name_runs(text):
        found.append((tokens[run[0]][0], " ".join(tokens[i][1] for i in run)))
        for i in run:
            if content_words(tokens[i][1]):
                found.append((tokens[i][0], tokens[i][1]))
    return found


def _name_runs(text: str) -> list[tuple[list[tuple[int, str]], list[int]]]:
    """Each name run as (its sentence's tokens, the indexes of the run's tokens)."""
    found = []
    for start, end in _sentences(text):
        # A possessive names its owner: "Nvidia's" is "Nvidia" (T24; before it, the term was "Nvidia's" and
        # matched no passage that said "Nvidia").
        tokens = [(m.start(), _POSSESSIVE.sub("", m.group(0).rstrip(".'’-"))) for m in _TOKEN.finditer(text, start, end)]
        tokens = [(pos, word) for pos, word in tokens if word]

        def qualifies(i: int) -> bool:
            word = tokens[i][1]
            if word == "I" or not _name_token(word):
                return False
            if i > 0:
                return True
            # A sentence's first token: an acronym or mixed case counts on its own; a merely
            # capitalized token counts only when it is a content word ("Is", "What" are not) and the
            # next token is a name token too.
            strong = _is_strong_name(word)
            return strong or (bool(content_words(word)) and i + 1 < len(tokens) and _name_token(tokens[i + 1][1]))

        def adjoins(i: int) -> bool:
            """Only whitespace between the previous token and this one: "Verlanda, Puerto Rico" is two names."""
            previous_start, previous = tokens[i - 1]
            return not text[previous_start + len(previous) : tokens[i][0]].strip()

        runs, run, pending = [], [], []
        for i in range(len(tokens)):
            if i and not adjoins(i) and run:
                runs.append(run)
                run, pending = [], []
            if qualifies(i):
                run += pending + [i]
                pending = []
            elif run and plain(tokens[i][1].casefold()) in _PARTICLES:
                pending.append(i)
            else:
                if run:
                    runs.append(run)
                run, pending = [], []
        if run:
            runs.append(run)

        found += [(tokens, run) for run in runs]
    return found


def phrase_pattern(phrase: str) -> re.Pattern[str] | None:
    """The pattern that finds a phrase in folded text: its words in order, word-bounded at both ends."""
    words = _WORD.findall(plain(phrase.casefold()))
    if not words:
        return None
    return re.compile(r"(?<!\w)" + r"\W+".join(re.escape(w) for w in words) + r"(?!\w)")


_ELISION = re.compile(r"\s*(?:…|\.{3,}|\[…\]|\[\.{3}\])\s*")


def entity_spans(text: str) -> list[tuple[int, int, str, bool, tuple[str, ...]]]:
    """The quoted phrases and whole names in a text (T24, the answer-side mirror of the key terms), each as
    (start, end, text, opener, parts). A name is its whole run ("Elena Markovic"), not also its words; a
    quoted phrase has at least two content words. `opener`: the name opens its sentence with a word that is
    only capitalized, as any sentence's first word is, so that word may not be part of the name. `parts`:
    what the text joins — the names on either side of a particle ("Brazil and Turkey", "Andy Burnham of the
    Labour Party") or the pieces of a quotation around an elision; one part when it joins nothing."""
    found: list[tuple[int, int, str, bool, tuple[str, ...]]] = []
    for match in (*_QUOTED.finditer(text), *_SINGLE_QUOTED.finditer(text)):
        group = next(i for i, g in enumerate(match.groups(), 1) if g is not None)
        phrase = " ".join(match.group(group).split())
        if len(content_words(phrase)) >= 2:
            pieces = tuple(piece for piece in _ELISION.split(phrase) if content_words(piece))
            found.append((match.start(group), match.end(group), phrase, False, pieces or (phrase,)))
    for tokens, run in _name_runs(text):
        first, last = tokens[run[0]], tokens[run[-1]]
        word = first[1]
        strong = _is_strong_name(word)
        parts, current = [], []
        for i in run:
            if plain(tokens[i][1].casefold()) in _PARTICLES and not _name_token(tokens[i][1]):
                if current:
                    parts.append(" ".join(current))
                current = []
            else:
                current.append(tokens[i][1])
        if current:
            parts.append(" ".join(current))
        found.append((first[0], last[0] + len(last[1]), " ".join(tokens[i][1] for i in run),
                      run[0] == 0 and not strong, tuple(parts)))
    return sorted(found)


def _terms(text: str) -> list[tuple[str, str, object]]:
    """Every key term of the URL-stripped message: (text, kind, matcher), where the matcher is a
    compiled pattern for phrase and word terms and the readings set for numbers."""
    found: list[tuple[int, str, str, object]] = []
    for match in _QUOTED.finditer(text):
        phrase = " ".join(next(g for g in match.groups() if g is not None).split())
        if len(content_words(phrase)) >= 2:
            found.append((match.start(), phrase, "quoted", None))
    for match in _SINGLE_QUOTED.finditer(text):
        phrase = " ".join(match.group(1).split())
        if len(content_words(phrase)) >= 2:
            found.append((match.start(), phrase, "quoted", None))
    found += [(pos, phrase, "name", None) for pos, phrase in _names(text)]
    for start, end, readings in number_spans(text):
        found.append((start, " ".join(text[start:end].split()), "number", readings))

    # A word already inside a quoted or name term is not a term again; digits are numbers, not words.
    covered = {plain(token) for _, term_text, kind, _ in found if kind != "number"
               for token in _WORD.findall(term_text.casefold())}
    seen: set[str] = set()
    for match in _WORD.finditer(text):
        word, folded = match.group(0), match.group(0).casefold()
        if folded.isdigit() or folded in seen or not content_words(folded) or plain(folded) in covered:
            continue
        seen.add(folded)
        found.append((match.start(), word, "word", None))

    found.sort(key=lambda f: f[0])
    out, deduped = [], set()
    for _, term_text, kind, readings in found:
        if term_text.casefold() in deduped:
            continue
        deduped.add(term_text.casefold())
        if kind == "number":
            out.append((term_text, kind, readings))
        else:
            tokens = _WORD.findall(plain(term_text.casefold()))
            pattern = re.compile(r"(?<!\w)" + r"\W+".join(re.escape(t) for t in tokens) + r"(?!\w)")
            out.append((term_text, kind, pattern))
    return out
