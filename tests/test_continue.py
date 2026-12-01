"""T51b through the chat API, with a synthetic store and controlled llama-server transport."""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import hashlib
import json
import sqlite3
from contextlib import asynccontextmanager, closing
from types import SimpleNamespace

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.config import ContinueQualification
from chat_harness.continuation import digest, gguf_fingerprint
from chat_harness.controller import Controller
from chat_harness.domain import ContinueTarget, HarnessError
from chat_harness.export import export_store
from chat_harness.local_models import LocalModels, ServerRecord
from chat_harness.storage.store import ConversationStore
from support import (
    Served,
    adapter_for,
    answer_body,
    chunk,
    events,
    fake_llama_server,
    respond,
    sse,
    streamed,
    transport,
)
from test_detect import detecting
from test_local_models import settings_for
from web_support import PAGE_A, fake_tavily, result, web

pytestmark = pytest.mark.anyio


class Chat:
    def __init__(self, root, continuations=2, attempts=4, working=4096):
        self.db = root / "synthetic.db"
        self.paths = [root / part / "same.gguf" for part in ("first", "second")]
        for p in self.paths:
            p.parent.mkdir()
            p.write_bytes(b"synthetic fixture weights")
        self.served = Served(str(self.paths[0]))
        self.settings = settings_for(8080, root, root / "fake-server", "--reasoning", "off")
        qualifications = tuple(
            ContinueQualification(
                form="A",
                adapter="llama-server",
                measurement="fixture",
                model_path=str(p.resolve()),
                file_size=p.stat().st_size,
                file_mtime=dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),
                build=self.served.build,
                template_sha256=hashlib.sha256(self.served.template.encode()).hexdigest(),
                launch_args_sha256=digest(self.settings.args),
            )
            for p in self.paths
        )
        binding = detecting(
            max_continuations_per_turn=continuations,
            max_attempts_per_turn=attempts,
            working_limit_tokens=working,
            soft_limit_tokens=None,
            memory_limit_tokens=32,
            evidence_limit_tokens=64,
        )
        self.binding = binding.model_copy(
            update={"llama_server": binding.llama_server.model_copy(update={"continuations": qualifications})}
        )
        self.launcher = LocalModels(self.settings, self.binding, data_dir=root)
        self.load(0)
        self.replies = []
        self.rendered = []
        native = fake_llama_server(served=self.served)

        async def handler(request):
            if request.url.path == "/apply-template":
                self.rendered.append(json.loads(request.content)["messages"])
            if request.url.path.endswith("/chat/completions"):
                body = self.replies.pop(0)
                if isinstance(body, tuple):
                    return respond(answer_body(body[0], finish=body[1]))
                return body
            return await native(request)

        self.transport = transport(handler)
        self.web, self.searches, self.fetches = web()
        self.cid = None

    def load(self, index):
        path = str(self.paths[index])
        self.served.swap(path)
        self.launcher.started = ServerRecord(
            123, ["fixture", "-m", path, *self.settings.args], path, "fixture", "fixture", 1
        )
        self.launcher.process = SimpleNamespace(pid=123, returncode=None)
        self.launcher.loaded_gguf = gguf_fingerprint(path)
        self.launcher.launch_options_known = True

    @asynccontextmanager
    async def open(self):
        with ConversationStore.open(self.db, synthetic=True) as store:
            controller = Controller(
                store,
                {"local": self.binding},
                local_models=self.launcher,
                web=self.web,
                source_guards=True,
                make=lambda b: adapter_for(b, self.transport),
            )
            await controller.prepare("local")
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(controller, port=8765)), base_url="http://127.0.0.1:8765"
            ) as client:
                if self.cid is None:
                    self.cid = (await client.post("/api/conversations", json={})).json()["id"]
                yield store, controller, client

    def url(self, action=""):
        return "/api/conversations/" + self.cid + ("/" + action if action else "")

    async def latest(self, client):
        return (await client.get(self.url())).json()["turns"][-1]

    async def send(self, client, text="hello"):
        return events(await client.post(self.url("messages"), json={"text": text, "binding": "local"}))

    async def more(self, client, view=None):
        t = view or await self.latest(client)
        return await client.post(
            self.url("continue"),
            json={
                "answer_message_id": t["answer_message_id"],
                "attempt_id": t.get("answer_attempt_id") or "fixture-missing",
            },
        )


async def test_two_exact_joins_reopen_checks_and_deletion_exports(tmp_path):
    h = Chat(tmp_path)
    prefix = "Look at https://invented.invalid/fiction"
    h.replies.extend([(prefix, "length"), ("\r\nNext", "length"), ("  line.", "stop")])
    async with h.open() as (store, _, client):
        await h.send(client)
        old = await h.latest(client)
        assert old["can_continue"]
        await h.more(client)
        assert (await h.latest(client))["continued"] == 1
    async with h.open() as (store, controller, client):
        after = events(await h.more(client))
        last = await h.latest(client)
        assert last["answer_text"] == prefix + "\r\nNext  line." and last["continued"] == 2
        assert not last["can_continue"]
        assert last["check"] == after[-1][1]["check"]
        assert last["sentences"] == after[-1][1]["sentences"]
        assert last["citations"] == after[-1][1]["citations"]
        (flag,) = last["check"]["flags"]
        assert last["answer_text"][flag["start"] : flag["end"]] == "https://invented.invalid/fiction"
        assert flag["kind"] == "unsent_link"
        a, b, c = store.attempts(last["id"])
        assert [a.continuation_parent_id, b.continuation_parent_id, c.continuation_parent_id] == [None, a.id, b.id]
        assert len({a.base_messages_fingerprint, b.base_messages_fingerprint, c.base_messages_fingerprint}) == 1
        assert [b.delivered_chars, c.delivered_chars] == [6, 7]
        base = h.transport.bodies[0]["messages"]
        for body, tail in zip(h.transport.bodies[1:], (prefix, prefix + "\r\nNext"), strict=True):
            assert body["messages"] == [*base, {"role": "assistant", "content": tail}]
            assert body["messages"] in h.rendered
        assert not h.searches.requests and not h.fetches.requests
        store.delete_conversation(h.cid)
        assert (await h.more(client, old)).status_code == 410
        assert h.transport.count == 3
    db, dump, _ = export_store(h.db, tmp_path / "out")
    assert a.base_messages_fingerprint not in dump.read_text() and a.producing_gguf_fingerprint not in dump.read_text()
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM attempts WHERE base_messages_fingerprint IS NOT NULL OR producing_gguf_fingerprint IS NOT NULL"
        ).fetchone() == (0,)
        assert connection.execute("SELECT COUNT(continuation_parent_id) FROM attempts").fetchone() == (2,)


@pytest.mark.parametrize("outcome", ["blank", "failed", "cancelled"])
async def test_failed_dispatch_keeps_parent_checks_and_spends_allowance(tmp_path, outcome):
    h = Chat(tmp_path, continuations=2, attempts=5)
    h.replies.extend([("https://madeup.invalid/id", "length"), (" first", "length")])
    async with h.open() as (store, controller, client):
        await h.send(client)
        events(await h.more(client))
        old = await h.latest(client)
        if outcome == "cancelled":
            h.replies.append(respond(streamed(sse(chunk("discard")), hang=15)()))
            turn = await controller.retry_turn(
                h.cid, continuation=ContinueTarget(old["answer_message_id"], old["answer_attempt_id"])
            )
            running = controller.start(turn)
            while (await asyncio.wait_for(running.events.get(), 3)).kind != "text_delta":
                pass
            running.cancel()
            await running.task
        else:
            h.replies.append((" \n", "length") if outcome == "blank" else httpx.Response(503))
            events(await h.more(client))
    async with h.open() as (store, _, client):
        last = await h.latest(client)
        for key in ("answer_message_id", "answer_attempt_id", "answer_text", "check", "continued"):
            assert last[key] == old[key]
        assert last["continued"] == 1 and not last["can_continue"]
        assert (await h.more(client)).status_code == 409
        assert (
            store.attempts(last["id"])[-1].status
            == {"blank": "completed", "failed": "failed", "cancelled": "cancelled"}[outcome]
        )
        assert h.transport.count == last["attempts_used"] == 3


async def test_base_changes_on_equal_count_pin_edit_retry_establishes_new_base(tmp_path):
    h = Chat(tmp_path)
    h.replies.extend([("One", "length"), ("Two", "length"), (" three", "stop")])
    async with h.open() as (store, ctrl, client):
        note = ctrl.memory.remember("colour red")
        ctrl.memory.pin(note.id)
        await h.send(client)
        old = await h.latest(client)
        ctrl.memory.edit(note.id, revision=1, text="colour tan")
        assert (await h.more(client, old)).status_code == 409
        assert h.transport.count == 1 and store.get_turn(old["id"]).attempts == 1
        events(await client.post(h.url("retry")))
        assert (await h.more(client, old)).status_code == 409
        events(await h.more(client))
        a, b, _ = store.attempts(old["id"])
        assert (
            a.admitted_input.value == b.admitted_input.value
            and a.base_messages_fingerprint != b.base_messages_fingerprint
        )
        assert (await h.latest(client))["answer_text"] == "Two three"


@pytest.mark.parametrize("change", ["mode", "unknown", "stopped", "different_file", "unqualified", "template"])
async def test_launch_and_parent_file_identity_refusals(tmp_path, change):
    h = Chat(tmp_path)
    h.replies.append(("A", "length"))
    async with h.open() as (store, ctrl, client):
        await h.send(client)
        old = await h.latest(client)
        assert old["can_continue"]
        if change == "mode":
            h.launcher.started.argv[-1] = "on"
        elif change == "unknown":
            h.launcher.launch_options_known = False
        elif change == "stopped":
            h.launcher.process = None
        elif change == "different_file":
            h.load(1)
        elif change == "template":
            h.served.template += "different"
        else:
            ctrl.bindings["local"] = h.binding.model_copy(
                update={"llama_server": h.binding.llama_server.model_copy(update={"continuations": ()})}
            )
        await ctrl.prepare("local")
        assert not (await h.latest(client))["can_continue"]
        assert (await h.more(client, old)).status_code == 409
        assert h.transport.count == store.get_turn(old["id"]).attempts == 1
        if change == "different_file":
            h.load(0)
            await ctrl.prepare("local")
            assert (await h.latest(client))["can_continue"]
            h.load(1)
            h.replies.extend([("B", "length"), ("!", "stop")])
            events(await client.post(h.url("retry")))
            events(await h.more(client))
            assert (await h.latest(client))["answer_text"] == "B!"


@pytest.mark.parametrize("race", ["new_turn", "last_slot", "delete", "launch"])
async def test_two_controllers_revalidate_at_dispatch(tmp_path, race):
    h = Chat(tmp_path, continuations=1, attempts=2)
    h.replies.extend([("A", "length"), ("B", "stop")])
    async with h.open() as (store, ctrl, client), h.open() as (_, other, second):
        await h.send(client)
        old = await h.latest(client)
        turn = await ctrl.retry_turn(
            h.cid, continuation=ContinueTarget(old["answer_message_id"], old["answer_attempt_id"])
        )
        if race == "new_turn":
            await h.send(second, "Newer")
        elif race == "last_slot":
            events(await h.more(second, old))
        elif race == "delete":
            store.delete_conversation(h.cid)
        else:
            h.launcher.launch_options_known = False
        with pytest.raises(HarnessError):
            ctrl.start(turn)
        assert ctrl.pool.answer is None
        assert store.get_turn(old["id"]).attempts == (2 if race == "last_slot" else 1)
        assert h.transport.count == (2 if race in ("new_turn", "last_slot") else 1)


@pytest.mark.parametrize("disabled", [True, False])
async def test_off_and_over_budget_refuse_before_dispatch(tmp_path, disabled):
    h = Chat(tmp_path, continuations=0 if disabled else 1, working=162)
    h.replies.append(("a " * 200, "length"))
    async with h.open() as (store, _, client):
        await h.send(client)
        old = await h.latest(client)
        response = await h.more(client, old)
        if disabled:
            assert not old.get("can_continue")
        assert response.status_code == (409 if disabled else 422)
        assert h.transport.count == store.get_turn(old["id"]).attempts == 1


@pytest.mark.parametrize("value,expected", [("73", 0), ("81", 1)])
async def test_grounding_uses_only_sent_sources_for_joined_claim(tmp_path, value, expected):
    h = Chat(tmp_path)
    h.web, h.searches, h.fetches = web(
        fake_tavily([result(PAGE_A, "Garden release notes", None)]),
        {PAGE_A: "<article><p>The garden release has 73 seeds in the packet.</p></article>"},
    )
    h.replies.extend([(f"See {PAGE_A}. The packet has {value}", "length"), (" seeds [S1].", "stop")])
    async with h.open() as (_, _, client):
        await h.send(client, "Search the web for the garden release seed count")
        old = await h.latest(client)
        assert old["sources"]
        calls = (len(h.searches.requests), len(h.fetches.requests))
        response = events(await h.more(client))
        last = await h.latest(client)
        assert last["check"] == response[-1][1]["check"]
        assert last["citations"] == response[-1][1]["citations"] and last["citations"]
        assert last["check"]["unsupported"] == expected
        assert not any(f["kind"] == "unsent_link" for f in last["check"]["flags"])
        assert calls == (len(h.searches.requests), len(h.fetches.requests)) == (1, 1)


async def test_v24_cutoff_migrates_disabled_with_backup(tmp_path):
    from test_conversation_delete import at_version

    h = Chat(tmp_path)
    h.replies.append(("Old answer", "length"))
    async with h.open() as (_, _, client):
        await h.send(client)
        old = await h.latest(client)
    previous = tmp_path / "v24.db"
    at_version(h.db, previous, 24)
    h.db = previous
    async with h.open() as (store, _, client):
        assert store.backup and store.backup.is_file()
        with closing(sqlite3.connect(store.backup)) as backup:
            assert backup.execute("SELECT MAX(version) FROM schema_migrations").fetchone() == (24,)
        assert (await h.latest(client))["answer_text"] == "Old answer"
        assert store.get_turn(old["id"]).budget.max_continuations == 0
        assert (await h.more(client, old)).status_code == 409
        assert h.transport.count == 1


@pytest.mark.parametrize("retry_result", ["failed", "cancelled", "completed"])
async def test_retry_spends_last_total_attempt(tmp_path, retry_result):
    h = Chat(tmp_path, attempts=2, continuations=2)
    h.replies.append(("First", "length"))
    async with h.open() as (store, ctrl, client):
        await h.send(client)
        old = await h.latest(client)
        if retry_result == "cancelled":
            h.replies.append(respond(streamed(sse(chunk("discard")), hang=15)()))
            running = ctrl.start(await ctrl.retry_turn(h.cid))
            while (await asyncio.wait_for(running.events.get(), 3)).kind != "text_delta":
                pass
            running.cancel()
            await running.task
        else:
            h.replies.append(httpx.Response(503) if retry_result == "failed" else ("Again", "length"))
            events(await client.post(h.url("retry")))
        assert not (await h.latest(client))["can_continue"]
        assert (await h.more(client)).status_code == 409
        assert store.attempts(old["id"])[-1].status == retry_result
        assert h.transport.count == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_messages_fingerprint", None),
        ("base_messages_fingerprint", "messages-v0:x"),
        ("producing_gguf_fingerprint", None),
    ],
)
async def test_unknown_parent_metadata_refuses_and_metadata_is_immutable(tmp_path, field, value):
    h = Chat(tmp_path)
    h.replies.append(("First", "length"))
    async with h.open() as (store, _, client):
        await h.send(client)
        old = await h.latest(client)
        with pytest.raises(sqlite3.IntegrityError, match="fixed"):
            store._conn.execute(f"UPDATE attempts SET {field} = ?", (value,))
        # Construct an imported/unknown record independently of the writer under test.
        store._conn.execute("DROP TRIGGER attempts_fingerprints_fixed")
        store._conn.execute(f"UPDATE attempts SET {field} = ?", (value,))
        assert not (await h.latest(client))["can_continue"]
        assert (await h.more(client, old)).status_code == 409
        assert h.transport.count == 1


async def test_runtime_mismatch_refuses_before_native_calls(tmp_path):
    h = Chat(tmp_path)
    h.replies.append(("A", "length"))
    async with h.open() as (store, ctrl, client):
        await h.send(client)
        old = await h.latest(client)
        from chat_harness.config import MlxServer

        for runtime in ("lamq", "mlx"):
            ctrl.bindings["local"] = h.binding.model_copy(
                update={"llama_server": None, "mlx": MlxServer(runtime=runtime, model_folder=str(tmp_path))}
            )
            calls = len(h.transport.requests)
            assert not (await h.latest(client))["can_continue"]
            assert (await h.more(client, old)).status_code == 409
            assert len(h.transport.requests) == calls
            assert store.get_turn(old["id"]).attempts == 1


async def test_native_prefix_count_keeps_its_own_label_and_matches_generation(llama_provider):
    """Exercise the production prefix counter on fixture transport or with --binding=<name>."""
    from chat_harness.domain import CallRole, ChatRequest, Exactness, Message, Role, new_id

    adapter = llama_provider.adapter
    await adapter.prepare()
    messages = (Message(Role.USER, "Count from 1 to 8, one number per line."), Message(Role.ASSISTANT, "1\n2\n3"))
    count = await adapter.count_continuation(messages)
    assert count.exactness is Exactness.ESTIMATE
    request = ChatRequest(
        "synthetic",
        new_id("turn"),
        new_id("att"),
        CallRole.VERIFICATION,
        adapter.binding.name,
        adapter.binding.model.model_id,
        messages,
        dataclasses.replace(adapter.binding.execution.budget(), max_output_tokens=32),
        model_identity=adapter.identity,
        admitted_input=count,
    )
    stream = adapter.start(request)
    async for _ in stream:
        pass
    reported = stream.result.diagnostics
    assert reported.server_prompt_tokens is not None and reported.server_cached_tokens is not None
    assert count.value == reported.server_prompt_tokens + reported.server_cached_tokens


async def test_source_of_exact_label_and_native_failure(tmp_path, monkeypatch):
    from chat_harness.domain import Exactness
    from chat_harness.providers.llama_server import LlamaServerError

    h = Chat(tmp_path)
    h.replies.extend([("First", "length"), (" next", "length")])
    async with h.open() as (store, ctrl, client):
        await h.send(client)
        adapter = ctrl.adapter("local")
        adapter.counting_records = lambda _: (True, "synthetic ordinary-chat verification")
        events(await h.more(client))
        last = await h.latest(client)
        assert adapter._exactness() is Exactness.EXACT
        assert store.attempts(last["id"])[-1].admitted_input.exactness is Exactness.ESTIMATE

        async def fail_prefix(messages):
            raise LlamaServerError("synthetic tokenizer unavailable")

        monkeypatch.setattr(adapter, "count_continuation", fail_prefix)
        assert (await h.more(client)).status_code == 503
        assert h.transport.count == store.get_turn(last["id"]).attempts == 2
        assert ctrl.pool.answer is None


async def test_reopened_turn_uses_frozen_caps_and_keeps_applicable_prior_warning(tmp_path):
    h = Chat(tmp_path, continuations=1, attempts=2)
    h.replies.extend([("See https://invented.invalid/old", "length"), (" after lunch.", "length")])
    async with h.open() as (_, _, client):
        await h.send(client)
    h.binding = h.binding.model_copy(
        update={
            "execution": h.binding.execution.model_copy(
                update={"max_continuations_per_turn": 0, "max_attempts_per_turn": 5}
            )
        }
    )
    async with h.open() as (store, ctrl, client):
        ctrl.source_guards = False
        events(await h.more(client))
        last = await h.latest(client)
        assert last["check"]["flags"][0]["kind"] == "unsent_link"
        assert last["max_attempts"] == 2 and not last["can_continue"]
        assert store.get_turn(last["id"]).budget.max_continuations == 1
        assert (await h.more(client)).status_code == 409


async def test_simultaneous_clients_cannot_spend_the_same_slot(tmp_path):
    h = Chat(tmp_path, continuations=1, attempts=2)
    h.replies.extend([("A", "length"), (" B", "stop")])
    async with h.open() as (store, _, client), h.open() as (_, _, second):
        await h.send(client)
        old = await h.latest(client)
        replies = await asyncio.gather(h.more(client, old), h.more(second, old))
        assert sorted(r.status_code for r in replies) == [200, 409]
        assert h.transport.count == store.get_turn(old["id"]).attempts == 2


async def test_abandoned_continuation_counts_after_reopen(tmp_path):
    from support import finished_pid

    h = Chat(tmp_path, continuations=1, attempts=4)
    h.replies.append(("First", "length"))
    async with h.open() as (store, ctrl, client):
        await h.send(client)
        old = await h.latest(client)
        turn = await ctrl.retry_turn(
            h.cid, continuation=ContinueTarget(old["answer_message_id"], old["answer_attempt_id"])
        )
        turn.dispatch()  # the row exists when the owner disappears before recording an outcome
        store._conn.execute("UPDATE attempts SET owner_pid = ? WHERE status = 'dispatched'", (finished_pid(),))
        ctrl.release(turn)
    async with h.open() as (store, _, client):
        assert store.attempts(old["id"])[-1].status == "abandoned"
        last = await h.latest(client)
        assert (last["answer_text"], last["continued"], last["can_continue"]) == ("First", 0, False)
        assert (await h.more(client, old)).status_code == 409
