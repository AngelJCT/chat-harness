"""Readable text from a fetched page, with the standard library's HTML parser (T7).

Kept: the title, headings, and the text of every block outside the dropped
regions (paragraphs, list items, table rows with cells joined by " | ",
preformatted text, quotations, and text placed directly in containers).
Dropped: scripts, styles, navigation, headers, footers, asides, forms, and
embedded frames. Dates the page states (meta tags and JSON-LD) are kept as
written; the fetch time is recorded separately and never stands in for them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

from chat_harness.search.fetch import Body

_DROP = frozenset(
    "script style noscript template svg nav header footer aside form iframe object embed button select "
    "textarea dialog menu".split()
)
_BLOCK = frozenset(
    "address article blockquote body br caption dd details div dl dt fieldset figcaption figure h1 h2 h3 h4 h5 h6 "
    "hr li main ol p pre section summary table tbody td tfoot th thead tr ul".split()
)
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_PUBLISHED = frozenset({"article:published_time", "og:published_time", "datepublished", "date", "dc.date",
                        "dcterms.date", "dcterms.created"})
_MODIFIED = frozenset({"article:modified_time", "og:updated_time", "datemodified", "dcterms.modified",
                       "last-modified"})
_LD_DATE = re.compile(r'"(datePublished|dateModified)"\s*:\s*"([^"]{4,40})"')
_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?([A-Za-z0-9._:-]+)""", re.IGNORECASE)


@dataclass(frozen=True)
class Block:
    text: str
    heading: int = 0  # 1-6 for a heading, 0 for text


@dataclass(frozen=True)
class Page:
    url: str
    title: str | None
    blocks: tuple[Block, ...]
    published: str | None  # as the page states it
    modified: str | None
    truncated: bool


def decode(body: Body) -> str:
    charset = body.charset
    if charset is None:
        found = _META_CHARSET.search(body.data[:4096])
        charset = found.group(1).decode("ascii") if found else "utf-8"
    try:
        return body.data.decode(charset, errors="replace")
    except LookupError:
        return body.data.decode("utf-8", errors="replace")


def extract(body: Body) -> Page:
    text = decode(body)
    if body.content_type == "text/plain":
        blocks = tuple(Block(" ".join(p.split())) for p in re.split(r"\n\s*\n", text) if p.strip())
        return Page(body.url, None, blocks, None, None, body.truncated)
    parser = _Reader()
    parser.feed(text)
    parser.close()
    parser.flush()
    title = parser.title or parser.og_title or next((b.text for b in parser.blocks if b.heading == 1), None)
    return Page(body.url, title, tuple(parser.blocks), parser.published, parser.modified, body.truncated)


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.title: str | None = None
        self.og_title: str | None = None
        self.published: str | None = None
        self.modified: str | None = None
        self._dropped = 0  # depth inside dropped elements
        self._in_title = False
        self._in_ld = False
        self._heading = 0
        self._text: list[str] = []
        self._cells: list[str] | None = None  # the current table row's cells

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {k.lower(): v or "" for k, v in attrs}
        if tag == "meta":
            self._meta(attributes)
            return
        if tag == "script" and attributes.get("type", "").lower() == "application/ld+json":
            self._in_ld = True
            return
        if tag in _DROP:
            if tag not in _VOID:
                self._dropped += 1
            return
        if tag == "title":
            self._in_title = not self._dropped  # an SVG's <title> names the image, not the page
            return
        if self._dropped:
            return
        if tag in ("td", "th"):
            self._cell()
            if self._cells is None:
                self._cells = []
            return
        if tag in _BLOCK:
            self.flush()
            if tag == "tr":
                self._cells = []
            if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
                self._heading = int(tag[1])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta":
            self._meta({k.lower(): v or "" for k, v in attrs})
        elif tag in _BLOCK and not self._dropped:
            self.flush()

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_ld:
            self._in_ld = False
            return
        if tag in _DROP:
            self._dropped = max(0, self._dropped - 1)
            return
        if tag == "title":
            self._in_title = False
            return
        if self._dropped:
            return
        if tag in ("td", "th"):
            self._cell()
        elif tag in _BLOCK:
            self.flush()

    def handle_data(self, data: str) -> None:
        if self._in_ld:
            for name, value in _LD_DATE.findall(data):
                if name == "datePublished":
                    self.published = self.published or value
                else:
                    self.modified = self.modified or value
            return
        if self._in_title:
            self.title = ((self.title or "") + " " + " ".join(data.split())).strip() or None
            return
        if not self._dropped:
            self._text.append(data)

    def _meta(self, attributes: dict[str, str]) -> None:
        name = (attributes.get("property") or attributes.get("name") or attributes.get("itemprop") or "").lower()
        content = " ".join(attributes.get("content", "").split())
        if not content:
            return
        if name == "og:title":
            self.og_title = self.og_title or content
        elif name in _PUBLISHED:
            self.published = self.published or content
        elif name in _MODIFIED:
            self.modified = self.modified or content

    def _cell(self) -> None:
        text = " ".join("".join(self._text).split())
        self._text = []
        if text and self._cells is not None:
            self._cells.append(text)
        elif text:
            self.blocks.append(Block(text))

    def flush(self) -> None:
        if self._cells:
            self._cell()
            self.blocks.append(Block(" | ".join(self._cells)))
            self._cells = None
        text = " ".join("".join(self._text).split())
        self._text = []
        if text:
            self.blocks.append(Block(text, self._heading))
        self._heading = 0
