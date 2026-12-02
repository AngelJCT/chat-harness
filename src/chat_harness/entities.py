"""Names in the answer (D8 rules 7, T24, plan 2026-11-08 step 4). Deterministic; no model call.

The answer-side mirror of T19's key terms. In a cited sentence, each whole
name and each quoted phrase (`coverage.entity_spans`: the same rules that find
a message's names and quoted phrases) is looked for in every text the turn
sent as a source and in the `known` texts: the request the attempt sent, or,
for a recheck, the turn's message and the conversation's earlier messages and
answers. One found in none is flagged `unsupported_entity` over its own span,
with the detail "'Recursive Gradient Folding' is in no source sent".

- A sentence with no citation is not checked: with a number it is already
  `uncited`, and a name alone in an uncited sentence claims no source.
- Each name is flagged once per answer, at its first cited sentence.
- Month and weekday names are not names here: a date is checked as numbers.
- A sentence's first word is capitalized whatever it is. One capitalized word
  alone at a sentence's start ("Later, …", "**Answer:** Based on …") is not
  taken for a name, and a longer name that opens a sentence is also looked
  for without its first word ("Later Dorrin Halvek" passes when "Dorrin
  Halvek" is in a source). Markdown emphasis is read as space.
- Names joined by a lower-case particle ("Brazil and Turkey", "Andy Burnham
  of the Labour Party") pass when each is found on its own, and so do the
  pieces of a quotation around an elision ("In 1877 … and by 1879"). The
  detail names the parts that were not found.
- Matching is the key terms' matching: the name's words in order, compared
  without case or accents, a possessive read as its owner.

The flag says the words are in nothing the model was sent, never that the
statement is false: "Europe" in an answer whose sources say "European" is
flagged, and so is a name the model knows from training. How often that
happens on real answers is what `evaluation recheck --entities check`
measures; the rule is off (`[web] entity_check = false`) until Angel has seen
that rate. Like the single-source flag, it is information: it is not counted
in `Check.flagged()`.
"""

from __future__ import annotations

import re
from typing import Mapping, Sequence

from chat_harness.grounding import _MONTHS, MARKER, Check, Flag, code_spans, refs, sentences
from chat_harness.memory import plain
from chat_harness.search.coverage import _dotted, entity_spans, phrase_pattern

KIND = "unsupported_entity"
_MARKDOWN = re.compile(r"[*`#]+")
_UNDER_EMP = re.compile(r"(?<!\w)_+|_+(?!\w)")
_DATE_WORDS = frozenset(name for names in _MONTHS.values() for name in names) | frozenset(
    "monday tuesday wednesday thursday friday saturday sunday "
    "lunes martes miercoles jueves viernes sabado domingo".split()
)


def entity_flags(text: str, *, sources: Mapping[str, str], known: Sequence[str] = ()) -> tuple[Flag, ...]:
    """A flag for each name or quoted phrase of a cited sentence that is in no source text and no known text."""
    cited_at = [r.start for r in refs(text)]
    if not cited_at:
        return ()
    skip = code_spans(text)
    haystacks = [plain(t.casefold()) for t in (*sources.values(), *known)]
    flags, seen = [], set()
    for start, end in sentences(text):
        if not any(start <= at < end for at in cited_at):
            continue
        body = MARKER.sub(lambda m: " " * len(m.group(0)), text[start:end])  # positions kept
        for sa, sb in skip:
            lo, hi = max(0, sa - start), min(end - start, sb - start)
            if lo < hi:
                body = body[:lo] + (" " * (hi - lo)) + body[hi:]
        body = _MARKDOWN.sub(lambda m: " " * len(m.group(0)), body)
        body = _UNDER_EMP.sub(lambda m: " " * len(m.group(0)), body)
        for a, b, phrase, opener, parts in entity_spans(body):
            words = plain(phrase.casefold()).split()
            if phrase.casefold() in seen or all(w in _DATE_WORDS for w in words):
                continue
            if any(f.start < start + b and start + a < f.end for f in flags):
                continue  # overlaps an already flagged quotation or name span
            if opener and len(words) == 1:
                continue  # a sentence's first word, capitalized as any is
            seen.add(phrase.casefold())

            def sent(part: str, first: bool) -> bool:
                forms = [part] + ([part.split(" ", 1)[1]] if first and opener and " " in part else [])
                patterns = [p for form in forms for p in (phrase_pattern(form), _dotted(form)) if p is not None]
                return any(p.search(h) for p in patterns for h in haystacks)

            if sent(phrase, True):
                continue
            missing = [part for n, part in enumerate(parts) if not sent(part, n == 0)] if len(parts) > 1 else [phrase]
            missing = [part for part in missing if not all(w in _DATE_WORDS for w in plain(part.casefold()).split())]
            if missing:
                named = ", ".join(f"'{part}'" for part in missing)
                flags.append(Flag(start + a, start + b, KIND,
                                  f"{named} {'is' if len(missing) == 1 else 'are'} in no source sent"))
    return tuple(flags)


def with_entities(found: Check, flags: Sequence[Flag]) -> Check:
    """A check with the name rule's flags added (rules 7)."""
    merged = tuple(sorted((*found.flags, *flags), key=lambda f: (f.start, f.end)))
    return Check(found.checked, found.unsupported, found.uncited, found.unknown, merged, unsent=found.unsent)
