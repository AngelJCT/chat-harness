"""Opt-in section context for existing selected passages (E13).

Keep the immediately adjacent passage on each side when its section and
snapshot metadata match. Saved passages do not retain HTML paragraph
boundaries, so these are bounded section windows, not reconstructed paragraphs.
One neighbor on each side is a design choice, not a measured optimum.
No ranking, text, citation, admission or source-authority rule changes here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from chat_harness.search.passages import Passage, Source


@dataclass(frozen=True)
class SectionWindow:
    source: Source
    start: int  # zero-based inclusive position in the original source
    stop: int  # exclusive position
    focuses: tuple[Passage, ...]  # original selected objects, in selection order

    @property
    def passages(self) -> tuple[Passage, ...]:
        return self.source.passages[self.start:self.stop]


def _section_key(p: Passage) -> tuple:
    heading, separator, _ = p.text.partition("\n")
    # chunk() normalizes the body onto one line and prefixes its heading
    # path on a separate line. Snippet lines are not heading metadata.
    path = heading if separator and not p.snippet else None
    return (p.url, p.title, path, p.snippet, p.fetched_at, p.published,
            p.modified, p.stale, p.supplied, p.truncated)


def section_windows(sources: Sequence[Source], selected: Sequence[Passage]) -> tuple[SectionWindow, ...]:
    """Expand owned focuses, merging overlaps without discarding any selected text.

The caller must admit the complete prepared pack or refuse it. In particular,
it must not flatten these windows and silently clip a qualifier to fit a
budget. E13 uses the existing minimal controller's complete-evidence guard.
"""
    positions: dict[int, tuple[int, int]] = {}
    for source_index, source in enumerate(sources):
        for ordinal, passage in enumerate(source.passages):
            if passage.url != source.url:
                raise ValueError("passage URL does not belong to its source")
            if id(passage) in positions:
                raise ValueError("passage object has ambiguous source ownership")
            positions[id(passage)] = source_index, ordinal

    intervals: dict[int, list[tuple[int, int, list[tuple[int, Passage]]]]] = {}
    seen: set[int] = set()
    for rank, focus in enumerate(selected):
        if id(focus) not in positions:
            raise ValueError("selected passage is not an original source object")
        if id(focus) in seen:
            raise ValueError("selected passage appears more than once")
        seen.add(id(focus))
        source_index, ordinal = positions[id(focus)]
        passages = sources[source_index].passages
        start, stop = ordinal, ordinal + 1
        if not focus.snippet:
            key = _section_key(focus)
            if ordinal and _section_key(passages[ordinal - 1]) == key:
                start -= 1
            if stop < len(passages) and _section_key(passages[stop]) == key:
                stop += 1
        intervals.setdefault(source_index, []).append((start, stop, [(rank, focus)]))

    ranked_windows: list[tuple[int, SectionWindow]] = []
    for source_index, ranges in intervals.items():
        merged: list[tuple[int, int, list[tuple[int, Passage]]]] = []
        for start, stop, focuses in sorted(ranges, key=lambda r: (r[0], r[1])):
            if merged and start < merged[-1][1]:
                previous_start, previous_stop, previous_focuses = merged.pop()
                merged.append((previous_start, max(previous_stop, stop), previous_focuses + focuses))
            else:
                merged.append((start, stop, focuses))
        for start, stop, focuses in merged:
            focuses.sort(key=lambda f: f[0])
            ranked_windows.append((focuses[0][0], SectionWindow(
                sources[source_index], start, stop, tuple(p for _, p in focuses))))
    ranked_windows.sort(key=lambda w: w[0])
    return tuple(window for _, window in ranked_windows)
