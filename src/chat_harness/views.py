"""JSON-ready views of a turn's sources, D8 check, and citations, shared by the API and the eval runner."""

from __future__ import annotations

from typing import Any

from chat_harness.grounding import Check, introduces, sentences
from chat_harness.labels import grouped
from chat_harness.search.passages import Passage
from chat_harness.search.pipeline import source_dates
from chat_harness.storage.evidence import Aliases, citations


def source_views(passages: list[tuple[str, Passage]]) -> list[dict[str, Any]]:
    """Each source once, with the aliases it was sent under. No passage text."""
    return [
        {"aliases": aliases, "url": p.url, "title": p.title, "snippet": p.snippet, "stale": p.stale,
         "fetched_at": p.fetched_at, "published": p.published, "modified": p.modified, "dates": source_dates(p)}
        for aliases, p in grouped(passages)
    ]


def check_view(check: Check | None) -> dict[str, Any] | None:
    if check is None:
        return None
    return {"checked": check.checked, "unsupported": check.unsupported, "uncited": check.uncited,
            "unknown_citations": check.unknown, "unsent_links": check.unsent,
            "single_source": check.single,  # rules 6 (T22); zero when the rule did not run or found none
            "unsupported_entities": check.entities,  # rules 7 (T24); zero when the rule did not run or found none
            "label": check.label(),
            "flags": [vars(f) for f in check.flags]}


def citation_views(text: str, seq: int, known: Aliases) -> list[dict[str, Any]]:
    """Each reference in an answer, resolved from the store; the page links only resolved ones."""
    out = []
    for c in citations(text, seq, known):
        p = None if c.source is None else c.source.passage
        out.append({"start": c.ref.start, "end": c.ref.end, "turn": c.seq, "alias": c.ref.alias, "status": c.status,
                    "url": None if p is None else p.url, "title": None if p is None else p.title})
    return out


def sentence_views(text: str, seq: int, known: Aliases) -> list[dict[str, Any]]:
    """An answer's sentences as D8 cuts them, each with what it cites, for the page's proof view.
    `support` is "cited" when a citation in the sentence names a source that was sent (this turn's or an
    earlier one's), "label" for a heading or a line that ends in a colon, and "plain" otherwise. It says what
    a sentence cites, never that the sentence is true: a cited sentence can still misstate its source."""
    cites = citations(text, seq, known)
    out = []
    for start, end in sentences(text):
        named = list(dict.fromkeys((c.seq, c.ref.alias) for c in cites
                                   if start <= c.ref.start < end and c.status != "unknown"))
        support = "cited" if named else "label" if introduces(text, start, end) else "plain"
        out.append({"start": start, "end": end, "support": support,
                    "cites": [{"turn": turn, "alias": alias} for turn, alias in named]})
    return out
