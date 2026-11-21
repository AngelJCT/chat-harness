"""Explicit memory (T9) through the controller and the HTTP API, on fixture transports.

The exit condition: save -> restart -> recall -> correct -> recall, across a
hosted and a local binding, with each attempt recording the memory revisions
it sent. The store is synthetic there; a store that is not synthetic never
sends memory to a hosted binding.
"""

from __future__ import annotations

import contextlib
import sqlite3
from dataclasses import dataclass

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.controller import Controller
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from support import (
    CountingTransport, adapter_for, events, fake_chat_server, fake_llama_server, make_binding, respond, transport,
)

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
ALLOWANCE = {"memory_limit_tokens": 512}  # fixture policy, not a measurement
NOTE = "My laptop has 24 GB of unified memory"
QUESTION = "How much memory does my laptop have?"


@dataclass
class Harness:
    client: httpx.AsyncClient
    store: ConversationStore
    controller: Controller
    transports: dict[str, CountingTransport]

    async def conversation(self, **body) -> str:
        response = await self.client.post("/api/conversations", json=body)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def send(self, conversation_id: str, text: str, binding: str) -> list[tuple[str, dict]]:
        response = await self.client.post(f"/api/conversations/{conversation_id}/messages",
                                          json={"text": text, "binding": binding})
        return events(response)

    async def remember(self, text: str, **fields) -> dict:
        response = await self.client.post("/api/memory", json={"text": text, **fields})
        assert response.status_code == 201, response.text
        return response.json()

    def last_user(self, binding: str) -> str:
        return [m["content"] for m in self.transports[binding].bodies[-1]["messages"] if m["role"] == "user"][-1]


@contextlib.asynccontextmanager
async def serving(tmp_path, *, synthetic: bool = False, allowance: bool = True, **handlers):
    execution = ALLOWANCE if allowance else {}
    bindings = {}
    if "local" in handlers:
        bindings["local"] = make_binding("local", execution=execution, **LOCAL)
    if "hosted" in handlers:
        bindings["hosted"] = make_binding("hosted", execution=execution)
    transports = {name: transport(handler) for name, handler in handlers.items()}
    with ConversationStore.open(tmp_path / "chat.db", synthetic=synthetic) as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name]))
        app = create_app(controller, port=PORT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            yield Harness(client, store, controller, transports)
        await controller.shutdown()


def turn_event(evs: list[tuple[str, dict]]) -> dict:
    return next(d for k, d in evs if k == "turn")


def servers() -> dict:
    return {"local": fake_llama_server(), "hosted": fake_chat_server()}


# --- exit condition -----------------------------------------------------------------------------


async def test_save_restart_recall_correct_recall_across_a_hosted_and_a_local_binding(tmp_path):
    async with serving(tmp_path, synthetic=True, **servers()) as h:
        first = await h.conversation()
        await h.send(first, "hello", "local")
        saved = await h.remember(NOTE, kind="environment_fact", conversation_id=first)
        assert (saved["revision"], saved["scope"], saved["provenance"]) == (1, "General", "explicit_user_statement")

    async with serving(tmp_path, **servers()) as h:  # a restart; the store stays synthetic
        second = await h.conversation()
        recalled = await h.send(second, QUESTION, "hosted")
        sent = h.last_user("hosted")
        view = (await h.client.get(f"/api/conversations/{second}")).json()
        corrected = await h.client.patch(f"/api/memory/{saved['id']}",
                                         json={"revision": 1, "text": "My laptop has 36 GB of unified memory"})

    assert sent.startswith(QUESTION + "\n\n[Saved notes")
    assert f"({saved['short_id']}, saved " in sent and NOTE in sent
    assert turn_event(recalled)["memory"]["used"] == [{"id": saved["id"], "revision": 1,
                                                       "label": f"{saved['short_id']} r1", "kind": saved["kind"]}]
    assert [r["revision"] for r in view["turns"][0]["memory_used"]] == [1]
    assert view["turns"][0]["user_text"] == QUESTION  # the stored message is the user's own text
    assert corrected.json()["revision"] == 2

    async with serving(tmp_path, **servers()) as h:
        third = await h.conversation()
        again = await h.send(third, QUESTION, "local")
        sent = h.last_user("local")
        used = h.controller.memory.used(turn_event(again)["attempt_id"])

    assert "36 GB" in sent and "24 GB" not in sent
    assert [(r.id, r.revision) for r in used] == [(saved["id"], 2)]


async def test_a_store_that_is_not_synthetic_never_sends_memory_to_a_hosted_binding(tmp_path):
    async with serving(tmp_path, **servers()) as h:
        await h.remember(NOTE)
        hosted = await h.send(await h.conversation(), QUESTION, "hosted")
        local = await h.send(await h.conversation(), QUESTION, "local")

        assert h.last_user("hosted") == QUESTION
        stayed = "stays on this machine; not sent to fixture.invalid"
        assert turn_event(hosted)["memory"] == {"used": [], "label": stayed, "exemplars": [], "exemplar_label": stayed}
        assert NOTE in h.last_user("local")
        assert "memory: " in turn_event(local)["context"]


async def test_the_database_refuses_memory_for_a_hosted_dispatch_from_a_real_store(tmp_path):
    async with serving(tmp_path, **servers()) as h:
        await h.remember(NOTE)
        conversation = await h.conversation()
        # Simulate a controller bug that retrieves memory for a hosted turn anyway.
        h.controller._memory_for = lambda c, b, text, p: (h.controller.memory.retrieve(text, project=None), None)
        turn = await h.controller.new_turn(conversation, QUESTION, "hosted")
        assert turn.context.memory

        with pytest.raises(StoreError, match="never goes to an external destination"):
            h.controller.start(turn)
        assert h.transports["hosted"].count == 0
        assert h.store.last_turn(conversation).attempts == 0


# --- changes after packing, retries --------------------------------------------------------------


@pytest.mark.parametrize("model_reply", ["Fixture model answer.", ""], ids=["answered", "empty-retry"])
async def test_computed_recall_and_its_retry_report_only_the_notes_dispatched(tmp_path, model_reply):
    question = "What did I say about the meridian widget?"
    async with serving(tmp_path, synthetic=True, local=fake_llama_server(reply=lambda _: model_reply)) as h:
        h.controller.computed = ("recall",)
        conversation = await h.conversation(project="workbench")
        note = await h.remember("The meridian widget is amber.", project="workbench")
        obsolete = await h.remember("The meridian widget has brass feet.", project="workbench")
        await h.remember("The meridian widget elsewhere is copper.", project="other")

        first = turn_event(await h.send(conversation, question, "local"))
        assert first["answered_by"] == "controller:recall" and h.transports["local"].count == 0
        assert first["memory"]["used"] == [] and first["memory"]["exemplars"] == []
        assert "controller" in first["memory"]["label"] and note["short_id"] not in first["context"]
        diagnostics = f"/api/turns/{first['turn_id']}/diagnostics"
        [saved] = (await h.client.get(diagnostics)).json()["attempts"]
        assert saved["id"] == first["attempt_id"] and saved["memory_sent"] == []
        conversation_url = f"/api/conversations/{conversation}"
        assert (await h.client.get(conversation_url)).json()["turns"][0]["memory_used"] == []

        edit = await h.client.patch(f"/api/memory/{note['id']}", json={
            "revision": 1, "text": "The meridian widget is blue.",
        })
        assert edit.json()["revision"] == 2
        forgotten = await h.client.delete(f"/api/memory/{obsolete['id']}")
        assert forgotten.is_success
        added = await h.remember("The meridian widget has silver handles.")
        retry = turn_event(events(await h.client.post(f"{conversation_url}/retry")))
        assert retry["attempt"] == 2 and retry["answered_by"] is None and h.transports["local"].count == 1
        sent = h.last_user("local")
        assert note["short_id"] in sent and "The meridian widget is blue." in sent
        assert added["short_id"] in sent and added["original_text"] in sent
        assert all(s not in sent for s in ("amber", "brass", "copper", obsolete["short_id"]))
        used = retry["memory"]["used"]
        assert sorted((r["id"], r["revision"]) for r in used) == sorted([(note["id"], 2), (added["id"], 1)])

    with contextlib.closing(sqlite3.connect(tmp_path / "chat.db")) as db:
        assert db.execute("SELECT attempt_id, memory_id, revision FROM attempt_memory ORDER BY rowid").fetchall() == [
            (retry["attempt_id"], r["id"], r["revision"]) for r in used
        ]
    async with serving(tmp_path, local=fake_llama_server()) as h:
        attempts = (await h.client.get(diagnostics)).json()["attempts"]
        assert [(a["id"], a["memory_sent"]) for a in attempts] == [(first["attempt_id"], []), (retry["attempt_id"], used)]
        [stored] = (await h.client.get(conversation_url)).json()["turns"]
        assert stored["memory_used"] == (used if model_reply else [])
        assert stored["answered_by"] == (None if model_reply else "controller:recall")


async def test_old_computed_attempts_with_spurious_memory_rows_report_zero_notes(tmp_path):
    async with serving(tmp_path, synthetic=True, local=fake_llama_server()) as h:
        h.controller.computed = ("recall",)
        note = await h.remember("The meridian widget is amber.")
        conversation = await h.conversation()
        turn = await h.controller.new_turn(conversation, "What did I say about the meridian widget?", "local")
        running = h.controller.start(turn)
        # Older writers recorded a selected note here, while the computed attempt was still dispatched.
        with contextlib.closing(sqlite3.connect(tmp_path / "chat.db")) as db, db:
            db.execute("INSERT OR IGNORE INTO attempt_memory (attempt_id, memory_id, revision) VALUES (?, ?, 1)",
                       (running.attempt_id, note["id"]))
        await running.task
    async with serving(tmp_path, local=fake_llama_server()) as h:
        [attempt] = (await h.client.get(f"/api/turns/{turn.turn_id}/diagnostics")).json()["attempts"]
        assert attempt["answered_by"] == "controller:recall" and attempt["memory_sent"] == []


async def test_a_note_forgotten_after_packing_refuses_the_dispatch_and_a_retry_leaves_it_out(tmp_path):
    async with serving(tmp_path, **servers()) as h:
        note = await h.remember(NOTE)
        conversation = await h.conversation()
        turn = await h.controller.new_turn(conversation, QUESTION, "local")
        await h.controller.forget(note["id"])

        with pytest.raises(StoreError, match="changed or forgotten after this message was packed"):
            h.controller.start(turn)
        sent_before = h.transports["local"].count
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")

        assert sent_before == 0
        assert turn_event(events(retried))["memory"]["label"] == "none matched"
        assert h.last_user("local") == QUESTION
        assert h.store.last_turn(conversation).attempts == 1


async def test_a_retry_sends_the_corrected_revision(tmp_path):
    calls = []

    def flaky(request: httpx.Request):
        calls.append(request)
        return respond(b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"}) \
            if len(calls) == 1 else fake_chat_server()(request)

    async with serving(tmp_path, synthetic=True, hosted=flaky) as h:
        note = await h.remember("The meeting is on Tuesday")
        conversation = await h.conversation()
        failed = await h.send(conversation, "When is the meeting?", "hosted")
        await h.client.patch(f"/api/memory/{note['id']}", json={"revision": 1, "text": "The meeting is on Thursday"})
        retried = events(await h.client.post(f"/api/conversations/{conversation}/retry"))

        assert [k for k, _ in failed][-1] == "failed"
        assert "Thursday" in h.last_user("hosted") and "Tuesday" not in h.last_user("hosted")
        assert turn_event(retried)["memory"]["used"][0]["revision"] == 2


# --- the switch, scope, allowance -------------------------------------------------------------------


async def test_remember_across_chats_off_retrieves_nothing_and_saves_nothing(tmp_path):
    async with serving(tmp_path, **servers()) as h:
        await h.remember(NOTE)
        conversation = await h.conversation(memory_enabled=False)
        off = await h.send(conversation, QUESTION, "local")
        refused = await h.client.post("/api/memory", json={"text": "not kept", "conversation_id": conversation})
        switched = await h.client.patch(f"/api/conversations/{conversation}", json={"memory_enabled": True})
        on = await h.send(conversation, QUESTION, "local")

        assert turn_event(off)["memory"] == {"used": [], "label": "off for this conversation", "exemplars": [],
                                             "exemplar_label": "off for this conversation"}
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "memory_off")
        assert switched.json()["memory_enabled"] is True
        assert len(turn_event(on)["memory"]["used"]) == 1
        assert [m.original_text for m in h.controller.memory.items()] == [NOTE]


async def test_a_conversation_retrieves_general_and_its_own_project_only(tmp_path):
    async with serving(tmp_path, local=fake_llama_server()) as h:
        await h.remember("The garden faces north")
        await h.remember("The garden uses raised beds", project="home")
        await h.remember("The garden at work needs a permit", project="work")
        home = await h.conversation(project="home")
        evs = await h.send(home, "What do I know about the garden?", "local")
        sent = h.last_user("local")

        assert "faces north" in sent and "raised beds" in sent and "permit" not in sent
        assert len(turn_event(evs)["memory"]["used"]) == 2
        assert (await h.client.get(f"/api/conversations/{home}")).json()["project"] == "home"


async def test_a_binding_without_a_memory_allowance_sends_no_memory(tmp_path):
    async with serving(tmp_path, allowance=False, local=fake_llama_server()) as h:
        await h.remember(NOTE)
        evs = await h.send(await h.conversation(), QUESTION, "local")

        assert h.last_user("local") == QUESTION
        assert turn_event(evs)["memory"]["label"] == "local has no memory allowance (execution.memory_limit_tokens)"


# --- memory routes -----------------------------------------------------------------------------------


async def test_forget_through_the_api_redacts_erases_local_slots_and_is_final(tmp_path):
    async with serving(tmp_path, **servers()) as h:
        note = await h.remember(NOTE, aliases=["RAM"])
        forgot = await h.client.delete(f"/api/memory/{note['id']}")
        shown = (await h.client.get(f"/api/memory/{note['id']}")).json()
        listed = (await h.client.get("/api/memory")).json()
        with_forgotten = (await h.client.get("/api/memory", params={"include_forgotten": True})).json()
        again = await h.client.delete(f"/api/memory/{note['id']}")
        edit = await h.client.patch(f"/api/memory/{note['id']}", json={"revision": 2, "text": "back"})
        later = await h.send(await h.conversation(), QUESTION, "local")

    body = forgot.json()
    assert (body["status"], body["original_text"], body["aliases"]) == ("deleted", None, [])
    assert "local: slot 0 erased" in body["lines"][1]
    assert ("POST", "/slots/0?action=erase") in h.transports["local"].requests
    assert [r["payload"] for r in shown["revisions"]] == [None, None]
    assert listed["memory"] == [] and [m["status"] for m in with_forgotten["memory"]] == ["deleted"]
    assert (again.status_code, again.json()["error"]["code"]) == (410, "memory_forgotten")
    assert edit.status_code == 410
    assert NOTE not in h.last_user("local") and turn_event(later)["memory"]["label"] == "none matched"


async def test_a_stale_or_unknown_edit_and_an_invalid_note_are_refused(tmp_path):
    async with serving(tmp_path, local=fake_llama_server()) as h:
        note = await h.remember("first", canonical_en="first", aliases=["one"])
        ok = await h.client.patch(f"/api/memory/{note['id']}", json={"revision": 1, "aliases": None})
        stale = await h.client.patch(f"/api/memory/{note['id']}", json={"revision": 1, "text": "late"})
        unknown = await h.client.patch("/api/memory/mem_missing", json={"revision": 1, "text": "x"})
        blank = await h.client.post("/api/memory", json={"text": "  "})
        kind = await h.client.post("/api/memory", json={"text": "x", "kind": "secret"})

    assert (ok.json()["revision"], ok.json()["aliases"], ok.json()["canonical_text_en"]) == (2, [], "first")
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "memory_conflict")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "unknown_memory")
    assert [(r.status_code, r.json()["error"]["code"]) for r in (blank, kind)] == [(400, "invalid_memory")] * 2


async def test_the_memory_listing_says_whether_the_store_is_synthetic(tmp_path):
    async with serving(tmp_path, synthetic=True, local=fake_llama_server()) as h:
        assert (await h.client.get("/api/memory")).json() == {"synthetic": True, "memory": []}
