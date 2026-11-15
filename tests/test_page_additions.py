"""Page additions of 2026-11-11: live status (T17b's `progress` event), the settings the page shows, and a
conversation exported as Markdown (plan step 9.1). Synthetic content; both fixture bindings for the stream.
"""

from __future__ import annotations

import pytest

from chat_harness.providers.openai_chat import PROGRESS_STEP
from support import chunk, fake_chat_server, fake_llama_server, respond, sse
from test_corroboration import ALPHA, ASKED, BETA, PAGES, SEARCH, alias_of
from test_web_api import events, serving

pytestmark = pytest.mark.anyio

THOUGHT = "x" * 150  # three of these cross the step twice


def thinking(body_of_native=None):
    """A chat stream with three reasoning deltas, then the answer."""
    stream = sse(chunk(reasoning_content=THOUGHT), chunk(reasoning_content=THOUGHT), chunk(reasoning_content=THOUGHT),
                 chunk("The "), chunk("answer."), chunk(finish="stop"), "[DONE]")

    async def handler(request):
        if request.url.path.endswith("/chat/completions"):
            return respond(stream)
        return await body_of_native(request)

    return handler


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_the_stream_says_how_much_the_model_has_thought_and_the_answer_is_unchanged(tmp_path, binding):
    assert PROGRESS_STEP == 200
    servers = {"hosted": thinking(), "local": thinking(fake_llama_server())}
    async with serving(tmp_path, **servers) as h:
        conversation = await h.conversation(web_mode="off")
        stream = events(await h.send(conversation, "question", binding))
        kinds = [k for k, _ in stream]
        # The first reasoning text, then each time another 200 characters have arrived: 150, 300, 450.
        assert [d["reasoning_chars"] for k, d in stream if k == "progress"] == [150, 300, 450]
        assert kinds.index("progress") < kinds.index("text_delta") and kinds[-1] == "completed"
        assert all(set(d) == {"reasoning_chars"} for k, d in stream if k == "progress")  # a count, never the text
        assert "".join(d["text"] for k, d in stream if k == "text_delta") == "The answer."
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert stored["answer_text"] == "The answer." and THOUGHT not in str(stored)


async def test_an_answer_with_no_separate_reasoning_sends_no_progress(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation(web_mode="off")
        stream = events(await h.send(conversation, "question", "hosted"))
        assert "progress" not in [k for k, _ in stream]


async def test_the_page_can_read_what_the_process_runs_under(tmp_path):
    async with serving(tmp_path, web_settings={"corroboration": "check", "selection": "anchors"}) as h:
        h.controller.computed = ("arithmetic",)
        got = (await h.client.get("/api/settings")).json()
        assert got["computed"] == ["arithmetic"]
        assert got["web"] == {"online": True, "library": None, "coverage_trigger": "off", "corroboration": "check",
                              "query_form": "message", "selection": "anchors", "min_passage_words": 0,
                              "entity_check": False, "pronoun_subject": False, "release_model": False,
                              "library_cue": "factual", "unread_page": "snippet", "fresh_pages": "cached",
                              "result_dates": "off"}
    async with serving(tmp_path / "offline", web_settings={"enabled": False}) as h:
        assert (await h.client.get("/api/settings")).json()["web"]["online"] is False
    async with serving(tmp_path / "none", configured=False) as h:
        got = (await h.client.get("/api/settings")).json()
        assert (got["web"], got["computed"], got["changed"]) == (None, [], [])


async def test_the_settings_say_whether_the_library_is_indexed(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    (root / "ferry.md").write_text("# Ferry\n\nThe Zorvale ferry carried 4810 passengers in its first season.\n",
                                   encoding="utf-8")
    from chat_harness.search.library import Library

    async with serving(tmp_path) as h:
        library = Library([root], tmp_path / "index.db", passage_words=60, max_file_bytes=1_000_000)
        h.controller.web.library = library
        before = (await h.client.get("/api/settings")).json()["web"]["library"]
        assert before == {"roots": ["library"], "indexed": False, "built_at": None, "files": 0, "passages": 0,
                          "file_code": None, "file_code_wanted": "flat"}
        library.index()
        after = (await h.client.get("/api/settings")).json()["web"]["library"]
        assert (after["indexed"], after["files"], after["passages"]) == (True, 1, 1) and after["built_at"]
        assert (after["file_code"], after["file_code_wanted"]) == ("flat", "flat")  # T35: the index's form


def scripted(body: dict) -> str:
    a, b = alias_of(body, ALPHA), alias_of(body, BETA)
    return f"The ferry carried 4810 passengers [{a}]. Its hull weighs 77 tonnes [{b}]."


async def test_a_conversation_exports_as_markdown_from_the_store(tmp_path):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, hosted=fake_chat_server(reply=scripted)) as h:
        h.controller.computed = ("arithmetic",)
        conversation = await h.conversation(web_mode="on")
        await h.send(conversation, ASKED, "hosted")
        await h.send(conversation, "what is 15 + 27", "hosted")
        before = (h.transports["hosted"].count, len(h.searches.requests))

        response = await h.client.get(f"/api/conversations/{conversation}/export")
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/markdown")
        assert response.headers["content-disposition"] == f'attachment; filename="conversation-{conversation}.md"'
        text = response.text
        assert (h.transports["hosted"].count, len(h.searches.requests)) == before  # reading it sends nothing

        assert f"- Conversation: {conversation}" in text and "- Turns: 2" in text
        assert f"## Turn 1\n\n**You**\n\n> {ASKED}\n" in text
        assert "**Answer** · hosted (" in text and "The ferry carried 4810 passengers [S" in text
        assert f"- Lookup: searched " in text and f"“{ASKED}”" in text
        assert "- Check: number check: 2 cited sentences checked, 1 unsupported" in text
        assert "  - unsupported: “Its hull weighs 77 tonnes [S" in text
        assert "- Sources sent:" in text and f"Alpha harbour notes — {ALPHA} (Fetched " in text
        assert "## Turn 2" in text and "> what is 15 + 27" in text
        assert "**Answer** · computed by the harness (arithmetic); no model was called · attempts 1/2\n\n15 + 27 = 42" in text
        assert "4810 passengers in its first season" not in text  # sources are listed, their text is not copied

        missing = await h.client.get("/api/conversations/conv_missing/export")
        assert missing.status_code == 404


# --- the proof view's data: an answer's sentences and what each cites -------------------------------------


async def test_an_answer_comes_with_its_sentences_and_what_each_cites(tmp_path):
    """The same cut the check uses (`grounding.sentences`). A citation counts only when it names a source that
    was sent; a heading or a line ending in a colon is a label, not a sentence that lacks a citation."""

    def reply(body):
        a, b = alias_of(body, ALPHA), alias_of(body, BETA)
        return (f"## Summary\n\nThe ferry carried 4810 passengers [{a}]. It has 42 berths [{a}, {b}]. "
                f"Its captain is well liked. A claim with a made-up source [S9].\n\nIn short:\n- It sails daily.")

    async with serving(tmp_path, search=SEARCH, pages=PAGES, hosted=fake_chat_server(reply=reply)) as h:
        conversation = await h.conversation()
        stream = events(await h.send(conversation, ASKED, "hosted"))
        ended = stream[-1][1]
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert ended["sentences"] == stored["sentences"]  # the stream and the stored view agree
        sent = h.transports["hosted"].bodies[-1]
        text, a, b = stored["answer_text"], alias_of(sent, ALPHA), alias_of(sent, BETA)
        found = [(text[s["start"]:s["end"]], s["support"], [c["alias"] for c in s["cites"]]) for s in stored["sentences"]]
        assert found == [
            ("## Summary", "label", []),
            (f"The ferry carried 4810 passengers [{a}].", "cited", [a]),
            (f"It has 42 berths [{a}, {b}].", "cited", [a, b]),
            ("Its captain is well liked.", "plain", []),
            ("A claim with a made-up source [S9].", "plain", []),  # S9 was not sent: it supports nothing
            ("In short:", "label", []),
            ("- It sails daily.", "plain", []),
        ]
        assert all(c["turn"] == 1 for s in stored["sentences"] for c in s["cites"])


async def test_an_unanswered_turn_has_no_sentences(tmp_path):
    async def failing(request):
        return respond(b"", status=503, headers={"content-type": "text/plain"})

    async with serving(tmp_path, hosted=failing) as h:
        conversation = await h.conversation(web_mode="off")
        await h.send(conversation, "question", "hosted")
        assert (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]["sentences"] == []
