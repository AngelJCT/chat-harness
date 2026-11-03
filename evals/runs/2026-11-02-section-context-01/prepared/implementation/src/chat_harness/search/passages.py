"""Passages and lexical selection (T7, blueprint §7 steps 2, 3, and 5).

A page is cut into passages at section boundaries and at a word cap, each
prefixed with its heading path, so a passage keeps the qualifying text of its
own section. A search result without a fetched page keeps the provider's
snippet as one passage, labeled a snippet.

Selection scores passages with BM25 against the message's content words
(the same words memory retrieval uses, compared without accents), then takes
them round-robin across sources so one keyword-heavy page cannot fill the
pool; supplied-URL pages come first. A search-result passage with no message
word is not usable; a supplied page's passages are usable in document order
after its scored ones. Near-identical passages (repeated or syndicated text)
are dropped. BM25's constants and the near-duplicate threshold are design
choices, not measurements.

E12's opt-in `context_fields` candidate scores bodies separately from titles
and heading paths. Within each source, body score comes first, then context
score; sources use the same ordering before the existing round-robin pass.
Context-only matches remain eligible, without being treated as answers.
Different titles prevent near-duplicate removal in this mode. Production
uses the original selection until the candidate is qualified.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Sequence

from chat_harness.memory import content_words, plain
from chat_harness.search.extract import Page

_WORD = re.compile(r"\w+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_K1, _B = 1.2, 0.75
_SHINGLE = 8
_NEAR_DUPLICATE = 0.8  # Jaccard similarity of word shingles


@dataclass(frozen=True)
class Passage:
    url: str
    title: str | None
    text: str
    snippet: bool  # the provider's snippet, not text from a fetched page
    fetched_at: str | None  # UTC; None for a snippet
    published: str | None  # as the page or provider states it
    modified: str | None
    stale: bool = False  # an old copy whose recheck failed
    supplied: bool = False  # from a URL in the user's message
    truncated: bool = False  # the page was longer than the byte cap


@dataclass(frozen=True)
class Source:
    """One page or search result and its passages, in document order."""

    url: str
    passages: tuple[Passage, ...]
    supplied: bool = False


def _sentences(text: str, limit: int) -> list[str]:
    """Pieces of at most `limit` words, cut at sentence ends where possible."""
    pieces, current = [], []
    for sentence in _SENTENCE_END.split(text):
        words = sentence.split()
        while len(words) > limit:
            if current:
                pieces.append(" ".join(current))
                current = []
            pieces.append(" ".join(words[:limit]))
            words = words[limit:]
        if current and len(current) + len(words) > limit:
            pieces.append(" ".join(current))
            current = []
        current += words
    if current:
        pieces.append(" ".join(current))
    return pieces


def chunk(page: Page, limit: int, *, fetched_at: str, stale: bool = False, supplied: bool = False) -> Source:
    path: list[tuple[int, str]] = []
    texts: list[tuple[str, str]] = []  # (heading path, text)
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            texts.append((" > ".join(h for _, h in path), " ".join(buffer)))
            buffer.clear()

    for block in page.blocks:
        if block.heading:
            flush()
            path = [h for h in path if h[0] < block.heading] + [(block.heading, block.text)]
            continue
        for piece in _sentences(block.text, limit):
            if buffer and len(" ".join(buffer).split()) + len(piece.split()) > limit:
                flush()
            buffer.append(piece)
    flush()
    passages = tuple(
        Passage(page.url, page.title, f"{heading}\n{text}" if heading else text, False, fetched_at,
                page.published, page.modified, stale, supplied, page.truncated)
        for heading, text in texts
    )
    return Source(page.url, passages, supplied)


def _tokens(text: str) -> list[str]:
    return [plain(w) for w in _WORD.findall(text.casefold())]


def _shingles(text: str) -> frozenset:
    words = _tokens(text)
    if len(words) < _SHINGLE:
        return frozenset([tuple(words)])
    return frozenset(tuple(words[i : i + _SHINGLE]) for i in range(len(words) - _SHINGLE + 1))


def _similar(a: frozenset, b: frozenset) -> bool:
    return len(a & b) / len(a | b) >= _NEAR_DUPLICATE if a and b else False


def _bm25(terms: Sequence[str], everything: Sequence[Passage],
          field: Callable[[Passage], str]) -> Callable[[Passage], float]:
    documents = {id(p): Counter(_tokens(field(p))) for p in everything}
    average = sum(sum(d.values()) for d in documents.values()) / len(everything) or 1
    frequency = {t: sum(1 for d in documents.values() if t in d) for t in terms}

    def score(passage: Passage) -> float:
        words = documents[id(passage)]
        length = sum(words.values())
        total = 0.0
        for term in terms:
            tf = words.get(term, 0)
            if tf:
                idf = math.log(1 + (len(everything) - frequency[term] + 0.5) / (frequency[term] + 0.5))
                total += idf * tf * (_K1 + 1) / (tf + _K1 * (1 - _B + _B * length / average))
        return total

    return score


def _fields(passage: Passage) -> tuple[str, str]:
    # chunk() emits a single heading-path line followed by normalized body
    # text. Provider snippets are not chunk() output: keep all their lines
    # in the body. Neither field extraction nor scoring changes the passage.
    heading, separator, body = passage.text.partition("\n")
    if passage.snippet or not separator:
        heading, body = "", passage.text
    return body, "\n".join(x for x in (passage.title, heading) if x)


def select(query: str, sources: Sequence[Source], limit: int, *, context_fields: bool = False) -> list[Passage]:
    terms = list(dict.fromkeys(plain(t) for t in content_words(query)))
    everything = [p for s in sources for p in s.passages]
    if not everything:
        return []
    if context_fields:
        fields = {id(p): _fields(p) for p in everything}
        body_score = _bm25(terms, everything, lambda p: fields[id(p)][0])
        context_score = _bm25(terms, everything, lambda p: fields[id(p)][1])
    else:
        body_score = _bm25(terms, everything, lambda p: p.text)
        context_score = lambda p: 0.0

    ranked: list[tuple[bool, tuple[float, float], list[Passage]]] = []
    for source in sources:
        scored = [((body_score(p), context_score(p)), i, p) for i, p in enumerate(source.passages)]
        usable = sorted(((s, i, p) for s, i, p in scored if s > (0.0, 0.0)),
                        key=lambda x: (-x[0][0], -x[0][1], x[1]))
        order = [p for _, _, p in usable]
        if source.supplied:
            order += [p for s, _, p in scored if s == (0.0, 0.0)]
        if order:
            best = usable[0][0] if usable else (0.0, 0.0)
            ranked.append((source.supplied, best, order))
    ranked.sort(key=lambda r: (not r[0], -r[1][0], -r[1][1]))

    chosen: list[Passage] = []
    seen: list[tuple[str, frozenset]] = []
    for depth in range(max((len(r[2]) for r in ranked), default=0)):
        for _, _, order in ranked:
            if depth >= len(order) or len(chosen) >= limit:
                continue
            passage = order[depth]
            shingles = _shingles(passage.text)
            title = (passage.title or "") if context_fields else ""
            if any(title == other_title and _similar(shingles, other) for other_title, other in seen):
                continue
            seen.append((title, shingles))
            chosen.append(passage)
    return chosen
