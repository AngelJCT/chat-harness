"""The cleaned copy a preview draws (T51a, DECISIONS D57).

`clean` writes its own output from what `html.parser` reports: an allowed element as a tag it writes, an allowed
attribute with its value escaped, and text escaped. Nothing in the block is copied through as markup, so a `<`
reaches the output only where the cleaner starts a tag. What is allowed is one file, preview_allowed.json, which
the page's check (frontend/src/previewCheck.ts) reads too; this module keeps no list of its own. The rules are in
docs/tickets/T51.md, "Revised design, 2026-11-24", and the shared cases in frontend/src/test/preview_clean.cases.json.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from html.parser import HTMLParser
from importlib.resources import files
from typing import Any, NamedTuple

ALLOWED: dict[str, Any] = json.loads((files("chat_harness") / "preview_allowed.json").read_text(encoding="utf-8"))

_ELEMENTS = frozenset(ALLOWED["elements"])
_SVG = frozenset(ALLOWED["svg_elements"])
_VOID = frozenset(ALLOWED["void_elements"])
_DROPPED = frozenset(ALLOWED["dropped_with_content"])
_GLOBAL = frozenset(ALLOWED["global_attributes"])
_PREFIXES = tuple(ALLOWED["attribute_prefixes"])
_PER_ELEMENT = {name: frozenset(names) for name, names in ALLOWED["element_attributes"].items()}
_SVG_ATTRIBUTES = frozenset(ALLOWED["svg_attributes"])
_IMAGE = ALLOWED["image_address"]
_IMAGE_PREFIX = ALLOWED["image_address_prefix"]
_IMAGE_BLOCKED = tuple(ALLOWED["image_address_blocked_prefixes"])
_FRAGMENT = ALLOWED["fragment_address"]
_FRAGMENT_PREFIX = ALLOWED["fragment_address_prefix"]
_META_NAMES = frozenset(ALLOWED["meta_names"])
_KINDS = frozenset(ALLOWED["removed_kinds"]) | _DROPPED

# Elements the parser reads as text up to their end tag. A self-closed one is written closed: its start tag alone
# would make the next pass read the rest of the block as its text.
_TEXT_ELEMENTS = frozenset(HTMLParser.CDATA_CONTENT_ELEMENTS) | frozenset(
    getattr(HTMLParser, "RCDATA_CONTENT_ELEMENTS", ()))

_NAME = re.compile(r"[a-z][a-z0-9-]*")
# url( not followed, after optional spaces and at most one quote, by #. The page's check uses the same pattern.
_OUTSIDE_URL = re.compile(r"url\((?![ \t\n\r\f]*['\"]?#)", re.IGNORECASE)
# UNVERIFIED: "trimmed of whitespace" read as HTML's ASCII whitespace, so a value Python's str.strip would trim
# further (a no-break space, say) is not kept; the page's check trims the same characters.
_SPACE = " \t\n\r\f"
_ENTITY = re.compile(r"[a-zA-Z][-.a-zA-Z0-9]*")
_CHARREF = re.compile(r"[0-9]+|[xX][0-9a-fA-F]+")


_CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|([^\r\n\f]))")
_CSS_HEX = frozenset("0123456789abcdefABCDEF")
_CSS_FUNCTIONS = frozenset(("url", "image-set", "-webkit-image-set"))


def _allowed_image_address(value: str) -> bool:
    address = value.strip(_SPACE).lower()
    return address.startswith(_IMAGE_PREFIX) and not address.startswith(_IMAGE_BLOCKED)


def _strip_css_comments(text: str) -> str:
    out = []
    quote = None
    i = 0
    while i < len(text):
        c = text[i]
        if quote is not None:
            out.append(c)
            if c == "\\" and i + 1 < len(text):
                i += 1
                out.append(text[i])
                if text[i] == "\r" and i + 1 < len(text) and text[i + 1] == "\n":
                    i += 1
                    out.append(text[i])
            elif c in "\r\n\f":
                quote = None
            elif c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"":
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            out.append(" ")
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _css_unescape(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        digits, single = match.groups()
        if digits is None:
            return single
        point = int(digits, 16)
        if point == 0 or point > 0x10FFFF or 0xD800 <= point <= 0xDFFF:
            return "\ufffd"
        return chr(point)

    return _CSS_ESCAPE.sub(replace, text)


def _allowed_css_url_target(raw_arg: str) -> bool:
    target = _css_unescape(_strip_css_comments(raw_arg)).strip(_SPACE)
    if len(target) >= 2 and target[0] == target[-1] and target[0] in "'\"":
        target = target[1:-1].strip(_SPACE)
    return bool(target) and (target.startswith(_FRAGMENT_PREFIX) or _allowed_image_address(target))


def _css_comment_end(text: str, start: int) -> int:
    end = text.find("*/", start + 2)
    return len(text) if end < 0 else end + 2


def _css_string_end(text: str, start: int) -> int | None:
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            if i + 2 < len(text) and text[i + 1] == "\r" and text[i + 2] == "\n":
                i += 3
            else:
                i += 2 if i + 1 < len(text) else 1
            continue
        if text[i] in "\r\n\f":
            return i
        if text[i] == quote:
            return i + 1
        i += 1
    return None


def _css_escape_end(text: str, start: int) -> int:
    if start + 1 >= len(text) or text[start + 1] in "\r\n\f":
        return start + 1
    i = start + 1
    if text[i] in _CSS_HEX:
        count = 0
        while i < len(text) and count < 6 and text[i] in _CSS_HEX:
            i += 1
            count += 1
        if i < len(text):
            if text[i] == "\r" and i + 1 < len(text) and text[i + 1] == "\n":
                i += 2
            elif text[i] in _SPACE:
                i += 1
        return i
    return start + 2


def _css_name(text: str, start: int) -> tuple[str, int]:
    out = []
    i = start
    while i < len(text):
        c = text[i]
        if c.isascii() and (c.isalnum() or c in "_-") or not c.isascii():
            out.append(c.lower())
            i += 1
            continue
        if c == "\\":
            end = _css_escape_end(text, i)
            if end == i + 1:
                break
            out.append(_css_unescape(text[i:end]).lower())
            i = end
            continue
        break
    return "".join(out), i


def _css_space_end(text: str, start: int) -> int:
    i = start
    while i < len(text):
        if text[i] in _SPACE:
            i += 1
            continue
        if text[i] == "/" and i + 1 < len(text) and text[i + 1] == "*":
            i = _css_comment_end(text, i)
            continue
        break
    return i


def _css_function_close(text: str, opening: int) -> int | None:
    depth = 1
    i = opening + 1
    while i < len(text):
        c = text[i]
        if c in "'\"":
            end = _css_string_end(text, i)
            if end is None:
                return None
            i = end
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "*":
            i = _css_comment_end(text, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _css_import_end(text: str, start: int) -> int:
    depth = 0
    i = start
    while i < len(text):
        c = text[i]
        if c in "'\"":
            end = _css_string_end(text, i)
            if end is None:
                return len(text)
            i = end
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "*":
            i = _css_comment_end(text, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")" and depth:
            depth -= 1
        elif depth == 0 and c == ";":
            return i + 1
        elif depth == 0 and c in "\r\n":
            return i
        i += 1
    return len(text)


def _css_preceded(text: str, start: int) -> bool:
    return start > 0 and text[start - 1].isascii() and (text[start - 1].isalnum() or text[start - 1] in "_-")


def _css_string_target(raw: str) -> bool:
    target = _css_unescape(raw).strip(_SPACE)
    return bool(target) and (target.startswith(_FRAGMENT_PREFIX) or _allowed_image_address(target))


def _image_set_allowed(raw_arg: str) -> bool:
    i = 0
    while i < len(raw_arg):
        c = raw_arg[i]
        if c in "'\"":
            end = _css_string_end(raw_arg, i)
            if end is None or raw_arg[end - 1] != c or not _css_string_target(raw_arg[i + 1:end - 1]):
                return False
            i = end
            continue
        if c == "/" and i + 1 < len(raw_arg) and raw_arg[i + 1] == "*":
            i = _css_comment_end(raw_arg, i)
            continue
        if (c.isalpha() or c in "_-\\" or not c.isascii()) and not _css_preceded(raw_arg, i):
            name, end = _css_name(raw_arg, i)
            if name:
                opening = _css_space_end(raw_arg, end)
                if name == "url" and opening < len(raw_arg) and raw_arg[opening] == "(":
                    close = _css_function_close(raw_arg, opening)
                    if close is None or not _allowed_css_url_target(raw_arg[opening + 1:close]):
                        return False
                    i = close + 1
                    continue
                i = end
                continue
        if c == "\\":
            i = _css_escape_end(raw_arg, i)
            continue
        i += 1
    return True


def _scan_css(text: str) -> tuple[str, int, bool]:
    """The CSS with unsafe fetching constructs replaced, their count, and whether any was present."""
    out = []
    removed = 0
    unsafe = False
    i = 0
    while i < len(text):
        c = text[i]
        if c in "'\"":
            end = _css_string_end(text, i)
            if end is None:
                out.append(text[i:])
                break
            out.append(text[i:end])
            i = end
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "*":
            end = _css_comment_end(text, i)
            out.append(text[i:end])
            i = end
            continue
        if c == "@":
            name, end = _css_name(text, i + 1)
            if name == "import":
                i = _css_import_end(text, end)
                removed += 1
                unsafe = True
                continue
            out.append(c)
            i += 1
            continue
        if (c.isalpha() or c in "_-\\" or not c.isascii()) and not _css_preceded(text, i):
            name, end = _css_name(text, i)
            if name:
                opening = _css_space_end(text, end)
                if name in _CSS_FUNCTIONS and opening < len(text) and text[opening] == "(":
                    close = _css_function_close(text, opening)
                    raw_arg = text[opening + 1:] if close is None else text[opening + 1:close]
                    bad = close is None
                    if close is not None:
                        bad = (not _allowed_css_url_target(raw_arg) if name == "url"
                               else not _image_set_allowed(raw_arg))
                    if bad:
                        out.append("none")
                        removed += 1
                        unsafe = True
                        i = len(text) if close is None else close + 1
                        continue
                    out.append(text[i:close + 1])
                    i = close + 1
                    continue
                out.append(text[i:end])
                i = end
                continue
        if c == "\\":
            end = _css_escape_end(text, i)
            out.append(text[i:end])
            i = end
            continue
        out.append(c)
        i += 1
    return "".join(out), removed, unsafe


def _css_has_unsafe_address(text: str) -> bool:
    return _scan_css(text)[2]


def _clean_style_body(body: str) -> tuple[str, int]:
    cleaned, removed, _ = _scan_css(body)
    return cleaned, removed


class Cleaned(NamedTuple):
    html: str
    removed: dict[str, int]


def clean(block: str) -> Cleaned:
    """The block as the preview draws it, and how many things of each kind were removed."""
    parser = _Cleaner()
    parser.feed(block)
    parser.close()
    parser.finish()
    removed = {kind: n for kind, n in parser.removed.items() if n > 0 and kind in _KINDS}
    return Cleaned("".join(parser.out), removed)


def _attribute_kept(element: str, name: str, value: str) -> str | None:
    """None if the attribute is kept, else the kind it is counted under."""
    if not (_NAME.fullmatch(name) and (name in _GLOBAL or name in _PER_ELEMENT.get(element, ())
                                       or name.startswith(_PREFIXES)
                                       or (element in _SVG and name in _SVG_ATTRIBUTES))):
        return "handler" if name.startswith("on") else "attribute"
    if _IMAGE.get(element) == name and not _allowed_image_address(value):
        return "address"
    if _FRAGMENT.get(element) == name and not value.strip(_SPACE).startswith(_FRAGMENT_PREFIX):
        return "address"
    if name == "style":
        if _css_has_unsafe_address(value):
            return "address"
    elif "\\" in value or _OUTSIDE_URL.search(value):
        return "address"
    return None


class _Cleaner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.out: list[str] = []
        self.removed: Counter[str] = Counter()
        self._dropping: list[Any] | None = None  # [name, depth] of the element going with its content
        self._style: tuple[str, Counter[str], list[str], bool] | None = None  # start tag, counts, text, in_svg
        self._svg_depth: int = 0

    # --- tags ---

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, closed=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, closed=True)

    def _start(self, tag: str, attrs: list[tuple[str, str | None]], *, closed: bool) -> None:
        if self._dropping is not None:
            if tag == self._dropping[0] and not closed and tag not in _VOID:
                self._dropping[1] += 1
            return
        if self._style is not None:  # the parser reads a style's content as text; nothing else starts in it
            return
        if tag in _DROPPED:
            self.removed[tag] += 1
            if not closed and tag not in _VOID:
                self._dropping = [tag, 1]
            return
        if tag not in _ELEMENTS:
            self.removed["tag"] += 1
            return
        counts: Counter[str] = Counter()
        kept: list[tuple[str, str]] = []
        seen: set[str] = set()
        for name, value in attrs:
            if name in seen:  # the first of a name wins, as in a browser; later ones go uncounted
                continue
            seen.add(name)
            value = "" if value is None else value
            kind = _attribute_kept(tag, name, value)
            if kind is None:
                kept.append((name, value))
            else:
                counts[kind] += 1
        if tag == "meta":
            self._meta(attrs, kept, counts)
            return
        start = f"<{tag}" + "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in kept) + ">"
        if tag == "style" and not closed:
            self._style = (start, counts, [], self._svg_depth > 0)
            return
        if tag == "svg" and not closed:
            self._svg_depth += 1
        self.removed.update(counts)
        self.out.append(start)
        if closed and (tag in _SVG or tag in _TEXT_ELEMENTS):
            self.out.append(f"</{tag}>")

    def _meta(self, attrs: list[tuple[str, str | None]], kept: list[tuple[str, str]], counts: Counter[str]) -> None:
        values = dict(kept)
        if "charset" in values:
            written = [("charset", values["charset"])]
        elif "name" in values and values["name"].lower() in _META_NAMES:
            written = [(n, values[n]) for n in ("name", "content") if n in values]
        else:
            self.removed["meta"] += 1
            return
        self.removed.update(counts)
        omitted = len(kept) - len(written)
        if omitted > 0:
            self.removed["attribute"] += omitted
        self.out.append("<meta" + "".join(f' {n}="{html.escape(v, quote=True)}"' for n, v in written) + ">")

    def handle_endtag(self, tag: str) -> None:
        if self._dropping is not None:
            if tag == self._dropping[0]:
                self._dropping[1] -= 1
                if self._dropping[1] == 0:
                    self._dropping = None
            return
        if self._style is not None:
            if tag == "style":
                self._end_style()
            return
        if tag in _ELEMENTS and tag not in _VOID:
            if tag == "svg" and self._svg_depth > 0:
                self._svg_depth -= 1
            self.out.append(f"</{tag}>")

    def _end_style(self) -> None:
        assert self._style is not None
        start, counts, text, in_svg = self._style
        self._style = None
        body = "".join(text)
        if "<" in body:  # inside SVG a browser reads it as markup
            self.removed["style"] += 1
            return
        if in_svg:
            decoded = html.unescape(body)
            if "<" in decoded or _css_has_unsafe_address(decoded):
                self.removed["style"] += 1
                return
        cleaned_body, css_removed = _clean_style_body(body)
        if _css_has_unsafe_address(cleaned_body):  # fail closed if cleaning missed an address
            self.removed["style"] += 1
            return
        if css_removed:
            counts["address"] += css_removed
        self.removed.update(counts)
        self.out.append(f"{start}{cleaned_body}</style>")

    def finish(self) -> None:
        """At the end of the block: a style left open is closed; anything left dropping stays dropped."""
        if self._style is not None and self._dropping is None:
            self._end_style()

    # --- text ---

    def _text(self, text: str) -> None:
        if self._dropping is not None:
            return
        if self._style is not None:
            self._style[2].append(text)  # as written: CSS is not escaped text
            return
        self.out.append(html.escape(text, quote=False))

    def handle_data(self, data: str) -> None:
        self._text(data)

    def handle_entityref(self, name: str) -> None:
        if self._dropping is None and self._style is None and _ENTITY.fullmatch(name):
            self.out.append(f"&{name};")
        else:
            self._text(f"&{name}")

    def handle_charref(self, name: str) -> None:
        if self._dropping is None and self._style is None and _CHARREF.fullmatch(name):
            self.out.append(f"&#{name};")
        else:
            self._text(f"&#{name}")

    # --- everything else ---

    def handle_decl(self, decl: str) -> None:
        if self._dropping is not None or self._style is not None:
            return
        if decl.lower().startswith("doctype"):
            self.out.append("<!doctype html>")
        else:
            self.removed["comment"] += 1

    def _dropped(self, _: str) -> None:
        if self._dropping is None and self._style is None:
            self.removed["comment"] += 1

    handle_comment = handle_pi = unknown_decl = _dropped
