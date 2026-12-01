"""T51a: an answer saved as Markdown names the answer its view shows, and a cut-off answer says so.

On fixture transports and a synthetic store; the bodies are hand-written SSE (support.py), not recorded traffic.
"""

from __future__ import annotations

import contextlib
from typing import Callable, Iterator

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore
from support import adapter_for, answer_body, chunk, events, make_binding, respond, sse, transport

pytestmark = pytest.mark.anyio

ORIGIN = "http://127.0.0.1:8765"
BUSY = (b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})
EMPTY = sse(chunk(reasoning_content="..."), chunk(finish="stop"), "[DONE]")  # completes with no answer text


@contextlib.asynccontextmanager
async def serving(tmp_path, replies: Iterator[Callable[[], httpx.Response]]):
    """One hosted fixture binding with room for four attempts a turn; each dispatch takes the next reply."""
    binding = make_binding("hosted", execution={"max_attempts_per_turn": 4})
    t = transport(lambda request: next(replies)())
    store = ConversationStore.open(tmp_path / "chat.db")
    controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, t))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=8765)),
                                     base_url=ORIGIN) as client:
            yield client
        await controller.shutdown()
    finally:
        store.close()


async def start(client: httpx.AsyncClient) -> str:
    conversation = (await client.post("/api/conversations", json={})).json()["id"]
    events(await client.post(f"/api/conversations/{conversation}/messages", json={"text": "question", "binding": "hosted"}))
    return conversation


async def retry(client: httpx.AsyncClient, conversation: str) -> None:
    events(await client.post(f"/api/conversations/{conversation}/retry"))


async def turn_of(client: httpx.AsyncClient, conversation: str) -> dict:
    [turn] = (await client.get(f"/api/conversations/{conversation}")).json()["turns"]
    return turn


# --- the cut-off notice follows the kept answer's attempt -------------------------------------------------------

async def test_a_kept_cut_off_answer_stays_marked_through_an_empty_and_a_failed_retry(tmp_path):
    replies = iter([
        lambda: respond(answer_body("cut ", "short", finish="length")),
        lambda: respond(EMPTY),
        lambda: respond(*BUSY),
        lambda: respond(answer_body("whole answer")),
    ])
    async with serving(tmp_path, replies) as client:
        conversation = await start(client)
        first = await turn_of(client, conversation)
        assert (first["answer_text"], first["answer_finish_reason"]) == ("cut short", "length")
        assert first["max_output_tokens"] == 64  # make_binding's fixture cap, frozen with the turn

        await retry(client, conversation)  # completes with no text: the cut-off answer stays on display
        empty = await turn_of(client, conversation)
        assert (empty["last_attempt_status"], empty["attempts_used"]) == ("completed", 2)
        assert (empty["answer_text"], empty["answer_message_id"], empty["answer_finish_reason"]) == (
            "cut short", first["answer_message_id"], "length")

        await retry(client, conversation)  # fails
        failed = await turn_of(client, conversation)
        assert (failed["last_attempt_status"], failed["attempts_used"]) == ("failed", 3)
        assert (failed["answer_text"], failed["answer_finish_reason"]) == ("cut short", "length")

        await retry(client, conversation)  # a whole answer replaces it
        whole = await turn_of(client, conversation)
        assert (whole["answer_text"], whole["answer_finish_reason"]) == ("whole answer", "stop")
        assert whole["answer_message_id"] != first["answer_message_id"]


async def test_a_turn_with_no_kept_answer_has_no_finish_reason_to_show(tmp_path):
    async with serving(tmp_path, iter([lambda: respond(sse(chunk(reasoning_content="..."), chunk(finish="length"),
                                                               "[DONE]"))])) as client:
        turn = await turn_of(client, await start(client))
    assert (turn["answer_text"], turn["answer_finish_reason"]) == (None, None)


# --- the Markdown save refuses a stale answer id ("two-tab retry") ----------------------------------------------

async def test_a_stale_view_cannot_save_the_answer_that_replaced_it(tmp_path):
    a_text = "Answer A\r\n\r\n```html\r\n<p>ALPHA</p>\r\n```\r\n"  # CRLF, and a final line ending: kept as stored
    replies = iter([lambda: respond(answer_body(a_text)), lambda: respond(answer_body("Answer B\n\n```html\n<p>BETA</p>\n```"))])
    async with serving(tmp_path, replies) as client:
        conversation = await start(client)
        a = await turn_of(client, conversation)
        url = f"/api/turns/{a['id']}/answers/{{}}/export"

        saved_a = await client.get(url.format(a["answer_message_id"]))
        assert saved_a.status_code == 200 and saved_a.content == a_text.encode("utf-8")

        await retry(client, conversation)
        b = await turn_of(client, conversation)
        assert b["answer_message_id"] != a["answer_message_id"]

        stale = await client.get(url.format(a["answer_message_id"]))
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "answer_replaced"
        assert "ALPHA" not in stale.text and "BETA" not in stale.text

        current = await client.get(url.format(b["answer_message_id"]))
        assert current.status_code == 200 and current.content == b"Answer B\n\n```html\n<p>BETA</p>\n```"
        assert current.headers["content-type"] == "text/markdown; charset=utf-8"
        assert current.headers["content-disposition"] == f'attachment; filename="answer-{b["answer_message_id"]}.md"'
        assert current.headers["cache-control"] == "no-store"
        assert current.headers["x-content-type-options"] == "nosniff"

        made_up = await client.get(url.format("not-an-answer"))
        assert made_up.status_code == 409 and made_up.json()["error"]["code"] == "answer_replaced"
        unknown = await client.get(f"/api/turns/no-such-turn/answers/{b['answer_message_id']}/export")
        assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "unknown_turn"

        assert (await client.delete(f"/api/conversations/{conversation}")).status_code == 200
        gone = await client.get(url.format(b["answer_message_id"]))
        assert gone.status_code == 410 and gone.json()["error"]["code"] == "conversation_deleted"


async def test_a_turn_with_no_kept_answer_has_nothing_to_save(tmp_path):
    async with serving(tmp_path, iter([lambda: respond(EMPTY)])) as client:
        turn = await turn_of(client, await start(client))
        assert turn["answer_message_id"] is None
        response = await client.get(f"/api/turns/{turn['id']}/answers/anything/export")
    assert response.status_code == 409 and response.json()["error"]["code"] == "answer_replaced"
