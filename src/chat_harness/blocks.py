"""An answer's fenced code blocks as the page draws them (T51a): what Copy, block download and the preview use.

The rule is the page's (frontend/src/markdown.ts), kept in step by the shared cases in
frontend/src/test/code_blocks.cases.json. LF and CRLF end a line; a lone CR does not. A fence opens on a line of
three or more backticks (with no backtick after the run) or tildes, indented at most three spaces, and closes on
a line of the same character at least as many times, optionally followed by spaces or tabs; an unclosed fence
runs to the last line. The language is the info string's first word, lowercased. A body is the block's lines
joined with LF, fences excluded, indentation and empty lines kept. Blocks are indexed from zero in that order.

Separate from `grounding.code_blocks`, which decides what a model is sent and is not changed here: it reads lines
with `str.splitlines`, so it also breaks a line at a lone CR, U+2028, U+0085 and the like.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*\Z)|~{3,})")  # markdown.ts FENCE
_LANG = re.compile(r"[\w#+.-]+", re.ASCII)  # a JavaScript \w is ASCII
# What JavaScript's String.prototype.trim removes, so the first word is read where the page reads it.
_JS_SPACE = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
             "\u2028\u2029\u202f\u205f\u3000\ufeff")


class FencedBlock(NamedTuple):
    lang: str | None
    body: str


class FencedBlockInfo(NamedTuple):
    lang: str | None
    body: str
    closed: bool


def _lines(text: str) -> list[str]:
    """The text's lines at LF, each without the CR of a CRLF; a CR not followed by LF stays in its line."""
    lines = text.split("\n")
    return [line[:-1] if k + 1 < len(lines) and line.endswith("\r") else line for k, line in enumerate(lines)]


def fenced_blocks_info(text: str) -> list[FencedBlockInfo]:
    """Every fenced block of an answer, in displayed order, with its language, body, and whether its fence closed."""
    lines = _lines(text)
    blocks: list[FencedBlockInfo] = []
    i = 0
    while i < len(lines):
        fence = _FENCE.match(lines[i])
        if not fence:
            i += 1
            continue
        run = fence.group(1)
        lang = _LANG.match(lines[i][fence.end():].strip(_JS_SPACE))
        close = re.compile(rf" {{0,3}}{re.escape(run[0])}{{{len(run)},}}[ \t]*")
        body: list[str] = []
        i += 1
        while i < len(lines) and not close.fullmatch(lines[i]):
            body.append(lines[i])
            i += 1
        closed = i < len(lines)
        i += 1  # the closing fence, if there is one
        blocks.append(FencedBlockInfo(lang.group(0).lower() if lang else None, "\n".join(body), closed))
    return blocks


def fenced_blocks(text: str) -> list[FencedBlock]:
    """Every fenced block of an answer, in displayed order, with its language and body."""
    return [FencedBlock(b.lang, b.body) for b in fenced_blocks_info(text)]
