"""Readable text from a fetched page, with the standard library's HTML parser (T7).

Kept: the title, headings, and the text of every block outside the dropped
regions (paragraphs, list items, table rows with cells joined by " | ",
preformatted text, quotations, and text placed directly in containers).
Dropped: scripts, styles, navigation, headers, footers, asides, forms, and
embedded frames. Dates the page states (meta tags and JSON-LD) are kept as
written; the fetch time is recorded separately and never stands in for them.

A table row is one block. Inside a cell, a line break, paragraph, list item or
other block that is not table structure or a heading ends a piece of the
cell, not the row; the pieces are joined with a space (T20). A heading or a
nested table inside a cell ends the row. A cell with several pieces and more
than `_CELL_WORDS` words is a layout cell, as on a page laid out with a
table: its pieces are blocks of their own.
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
# Block tags that end a piece of an open table cell instead of its row (T20).
_CELL_BREAKS = _BLOCK - frozenset("caption h1 h2 h3 h4 h5 h6 table tbody td tfoot th thead tr".split())
_CELL_WORDS = 60  # a design choice, not a measurement: a longer cell of several pieces is layout, not data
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
    kept: bool = False  # T35: a code block; `text` is its lines as written, and is not rejoined into words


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


def kept_lines(lines: list[str]) -> list[str]:
    """A code block's lines (T35): leading whitespace as written, trailing whitespace dropped, and no blank
    lines at either end."""
    lines = [line.rstrip() for line in lines]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def extract(body: Body, *, keep_code: bool = False) -> Page:
    """`keep_code` (T35) is for a local file: a `<pre>` outside a table becomes a kept block. A fetched web
    page is read without it, as before."""
    text = decode(body)
    if body.content_type == "text/plain":
        blocks = tuple(Block(" ".join(p.split())) for p in re.split(r"\n\s*\n", text) if p.strip())
        return Page(body.url, None, blocks, None, None, body.truncated)
    parser = _Reader(keep_code)
    parser.feed(text)
    parser.close()
    parser.flush()
    title = parser.title or parser.og_title or next((b.text for b in parser.blocks if b.heading == 1), None)
    return Page(body.url, title, tuple(parser.blocks), parser.published, parser.modified, body.truncated)


class _Reader(HTMLParser):
    def __init__(self, keep_code: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self._keep_code = keep_code
        self._pre = 0  # T35: depth inside a <pre> whose lines are kept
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
        self._cells: list[str] | None = None  # the current table row's closed cells
        self._parts: list[str] = []  # the open cell's pieces so far
        self._in_cell = False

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
        if self._pre:  # inside a kept <pre>: its markup is not structure, and a <br> is a line end
            if tag == "pre":
                self._pre += 1
            elif tag == "br":
                self._text.append("\n")
            return
        # A row with no closed cells ([]) does not hold a <pre> back (T46): an empty row leaves `_cells` as [] after
        # its table, and `is None` here kept every later <pre> in the file from being kept.
        if tag == "pre" and self._keep_code and not self._in_cell and not self._cells:
            self.flush()
            self._pre = 1
            return
        if tag in ("td", "th"):
            self._cell()
            if self._cells is None:
                self._cells = []
            self._in_cell = True
            return
        if tag in _BLOCK:
            self._boundary(tag)
            if tag == "tr":
                self._cells = []
            if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
                self._heading = int(tag[1])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta":
            self._meta({k.lower(): v or "" for k, v in attrs})
        elif self._pre and not self._dropped:
            if tag == "br":
                self._text.append("\n")
        elif tag in _BLOCK and not self._dropped:
            self._boundary(tag)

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
        if self._pre:
            if tag == "pre":
                self._pre -= 1
                if not self._pre:
                    self._kept()
            return
        if tag in ("td", "th"):
            self._cell()
        elif tag in _BLOCK:
            self._boundary(tag)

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

    def _boundary(self, tag: str) -> None:
        """A block tag: inside an open cell it ends a piece of the cell, unless it is table structure or a heading."""
        if self._in_cell and tag in _CELL_BREAKS:
            self._piece()
        else:
            self.flush()

    def _piece(self) -> None:
        text = " ".join("".join(self._text).split())
        self._text = []
        if text:
            self._parts.append(text)

    def _cell(self) -> None:
        """Close the open cell. Its pieces, joined, are one cell of the row; a long cell of several pieces is a
        layout cell, and its pieces are blocks."""
        self._piece()
        parts, self._parts, self._in_cell = self._parts, [], False
        if not parts:
            return
        if self._cells is None:  # text outside any row
            self.blocks += [Block(part) for part in parts]
        elif len(parts) > 1 and sum(len(part.split()) for part in parts) > _CELL_WORDS:
            if self._cells:
                self.blocks.append(Block(" | ".join(self._cells)))
                self._cells = []
            self.blocks += [Block(part) for part in parts]
        else:
            self._cells.append(" ".join(parts))

    def _kept(self) -> None:
        """Close a kept <pre>: its lines as written, without trailing whitespace or blank lines at its ends."""
        text, self._text = "".join(self._text), []
        lines = kept_lines(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        if lines:
            self.blocks.append(Block("\n".join(lines), kept=True))

    def flush(self) -> None:
        if self._pre:  # the page ended inside a <pre>
            self._pre = 0
            self._kept()
            return
        if self._cells:
            self._cell()
            if self._cells:
                self.blocks.append(Block(" | ".join(self._cells)))
            self._cells = None
        self._in_cell = False
        parts, self._parts = self._parts, []
        self.blocks += [Block(part) for part in parts]  # an open cell's pieces, when a heading or a table ends it
        text = " ".join("".join(self._text).split())
        self._text = []
        if text:
            self.blocks.append(Block(text, self._heading))
        self._heading = 0
