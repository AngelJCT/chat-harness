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

T23 (plan 2026-11-08 step 3, both off unless `[web]` sets them):
- `min_words` (3.3): a passage whose body, after its heading path, has fewer
  distinct content words is not a candidate, unless it is its source's only
  passage. A breadcrumb or a heading with no text under it says nothing.
- `anchored` (3.2, 3.4): given each passage's anchors (the message's quoted
  phrases, names and numbers it contains, `coverage.anchor_sets`), a source's
  passages are ordered by how many anchors they hold, then BM25, and a
  passage holding none is usable only when no passage of any source holds
  one. Of two sources equal in anchors, a page read comes before a search
  snippet. The limit is then a ceiling: after one passage of each source,
  a passage is added only while it holds an anchor no chosen passage has.
  A turn with a supplied URL is not cut short: the user asked for that page.
  A message with no anchor is selected as before.

Independence (T22, DECISIONS D31): `site_of` names the site a URL belongs to
and `origins` groups sent passages into origins. Two passages are one origin
when they are from one site, or when their text is near-identical (a mirror
or a syndicated copy repeats a statement; it does not corroborate it). The
site rule is a rule of thumb, not the public-suffix list.
"""

from __future__ import annotations

import ipaddress
import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import Callable, Sequence
from urllib.parse import urlsplit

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


SCHEME = "library:"  # a local library file's name: library:<root folder name>/<path under the root> (T21)


ATTACHED = "attached:"  # a file attached to one message (T27): attached:<file name>, never its folder


def is_file(url: str) -> bool:
    """Whether a source is a file on this machine: a library file (T21) or an attached one (T27), not a web
    page or a search snippet."""
    return url.startswith((SCHEME, ATTACHED))


def is_attached(url: str) -> bool:
    return url.startswith(ATTACHED)


def file_name(url: str) -> str:
    """A file source's name without its scheme: `<root>/<path>` or the attached file's name."""
    return url[len(ATTACHED):] if url.startswith(ATTACHED) else url[len(SCHEME):]


@dataclass(frozen=True)
class Attached:
    """The file a turn was sent with (T27): its name and what identifies its content. No path."""

    name: str
    bytes: int
    sha256: str
    passages: int  # passages the file was cut into


@dataclass(frozen=True)
class FileInfo:
    """What names a library file's content beyond the passages a lookup returned (T21)."""

    bytes: int
    sha256: str


@dataclass(frozen=True)
class Source:
    """One page, search result or library file and its passages, in document order. For a library file,
    `passages` are the ones the lookup returned, and a passage's `fetched_at` is when the file was indexed,
    `modified` the file's modification time, and `stale` that the file has changed since it was indexed."""

    url: str
    passages: tuple[Passage, ...]
    supplied: bool = False
    file: FileInfo | None = None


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


KEPT_INDENT = "    "  # T35: what a kept line is indented by in a passage, so that it never starts at the margin


def _is_fence(line: str) -> bool:
    return line.lstrip().startswith(("```", "~~~"))


def _kept_pieces(text: str, limit: int) -> list[str]:
    """A kept block (T35) as passage text: every line indented, cut at line ends into pieces of at most `limit`
    words. A line is never cut, so a line longer than the cap makes its piece longer than the cap. A Markdown
    block's fence lines stay with the line next to them, so no piece is a fence alone; a piece may then pass
    the cap by its closing fence."""
    lines = text.split("\n")
    opened = _is_fence(lines[0])
    closed = len(lines) > 1 and _is_fence(lines[-1])
    pieces: list[list[str]] = []
    current: list[str] = []
    words = 0
    for at, line in enumerate(lines):
        count = len(line.split())
        beside_a_fence = (opened and at == 1) or (closed and at == len(lines) - 1)
        if current and words + count > limit and not beside_a_fence:
            pieces.append(current)
            current, words = [], 0
        if current or line:  # a piece does not open with a blank line
            current.append(line)
            words += count
    pieces.append(current)
    out = []
    for piece in pieces:
        while piece and not piece[-1]:
            piece.pop()
        if piece:
            out.append("\n".join(KEPT_INDENT + line if line else "" for line in piece))
    return out


def chunk(page: Page, limit: int, *, fetched_at: str, stale: bool = False, supplied: bool = False) -> Source:
    path: list[tuple[int, str]] = []
    texts: list[tuple[str, str]] = []  # (heading path, text)
    buffer: list[tuple[str, bool]] = []  # (piece, whether its lines are kept)

    def flush() -> None:
        if not buffer:
            return
        lines: list[str] = []
        flat: list[str] = []
        for piece, kept in buffer:  # text runs on, joined by spaces; a kept piece stands on its own lines
            if kept:
                if flat:
                    lines.append(" ".join(flat))
                    flat = []
                lines.append(piece)
            else:
                flat.append(piece)
        if flat:
            lines.append(" ".join(flat))
        texts.append((" > ".join(h for _, h in path), "\n".join(lines)))
        buffer.clear()

    for block in page.blocks:
        if block.heading:
            flush()
            path = [h for h in path if h[0] < block.heading] + [(block.heading, block.text)]
            continue
        pieces = _kept_pieces(block.text, limit) if block.kept else _sentences(block.text, limit)
        for piece in pieces:
            if buffer and sum(len(held.split()) for held, _ in buffer) + len(piece.split()) > limit:
                flush()
            buffer.append((piece, block.kept))
    flush()

    def written(heading: str, text: str) -> str:
        # A passage's first line is its heading path (`_fields`). Text with lines of its own and no heading
        # path gets an empty one, so its first line is not read as a heading (T35).
        return f"{heading}\n{text}" if heading or "\n" in text else text

    passages = tuple(
        Passage(page.url, page.title, written(heading, text), False, fetched_at,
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


# UNVERIFIED: that these second-level labels, under a two-letter country code, are the ones a registrable
# domain needs a third label for (bbc.co.uk, gob.com.mx). The public-suffix list is the full answer and would
# be a new dependency (T22). A host this rule gets wrong is split into more sites or joined into fewer.
_GENERIC_SECOND = frozenset("ac co com edu gob gov net org".split())


def site_of(url: str) -> str:
    """The site a source belongs to: its host's registrable domain by a rule of thumb. The last two labels
    of the host, or three when the second-to-last is a short generic label under a two-letter country code
    (`bbc.co.uk`). `en.wikipedia.org` and `es.wikipedia.org` are one site. An IP address or a one-label host
    is its own site; a URL with no host is named by its own text. A library file (T21) belongs to its root's
    first folder, so the chapters of one book are one origin."""
    if is_file(url):  # a library file: its root and first folder (or the file itself, directly under the root)
        return "/".join(url.split("/")[:2])
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        host = ""
    if not host:
        return url
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    labels = host.removeprefix("www.").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    keep = 3 if len(labels[-1]) == 2 and labels[-2] in _GENERIC_SECOND else 2
    return ".".join(labels[-keep:])


def origins(passages: Sequence[Passage]) -> list[str]:
    """Each passage's origin, in the passages' order: its site, or the sites joined with " = " when
    near-identical text ties passages of several sites together. Passages with the same origin do not
    corroborate each other (T22)."""
    sites = [site_of(p.url) for p in passages]
    group = list(range(len(passages)))

    def root(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    shingles = [_shingles(p.text) for p in passages]
    for i in range(len(passages)):
        for j in range(i):
            if sites[i] == sites[j] or _similar(shingles[i], shingles[j]):
                group[root(i)] = root(j)
    members: dict[int, list[str]] = {}
    for i, site in enumerate(sites):
        members.setdefault(root(i), [])
        if site not in members[root(i)]:
            members[root(i)].append(site)
    return [" = ".join(members[root(i)]) for i in range(len(passages))]


def _bm25(terms: Sequence[str], everything: Sequence[Passage]) -> Callable[[Passage], float]:
    documents = {id(p): Counter(_tokens(p.text)) for p in everything}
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


def select(query: str, sources: Sequence[Source], limit: int, *,
           min_words: int = 0, anchored: Callable[[Passage], frozenset[str]] | None = None) -> list[Passage]:
    terms = list(dict.fromkeys(plain(t) for t in content_words(query)))
    if min_words:  # T23 (3.3): a source's only passage stays, whatever its length
        sources = [s if len(s.passages) == 1 else
                   replace(s, passages=tuple(p for p in s.passages if len(content_words(_fields(p)[0])) >= min_words))
                   for s in sources]
    everything = [p for s in sources for p in s.passages]
    if not everything:
        return []
    score = _bm25(terms, everything)
    held = {id(p): anchored(p) for p in everything} if anchored is not None else {}
    by_anchor = any(held.values())  # T23 (3.2): some passage holds an anchor of the message

    def anchors(passage: Passage) -> int:
        return len(held[id(passage)]) if by_anchor else 0

    ranked: list[tuple[tuple, list[Passage]]] = []
    for source in sources:
        scored = [(score(p), i, p) for i, p in enumerate(source.passages)]
        usable = sorted(((s, i, p) for s, i, p in scored if (anchors(p) if by_anchor else s > 0.0)),
                        key=lambda x: (-anchors(x[2]), -x[0], x[1]))
        order = [p for _, _, p in usable]
        if source.supplied:
            order += [p for s, _, p in scored if not (anchors(p) if by_anchor else s > 0.0)]
        if order:
            best = usable[0][0] if usable else 0.0
            top = anchors(usable[0][2]) if usable else 0
            # Supplied pages first; then anchors held; then, of equals, a page read before a snippet (3.4).
            ranked.append(((not source.supplied, -top, by_anchor and order[0].snippet, -best), order))
    ranked.sort(key=lambda r: r[0])

    ceiling = by_anchor and not any(s.supplied for s in sources)
    wanted = frozenset().union(*held.values()) if ceiling else frozenset()
    covered: set[str] = set()
    chosen: list[Passage] = []
    seen: list[frozenset] = []
    for depth in range(max((len(order) for _, order in ranked), default=0)):
        if ceiling and depth and covered >= wanted:
            break  # every anchor any candidate holds is in a chosen passage, and every source gave one
        for _, order in ranked:
            if depth >= len(order) or len(chosen) >= limit:
                continue
            passage = order[depth]
            if ceiling and depth and held[id(passage)] <= covered:
                continue  # it would add no anchor the chosen passages lack
            shingles = _shingles(passage.text)
            if any(_similar(shingles, other) for other in seen):
                continue
            seen.append(shingles)
            chosen.append(passage)
            covered |= held.get(id(passage), frozenset())
    return chosen
