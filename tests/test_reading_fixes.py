"""T46 (DECISIONS D50): four places where text was read wrong before it was sent. Synthetic text and fixture
transports only; no model is run and nothing is measured."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import zoneinfo

import pytest

from chat_harness.computed import dates, recall
from chat_harness.grounding import RULES, check, code_blocks, code_spans, links, refs, sentences, unsent_links
from chat_harness.search.extract import Body, extract
from chat_harness.search.library import _markdown_page
from chat_harness.search.passages import chunk
from chat_harness.storage.evidence import Aliases, as_history
from support import fake_chat_server, fake_llama_server
from test_web_api import QUESTION, serving

STUB = "\n\n[Sources cited above"


# --- A: a citation range from an earlier turn keeps its turn ------------------------------------------


def named(text: str, seq: int) -> list[tuple[int, str]]:
    """The turn and alias of every reference `refs` reads, a bare alias taken as turn `seq`."""
    return [(seq if r.turn is None else r.turn, r.alias) for r in refs(text)]


def stub_names(sent: str) -> list[str]:
    return [line.split(" ", 1)[0] for line in sent.split(STUB, 1)[1].split("\n")[1:]]


@pytest.mark.parametrize("answer, rewritten", [
    ("It rose [t1:S2–S5] then.", "It rose [t1:S2–S5] then."),  # a scoped start with a bare end: left as written
    ("It rose [t1:S5–S2] then.", "It rose [t1:S5–S2] then."),  # backwards: two ends, both in turn 1
    ("It rose [t1:S2–S90] then.", "It rose [t1:S2–S90] then."),  # too wide: two ends, both in turn 1
    ("It rose [S2–t1:S5] then.", "It rose [t3:S2–t1:S5] then."),  # a bare start with a scoped end
    ("It rose [t1:S2, S3] then.", "It rose [t1:S2, t3:S3] then."),  # a list
    ("It rose [S2–S5] then.", "It rose [t3:S2–t3:S5] then."),
    ("It rose [any of t1:S2-S4; S6] then.", "It rose [any of t1:S2-S4; t3:S6] then."),
])
def test_a_rewritten_answer_names_the_same_turn_and_alias_for_every_reference(answer, rewritten):
    known = Aliases({}, frozenset())
    sent = as_history(answer, 3, known)
    text = sent.split(STUB, 1)[0]
    assert text == rewritten
    assert named(text, 3) == named(answer, 3)
    assert stub_names(sent) == list(dict.fromkeys(f"t{t}:{a}" for t, a in named(answer, 3)))


def test_a_range_inside_code_is_sent_as_written():
    answer = "It rose [t1:S2–S5].\n\n```\nx = arr[t1:S2–S5]\n```\n\nSee `row[S2–S5]`."
    sent = as_history(answer, 3, Aliases({}, frozenset()))
    assert sent.split(STUB, 1)[0] == answer
    assert stub_names(sent) == ["t1:S2", "t1:S3", "t1:S4", "t1:S5"]


RANGED = "It rose [t1:S2–S5] then."


def three_turns(body: dict) -> str:
    users = sum(1 for m in body["messages"] if m["role"] == "user")
    return {1: "The release added slot erase [S1].", 2: RANGED}.get(users, "Done.")


@pytest.mark.anyio
@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_history_a_third_turn_sends_keeps_an_earlier_turns_range(tmp_path, binding):
    servers = {"hosted": fake_chat_server(reply=three_turns), "local": fake_llama_server(reply=three_turns)}
    async with serving(tmp_path, **servers) as h:
        conversation = await h.conversation()
        for _ in range(3):
            await h.send(conversation, QUESTION, binding)
        third = h.transports[binding].bodies[-1]["messages"]

    prior = third[-2]["content"]
    assert prior.startswith(RANGED + STUB)
    assert stub_names(prior) == ["t1:S2", "t1:S3", "t1:S4", "t1:S5"]


# --- B: a code block after an empty table row keeps its lines -----------------------------------------


@pytest.mark.parametrize("row", ["<tr></tr>", "<tr><td></td></tr>", "<tr><td>a</td></tr>"])
@pytest.mark.parametrize("keep_code", [True, False])
def test_a_pre_after_a_table_row_is_read_by_the_setting(row, keep_code):
    html = f"<html><body><table>{row}</table><pre>def f():\n    return 1</pre></body></html>".encode()
    body = Body("library:manuals/a.html", "text/html", "utf-8", html, False,
                "2026-11-20T00:00:00+00:00", "2026-11-20T00:00:00+00:00", None, None)
    blocks = [(b.text, b.kept) for b in extract(body, keep_code=keep_code).blocks]
    code = ("def f():\n    return 1", True) if keep_code else ("def f(): return 1", False)
    assert blocks == ([("a", False)] if "a" in row else []) + [code]


def read(html: str, keep_code: bool) -> list[tuple[bool, str]]:
    body = Body("library:manuals/a.html", "text/html", "utf-8", f"<html><body>{html}</body></html>".encode(), False,
                "2026-11-20T00:00:00+00:00", "2026-11-20T00:00:00+00:00", None, None)
    return [(b.kept, b.text) for b in extract(body, keep_code=keep_code).blocks]


@pytest.mark.parametrize("html, blocks", [
    ("<table><tr><td><h2>T</h2>tail text</td><td>b</td></tr></table>", [(False, "T"), (False, "tail text | b")]),
    ("<table><tr></tr></table><p>after the table</p>", [(False, "after the table")]),
    ("<table><tr><td>a</td><td>b</td></tr></table><p>after the table</p>", [(False, "a | b"), (False, "after the table")]),
])
def test_a_page_read_without_kept_code_gives_the_blocks_it_gave_before(html, blocks):
    """Fix B is on the kept path only: a web page (keep_code off) is read exactly as before T46."""
    assert read(html, False) == blocks


def test_a_heading_in_a_cell_is_read_the_same_with_kept_code():
    assert read("<table><tr><td><h2>T</h2>tail text</td><td>b</td></tr></table>", True) == [
        (False, "T"), (False, "tail text | b")]


# --- C: a line that opens with inline code is not a fence ---------------------------------------------

INLINE_FIRST = "```inline``` works.\nThe cost is 9999 dollars and https://invented.example/x."


def test_the_rules_version_is_10():
    assert RULES == 10


def test_a_line_that_opens_with_inline_code_is_checked_as_prose():
    assert code_blocks(INLINE_FIRST) == []
    assert [INLINE_FIRST[a:b] for a, b in sentences(INLINE_FIRST)] == [
        "```inline``` works.", "The cost is 9999 dollars and https://invented.example/x."]
    assert [url for *_, url in links(INLINE_FIRST)] == ["https://invented.example/x"]
    found = check(INLINE_FIRST, sources={"S1": "The cost is 12 dollars."}, resolves=lambda n, a: False, turn=1)
    assert [(f.kind, INLINE_FIRST[f.start:f.end]) for f in found.flags] == [
        ("uncited", "The cost is 9999 dollars and https://invented.example/x.")]
    assert [INLINE_FIRST[f.start:f.end] for f in unsent_links(INLINE_FIRST, [])] == ["https://invented.example/x"]


def test_a_real_fence_and_a_tilde_fence_with_backticks_after_it_are_still_fences():
    fenced = "Run it:\n\n```python\nx = 9999\n```\n\nDone."
    assert [fenced[a:b] for a, b in code_blocks(fenced)] == ["```python\nx = 9999\n```\n"]
    tilde = "Run it:\n\n~~~ `sh` here\nx = 9999\n~~~\n\nDone."
    assert [tilde[a:b] for a, b in code_blocks(tilde)] == ["~~~ `sh` here\nx = 9999\n~~~\n"]
    closing = "```\nx = 1\n```\nafter"  # a closing fence is read as before
    assert [closing[a:b] for a, b in code_spans(closing)] == ["```\nx = 1\n```\n"]


@pytest.mark.parametrize("keep", [True, False])
def test_the_same_line_in_a_local_markdown_file_is_prose(keep):
    page = _markdown_page("library:manuals/a.md", f"# Notes\n\n{INLINE_FIRST}\n\nMore text.\n", "a", keep)
    passages = [p.text for p in chunk(page, 60, fetched_at="2026-11-20T00:00:00+00:00").passages]
    assert passages == [f"Notes\n{' '.join(INLINE_FIRST.split())} More text."]
    assert not any(b.kept for b in page.blocks)


# --- D: two slips in computed answers ------------------------------------------------------------------

ZONE = "America/Puerto_Rico"
NOW = dt.datetime(2026, 11, 11, 14, 0, tzinfo=zoneinfo.ZoneInfo(ZONE))  # a Wednesday


@pytest.mark.parametrize("message", [
    "¿Qué fecha es hace en 5 días?",  # both directions
    "¿Qué fecha es hace dentro de 5 días?",
    "¿Qué fecha fue en 5 días?",  # past, ahead
    "¿Qué fecha fue dentro de 5 días?",
    "¿Qué fecha será hace 5 días?",  # future, back
    "What date will it be 5 days ago?",
    "What will be the date 5 days ago?",
    "What was the date in 5 days?",  # sent to the model before this ticket too
    "What date is it in 5 days ago?",
])
def test_a_date_question_that_contradicts_itself_goes_to_the_model(message):
    assert dates(message, NOW, ZONE) is None


@pytest.mark.parametrize("message, answer", [
    ("¿Qué fecha fue hace 5 días?", "El viernes 2026-11-06 (5 días antes del miércoles 2026-11-11)."),
    ("¿Qué fecha será en 5 días?", "El lunes 2026-11-16 (5 días después del miércoles 2026-11-11)."),
    ("¿Qué fecha será dentro de 2 semanas?", "El miércoles 2026-11-25 (14 días después del miércoles 2026-11-11)."),
    ("¿Qué fecha es en 5 días?", "El lunes 2026-11-16 (5 días después del miércoles 2026-11-11)."),
    ("¿Qué fecha es hace 5 días?", "El viernes 2026-11-06 (5 días antes del miércoles 2026-11-11)."),
    ("What was the date 5 days ago?", "Friday 2026-11-06 (5 days before Wednesday 2026-11-11)."),
    ("What date will it be in 5 days?", "Monday 2026-11-16 (5 days after Wednesday 2026-11-11)."),
    ("What date will it be 5 days from now?", "Monday 2026-11-16 (5 days after Wednesday 2026-11-11)."),
    ("What is the date 5 days ago?", "Friday 2026-11-06 (5 days before Wednesday 2026-11-11)."),
])
def test_a_date_question_that_does_not_contradict_itself_is_answered_as_before(message, answer):
    assert dates(message, NOW, ZONE) == answer


@pytest.mark.parametrize("message, topic", [
    (unicodedata.normalize("NFD", "¿Qué dije sobre canción?"), unicodedata.normalize("NFD", "canción")),
    ("What did I say about straße?", "straße"),
    ("What did I say about  the   Straße  trip?", "the Straße trip"),
])
def test_a_recall_topic_is_quoted_as_it_was_written(message, topic):
    answer = recall(message, lambda: [(1, "Nothing about it here.")])
    quoted = re.search(r"[“«](.*)[”»]", answer).group(1)
    assert quoted == topic


def test_a_folded_topic_still_finds_the_messages_it_found():
    earlier = [(1, "I like the song canción a lot."), (2, "The Strasse is long.")]
    assert recall(unicodedata.normalize("NFD", "¿Qué dije sobre canción?"), lambda: earlier) == (
        "En el turno 1 escribiste:\n> I like the song canción a lot.")
    assert recall("What did I say about straße?", lambda: earlier) == "In turn 2 you wrote:\n> The Strasse is long."
