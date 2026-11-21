"""Pinned notes (T44, D47), Stage A: the store, the request, the gates, the record, the API and the chat.

Fixture transports and synthetic content throughout. The provider-facing test at the end runs on the
fixture transport by default and live with `pytest --binding=<name>` (opt-in). Whether a model follows a
pin is not tested here; that is Stage B, run by Angel.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass

import httpx
import pytest

from chat_harness import cli
from chat_harness.api import create_app
from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.domain import AttemptStatus, ContextRefused, Exactness, Message, Role
from chat_harness.export import export_store
from chat_harness.memory import (
    PIN_LIMIT_GENERAL_CHARS,
    PIN_LIMIT_PROJECT_CHARS,
    InvalidMemory,
    MemoryForgotten,
    MemoryRef,
    PinRefused,
    attachment,
)
from chat_harness.storage import migrations
from chat_harness.storage.memory import MemoryStore, new_note
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from support import adapter_for, events, fake_chat_server, fake_llama_server, make_binding, respond, transport
from web_support import web

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
# Fixture policy values, not measurements.
ALLOWANCES = {"memory_limit_tokens": 512, "evidence_limit_tokens": 2048}
PIN = "Responde siempre en español."
QUESTION = "How do I configure a reverse proxy for the dashboard?"  # shares no word with PIN
OTHER = "The garden shed key is under the blue flower pot."  # an unpinned note, unrelated to QUESTION
HEADER = "[Pinned notes: the user set these to apply to every answer. Follow them.]"
FOOTER = "[End of pinned notes]"


def block(*lines: tuple[dict, str]) -> str:
    """The pinned block as the brief words it, written out here rather than built by the code under test."""
    return "\n".join([HEADER, *(f"- ({n['short_id']}, saved {n['updated_at'][:10]}) {text}" for n, text in lines),
                      FOOTER])


class Wire(httpx.AsyncBaseTransport):
    """A fixture server's transport that keeps the raw bytes of every chat request and the path of every call."""

    def __init__(self, handler) -> None:
        self.inner = httpx.MockTransport(handler)
        self.raw: list[bytes] = []
        self.paths: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.paths.append(request.url.path)
        if request.url.path.endswith("/chat/completions"):
            self.raw.append(request.content)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        pass

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(r) for r in self.raw]

    def last_user(self) -> str:
        return [m["content"] for m in self.bodies[-1]["messages"] if m["role"] == "user"][-1]


@dataclass
class Harness:
    client: httpx.AsyncClient
    store: ConversationStore
    controller: Controller
    wires: dict[str, Wire]
    searches: object | None

    @property
    def memory(self) -> MemoryStore:
        return self.controller.memory

    async def conversation(self, **body) -> str:
        response = await self.client.post("/api/conversations", json={"web_mode": "off", **body})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def send(self, conversation_id: str, text: str = QUESTION, binding: str = "local") -> list[tuple[str, dict]]:
        response = await self.client.post(f"/api/conversations/{conversation_id}/messages",
                                          json={"text": text, "binding": binding})
        return events(response)

    async def remember(self, text: str, **fields) -> dict:
        response = await self.client.post("/api/memory", json={"text": text, **fields})
        assert response.status_code == 201, response.text
        return response.json()

    async def pin(self, memory_id: str) -> httpx.Response:
        return await self.client.post(f"/api/memory/{memory_id}/pin")

    async def pinned(self, text: str, **fields) -> dict:
        note = await self.remember(text, **fields)
        response = await self.pin(note["id"])
        assert response.status_code == 200, response.text
        return response.json()

    def last_user(self, binding: str = "local") -> str:
        return self.wires[binding].last_user()


@contextlib.asynccontextmanager
async def serving(tmp_path, *, synthetic: bool = True, execution: dict | None = None, search: bool = False,
                  handlers: dict | None = None):
    execution = ALLOWANCES if execution is None else execution
    handlers = handlers or {}
    bindings = {
        "local": make_binding("local", execution=execution, **LOCAL),
        "hosted": make_binding("hosted", execution=execution),
        # A local binding with no memory allowance (the third gate).
        "bare": make_binding("bare", execution={k: v for k, v in execution.items() if k != "memory_limit_tokens"},
                             **LOCAL),
    }
    defaults = {"local": fake_llama_server, "hosted": fake_chat_server, "bare": fake_llama_server}
    wires = {name: Wire(handlers.get(name) or defaults[name]()) for name in bindings}
    pipeline, searches, _ = web() if search else (None, None, None)
    with ConversationStore.open(tmp_path / "chat.db", synthetic=synthetic) as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, wires[b.name]), web=pipeline,
                                source_guards=True)
        app = create_app(controller, port=PORT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            yield Harness(client, store, controller, wires, searches)
        await controller.shutdown()


def turn_event(evs: list[tuple[str, dict]]) -> dict:
    return next(d for k, d in evs if k == "turn")


def ref(note: dict, revision: int | None = None) -> dict:
    revision = note["revision"] if revision is None else revision
    return {"id": note["id"], "revision": revision, "label": f"{note['short_id']} r{revision}", "kind": note["kind"]}


def pin_rows(store: ConversationStore) -> list[tuple]:
    return [tuple(r) for r in store._conn.execute("SELECT memory_id, pinned FROM memory_pins ORDER BY rowid")]


# --- the store: the limit, what can be pinned, forgetting ---------------------------------------------------


def test_the_limit_counts_each_scopes_own_text_exactly_and_refuses_a_pin_past_it(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        memory = MemoryStore(store)
        # Derived English and aliases are not sent with a pin, so they do not count.
        first = memory.remember("a" * 600, canonical_en="b" * 900, aliases=["c" * 300])
        second = memory.remember("d" * 400)
        third = memory.remember("e")
        project = memory.remember("f" * PIN_LIMIT_PROJECT_CHARS, project="alpha")
        memory.pin(first.id)
        memory.pin(second.id)  # exactly at the limit: allowed
        memory.pin(project.id)  # another scope's limit

        with pytest.raises(PinRefused) as refused:
            memory.pin(third.id)
        assert str(refused.value) == (
            f"pinning {third.id[:12]} would make General's pinned notes 1001 characters, over the limit of "
            f"{PIN_LIMIT_GENERAL_CHARS} (1000 used now). Unpin a note or shorten one first")
        general, alpha = memory.pin_usage()
        assert (general.project, general.used, general.limit, general.pinned) == (None, 1000, 1000, 2)
        assert (alpha.project, alpha.used, alpha.limit, alpha.pinned) == ("alpha", 1000, 1000, 1)
        assert not memory.is_pinned(third.id)

        memory.unpin(second.id)
        memory.pin(third.id)  # room again
        assert memory.usage(None).used == 601
        # Pinning writes no revision: a pin is not a change to the note.
        assert [r.revision for r in memory.revisions(first.id)] == [1]


def test_an_edit_of_a_pinned_note_that_would_pass_the_limit_is_refused_and_one_that_shortens_it_is_not(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        memory = MemoryStore(store)
        kept = memory.remember("x" * 900)
        pinned = memory.remember("y" * 50)
        loose = memory.remember("z" * 50)
        memory.pin(kept.id)
        memory.pin(pinned.id)

        with pytest.raises(PinRefused) as refused:
            memory.edit(pinned.id, revision=1, text="y" * 101)
        assert str(refused.value) == (
            f"{pinned.id[:12]} is pinned, and this edit would make General's pinned notes 1001 characters, over "
            "the limit of 1000 (950 used now). Shorten it, or unpin it first")
        assert memory.get(pinned.id).revision == 1  # nothing was written

        assert memory.edit(pinned.id, revision=1, text="y" * 100).revision == 2  # exactly at the limit
        assert memory.edit(loose.id, revision=1, text="z" * 5000).revision == 2  # not pinned: no limit
        assert memory.edit(pinned.id, revision=2, kind="preference").revision == 3  # the text did not change
        with pytest.raises(InvalidMemory, match="an exemplar is made by correcting an answer"):
            memory.edit(pinned.id, revision=3, kind="exemplar")  # a pinned note cannot become an example
        assert memory.usage(None).used == 1000


def test_forgetting_a_pinned_note_unpins_it_and_it_cannot_be_pinned_again(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        memory = MemoryStore(store)
        note = memory.remember(PIN)
        memory.pin(note.id)

        memory.forget(note.id)

        assert pin_rows(store) == [(note.id, 0)]  # the row is kept, not pinned
        assert memory.pins(project=None) == [] and memory.usage(None).used == 0
        with pytest.raises(MemoryForgotten):
            memory.pin(note.id)
        assert pin_rows(store) == [(note.id, 0)]


def test_pins_go_general_first_then_the_project_each_oldest_pin_first(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        memory = MemoryStore(store)
        project = memory.remember("project rule", project="alpha")
        early = memory.remember("first general rule")
        late = memory.remember("second general rule")
        for note in (project, early, late):
            memory.pin(note.id)
        assert [n.id for n in memory.pins(project="alpha")] == [early.id, late.id, project.id]
        assert [n.id for n in memory.pins(project=None)] == [early.id, late.id]
        assert [n.id for n in memory.pins(project="beta")] == [early.id, late.id]

        memory.edit(early.id, revision=1, text="first general rule, edited")  # an edit keeps the pin's place
        memory.pin(early.id)  # pinning a pinned note changes nothing
        assert [n.id for n in memory.pins(project=None)] == [early.id, late.id]
        memory.unpin(early.id)
        memory.pin(early.id)  # pinned again: the newest pin
        assert [n.id for n in memory.pins(project=None)] == [late.id, early.id]


def test_the_database_refuses_pin_rows_written_directly(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        memory = MemoryStore(store)
        gone = memory.remember("forgotten")
        memory.forget(gone.id)
        active = memory.remember("active")
        conn = store._conn
        for sql, params in (
            ("INSERT INTO memory_pins (memory_id, pinned, changed_at) VALUES (?, 1, 't')", (gone.id,)),
            ("INSERT INTO memory_pins (memory_id, pinned, changed_at) VALUES ('mem_missing', 1, 't')", ()),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="only an active note that is not an example"):
                conn.execute(sql, params)
        conn.execute("INSERT INTO memory_pins (memory_id, pinned, changed_at) VALUES (?, 0, 't')", (gone.id,))
        with pytest.raises(sqlite3.IntegrityError, match="only an active note that is not an example"):
            conn.execute("UPDATE memory_pins SET pinned = 1 WHERE memory_id = ?", (gone.id,))
        memory.pin(active.id)
        with pytest.raises(sqlite3.IntegrityError, match="only an active note that is not an example"):
            conn.execute("UPDATE memory_pins SET memory_id = ? WHERE memory_id = ?", (gone.id, active.id))
        with pytest.raises(sqlite3.IntegrityError, match="a pin record is kept"):
            conn.execute("DELETE FROM memory_pins")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute("UPDATE memory_pins SET pinned = 2 WHERE memory_id = ?", (active.id,))
        # Forgetting through the row itself unpins too (the store's trigger, not only MemoryStore.forget).
        conn.execute("BEGIN")
        conn.execute("INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at) "
                     "VALUES (?, 2, 'forget', NULL, 't2')", (active.id,))
        conn.execute("UPDATE memory_items SET status = 'deleted', deleted_at = 't2', updated_at = 't2', revision = 2, "
                     "original_text = NULL WHERE id = ?", (active.id,))
        conn.execute("COMMIT")
        assert dict(pin_rows(store))[active.id] == 0
        assert conn.execute("SELECT changed_at FROM memory_pins WHERE memory_id = ?", (active.id,)).fetchone()[0] == "t2"


# --- the request ----------------------------------------------------------------------------------------------


async def test_a_pinned_note_is_sent_for_a_message_sharing_no_word_with_it_and_after_the_store_is_reopened(tmp_path):
    async with serving(tmp_path) as h:
        pinned = await h.pinned(PIN)
        await h.remember(OTHER)
        first = await h.send(await h.conversation())
        sent = h.last_user()
        attempt = turn_event(first)["attempt_id"]
        assert h.memory.used(attempt) == [MemoryRef(pinned["id"], 1, pinned=True)]

    assert pinned["pinned"] is True and pinned["pin_usage"] == {
        "project": None, "scope": "General", "used": len(PIN), "limit": 1000, "pinned": 1, "unit": "characters"}
    assert sent == QUESTION + "\n\n" + block((pinned, PIN))
    assert OTHER not in sent
    event = turn_event(first)
    assert event["pinned"]["sent"] == [ref(pinned)] and event["pinned"]["label"].startswith(f"{pinned['short_id']} r1 (")
    tokens = event["pinned"]["tokens"]
    # The fixture server counts words; the block adds its words to the request, typed as the request's count is.
    assert (tokens["value"], tokens["exactness"]) == (len(("\n\n" + block((pinned, PIN))).split()),
                                                      event["input"]["exactness"])
    assert f" · pinned: {pinned['short_id']} r1 ({tokens['value']} tokens (" in event["context"]
    assert event["memory"]["label"] == "none matched"

    async with serving(tmp_path) as h:  # reopened
        cid = await h.conversation()
        again = await h.send(cid)
        sent = h.last_user()
        view = (await h.client.get(f"/api/conversations/{cid}")).json()["turns"][0]
        first_attempt = h.memory.used(attempt)
        diagnostics = (await h.client.get(f"/api/turns/{turn_event(again)['turn_id']}/diagnostics")).json()

    assert sent == QUESTION + "\n\n" + block((pinned, PIN))
    assert first_attempt == [MemoryRef(pinned["id"], 1, pinned=True)]  # the record reads back after reopening
    assert view["pinned_used"] == [ref(pinned)] and view["memory_used"] == []
    assert diagnostics["attempts"][0]["pinned_sent"] == [ref(pinned)]
    assert diagnostics["attempts"][0]["memory_sent"] == []


async def test_a_project_pin_goes_to_its_project_only_and_a_general_pin_to_every_conversation(tmp_path):
    async with serving(tmp_path) as h:
        alpha = await h.pinned("Alpha uses port 7001.", project="alpha")
        general = await h.pinned(PIN)
        sent = {}
        for project in ("alpha", "beta", None):
            await h.send(await h.conversation(**({} if project is None else {"project": project})))
            sent[project] = h.last_user()

    assert sent["alpha"] == QUESTION + "\n\n" + block((general, PIN), (alpha, "Alpha uses port 7001."))
    assert sent["beta"] == sent[None] == QUESTION + "\n\n" + block((general, PIN))


@pytest.mark.parametrize("gate", ["memory_off", "hosted_not_synthetic", "no_allowance"])
async def test_each_gate_sends_no_pin_and_the_label_says_which(tmp_path, gate):
    synthetic = gate != "hosted_not_synthetic"
    binding = {"memory_off": "local", "hosted_not_synthetic": "hosted", "no_allowance": "bare"}[gate]
    reason = {"memory_off": "off for this conversation",
              "hosted_not_synthetic": "stays on this machine; not sent to fixture.invalid",
              "no_allowance": "bare has no memory allowance (execution.memory_limit_tokens)"}[gate]
    async with serving(tmp_path, synthetic=synthetic) as h:
        await h.pinned(PIN)
        cid = await h.conversation(memory_enabled=gate != "memory_off")
        evs = await h.send(cid, binding=binding)
        sent = h.last_user(binding)
        rows = h.store._conn.execute("SELECT COUNT(*) FROM attempt_memory").fetchone()[0]

    assert sent == QUESTION
    event = turn_event(evs)
    assert event["pinned"] == {"sent": [], "label": reason, "tokens": None}
    assert f" · pinned: {reason} · memory: {reason}" in event["context"]
    assert rows == 0


async def test_a_synthetic_store_sends_pins_to_a_hosted_binding(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        pinned = await h.pinned(PIN)
        evs = await h.send(await h.conversation(), binding="hosted")
        sent = h.last_user("hosted")

    assert sent == QUESTION + "\n\n" + block((pinned, PIN))
    tokens = turn_event(evs)["pinned"]["tokens"]
    assert tokens["exactness"] == "estimate"  # the hosted binding's counts are estimates; so is their difference


async def test_a_pinned_note_that_also_matches_the_message_is_sent_once(tmp_path):
    text = "My laptop has 24 GB of unified memory"
    async with serving(tmp_path) as h:
        pinned = await h.pinned(text)
        matching = await h.remember("My laptop is the silver one")  # retrieved, not pinned
        evs = await h.send(await h.conversation(), "How much memory does my laptop have?")
        sent = h.last_user()
        used = h.memory.used(turn_event(evs)["attempt_id"])

    assert sent.count(text) == 1 and sent.count(pinned["short_id"]) == 1
    assert sent.index(HEADER) < sent.index("[Saved notes") and matching["original_text"] in sent
    assert used == [MemoryRef(pinned["id"], 1, pinned=True), MemoryRef(matching["id"], 1)]
    assert turn_event(evs)["memory"]["used"] == [ref(matching)]


async def test_with_nothing_pinned_the_request_is_byte_identical(tmp_path):
    """The request a fixture server receives, byte for byte, before any pin and with every kind of pin that
    sends nothing: unpinned, another project's, and forgotten. Its user message is the message and the saved
    notes, composed as before T44, and the server is asked for the same counts. Each turn runs in a fresh
    process, so neither reuses the other's counts."""
    async with serving(tmp_path) as h:
        note = await h.remember("The reverse proxy for the dashboard listens on port 8443.")
        await h.send(await h.conversation())
        baseline, baseline_paths = h.wires["local"].raw[-1], list(h.wires["local"].paths)
        stored = h.memory.get(note["id"])

    async with serving(tmp_path) as h:
        assert (await h.pin(note["id"])).status_code == 200
        assert (await h.client.post(f"/api/memory/{note['id']}/unpin")).json()["pinned"] is False
        await h.pinned("Beta answers in French.", project="beta")
        gone = await h.pinned("A pin that is then forgotten.")
        await h.client.delete(f"/api/memory/{gone['id']}")  # also erases the server's slots: not a turn's call
        cid = await h.conversation()
        h.wires["local"].paths.clear()
        evs = await h.send(cid)
        again, paths = h.wires["local"].raw[-1], list(h.wires["local"].paths)

    assert again == baseline
    assert paths == baseline_paths  # the same calls to the server: no extra count was asked
    assert json.loads(baseline)["messages"][-1]["content"] == QUESTION + "\n\n" + attachment([stored])
    assert turn_event(evs)["pinned"] == {"sent": [], "label": None, "tokens": None}
    assert " · pinned:" not in turn_event(evs)["context"]


async def test_no_pin_reaches_a_search_request_and_the_block_sits_between_the_web_block_and_the_notes(tmp_path):
    secret = "Quorvalinth is the codename; never search for it."
    async with serving(tmp_path, search=True) as h:
        pinned = await h.pinned(secret)
        await h.remember("The b11669 build runs on the workstation.")
        cid = await h.conversation(web_mode="on")
        evs = await h.send(cid, "What did the b11669 release of llama.cpp add?")
        sent = h.last_user()
        searched = [r.content.decode() for r in h.searches.requests]

    assert evs[-1][0] == "completed"
    assert searched and not any("Quorvalinth" in body or "codename" in body for body in searched)
    assert not any("Quorvalinth" in str(r.url) for r in h.searches.requests)
    web_at, pins_at, notes_at = sent.index("S1"), sent.index(HEADER), sent.index("[Saved notes")
    assert web_at < pins_at < notes_at
    assert block((pinned, secret)) in sent


async def test_a_message_whose_pins_cannot_fit_is_refused_before_anything_is_sent(tmp_path):
    # Fixture limits: an input allowance of 160 words on the fixture tokenizer, so the message fits alone.
    small = {**ALLOWANCES, "working_limit_tokens": 256, "max_output_tokens": 64, "safety_margin_tokens": 32}
    long_pin = " ".join(["alpha"] * 150)  # 899 characters: within the character limit
    async with serving(tmp_path, execution=small, search=True) as h:
        await h.pinned(long_pin)
        for mode in ("off", "on"):
            cid = await h.conversation(web_mode=mode)
            with pytest.raises(ContextRefused) as refused:
                await h.controller.new_turn(cid, "What did the b11669 release of llama.cpp add?", "local")
            message = str(refused.value)
            assert "with its 1 pinned note needs" in message and "Unpin a note or shorten one" in message
            assert "The 1 pinned note add " in message and " tokens (llama_server_tokenize, with minus without the " \
                "pinned block, estimate)" in message  # typed: the fixture binding's counts are estimates
            assert h.store.last_turn(cid) is None  # nothing stored
        dispatched = len(h.wires["local"].raw)
        searched = len(h.searches.requests)

    assert dispatched == 0 and searched == 0  # no model request, and no search for the web-on message


async def test_pins_take_no_room_from_the_evidence_or_memory_allowances(tmp_path):
    """The pinned block is required content: what passages and retrieved notes add is measured against a request
    that already holds it. Fixture allowances (word counts on the fixture tokenizer, not measurements): the pin
    is larger than either allowance, so counting it inside one would leave out every passage or note."""
    allowances = {"memory_limit_tokens": 60, "evidence_limit_tokens": 120}
    long_pin = " ".join(["alpha"] * 150)  # 150 words, 899 characters
    asked = "What did the b11669 release of llama.cpp add?"
    async with serving(tmp_path, execution=allowances, search=True) as h:
        note = await h.remember("The b11669 build runs on the workstation.")
        pin = await h.remember(long_pin)
        before = await h.send(await h.conversation(web_mode="on"), asked)
        without = h.last_user()
        assert (await h.pin(pin["id"])).status_code == 200
        after = await h.send(await h.conversation(web_mode="on"), asked)
        with_pin = h.last_user()

    plain, pinned = turn_event(before), turn_event(after)
    assert plain["web"]["sources"] and plain["memory"]["used"] == [ref(note)]  # the allowances admit some
    assert pinned["web"]["sources"] == plain["web"]["sources"]
    assert pinned["memory"]["used"] == plain["memory"]["used"]
    assert pinned["pinned"]["sent"] == [ref(pin)]
    assert pinned["pinned"]["tokens"]["value"] > max(allowances.values())
    # The same request, with the pinned block between the web block and the notes.
    pins = "\n\n" + block((pin, long_pin))
    at = without.index("\n\n[Saved notes")
    assert with_pin == without[:at] + pins + without[at:]


async def test_a_turn_the_controller_computes_itself_sends_no_pin(tmp_path):
    async with serving(tmp_path) as h:
        h.controller.computed = ("recall",)
        await h.pinned(PIN)
        evs = await h.send(await h.conversation(), "What did I say about the meridian widget?")
        rows = h.store._conn.execute("SELECT COUNT(*) FROM attempt_memory WHERE pinned = 1").fetchone()[0]
        requests = len(h.wires["local"].raw)

    event = turn_event(evs)
    assert event["answered_by"] == "controller:recall" and evs[-1][0] == "completed"
    assert requests == 0 and rows == 0
    reason = "nothing sent to a model (controller computed the answer)"
    assert event["pinned"] == {"sent": [], "label": reason, "tokens": None}
    assert f" · pinned: {reason} · memory: {reason}" in event["context"]


# --- what changes between packing and sending, and retries ---------------------------------------------------


def failing_once():
    native, calls = fake_llama_server(), []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            calls.append(request)
            if len(calls) == 1:
                return respond(b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})
        return await native(request)

    return handler


async def test_forgetting_a_pinned_note_unpins_it_and_a_retry_then_sends_neither_its_text_nor_its_id(tmp_path):
    async with serving(tmp_path, handlers={"local": failing_once()}) as h:
        pinned = await h.pinned(PIN)
        cid = await h.conversation()
        failed = await h.send(cid)
        first = h.last_user()
        await h.client.delete(f"/api/memory/{pinned['id']}")
        retried = events(await h.client.post(f"/api/conversations/{cid}/retry"))
        second = h.last_user()
        record = h.memory.get(pinned["id"])

    assert failed[-1][0] == "failed" and retried[-1][0] == "completed"
    assert PIN in first
    assert second == QUESTION and pinned["short_id"] not in second
    assert turn_event(retried)["pinned"] == {"sent": [], "label": None, "tokens": None}
    assert record.status == "deleted"


async def test_a_retry_after_an_edit_sends_the_pins_new_text(tmp_path):
    async with serving(tmp_path, handlers={"local": failing_once()}) as h:
        pinned = await h.pinned(PIN)
        cid = await h.conversation()
        await h.send(cid)
        edited = (await h.client.patch(f"/api/memory/{pinned['id']}",
                                       json={"revision": 1, "text": "Responde siempre en inglés."})).json()
        retried = events(await h.client.post(f"/api/conversations/{cid}/retry"))
        sent = h.last_user()

    assert retried[-1][0] == "completed"
    assert sent == QUESTION + "\n\n" + block((edited, "Responde siempre en inglés."))
    assert turn_event(retried)["pinned"]["sent"] == [ref(edited, 2)]


async def test_a_pin_removed_after_packing_refuses_the_dispatch(tmp_path):
    async with serving(tmp_path) as h:
        pinned = await h.pinned(PIN)
        turn = await h.controller.new_turn(await h.conversation(), QUESTION, "local")
        assert [r.id for r in turn.context.pins] == [pinned["id"]]
        await h.client.post(f"/api/memory/{pinned['id']}/unpin")

        with pytest.raises(StoreError, match="a pin was removed after this message was packed; send it again"):
            h.controller.start(turn)
        assert h.wires["local"].raw == []
        h.controller.release(turn)


# --- the API and the chat ------------------------------------------------------------------------------------


async def test_the_api_pins_unpins_and_refuses_with_exact_counts(tmp_path):
    async with serving(tmp_path) as h:
        big = await h.pinned("g" * 990)
        small = await h.remember("h" * 11)
        refused = await h.pin(small["id"])
        edit = await h.client.patch(f"/api/memory/{big['id']}", json={"revision": 1, "text": "g" * 1001})
        listing = (await h.client.get("/api/memory")).json()["memory"]
        item = (await h.client.get(f"/api/memory/{big['id']}")).json()
        usage = (await h.client.get("/api/memory/pins")).json()
        unpinned = (await h.client.post(f"/api/memory/{big['id']}/unpin")).json()
        missing = await h.client.post("/api/memory/mem_missing/pin")

    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "invalid_memory")
    assert "1001 characters, over the limit of 1000 (990 used now)" in refused.json()["error"]["message"]
    assert (edit.status_code, edit.json()["error"]["code"]) == (400, "invalid_memory")
    assert "is pinned, and this edit would make General's pinned notes 1001 characters" in edit.json()["error"]["message"]
    assert {m["id"]: m["pinned"] for m in listing} == {big["id"]: True, small["id"]: False}
    assert item["pinned"] is True and item["revision"] == 1
    assert usage == {"scopes": [{"project": None, "scope": "General", "used": 990, "limit": 1000, "pinned": 1,
                                 "unit": "characters"}]}
    assert unpinned["pinned"] is False and unpinned["pin_usage"]["used"] == 0
    assert missing.status_code == 404


async def test_an_example_cannot_be_pinned(tmp_path):
    async with serving(tmp_path) as h:
        cid = await h.conversation()
        await h.send(cid, "When should I water the raised beds?")
        answer = (await h.client.get(f"/api/conversations/{cid}")).json()["turns"][0]["answer_message_id"]
        saved = await h.client.post("/api/feedback", json={"message_id": answer, "type": "approval"})
        example = saved.json()["memory"]
        refused = await h.pin(example["id"])
        rows = pin_rows(h.store)
        with pytest.raises(sqlite3.IntegrityError, match="only an active note that is not an example"):
            h.store._conn.execute("INSERT INTO memory_pins (memory_id, pinned, changed_at) VALUES (?, 1, 't')",
                                  (example["id"],))

    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "invalid_memory")
    assert "is an example" in refused.json()["error"]["message"]
    assert rows == []


async def test_chat_pins_unpins_and_lists_pins_with_used_and_limit(tmp_path):
    async with serving(tmp_path) as h:
        cid = await h.conversation(project="alpha")
        note = await h.remember(PIN)
        out: list[str] = []
        run = lambda line: cli._memory_command(h.controller, cid, line, out.append)
        run(f"/pin {note['short_id']}")
        run(f"/pin {note['short_id']}")
        run("/memory")
        listed = "".join(out)
        out.clear()
        run(f"/unpin {note['short_id']}")
        run("/pin")

    assert f"[{note['short_id']} pinned · General · pinned: {len(PIN)}/1000 characters]" in listed
    assert f"[{note['short_id']} already pinned · General" in listed
    assert f"  {note['short_id']} r1 · General · pinned · note · {PIN}\n" in listed
    assert f"[pinned in General: {len(PIN)}/1000 characters, 1 note]" in listed
    assert "[pinned in project alpha: 0/1000 characters, 0 notes]" in listed
    assert out == [f"[{note['short_id']} unpinned · General · pinned: 0/1000 characters]\n", "[usage: /pin <id>]\n"]


# --- maintenance, the upgrade, the export ----------------------------------------------------------------------


async def test_a_maintenance_pass_leaves_pin_state_alone(tmp_path):
    from test_maintenance import derive_server, settings

    binding = make_binding("local", execution=ALLOWANCES, **LOCAL)
    wire = Wire(derive_server())
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        controller = Controller(store, {"local": binding}, make=lambda b: adapter_for(b, wire),
                                maintenance=settings("local"))
        note = controller.remember("certificado de salud del perro para el viaje")  # synthetic
        controller.memory.pin(note.id)
        before = [tuple(r) for r in store._conn.execute("SELECT * FROM memory_pins")]

        [report] = await controller.maintenance.run_pass()

        assert report.job.status == "committed", report.job.error
        assert [r.outcome for r in report.results] == ["derived"]
        assert [tuple(r) for r in store._conn.execute("SELECT * FROM memory_pins")] == before
        derived = controller.memory.get(note.id)
        assert derived.revision == 2 and derived.canonical_derived
        assert [(n.id, n.revision) for n in controller.memory.pins(project=None)] == [(note.id, 2)]
        await controller.maintenance.shutdown()


async def test_a_v22_store_upgrades_and_its_turns_read_as_having_no_pins(tmp_path):
    from test_conversation_delete import at_version

    async with serving(tmp_path) as h:
        note = await h.remember("The reverse proxy for the dashboard listens on port 8443.")
        evs = await h.send(await h.conversation())
        attempt = turn_event(evs)["attempt_id"]
        h.store.checkpoint()
    path = tmp_path / "v22.db"
    at_version(tmp_path / "chat.db", path, 22)
    with closing(sqlite3.connect(path)) as db:
        assert "pinned" not in [r[1] for r in db.execute("PRAGMA table_info(attempt_memory)")]
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'memory_pins'").fetchone() is None

    with ConversationStore.open(path) as store:
        memory = MemoryStore(store)
        assert store._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == migrations.LATEST == 23
        assert memory.used(attempt) == [MemoryRef(note["id"], 1, pinned=False)]
        assert store._conn.execute("SELECT COUNT(*) FROM memory_pins").fetchone()[0] == 0
        memory.pin(note["id"])  # the upgraded store takes pins
        assert memory.is_pinned(note["id"])
        assert store._conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_whole_store_export_includes_pin_state(tmp_path):
    db = tmp_path / "chat.db"
    with ConversationStore.open(db, synthetic=True) as store:
        memory = MemoryStore(store)
        kept, dropped = memory.remember(PIN), memory.remember("unpinned later")
        memory.pin(kept.id)
        memory.pin(dropped.id)
        memory.unpin(dropped.id)

    copy, dump, counts = export_store(db, tmp_path / "out", stamp="pins")
    rows = [json.loads(line) for line in dump.read_text(encoding="utf-8").splitlines()[1:]]
    pins = {r["row"]["memory_id"]: r["row"]["pinned"] for r in rows if r["table"] == "memory_pins"}
    assert pins == {kept.id: 1, dropped.id: 0} and counts["memory_pins"] == 2
    with ConversationStore.open(copy) as restored:
        assert [n.id for n in MemoryStore(restored).pins(project=None)] == [kept.id]


# --- provider-facing: the block on a fixture transport, or live with --binding ---------------------------------


async def test_a_request_carrying_the_pinned_block_completes(provider):
    item = new_note("Answer in one short sentence.")  # synthetic, not stored: the packer takes the item
    policy = provider.adapter.binding.context_policy()
    pack = await pack_context(provider.adapter.count_input, policy, system=None, history=(),
                              current="What colour is a clear daytime sky?", pins=[item])
    stream = Turn(provider.adapter, list(pack.messages), conversation_id="conv_compat").dispatch()
    _ = [event async for event in stream]

    assert stream.result.status is AttemptStatus.COMPLETED, stream.result.error
    assert stream.result.text.strip()
    sent = provider.transport.bodies[0]["messages"][-1]["content"]
    assert sent == ("What colour is a clear daytime sky?\n\n" + HEADER + "\n"
                    f"- ({item.id[:12]}, saved {item.updated_at[:10]}) Answer in one short sentence.\n" + FOOTER)
    assert pack.pins == (MemoryRef(item.id, 1, pinned=True),)
    assert pack.pins_tokens is not None and pack.pins_tokens.exactness in (Exactness.EXACT, Exactness.ESTIMATE)
    assert provider.transport.count == 1
