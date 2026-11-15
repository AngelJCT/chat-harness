"""T34 (DECISIONS D36): an answer the controller computes does not need llama-server.

A computed turn asks the runtime nothing, up or down: it is admitted on the model and limits the process
already knows, and its count is a typed estimate. Synthetic stores under tmp_path; the fixture llama-server
refuses connections while `served.up` is False.
"""

from __future__ import annotations

import contextlib
import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore
from support import Served, adapter_for, fake_chat_server, fake_llama_server, make_binding, transport
from test_detect import DETECT
from test_web_api import LOCAL, PORT, events

pytestmark = pytest.mark.anyio

ASKED, ANSWER = "2 + 2", "2 + 2 = 4"
UNASKED = "the controller computed the answer (arithmetic); nothing was searched; llama-server was not asked"
EXACT = {**LOCAL["llama_server"], "input_counting": "exact", "input_counting_source": "measurements/fixture.md"}


def named(counting: str = "estimate"):
    """A local binding whose model is named in the config, counting by estimate or (qualified) exactly."""
    if counting == "exact":
        return make_binding("local", connection=LOCAL["connection"], llama_server=EXACT)
    return make_binding("local", **LOCAL)


def detecting():
    return make_binding("local", model=DETECT, execution={"soft_limit_tokens": 3000}, **LOCAL)


class Running:
    def __init__(self, client, controller, wire, served, path) -> None:
        self.client, self.controller, self.wire, self.served, self.path = client, controller, wire, served, path

    async def conversation(self) -> str:
        return (await self.client.post("/api/conversations", json={})).json()["id"]

    async def send(self, conversation: str, text: str) -> httpx.Response:
        return await self.client.post(f"/api/conversations/{conversation}/messages",
                                      json={"text": text, "binding": "local"})

    def rows(self, sql: str) -> list[tuple]:
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()


@contextlib.asynccontextmanager
async def running(tmp_path, binding, *, computed=("arithmetic",)):
    served = Served()
    wire = transport(fake_llama_server(served=served))
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        controller = Controller(store, {"local": binding}, make=lambda b: adapter_for(b, wire), computed=computed)
        app = create_app(controller, port=PORT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url=f"http://127.0.0.1:{PORT}") as client:
            yield Running(client, controller, wire, served, tmp_path / "chat.db")
        await controller.shutdown()


def text_of(response) -> str:
    return "".join(d["text"] for k, d in events(response) if k == "text_delta")


# --- the runtime is down ------------------------------------------------------------------------------


@pytest.mark.parametrize("counting", ["estimate", "exact"])
@pytest.mark.parametrize("warm", [False, True], ids=["before any turn", "after a turn"])
async def test_a_binding_with_its_model_in_config_answers_with_the_runtime_down(tmp_path, counting, warm):
    async with running(tmp_path, named(counting)) as h:
        conversation = await h.conversation()
        if warm:
            assert events(await h.send(conversation, "hello there"))[-1][0] == "completed"
        h.served.up = False
        before = len(h.wire.requests)
        response = await h.send(conversation, ASKED)
        turn = next(d for k, d in events(response) if k == "turn")

        assert text_of(response) == ANSWER and events(response)[-1][0] == "completed"
        assert h.wire.requests[before:] == []  # nothing was asked of the server that is not there
        assert turn["answered_by"] == "controller:arithmetic" and turn["web"]["reason"] == UNASKED
        # The count describes a request that was not sent, and is never called exact.
        assert (turn["input"]["method"], turn["input"]["exactness"]) == ("utf8_bytes", "estimate")
        (method, exactness, answered_by), = h.rows(
            "SELECT admitted_input_method, admitted_input_exactness, answered_by FROM attempts ORDER BY rowid DESC LIMIT 1")
        assert (method, exactness, answered_by) == ("utf8_bytes", "estimate", "controller:arithmetic")
        assert h.rows("SELECT reason FROM turn_web ORDER BY rowid DESC LIMIT 1") == [(UNASKED,)]


async def test_a_detecting_binding_answers_on_the_model_it_last_read(tmp_path):
    async with running(tmp_path, detecting()) as h:
        conversation = await h.conversation()
        assert events(await h.send(conversation, "hello there"))[-1][0] == "completed"
        h.served.up = False
        before = len(h.wire.requests)
        response = await h.send(conversation, ASKED)

        assert text_of(response) == ANSWER and h.wire.requests[before:] == []
        # The turn names the model read for the turn before it; its record says the server was not asked.
        models = h.rows("SELECT model_id, working_limit_tokens FROM turns ORDER BY seq")
        assert models[0] == models[1] and models[1][0] and models[1][1] is not None
        assert h.rows("SELECT reason FROM turn_web ORDER BY rowid DESC LIMIT 1") == [(UNASKED,)]


async def test_a_detecting_binding_that_has_read_no_model_is_refused_and_says_why(tmp_path):
    async with running(tmp_path, detecting()) as h:
        conversation = await h.conversation()
        h.served.up = False
        response = await h.send(conversation, ASKED)

        assert response.status_code == 503 and response.json()["error"]["code"] == "runtime_unavailable"
        message = response.json()["error"]["message"]
        assert "The controller computed this answer (arithmetic), but local has read no model in this run" in message
        assert h.wire.requests == [("GET", "/props")]  # asked once, as before
        assert h.rows("SELECT COUNT(*) FROM turns") == [(0,)]  # nothing was stored


# --- the runtime is up --------------------------------------------------------------------------------


async def test_a_computed_turn_asks_a_running_server_nothing_either(tmp_path):
    async with running(tmp_path, named("exact")) as h:
        response = await h.send(await h.conversation(), ASKED)

        assert text_of(response) == ANSWER and h.wire.requests == []
        assert next(d for k, d in events(response) if k == "turn")["web"]["reason"] == UNASKED


async def test_a_detecting_binding_that_has_read_nothing_is_prepared_once_as_before(tmp_path):
    async with running(tmp_path, detecting()) as h:
        response = await h.send(await h.conversation(), ASKED)
        turn = next(d for k, d in events(response) if k == "turn")

        assert text_of(response) == ANSWER and ("GET", "/props") in h.wire.requests
        assert turn["web"]["reason"] == "the controller computed the answer (arithmetic); nothing was searched"
        (model_id, working), = h.rows("SELECT model_id, working_limit_tokens FROM turns")
        assert model_id and working is not None  # the model it has just read, and limits fitted to it


async def test_the_bindings_startup_notes_come_with_its_first_model_turn(tmp_path):
    async with running(tmp_path, named()) as h:
        conversation = await h.conversation()
        computed = next(d for k, d in events(await h.send(conversation, ASKED)) if k == "turn")
        assert computed["notes"] is None and h.wire.requests == []  # not prepared: its notes are still to come

        retried = events(await h.client.post(f"/api/conversations/{conversation}/retry"))
        turn = next(d for k, d in retried if k == "turn")
        assert retried[-1][0] == "completed" and turn["answered_by"] is None
        assert turn["notes"] and turn["notes"][0].startswith("llama-server: build ")
        assert ("GET", "/props") in h.wire.requests  # the retry asks the model, so it prepares the binding
        assert turn["input"]["method"] == "llama_server_tokenize"  # and counts natively


# --- a retry ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("binding, status, code", [
    (named(), 422, "context_refused"),  # prepared earlier: refused where its request is counted
    (detecting(), 503, "runtime_unavailable"),  # reads the model again: refused there
], ids=["model in config", "detecting"])
async def test_a_retry_asks_the_model_so_it_is_refused_while_the_runtime_is_down(tmp_path, binding, status, code):
    async with running(tmp_path, binding) as h:
        conversation = await h.conversation()
        assert events(await h.send(conversation, "hello there"))[-1][0] == "completed"
        h.served.up = False
        assert text_of(await h.send(conversation, ASKED)) == ANSWER
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")

        assert (retried.status_code, retried.json()["error"]["code"]) == (status, code)
        assert h.rows("SELECT COUNT(*) FROM attempts WHERE turn_id = (SELECT id FROM turns ORDER BY seq DESC LIMIT 1)") \
            == [(1,)]  # the refused retry used no attempt

        h.served.up = True  # and once it is back, the retry is the model's
        again = events(await h.client.post(f"/api/conversations/{conversation}/retry"))
        assert again[-1][0] == "completed" and next(d for k, d in again if k == "turn")["answered_by"] is None


async def test_a_retry_on_a_smaller_model_is_refused_by_the_turns_frozen_limits(tmp_path):
    async with running(tmp_path, detecting()) as h:
        conversation = await h.conversation()
        assert events(await h.send(conversation, "hello there"))[-1][0] == "completed"
        h.served.up = False
        assert text_of(await h.send(conversation, ASKED)) == ANSWER  # admitted on the limits last read
        h.served.up = True
        h.served.swap("/models/other/C-Q2_K.gguf", n_ctx=2048)
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")

        assert (retried.status_code, retried.json()["error"]["code"]) == (409, "retry_refused")
        assert "slot context of 2048" in retried.json()["error"]["message"]


# --- what does not change -------------------------------------------------------------------------------


async def test_a_message_the_model_answers_still_needs_the_runtime(tmp_path):
    async with running(tmp_path, named()) as h:
        h.served.up = False
        response = await h.send(await h.conversation(), "Explain how a tide table works")

        assert response.status_code == 503 and h.wire.requests == [("GET", "/props")]


async def test_without_a_computed_kind_the_refusal_is_what_it_was(tmp_path):
    async with running(tmp_path, named(), computed=()) as h:
        h.served.up = False
        response = await h.send(await h.conversation(), ASKED)

        assert response.status_code == 503
        assert "The controller computed" not in response.json()["error"]["message"]


async def test_a_hosted_bindings_computed_turn_is_what_it_was(tmp_path):
    wire = transport(fake_chat_server())
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        controller = Controller(store, {"hosted": make_binding("hosted")}, make=lambda b: adapter_for(b, wire),
                                computed=("arithmetic",))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=PORT)),
                                     base_url=f"http://127.0.0.1:{PORT}") as client:
            conversation = (await client.post("/api/conversations", json={})).json()["id"]
            response = await client.post(f"/api/conversations/{conversation}/messages",
                                         json={"text": ASKED, "binding": "hosted"})
            turn = next(d for k, d in events(response) if k == "turn")
        await controller.shutdown()

    assert turn["web"]["reason"] == "the controller computed the answer (arithmetic); nothing was searched"
    assert turn["notes"] == [] and wire.requests == []  # prepared as before: it has nothing to ask
