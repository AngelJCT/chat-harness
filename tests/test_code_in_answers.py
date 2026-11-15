"""T32, D8 rules 9: the answer check leaves code alone. Synthetic answers; no model, no network."""

from __future__ import annotations

import pytest

from chat_harness import grounding
from chat_harness.entities import entity_flags
from chat_harness.grounding import RULES, check, code_blocks, code_spans, links, refs, sentences, unsent_links
from chat_harness.storage.evidence import Aliases, as_history, citations
from chat_harness.views import sentence_views
from support import fake_chat_server
from test_corroboration import ALPHA, ASKED, PAGES, SEARCH, alias_of
from test_web_api import events, serving

SOURCES = {"S1": "The server listens on port 8080 and keeps 4 slots."}


def flags(text: str, sources=SOURCES):
    found = check(text, sources=sources, resolves=lambda n, a: False, turn=1)
    return [] if found is None else [(f.kind, text[f.start:f.end]) for f in found.flags]


def test_the_rules_version_moved():
    assert RULES >= 9


@pytest.mark.parametrize("block", [
    "```python\nport = 8080\nreturn 0\nfor i in range(10): pass\n```",
    "~~~\nport = 9999\n~~~",
    "   ```sh\ncurl http://127.0.0.1:8080/props --max-time 30\n   ```",
])
def test_a_fenced_block_is_not_read_for_sentences_or_numbers(block):
    text = f"The server listens on port 8080 [S1].\n\n{block}\n\nThat is all."
    assert flags(text) == []
    assert [text[a:b] for a, b in sentences(text)] == ["The server listens on port 8080 [S1].", "That is all."]


def test_a_number_outside_a_block_is_still_held_to_its_source():
    text = "The server keeps 99 slots [S1].\n\n```\nslots = 99\n```\n\nIt restarts every 7 days."
    assert flags(text) == [("unsupported", "The server keeps 99 slots [S1]."), ("uncited", "It restarts every 7 days.")]


def test_a_marker_in_code_is_not_a_citation():
    text = "Read the list [S1].\n\n```python\nfirst = arr[S1]\nrest = arr[S2, S3]\n```\n\nOr inline: `row[S9]`."
    assert [(r.alias, text[r.start:r.end]) for r in refs(text)] == [("S1", "S1")]
    assert flags(text) == []  # S9 and S2 are not unknown citations: they are code


def test_a_url_in_code_is_not_a_link_the_answer_gives():
    text = ("Ask the server:\n\n```sh\ncurl http://127.0.0.1:8080/props\n```\n\n"
            "Or open `http://127.0.0.1:8080/health`. The docs are at https://docs.fixture.example/api.")
    assert [url for *_, url in links(text)] == ["https://docs.fixture.example/api"]
    assert [text[f.start:f.end] for f in unsent_links(text, [])] == ["https://docs.fixture.example/api"]
    assert unsent_links("```\ncurl http://127.0.0.1:8080/props\n```", []) == ()


def test_a_url_a_turn_sent_inside_code_was_still_sent():
    passage = "[S1] Manual\nURL: https://docs.fixture.example/api\nRun `curl https://tools.fixture.example/get` first."
    assert unsent_links("Fetch it from https://tools.fixture.example/get first.", [passage]) == ()


def test_an_inline_spans_number_stays_part_of_its_sentence():
    """Angel's choice in T32: "the port is `8080` [S1]" is a claim; only links and citations in a span are code."""
    assert flags("The port is `8080` [S1].") == []
    assert flags("The port is `9090` [S1].") == [("unsupported", "The port is `9090` [S1].")]
    assert flags("The port is `9090`.") == [("uncited", "The port is `9090`.")]


def test_fences_are_found_as_the_page_finds_them():
    assert code_blocks("a\n```\nx = 1\ny = 2") == [(2, 17)]  # unclosed: to the end of the answer
    assert code_blocks("~~~~\n```\n~~~\n~~~~\nafter") == [(0, 18)]  # closed only by as many of its own character
    assert code_blocks("    ```\nfour spaces in: not a fence\n    ```") == []
    assert code_blocks("> ```\n> quoted\n> ```") == []  # the page shows this as a quote, so it is prose here too
    text = "Use `a` then:\n\n```\n`not a span`\n```\n\nand `b`."
    assert [text[a:b] for a, b in code_spans(text)] == ["`a`", "```\n`not a span`\n```\n", "`b`"]


def test_a_sentence_before_a_block_stands_on_its_own_words():
    text = "Run this with 4 slots [S1]:\n\n```\nserver --slots 4\n```"
    assert flags(text) == []
    assert flags("Run this with 5 slots [S1]:\n\n```\nserver --slots 5\n```") == [
        ("unsupported", "Run this with 5 slots [S1]:")]


def test_a_name_in_a_block_is_not_held_to_the_sources():
    text = "The manual covers the server [S1].\n\n```\n# by Captain Dorrin Halvek\nOwner = 'Zorvale Institute' [S1]\n```"
    assert entity_flags(text, sources=SOURCES) == ()


def test_an_answer_with_no_code_is_checked_as_before():
    text = "The server listens on port 8080 [S1]. It keeps 12 slots [S1]. It was built in 2019."
    assert flags(text) == [("unsupported", "It keeps 12 slots [S1]."), ("uncited", "It was built in 2019.")]
    assert code_spans(text) == []


def test_an_earlier_answers_code_goes_out_in_history_as_it_was_written():
    """Angel, 2026-11-14: a marker inside code is not a citation in history either. Before, `arr[S1]` in a code
    block was rewritten to `arr[t2:S1]` and S1 was listed under the answer."""
    known = Aliases({}, frozenset())
    only_code = "Read the list.\n\n```python\nfirst = arr[S1]\n```\n\nOr `row[S2]`."
    assert as_history(only_code, 2, known) == only_code  # nothing cited: sent byte for byte
    mixed = "The list has 4 rows [S1].\n\n```python\nfirst = arr[S1]\nrest = arr[S2, S3]\n```\n\nSee `row[S9]` [S3]."
    sent = as_history(mixed, 2, known)
    assert "The list has 4 rows [t2:S1]." in sent and "See `row[S9]` [t2:S3]." in sent  # prose citations are scoped
    assert "first = arr[S1]\nrest = arr[S2, S3]" in sent  # the code is untouched
    listed = sent.split("[Sources cited above", 1)[1]
    assert "t2:S1 " in listed and "t2:S3 " in listed and "S2" not in listed and "S9" not in listed
    assert [c.ref.alias for c in citations(mixed, 2, known)] == ["S1", "S3"]
    assert as_history("No citation and no code.", 2, known) == "No citation and no code."


def test_the_proof_views_sentences_leave_the_block_out():
    known = Aliases({}, frozenset())
    text = "## Steps\n\nStart it:\n\n```\nserver --port 8080\n```\n\nIt answers at once."
    assert [(text[s["start"]:s["end"]], s["support"]) for s in sentence_views(text, 1, known)] == [
        ("## Steps", "label"), ("Start it:", "label"), ("It answers at once.", "plain")]


@pytest.mark.anyio
async def test_a_stored_answer_with_code_carries_no_flag_or_citation_inside_it(tmp_path):
    def reply(body: dict) -> str:
        a = alias_of(body, ALPHA)
        return (f"The ferry carried 4810 passengers [{a}].\n\n```python\nseats = 300\nrow = seen[{a}]\n"
                "print('http://127.0.0.1:8080/props')\n```\n\nThat is the count.")

    async with serving(tmp_path, search=SEARCH, pages=PAGES, hosted=fake_chat_server(reply=reply)) as h:
        conversation = await h.conversation()
        ended = events(await h.send(conversation, ASKED, "hosted"))[-1][1]
        turn = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        text = turn["answer_text"]
        block = (text.index("```"), text.rindex("```") + 3)
        assert turn["check"]["flags"] == [] and ended["check"]["flags"] == []
        assert turn["check"]["label"].startswith("number check: 1 cited sentence")
        assert [c for c in turn["citations"] if block[0] <= c["start"] < block[1]] == []
        assert len(turn["citations"]) == 1
        assert all(not (block[0] <= s["start"] < block[1]) for s in turn["sentences"])
        assert turn["feedback"]["mark_good_refused"] is None  # an example URL in code no longer bars it


@pytest.mark.anyio
@pytest.mark.parametrize("cites_in_prose", [False, True])
async def test_the_no_lookup_note_follows_citations_in_prose_not_markers_in_code(tmp_path, cites_in_prose):
    """The note says earlier answers list sources. An answer whose only marker is inside code lists none."""

    def reply(body: dict) -> str:
        if len([m for m in body["messages"] if m["role"] == "user"]) > 1:
            return "A short poem."
        a = alias_of(body, ALPHA)
        prose = f"The ferry carried 4810 passengers [{a}]." if cites_in_prose else "The count is in the table."
        return f"{prose}\n\n```python\nrow = seen[{a}]\n```"

    async with serving(tmp_path, search=SEARCH, pages=PAGES, hosted=fake_chat_server(reply=reply)) as h:
        conversation = await h.conversation()
        events(await h.send(conversation, ASKED, "hosted"))
        events(await h.send(conversation, "write me a poem", "hosted"))  # not searched: no web block on this turn
        body = h.transports["hosted"].bodies[-1]["messages"]
        earlier = next(m["content"] for m in body if m["role"] == "assistant")
        assert ("[No web lookup for the message above]" in body[-1]["content"]) is cites_in_prose
        assert ("[Sources cited above" in earlier) is cites_in_prose
        assert "row = seen[S" in earlier and "seen[t1:" not in earlier  # the code went out as it was written
