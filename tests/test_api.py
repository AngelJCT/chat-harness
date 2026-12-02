"""HTTP API over the shared controller (T5), on fixture transports.

These test the controller and its routes, not provider compatibility, which
the live suites cover; so they run on fixtures only.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from dataclasses import dataclass

import httpx
import pytest
import uvicorn

from chat_harness.api import create_app
from chat_harness.controller import Controller, RetryRefused
from chat_harness.storage.store import ConversationStore
from support import (
    CountingTransport, adapter_for, events, fake_chat_server, fake_llama_server, finished_pid, make_binding, respond,
    transport,
)

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
BUSY = (b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


@dataclass
class Harness:
    client: httpx.AsyncClient
    store: ConversationStore
    controller: Controller
    transports: dict[str, CountingTransport]

    async def conversation(self, system: str | None = None) -> str:
        response = await self.client.post("/api/conversations", json={"system_prompt": system})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def send(self, conversation_id: str, text: str, binding: str) -> httpx.Response:
        return await self.client.post(f"/api/conversations/{conversation_id}/messages",
                                      json={"text": text, "binding": binding})


@contextlib.asynccontextmanager
async def serving(tmp_path, **handlers):
    """An app whose bindings are `local` (llama-server on loopback) and/or `hosted` (fixture.invalid)."""
    bindings = {}
    if "local" in handlers:
        bindings["local"] = make_binding("local", **LOCAL)
    if "hosted" in handlers:
        bindings["hosted"] = make_binding("hosted")
    transports = {name: transport(handler) for name, handler in handlers.items()}
    store = ConversationStore.open(tmp_path / "chat.db")
    _stores.append(store)  # stays open for assertions after the block; closed by _close_stores
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name]))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        yield Harness(client, store, controller, transports)
    await controller.shutdown()


_stores: list[ConversationStore] = []


@pytest.fixture(autouse=True)
def _close_stores():
    yield
    while _stores:
        _stores.pop().close()


def text_of(evs: list[tuple[str, dict]]) -> str:
    return "".join(d["text"] for k, d in evs if k == "text_delta")


def users(body: dict) -> list[str]:
    return [m["content"] for m in body["messages"] if m["role"] == "user"]


# --- exit condition: API-only start; local -> API -> local --------------------------------


async def test_the_api_chats_on_a_hosted_binding_while_the_local_runtime_is_down(tmp_path):
    async with serving(tmp_path, local=unreachable, hosted=fake_chat_server()) as h:
        listed = (await h.client.get("/api/bindings")).json()["bindings"]
        assert [(b["name"], b["destination"], b["ready"]) for b in listed] == [
            ("local", "local", True), ("hosted", "fixture.invalid", True)]

        conversation = await h.conversation()
        refused = await h.send(conversation, "hello", "local")
        answered = events(await h.send(conversation, "hello", "hosted"))

    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "runtime_unavailable"
    assert "Start it first" in refused.json()["error"]["message"]
    assert [k for k, _ in answered] == ["turn", "started", "text_delta", "text_delta", "text_delta", "completed"]
    assert text_of(answered) == "fixture reply 1"
    assert h.store.list_conversations()[0].turns == 1  # the refused local message left nothing


async def test_one_conversation_moves_local_to_hosted_and_back_under_the_data_policy(tmp_path):
    async with serving(tmp_path, local=fake_llama_server(), hosted=fake_chat_server()) as h:
        conversation = await h.conversation("be brief")
        first = events(await h.send(conversation, "first", "local"))

        refused = await h.send(conversation, "second", "hosted")
        assert refused.status_code == 403
        assert refused.json()["error"] | {"message": None} == {
            "code": "destination_not_granted", "host": "fixture.invalid", "message": None}
        assert h.transports["hosted"].count == 0

        granted = await h.client.post(f"/api/conversations/{conversation}/grants", json={"host": "fixture.invalid"})
        assert (granted.status_code, granted.json()["granted_by"]) == (201, "user")
        second = events(await h.send(conversation, "second", "hosted"))
        third = events(await h.send(conversation, "third", "local"))

        revoked = await h.client.delete(f"/api/conversations/{conversation}/grants/fixture.invalid")
        again = await h.send(conversation, "fourth", "hosted")
        view = (await h.client.get(f"/api/conversations/{conversation}")).json()

    # Each request is repacked and recounted for its destination.
    assert [e[1]["input"]["method"] for e in (first[0], second[0], third[0])] == [
        "llama_server_tokenize", "utf8_bytes", "llama_server_tokenize"]
    assert [e[1]["destination"] for e in (first[0], second[0], third[0])] == ["local", "fixture.invalid", "local"]
    [hosted_body] = h.transports["hosted"].bodies
    assert hosted_body["messages"][0] == {"role": "system", "content": "be brief"}
    assert users(hosted_body) == ["first", "second"]  # the hosted turn carries the local history
    assert users(h.transports["local"].bodies[-1]) == ["first", "second", "third"]

    assert revoked.json() == {"revoked": True}
    assert again.status_code == 403
    assert [t["destination"] for t in view["turns"]] == ["local", "fixture.invalid", "local"]
    assert view["grants"] == []


async def test_a_first_turn_on_a_hosted_binding_grants_its_host_and_a_revoke_refuses_retries(tmp_path):
    async with serving(tmp_path, hosted=lambda r: respond(*BUSY)) as h:
        conversation = await h.conversation()
        [*_, (kind, _)] = events(await h.send(conversation, "question", "hosted"))
        [grant] = (await h.client.get(f"/api/conversations/{conversation}")).json()["grants"]
        await h.client.delete(f"/api/conversations/{conversation}/grants/fixture.invalid")
        retry = await h.client.post(f"/api/conversations/{conversation}/retry")

    assert kind == "failed"
    assert (grant["host"], grant["granted_by"]) == ("fixture.invalid", "first_turn")
    assert retry.status_code == 403 and h.transports["hosted"].count == 1


# --- stop, disconnect, busy ------------------------------------------------------------------


async def wait_for_running(controller: Controller) -> str:
    for _ in range(500):
        if controller._running:
            return next(iter(controller._running))
        await asyncio.sleep(0.01)
    raise AssertionError("no attempt started")


async def test_stop_cancels_the_attempt_and_records_it(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server(delay=0.2)) as h:
        conversation = await h.conversation()
        sending = asyncio.create_task(h.send(conversation, "question", "hosted"))
        attempt_id = await wait_for_running(h.controller)
        stopped = await h.client.post(f"/api/attempts/{attempt_id}/cancel")
        evs = events(await sending)
        again = await h.client.post(f"/api/attempts/{attempt_id}/cancel")
        turn = h.store.last_turn(conversation)

    assert stopped.json() == {"cancelled": attempt_id}
    assert evs[-1][0] == "cancelled" and "remote stop unknown" in evs[-1][1]["summary"]
    assert [a.status for a in h.store.attempts(turn.id)] == ["cancelled"]
    assert turn.answer_text is None
    assert again.status_code == 404


async def test_a_reader_that_goes_away_cancels_the_attempt(tmp_path):
    hosted = transport(fake_chat_server(delay=0.3))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    with ConversationStore.open(tmp_path / "chat.db") as store:
        controller = Controller(store, {"hosted": make_binding("hosted")}, make=lambda b: adapter_for(b, hosted))
        server = uvicorn.Server(uvicorn.Config(create_app(controller, port=port), log_level="warning"))
        serving_task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                await asyncio.sleep(0.01)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                conversation = (await client.post("/api/conversations", json={})).json()["id"]
                async with client.stream("POST", f"/api/conversations/{conversation}/messages",
                                         json={"text": "question", "binding": "hosted"}) as response:
                    async for line in response.aiter_lines():
                        if line == "event: text_delta":
                            break  # leave after the first text
            turn = store.last_turn(conversation)
            for _ in range(300):
                if store.attempts(turn.id)[0].status != "dispatched":
                    break
                await asyncio.sleep(0.01)
            assert [a.status for a in store.attempts(turn.id)] == ["cancelled"]
            assert not controller._running and not controller._claimed
        finally:
            server.should_exit = True
            await serving_task


async def test_one_answer_per_conversation_and_one_local_answer_at_a_time(tmp_path):
    slow = fake_llama_server()

    async def slow_local(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            await asyncio.sleep(0.3)
        return await slow(request) if asyncio.iscoroutinefunction(slow) else slow(request)

    async with serving(tmp_path, local=slow_local, hosted=fake_chat_server()) as h:
        busy_conversation, other = await h.conversation(), await h.conversation()
        sending = asyncio.create_task(h.send(busy_conversation, "first", "local"))
        await wait_for_running(h.controller)

        same_conversation = await h.send(busy_conversation, "second", "hosted")
        retry_meanwhile = await h.client.post(f"/api/conversations/{busy_conversation}/retry")
        second_local = await h.send(other, "elsewhere", "local")
        hosted_elsewhere = events(await h.send(other, "elsewhere", "hosted"))
        await sending

    for refused in (same_conversation, retry_meanwhile, second_local):
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "busy", refused.text
    assert "local generation pool is busy" in second_local.json()["error"]["message"]
    assert hosted_elsewhere[-1][0] == "completed"  # hosted answers do not wait for the local pool
    assert [len(h.store.turns(c)) for c in (busy_conversation, other)] == [1, 1]
    assert h.transports["local"].count == 1


async def test_an_answer_in_progress_in_another_live_process_counts(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as h:
        conversation = await h.conversation()
        events(await h.send(conversation, "first", "hosted"))
        turn = h.store.last_turn(conversation)

        def other_process(pid: int) -> None:
            with contextlib.closing(__import__("sqlite3").connect(tmp_path / "chat.db")) as conn:
                conn.execute(
                    "INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid) "
                    "VALUES (?, ?, ?, 'dispatched', 'now', ?, ?)",
                    (f"att_other_{pid}", turn.id, 10 + pid % 1000, socket.gethostname(), pid),
                )
                conn.commit()

        other_process(os.getppid())  # alive: the process that started this test run
        refused = await h.send(conversation, "second", "hosted")
        h.store._conn.execute("UPDATE attempts SET status = 'abandoned' WHERE owner_pid = ?", (os.getppid(),))
        other_process(finished_pid())
        allowed = await h.send(conversation, "second", "hosted")

    assert refused.status_code == 409 and f"another process (pid {os.getppid()})" in refused.json()["error"]["message"]
    assert events(allowed)[-1][0] == "completed"


# --- refusals, retry, page, origin -------------------------------------------------------------


async def test_a_message_that_cannot_fit_is_refused_and_not_stored(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as h:
        conversation = await h.conversation()
        refused = await h.send(conversation, "x" * 5000, "hosted")

        after = events(await h.send(conversation, "short", "hosted"))

    assert refused.status_code == 422 and refused.json()["error"]["code"] == "context_refused"
    assert after[-1][0] == "completed"  # the refusal released the conversation
    assert [t.user_text for t in h.store.turns(conversation)] == ["short"] and h.transports["hosted"].count == 1


async def test_a_retry_is_refused_when_its_binding_now_sends_elsewhere(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        moved = make_binding("hosted", connection={"base_url": "https://elsewhere.invalid/v1"})
        for binding in (make_binding("hosted"), moved):
            failing = transport(lambda r: respond(*BUSY))
            controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, failing))
            if binding is not moved:
                conversation = store.create_conversation().id
                running = controller.start(await controller.new_turn(conversation, "question", "hosted"))
                await running.task
                continue
            store.grant(conversation, "elsewhere.invalid")
            with pytest.raises(RetryRefused, match="admitted for fixture.invalid, but hosted now sends to elsewhere"):
                await controller.retry_turn(conversation)


async def test_retry_runs_on_the_turns_binding_up_to_its_ceiling(tmp_path):
    async with serving(tmp_path, local=fake_llama_server(), hosted=lambda r: respond(*BUSY)) as h:
        conversation = await h.conversation()
        first = events(await h.send(conversation, "question", "hosted"))
        second = events(await h.client.post(f"/api/conversations/{conversation}/retry"))
        third = await h.client.post(f"/api/conversations/{conversation}/retry")

    assert [first[0][1]["attempt"], second[0][1]["attempt"]] == [1, 2]
    assert second[0][1]["binding"] == "hosted" and second[-1][0] == "failed"
    assert third.status_code == 409 and third.json()["error"]["code"] == "attempt_ceiling_reached"
    assert h.transports["hosted"].count == 2 and h.transports["local"].count == 0


async def test_a_completion_with_no_text_ends_with_answer_false_and_leaves_the_turn_retryable(tmp_path):
    """T14: the terminal event says there is no answer; the stored turn is unanswered; Retry can answer it."""
    from support import answer_body, chunk, sse

    empty = sse(chunk(reasoning_content="..."), chunk(finish="length"), "[DONE]")
    replies = iter([lambda: respond(empty), lambda: respond(answer_body("now ", "an answer"))])
    async with serving(tmp_path, hosted=lambda r: next(replies)()) as h:
        conversation = await h.conversation()
        first = events(await h.send(conversation, "question", "hosted"))
        kind, end = first[-1]
        assert (kind, end["status"], end["answer"], end["finish_reason"]) == ("completed", "completed", False, "length")
        assert "check" not in end and "citations" not in end
        assert end["summary"].startswith("completed · no answer text · finish: length")
        [turn] = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"]
        assert (turn["answer_text"], turn["last_attempt_status"], turn["attempts_used"]) == (None, "completed", 1)

        second = events(await h.client.post(f"/api/conversations/{conversation}/retry"))
        kind, end = second[-1]
        assert (kind, end["answer"], end["check"]) == ("completed", True, None)
        [turn] = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"]
        assert (turn["answer_text"], turn["attempts_used"]) == ("now an answer", 2)


async def test_unknown_conversations_and_bindings_are_refused(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as h:
        missing = await h.send("conv_missing", "hi", "hosted")
        conversation = await h.conversation()
        unknown_binding = await h.send(conversation, "hi", "nope")

    assert missing.status_code == 404
    assert unknown_binding.status_code == 400 and "unknown binding 'nope'" in unknown_binding.json()["error"]["message"]


async def test_a_binding_that_cannot_chat_says_why(tmp_path):
    bindings = {"keyless": make_binding("keyless", connection={"api_key_env": "FIXTURE_UNSET_KEY"})}
    with ConversationStore.open(tmp_path / "chat.db") as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transport(fake_chat_server())))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=PORT)),
                                     base_url=ORIGIN) as client:
            [listed] = (await client.get("/api/bindings")).json()["bindings"]

    assert listed["ready"] is False and "FIXTURE_UNSET_KEY is not set" in listed["problem"]


async def test_reset_cache_needs_a_llama_server_binding(tmp_path):
    async with serving(tmp_path, local=fake_llama_server(), hosted=fake_chat_server()) as h:
        local = await h.client.post("/api/bindings/local/reset-cache")
        hosted = await h.client.post("/api/bindings/hosted/reset-cache")

    assert local.json()["lines"][0] == "slot 0 erased (0 cached tokens)"
    assert hosted.status_code == 400


async def test_other_origins_and_hosts_are_refused(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as h:
        foreign = await h.client.post("/api/conversations", json={}, headers={"Origin": "http://evil.example"})
        rebound = await h.client.get("/api/conversations", headers={"Host": f"evil.example:{PORT}"})
        same_origin = await h.client.post("/api/conversations", json={}, headers={"Origin": ORIGIN})
        no_origin = await h.client.post("/api/conversations", json={})

    assert (foreign.status_code, rebound.status_code) == (403, 403)
    assert (same_origin.status_code, no_origin.status_code) == (201, 201)
    assert len(h.store.list_conversations()) == 2


async def test_create_file_from_block_with_missing_or_foreign_turn_returns_404_or_409(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server(reply=lambda _: "```html\n<p>hi</p>\n```")) as h:
        c1 = await h.conversation()
        c2 = await h.conversation()
        await h.send(c1, "write html", "hosted")
        turn = h.store.last_turn(c1)

        missing = await h.client.post(
            f"/api/conversations/{c1}/files/from-block",
            json={"name": None, "source": {"turn_id": "turn_missing", "answer_message_id": turn.answer_message_id, "block_index": 0}},
        )
        assert missing.status_code == 404

        foreign = await h.client.post(
            f"/api/conversations/{c2}/files/from-block",
            json={"name": None, "source": {"turn_id": turn.id, "answer_message_id": turn.answer_message_id, "block_index": 0}},
        )
        assert foreign.status_code == 409
