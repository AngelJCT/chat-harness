"""T51a block parity: the page and Python find the same fenced blocks, with LF and with CRLF line endings.

The cases are shared with frontend/src/test/blocks.test.tsx; both read frontend/src/test/code_blocks.cases.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from chat_harness.blocks import FencedBlock, fenced_blocks
from chat_harness.grounding import code_blocks

CASES = json.loads((Path(__file__).parents[1] / "frontend/src/test/code_blocks.cases.json").read_text("utf-8"))["cases"]


def crlf(text: str) -> str:
    return re.sub(r"\r?\n", "\r\n", text)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
@pytest.mark.parametrize("ending", ["as written", "crlf"])
def test_fenced_blocks_match_the_shared_cases(case, ending):
    text = case["text"] if ending == "as written" else crlf(case["text"])
    expected = [FencedBlock(b["lang"], b["body"]) for b in case["blocks"]]
    assert fenced_blocks(text) == expected
    if "grounding_differs" not in case:  # the reader that decides what a model is sent finds as many blocks
        assert len(code_blocks(text)) == len(expected)


def test_a_lone_carriage_return_is_where_the_two_readers_part():
    """Recorded, not changed: grounding.code_blocks breaks at a lone CR (str.splitlines); the page does not."""
    text = "```html\rx\r```"
    assert fenced_blocks(text) == [] and len(code_blocks(text)) == 1


def test_a_no_break_space_before_the_language_is_trimmed_as_the_page_trims_it():
    assert fenced_blocks("```\u00a0HTML\n<p>x</p>\n```") == [FencedBlock("html", "<p>x</p>")]
