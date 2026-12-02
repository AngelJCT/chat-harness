"""Maintenance (T10a): the queue, derived note text, and its scheduling, on fixture transports.

The exit condition, through a hosted and a llama-server fixture binding:
interrupted jobs skip no event, an event during a job stays pending, an old
job cannot undo a correction or restore a forgotten note, commits are
idempotent, the data policy refuses a hosted binding for a store that is not
synthetic, an answer waits only for the current maintenance call, retries
count, pause survives a restart, and Undo restores the earlier payload.

Notes and replies are synthetic. The derive call itself also runs live with
`pytest --binding=<name>` (opt-in), on a synthetic store.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from chat_harness import cli
from chat_harness.api import create_app
from chat_harness.config import MaintenanceSettings, load_config, parse_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError, Exactness, FinishReason, TokenCount
from chat_harness.maintenance import SYSTEM, InvalidReply, MaintenanceRefused, parse
from chat_harness.memory import MemoryConflict, UndoRefused, attachment
from chat_harness.providers import make_adapter
from chat_harness.storage.maintenance import NoteOutcome
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from support import (
    CountingTransport,
    _pieces,
    adapter_for,
    chunk,
    fake_llama_server,
    make_binding,
    occurrences,
    respond,
    sse,
    transport,
    until,
)

pytestmark = pytest.mark.anyio

LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
BINDINGS = ("hosted", "local")
PORT = 8765


def settings(binding: str, **overrides) -> MaintenanceSettings:
    # Fixture policy values, not measurements.
    values = dict(binding=binding, max_input_tokens=1024, max_output_tokens=64, attempt_deadline_s=5,
                  max_attempts_per_note=2, max_notes_per_job=10, poll_s=0.02)
    return MaintenanceSettings(**{**values, **overrides})


def note_of(user: str) -> str:
    return user.split("\n", 1)[1]


def tagged(note: str, language: str = "es") -> str:
    words = note.split()
    return f"Language: {language}\nEnglish: in English, {note}\nAliases: {words[0]} alias; alias {words[-1]}"


class Gate:
    """Holds a call's reply until released, and says when the call arrived."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()


def derive_server(*, reply=tagged, gates: dict[str, Gate] | None = None, status: list[int] | None = None):
    """A synthetic server: llama-server's native endpoints, and chat completions that answer a maintenance
    call with `reply(note)` and any other call with a fixed answer. A gate whose key is in the user message
    holds that reply; `status` (consumed one per call) makes calls fail."""
    native = fake_llama_server()

    async def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/chat/completions"):
            return await native(request)
        if status:
            code = status.pop(0)
            if code != 200:
                return httpx.Response(code, json={"error": {"message": "fixture: the note was 'secret'"}})
        body = json.loads(request.content)
        user = body["messages"][-1]["content"]
        maintenance = body["messages"][0]["content"] == SYSTEM
        text = reply(note_of(user)) if maintenance else "fixture answer"
        gate = next((g for key, g in (gates or {}).items() if key in user), None)

        async def gen():
            if gate is not None:
                gate.entered.set()
                await gate.release.wait()
            for piece in _pieces(text):
                yield sse(chunk(piece))
            yield sse(chunk(finish="stop"))
            yield sse("[DONE]")

        return respond(gen())

    return handler


@dataclass
class Harness:
    controller: Controller
    transport: CountingTransport

    @property
    def m(self):
        return self.controller.maintenance

    @property
    def records(self):
        return self.controller.maintenance.records

    def notes_sent(self) -> list[str]:
        return [note_of(b["messages"][-1]["content"]) for b in self.transport.bodies
                if b["messages"][0]["content"] == SYSTEM]

    def remember(self, text: str, **fields):
        return self.controller.remember(text, **fields)

    def item(self, memory_id: str):
        return self.controller.memory.get(memory_id)


def harness(store: ConversationStore, name: str, handler=None, **overrides) -> Harness:
    t = transport(handler or derive_server())
    bindings = {"local": make_binding("local", **LOCAL), "hosted": make_binding("hosted")}
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, t), maintenance=settings(name, **overrides))
    return Harness(controller, t)


@pytest.fixture
def store(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as s:
        yield s


# --- the reply ------------------------------------------------------------------------------------


def test_a_reply_is_three_tagged_lines_checked_in_code():
    assert parse("Language: es\nEnglish: the dog's papers\nAliases: dog papers; papeles del perro").aliases == (
        "dog papers", "papeles del perro")
    decorated = parse("Here you go:\n**Language:** es-PR\n- **English:** \"the vet\"\n**Aliases:** vet, veterinario.")
    assert (decorated.language, decorated.english, decorated.aliases) == ("es-PR", "the vet", ("vet", "veterinario"))


@pytest.mark.parametrize("reply, reason", [
    ("Language: es\nEnglish: x", "no Aliases: line"),
    ("English: x\nAliases: a", "no Language:"),
    ("Language: Spanish!\nEnglish: x\nAliases: a", "not a language tag"),
    ("Language: es\nEnglish: \"\"\nAliases: a", "English: line is empty"),
    ("Language: es\nEnglish: x\nAliases: ;;", "has no aliases"),
    ("Language: es\nEnglish: x\nAliases: " + "; ".join(f"a{i}" for i in range(9)), "9 aliases, over 8"),
    ("Language: es\nEnglish: x\nAliases: " + "a" * 81, "alias is over 80"),
    ("Language: es\nEnglish: " + "x" * 1001 + "\nAliases: a", "over 1000 characters"),
    ("fixture reply 1", "no Language:, English:, Aliases: line"),
])
def test_an_invalid_reply_says_why(reply, reason):
    with pytest.raises(InvalidReply, match=reason):
        parse(reply)


def test_a_reply_cut_off_at_the_output_cap_is_invalid():
    with pytest.raises(InvalidReply, match="cut off"):
        parse("Language: es\nEnglish: x\nAliases: a", FinishReason.LENGTH)


# --- deriving -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_pass_fills_missing_text_marked_derived_and_never_replaces_the_users(store, name):
    h = harness(store, name)
    plain = h.remember("certificado de salud del perro")
    own_aliases = h.remember("vacunas del gato", language="es", aliases=["cat shots"])
    own_english = h.remember("cita con la veterinaria", canonical_en="vet appointment")
    english = h.remember("the spare key is under the blue pot", language="en")
    complete = h.remember("papeles", language="es", canonical_en="papers", aliases=["documents"])

    [report] = await h.m.run_pass()

    assert report.job.status == "committed"
    assert {r.memory_id: r.outcome for r in report.results} == {
        plain.id: "derived", own_aliases.id: "derived", own_english.id: "derived", english.id: "derived",
        complete.id: "nothing_to_derive"}
    a = h.item(plain.id)
    assert (a.canonical_text_en, a.canonical_derived, a.aliases, a.aliases_derived) == (
        "in English, certificado de salud del perro", True, ("certificado alias", "alias perro"), True)
    b = h.item(own_aliases.id)
    assert (b.aliases, b.aliases_derived, b.canonical_derived) == (("cat shots",), False, True)
    c = h.item(own_english.id)
    assert (c.canonical_text_en, c.canonical_derived, c.aliases_derived) == ("vet appointment", False, True)
    d = h.item(english.id)
    assert (d.canonical_text_en, d.aliases_derived) == (None, True)  # English needs no canonical text
    assert complete.id not in [n for n in h.notes_sent()]  # nothing missing: no call
    assert len(h.notes_sent()) == 4
    revision = h.controller.memory.revisions(plain.id)[-1]
    assert (revision.reason, revision.source, revision.job_id) == ("edit", "maintenance", report.job.id)
    assert "In English (machine translation): in English, certificado" in attachment([a])
    assert "In English: vet appointment" in attachment([c])
    assert h.controller.memory.retrieve("salud perro alias", project=None)[0].id == plain.id
    assert h.records.backlog() == []


async def test_a_spanish_message_finds_an_english_note_through_derived_aliases(store):
    h = harness(store, "local", handler=derive_server(
        reply=lambda note: "Language: en\nEnglish: " + note + "\nAliases: spare key; llave de repuesto"))
    note = h.remember("the spare key is under the blue pot")
    assert h.controller.memory.retrieve("¿dónde está la llave?", project=None) == []

    await h.m.run_pass()

    assert [m.id for m in h.controller.memory.retrieve("¿dónde está la llave?", project=None)] == [note.id]


async def test_each_dispatch_records_its_typed_counts_and_no_note_text(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, "local")
        note = h.remember("zanzibarite-5521 papeles del perro")
        [report] = await h.m.run_pass()
        [row] = h.records.attempts_for(report.job.id, note.id)
        assert (row["status"], row["revision"], row["admitted_input_method"], row["admitted_input_exactness"]) == (
            "completed", 1, "llama_server_tokenize", "estimate")
        dumped = [dict(r) for table in ("maintenance_jobs", "maintenance_attempts", "maintenance_results",
                                        "memory_events") for r in store._conn.execute(f"SELECT * FROM {table}")]
    assert "zanzibarite" not in json.dumps(dumped)


# --- interruptions --------------------------------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_job_cancelled_mid_range_commits_nothing_and_the_next_job_takes_the_same_events(store, name):
    gate = Gate()
    h = harness(store, name, handler=derive_server(gates={"segunda": gate}))
    notes = [h.remember(t) for t in ("primera nota", "segunda nota", "tercera nota")]

    running = asyncio.create_task(h.m.run_pass())
    await gate.entered.wait()
    await h.m.shutdown()
    [report] = await running

    assert (report.job.status, report.job.error, report.results) == ("cancelled", "shut down", ())
    assert h.records.watermark("general") == 0
    assert [r["status"] for r in h.records.attempts_for(report.job.id, notes[1].id)] == ["cancelled"]
    assert all(not h.item(n.id).aliases for n in notes)  # the first note's reply was not applied

    again = harness(store, name)
    [next_report] = await again.m.run_pass()
    assert (next_report.job.after_event, next_report.job.through_event) == (0, 3)
    assert [r.outcome for r in next_report.results] == ["derived"] * 3


_CRASH = """
import os, sys
sys.path.insert(0, sys.argv[2])
from chat_harness.domain import Exactness, TokenCount
from chat_harness.storage.maintenance import MaintenanceStore
from chat_harness.storage.store import ConversationStore
records = MaintenanceStore(ConversationStore.open(sys.argv[1]))
claim = records.claim("general", binding_name="local", model_id="fixture-model", destination="local", max_notes=10)
records.dispatch(claim.job.id, claim.notes[0].item, seq=1, attempt_id="matt_crash",
                 admitted=TokenCount(9, "fixture", Exactness.ESTIMATE))
os._exit(17)
"""


async def test_a_job_whose_process_died_is_cancelled_and_its_events_run_again(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, "local")
        notes = [h.remember(t) for t in ("primera nota", "segunda nota")]
        done = subprocess.run([sys.executable, "-c", _CRASH, str(path), str(Path(__file__).parent)], timeout=60)
        assert done.returncode == 17

        [report] = await h.m.run_pass()

        [dead] = [j for j in h.records.jobs() if j.id != report.job.id]
        assert (dead.status, dead.error) == ("cancelled", "interrupted: its process ended")
        assert [r["status"] for r in h.records.attempts_for(dead.id, notes[0].id)] == ["abandoned"]
        assert (report.job.after_event, report.job.through_event, report.job.status) == (0, 2, "committed")
        assert [r.outcome for r in report.results] == ["derived", "derived"]


@pytest.mark.parametrize("name", BINDINGS)
async def test_an_event_during_a_job_stays_pending_after_it_commits(store, name):
    gate = Gate()
    h = harness(store, name, handler=derive_server(gates={"primera": gate}))
    first = h.remember("primera nota")

    job = asyncio.create_task(h.m.run_job("general"))
    await gate.entered.wait()
    later = h.remember("nota nueva")
    gate.release.set()
    report = await job

    assert (report.job.through_event, [r.memory_id for r in report.results]) == (1, [first.id])
    [scope] = h.records.backlog()
    assert (scope.processed_through, scope.pending_events, scope.pending_notes) == (1, 1, 1)
    [after] = await h.m.run_pass()
    assert [(r.memory_id, r.outcome) for r in after.results] == [(later.id, "derived")]


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_correction_during_a_job_is_kept_and_the_next_job_derives_from_it(store, name):
    gate = Gate()
    h = harness(store, name, handler=derive_server(gates={"vieja": gate}))
    note = h.remember("cita vieja con el veterinario")

    job = asyncio.create_task(h.m.run_job("general"))
    await gate.entered.wait()
    h.controller.edit(note.id, revision=1, text="cita nueva con la veterinaria")
    gate.release.set()
    report = await job

    [result] = report.results
    assert (result.outcome, result.read_revision, result.derived_revision) == ("changed_since", 1, None)
    corrected = h.item(note.id)
    assert (corrected.revision, corrected.original_text, corrected.canonical_text_en, corrected.aliases) == (
        2, "cita nueva con la veterinaria", None, ())
    [after] = await h.m.run_pass()
    assert [r.outcome for r in after.results] == ["derived"]
    assert h.item(note.id).canonical_text_en == "in English, cita nueva con la veterinaria"
    assert h.notes_sent()[-1] == "cita nueva con la veterinaria"


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_note_forgotten_during_a_job_stays_forgotten_and_leaves_no_copy(tmp_path, name):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path, synthetic=True) as store:
        gate = Gate()
        h = harness(store, name, handler=derive_server(gates={"zanzibarite": gate}))
        sent = h.remember("zanzibarite-7731 es mi frase de respaldo")
        waiting = h.remember("quokkanite-2208 es otra frase")

        job = asyncio.create_task(h.m.run_job("general"))
        await gate.entered.wait()
        await h.controller.forget(waiting.id)  # not sent yet: refused at its dispatch
        _, lines = await h.controller.forget(sent.id)  # in flight: cancelled, and waited for
        report = await job

        assert "its maintenance call was cancelled; the job gets nothing for it" in lines
        assert report.job.status == "committed"
        assert {r.memory_id: r.outcome for r in report.results} == {sent.id: "forgotten", waiting.id: "forgotten"}
        assert [r["status"] for r in h.records.attempts_for(report.job.id, sent.id)] == ["cancelled"]
        assert h.records.attempts_for(report.job.id, waiting.id) == []  # nothing was sent for it
        assert h.notes_sent() == ["zanzibarite-7731 es mi frase de respaldo"]
        assert all(h.item(n.id).status == "deleted" for n in (sent, waiting))
    for word in (b"zanzibarite", b"quokkanite", b"frase"):
        assert occurrences(path, word) == 0


async def test_a_dispatch_for_a_changed_note_is_refused_by_the_database(store):
    h = harness(store, "local")
    note = h.remember("primera nota")
    claim = h.records.claim("general", binding_name="local", model_id="fixture-model", destination="local",
                            max_notes=10)
    h.controller.edit(note.id, revision=1, text="otra nota")

    with pytest.raises(StoreError, match="changed or forgotten after this job read it"):
        h.records.dispatch(claim.job.id, claim.notes[0].item, seq=1, attempt_id="matt_x",
                           admitted=TokenCount(9, "fixture", Exactness.ESTIMATE))


# --- commits ----------------------------------------------------------------------------------


async def test_committing_a_job_twice_changes_nothing(store):
    h = harness(store, "local")
    note = h.remember("primera nota")
    [report] = await h.m.run_pass()
    revisions = h.controller.memory.revisions(note.id)
    outcomes = {r.memory_id: NoteOutcome("derived", 1, canonical_en="again", aliases=("again",))
                for r in report.results}

    assert h.records.commit(report.job.id, outcomes) == list(report.results)
    assert h.controller.memory.revisions(note.id) == revisions
    assert h.records.watermark("general") == 1
    with pytest.raises(sqlite3.Error, match="belongs to a running job"):
        store._conn.execute("INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at, job_id) "
                            "VALUES (?, 3, 'edit', '{}', 't', ?)", (note.id, report.job.id))


async def test_a_commit_never_replaces_a_field_the_user_supplied(store):
    h = harness(store, "local")
    note = h.remember("vacunas del gato", language="es", canonical_en="cat shots", aliases=["vaccines"])
    claim = h.records.claim("general", binding_name="local", model_id="fixture-model", destination="local",
                            max_notes=10)

    [result] = h.records.commit(claim.job.id, {note.id: NoteOutcome("derived", 1, canonical_en="the cat's shots",
                                                                     aliases=("machine alias",))})

    kept = h.item(note.id)
    assert (result.outcome, kept.revision) == ("nothing_to_derive", 1)
    assert (kept.canonical_text_en, kept.aliases, kept.canonical_derived, kept.aliases_derived) == (
        "cat shots", ("vaccines",), False, False)


@pytest.mark.parametrize("sql, message", [
    ("UPDATE maintenance_scopes SET processed_through = 0", "only advances"),
    ("DELETE FROM memory_events", "rows are kept"),
    ("UPDATE memory_events SET revision = 9", "written once"),
    ("UPDATE maintenance_jobs SET status = 'running'", "finished job is final"),
    ("DELETE FROM maintenance_results", "rows are kept"),
    ("INSERT INTO maintenance_jobs (id, kind, scope_key, after_event, through_event, binding_name, model_id, "
     "destination, status, owner_host, owner_pid, started_at) VALUES ('job_x', 'derive_note_text', 'general', 0, 1, "
     "'b', 'm', 'local', 'running', 'h', 1, 't')", "at its scope's watermark"),
])
async def test_the_database_refuses_changes_that_would_skip_or_rewrite_maintenance(store, sql, message):
    h = harness(store, "local")
    h.remember("primera nota")
    await h.m.run_pass()

    with pytest.raises(sqlite3.Error, match=message):
        store._conn.executescript(f"BEGIN; {sql}; COMMIT;")
    store._conn.execute("ROLLBACK")


# --- data policy ---------------------------------------------------------------------------------


async def test_a_hosted_binding_never_gets_notes_from_a_store_that_is_not_synthetic(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        h = harness(store, "hosted")
        h.remember("primera nota")

        with pytest.raises(MaintenanceRefused, match="sends to fixture.invalid; saved notes stay on this machine"):
            await h.m.run_pass()
        h.m.start()
        await asyncio.sleep(0.1)
        await h.m.shutdown()

        assert h.transport.requests == []
        assert h.m.status()["state"].startswith("not running: hosted sends to fixture.invalid")
        with pytest.raises(StoreError, match="never go to an external destination"):
            h.records.claim("general", binding_name="hosted", model_id="fixture-model", destination="fixture.invalid",
                            max_notes=10)


def test_the_maintenance_binding_must_be_configured_with_room_for_its_calls():
    binding = {"connection": {"base_url": "http://127.0.0.1:8080/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
               "model": {"model_id": "m", "context_limit_tokens": 1000, "context_limit_source": "fixture"},
               "execution": {"max_attempts_per_turn": 1, "max_output_tokens": 64, "attempt_deadline_s": 5}}
    base = {"binding": "b", "max_output_tokens": 64, "attempt_deadline_s": 5, "max_attempts_per_note": 1,
            "max_notes_per_job": 1, "poll_s": 1}
    parse_config({"bindings": {"b": binding}, "maintenance": {**base, "max_input_tokens": 936}})
    with pytest.raises(ConfigError, match="exceed b's context_limit_tokens 1000"):
        parse_config({"bindings": {"b": binding}, "maintenance": {**base, "max_input_tokens": 937}})
    with pytest.raises(ConfigError, match="not a configured binding"):
        parse_config({"bindings": {"b": binding}, "maintenance": {**base, "binding": "x", "max_input_tokens": 9}})
    unknown = {**binding, "model": {"model_id": "m"}}
    with pytest.raises(ConfigError, match="no known capacity"):
        parse_config({"bindings": {"b": unknown}, "maintenance": {**base, "max_input_tokens": 9}})


# --- priority ------------------------------------------------------------------------------------


async def test_an_answer_waits_only_for_the_current_call_and_maintenance_waits_for_the_answer(store):
    gate = Gate()
    h = harness(store, "local", handler=derive_server(gates={"primera": gate}))
    h.remember("primera nota")
    h.remember("segunda nota")
    conversation = store.create_conversation(memory_enabled=False, web_mode="off")

    maintaining = asyncio.create_task(h.m.run_pass())
    await gate.entered.wait()
    admitting = asyncio.create_task(h.controller.new_turn(conversation.id, "hola", "local"))
    await until(lambda: h.controller.pool.answers_waiting == 1)
    assert not admitting.done()  # waiting, not refused as busy

    gate.release.set()
    turn = await admitting
    await until(lambda: h.m.status()["state"] == "waiting for the local pool")
    assert h.notes_sent() == ["primera nota"]  # no new maintenance call while the answer holds the pool

    running = h.controller.start(turn)
    await running.task
    [report] = await maintaining

    assert report.job.status == "committed"
    order = ["answer" if b["messages"][0]["content"] != SYSTEM else note_of(b["messages"][-1]["content"])
             for b in h.transport.bodies]
    assert order == ["primera nota", "answer", "segunda nota"]


async def test_a_second_answer_is_still_refused_at_once(store):
    h = harness(store, "local")
    first = store.create_conversation(memory_enabled=False, web_mode="off")
    second = store.create_conversation(memory_enabled=False, web_mode="off")
    turn = await h.controller.new_turn(first.id, "hola", "local")

    with pytest.raises(Exception, match="local generation pool is busy"):
        await h.controller.new_turn(second.id, "hola", "local")
    h.controller.release(turn)


# --- the ceiling, failures, and the worker ------------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_invalid_replies_are_retried_within_the_ceiling_then_recorded(store, name):
    h = harness(store, name, handler=derive_server(reply=lambda note: "I cannot help with that."))
    note = h.remember("primera nota")

    [report] = await h.m.run_pass()

    [result] = report.results
    assert (result.outcome, result.detail) == ("invalid_output", "2 attempts; the last: no Language:, English:, "
                                                                 "Aliases: line")
    attempts = h.records.attempts_for(report.job.id, note.id)
    assert [(a["seq"], a["status"], a["invalid_reason"] is not None) for a in attempts] == [
        (1, "completed", True), (2, "completed", True)]
    assert len(h.transport.bodies) == 2
    assert h.records.watermark("general") == 1  # processed, not looped on
    assert await h.m.run_pass() == []
    assert len(h.transport.bodies) == 2


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_failed_call_fails_the_job_and_the_worker_waits_for_a_change_or_run_now(store, name):
    status = [500]
    h = harness(store, name, handler=derive_server(status=status))
    h.remember("primera nota")
    h.m.start()

    await until(lambda: h.records.last("failed") is not None)
    failed = h.records.last("failed")
    assert re.fullmatch(r"attempt 1 on mem_[0-9a-f]{8}: http_status \(HTTP 500\)", failed.error)
    assert "the provider's message is not stored" in json.dumps(
        [dict(r) for r in store._conn.execute("SELECT * FROM maintenance_attempts")])
    assert "secret" not in json.dumps([dict(r) for r in store._conn.execute("SELECT * FROM maintenance_attempts")])
    assert "secret" in h.m.status()["last_error"]  # shown while this process runs, never stored
    assert h.records.watermark("general") == 0
    await asyncio.sleep(0.15)  # several poll intervals
    assert len(h.transport.bodies) == 1  # not called again in a loop
    assert h.m.status()["scopes"][0]["waiting_for_change"] is True

    h.m.run_now()
    await until(lambda: h.records.last("committed") is not None)
    await h.m.shutdown()
    assert h.records.watermark("general") == 1
    assert len(h.transport.bodies) == 2


async def test_pause_survives_a_restart_and_run_now_still_runs_a_pass(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, "local")
        h.m.pause()
    with ConversationStore.open(path) as store:
        h = harness(store, "local")
        h.remember("primera nota")
        h.m.start()
        await asyncio.sleep(0.1)
        assert (h.m.status()["state"], h.transport.bodies) == ("paused", [])

        h.m.run_now()
        await until(lambda: h.records.last("committed") is not None)
        assert h.records.paused and h.m.status()["state"] == "paused"
        h.remember("segunda nota")
        await asyncio.sleep(0.1)
        assert len(h.transport.bodies) == 1  # still paused for the worker's own runs

        h.m.resume()
        await until(lambda: not h.records.backlog())
        await h.m.shutdown()
        assert len(h.transport.bodies) == 2


async def test_pausing_finishes_the_current_call_then_cancels_the_job(store):
    gate = Gate()
    h = harness(store, "local", handler=derive_server(gates={"primera": gate}))
    h.remember("primera nota")
    h.remember("segunda nota")
    h.m.start()
    await gate.entered.wait()

    h.m.pause()
    gate.release.set()
    await until(lambda: h.records.last("cancelled") is not None)

    assert h.records.last("cancelled").error == "paused"
    assert h.notes_sent() == ["primera nota"]
    assert h.records.watermark("general") == 0
    h.m.resume()
    await until(lambda: h.records.last("committed") is not None)
    await h.m.shutdown()
    assert h.notes_sent() == ["primera nota", "primera nota", "segunda nota"]


async def test_too_long_a_note_is_recorded_without_a_call(store):
    h = harness(store, "local", max_input_tokens=20)
    h.remember("una nota con demasiadas palabras para el límite de entrada que se configuró aquí")

    [report] = await h.m.run_pass()

    assert [r.outcome for r in report.results] == ["too_long"]
    assert "over max_input_tokens 20" in report.results[0].detail
    assert h.transport.bodies == []


async def test_scopes_are_coalesced_separately_and_jobs_are_cut_at_the_note_limit(store):
    h = harness(store, "local", max_notes_per_job=2)
    general = [h.remember(t) for t in ("una nota", "dos notas")]
    h.controller.edit(general[0].id, revision=1, kind="decision")  # a second event for the same note
    h.remember("tres notas")
    project = h.remember("nota del proyecto", project="casa")

    reports = await h.m.run_pass()

    assert [(r.job.scope_key, r.job.after_event, r.job.through_event, len(r.results)) for r in reports] == [
        ("general", 0, 3, 2), ("general", 3, 4, 1), ("project:casa", 0, 5, 1)]
    assert h.item(project.id).aliases_derived


# --- undo -------------------------------------------------------------------------------------------


async def test_undo_restores_the_earlier_payload_and_makes_no_event(store):
    h = harness(store, "local")
    note = h.remember("primera nota", language="es")
    await h.m.run_pass()
    memory = h.controller.memory
    events = store._conn.execute("SELECT COUNT(*) FROM memory_events").fetchone()[0]

    with pytest.raises(MemoryConflict):
        memory.undo(note.id, revision=1)
    restored = memory.undo(note.id, revision=2)

    revisions = memory.revisions(note.id)
    assert (restored.revision, restored.canonical_text_en, restored.aliases) == (3, None, ())
    assert revisions[2].payload == revisions[0].payload
    assert (revisions[2].source, revisions[2].restores) == ("undo", 1)
    assert store._conn.execute("SELECT COUNT(*) FROM memory_events").fetchone()[0] == events
    assert h.records.backlog() == []
    with pytest.raises(UndoRefused, match="was not written by maintenance"):
        memory.undo(note.id, revision=3)


async def test_user_edits_clear_or_keep_the_derived_marks(store):
    h = harness(store, "local")
    note = h.remember("primera nota")
    await h.m.run_pass()

    kept = h.controller.edit(note.id, revision=2, kind="decision")
    assert (kept.canonical_derived, kept.aliases_derived) == (True, True)
    owned = h.controller.edit(note.id, revision=3, aliases=["mi alias"])
    assert (owned.canonical_derived, owned.aliases_derived) == (True, False)
    moved = h.controller.edit(note.id, revision=4, text="otra nota")
    assert (moved.canonical_text_en, moved.canonical_derived, moved.aliases, moved.aliases_derived) == (
        None, False, (), False)


# --- the migration ------------------------------------------------------------------------------------


def test_the_migration_gives_each_active_note_an_event(tmp_path):
    from chat_harness.storage import migrations

    path = tmp_path / "v7.db"
    conn = sqlite3.connect(path, isolation_level=None)
    script = "".join(migrations.MIGRATIONS[:7])
    conn.executescript("BEGIN;" + script + """
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_migrations VALUES (1, 't'), (2, 't'), (3, 't'), (4, 't'), (5, 't'), (6, 't'), (7, 't');
        INSERT INTO memory_items (id, kind, original_text, provenance, status, revision, created_at, updated_at)
            VALUES ('mem_a', 'note', 'nota a', 'explicit_user_statement', 'active', 1, 't1', 't1'),
                   ('mem_b', 'note', 'nota b', 'explicit_user_statement', 'active', 1, 't2', 't2');
        INSERT INTO memory_revisions VALUES ('mem_b', 2, 'forget', NULL, 't3');
        UPDATE memory_items SET status = 'deleted', deleted_at = 't3', revision = 2, original_text = NULL
            WHERE id = 'mem_b';
        COMMIT;""")
    conn.close()

    with ConversationStore.open(path) as store:
        rows = store._conn.execute("SELECT seq, memory_id, revision, scope_key FROM memory_events").fetchall()
        assert [tuple(r) for r in rows] == [(1, "mem_a", 1, "general")]
        assert store._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == migrations.LATEST


# --- the API and the CLI --------------------------------------------------------------------------------


async def test_the_api_shows_the_backlog_switches_the_worker_and_undoes(store):
    h = harness(store, "local")
    app = create_app(h.controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as client:
        note = (await client.post("/api/memory", json={"text": "primera nota"})).json()
        status = (await client.get("/api/maintenance")).json()
        assert (status["pending_events"], status["state"], status["binding"]) == (1, "not running in this process",
                                                                                   "local")
        refused = await client.post("/api/maintenance/run")
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "maintenance_refused")
        assert (await client.post("/api/maintenance/pause")).json()["paused"] is True
        assert (await client.post("/api/maintenance/resume")).json()["paused"] is False

        await h.m.run_pass()
        view = (await client.get(f"/api/memory/{note['id']}")).json()
        assert (view["aliases_derived"], view["undoable"], view["revisions"][-1]["source"]) == (True, True,
                                                                                                "maintenance")
        stale = await client.post(f"/api/memory/{note['id']}/undo", json={"revision": 1})
        assert stale.status_code == 409
        undone = (await client.post(f"/api/memory/{note['id']}/undo", json={"revision": 2})).json()
        assert (undone["revision"], undone["aliases"], undone["undoable"]) == (3, [], False)
        again = await client.post(f"/api/memory/{note['id']}/undo", json={"revision": 3})
        assert again.json()["error"]["code"] == "undo_refused"
        status = (await client.get("/api/maintenance")).json()
        assert [r["outcome"] for r in status["last_results"]] == ["derived"]
    await h.controller.shutdown()


async def test_the_chat_lists_derived_marks_and_undoes(store):
    h = harness(store, "local")
    conversation = store.create_conversation()
    note = h.remember("primera nota")
    await h.m.run_pass()
    out: list[str] = []

    cli._memory_command(h.controller, conversation.id, "/memory", out.append)
    cli._memory_command(h.controller, conversation.id, f"/undo {note.id[:12]}", out.append)
    cli._memory_command(h.controller, conversation.id, f"/undo {note.id[:12]}", out.append)

    text = "".join(out)
    assert "English (machine translation): in English, primera nota" in text
    assert "Aliases (machine-made): primera alias; alias nota" in text
    assert "is now revision 3: revision 1 restored" in text
    assert "was not written by maintenance" in text


def test_maintain_shows_the_backlog_and_pauses_without_a_model_call(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text("""
[bindings.local.connection]
base_url = "http://127.0.0.1:9/v1"
connect_timeout_s = 1
read_timeout_s = 1
[bindings.local.model]
model_id = "fixture-model"
context_limit_tokens = 4096
context_limit_source = "fixture"
[bindings.local.execution]
max_attempts_per_turn = 1
max_output_tokens = 64
attempt_deadline_s = 5
[maintenance]
binding = "local"
max_input_tokens = 1024
max_output_tokens = 64
attempt_deadline_s = 5
max_attempts_per_note = 2
max_notes_per_job = 10
poll_s = 1
""")
    db = tmp_path / "chat.db"
    with ConversationStore.open(db) as store:
        Controller.from_config(load_config(config), store).remember("primera nota")

    assert cli.main(["maintain", "--config", str(config), "--db", str(db), "--pause"]) == 0
    assert cli.main(["maintain", "--config", str(config), "--db", str(db), "--status"]) == 0
    out = capsys.readouterr().out
    assert "[maintenance paused" in out
    assert "maintenance: paused · binding local (local)" in out
    assert "pending: 1 event" in out


# --- the derive call against a binding (fixture, or live with --binding) -------------------------------


@pytest.fixture
async def derive_binding(request):
    name = request.config.getoption("--binding")
    if name is None:
        binding = make_binding("fixture")
        yield binding, transport(derive_server()), False
        return
    binding = load_config(request.config.getoption("--harness-config")).binding(name)
    inner = httpx.AsyncHTTPTransport(retries=0)
    try:
        yield binding, CountingTransport(inner), True
    finally:
        await inner.aclose()


async def test_a_derive_pass_through_a_binding_records_every_dispatch(tmp_path, derive_binding):
    binding, t, live = derive_binding
    execution = binding.execution
    chosen = settings(binding.name, max_output_tokens=execution.max_output_tokens if live else 64,
                      attempt_deadline_s=execution.attempt_deadline_s if live else 5)
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        adapter = make_adapter(binding, transport=t) if live else adapter_for(binding, t)
        controller = Controller(store, {binding.name: binding}, make=lambda _: adapter, maintenance=chosen)
        spanish = controller.remember("certificado de salud del perro para el viaje")  # synthetic
        english = controller.remember("the spare key is under the blue flower pot", language="en")

        [report] = await controller.maintenance.run_pass()

        assert report.job.status == "committed", report.job.error
        outcomes = {r.memory_id: r.outcome for r in report.results}
        dispatched = sum(len(controller.maintenance.records.attempts_for(report.job.id, m)) for m in outcomes)
        assert dispatched == len(t.bodies) <= 2 * chosen.max_attempts_per_note
        for memory_id, outcome in outcomes.items():
            assert outcome in ("derived", "invalid_output", "nothing_to_derive")
            item = controller.memory.get(memory_id)
            if outcome == "derived":
                assert item.aliases_derived or item.canonical_derived
        assert controller.memory.get(english.id).canonical_text_en is None
        if not live:
            assert outcomes == {spanish.id: "derived", english.id: "derived"}


def test_parse_rejects_empty_language():
    with pytest.raises(InvalidReply, match="no Language: line"):
        parse("Language: \nEnglish: hi\nAliases: h")


async def test_cumulative_attempt_cap_halt_and_mlx_build_discovery(store):
    from dataclasses import replace as dc_replace
    from chat_harness.domain import AttemptError, AttemptResult, AttemptStatus, ErrorKind, ModelIdentity
    from chat_harness.maintenance import _Stop

    # Cumulative max_attempts_per_note spans across jobs when an earlier job failed mid-flight.
    h = harness(store, "local", handler=derive_server(reply=lambda _: "bad"), max_attempts_per_note=3)
    note = h.remember("primera nota")
    claim = h.m.records.claim("general", binding_name="local", model_id="fixture-model",
                              destination="local", max_notes=10)
    assert claim is not None
    for seq in (1, 2):
        aid = f"prior_note_{seq}"
        h.m.records.dispatch(claim.job.id, note, seq=seq, attempt_id=aid,
                             admitted=TokenCount(10, "t", Exactness.EXACT), identity=None)
        h.m.records.finish_attempt(
            aid,
            AttemptResult(attempt_id=aid, status=AttemptStatus.FAILED, text="", interrupted=False,
                          finish_reason=None, usage=None, error=AttemptError(ErrorKind.TIMEOUT, "timeout"),
                          client_closed=False, remote_stopped=False, diagnostics=None),
        )
    h.m.records.finish(claim.job.id, "failed", "stopped")

    [report] = await h.m.run_pass()
    assert len(h.transport.bodies) == 1  # only 3 - 2 = 1 attempt remaining across jobs
    assert report.results[0].outcome == "invalid_output" and "2 prior" in report.results[0].detail

    # run_pass checks self._halt before dispatching any job.
    h.remember("segunda nota")
    h.m._halt = True
    assert await h.m.run_pass() == []

    # _same_model updates initial build=None on first MLX/local-folder discovery, then aborts on switch.
    base_id = ModelIdentity(model_path="/m/qwen.gguf", request_model="qwen", capacity=4096,
                            read_at="t", file_size=1, file_mtime="t", build=None, template_sha256="t")
    h.m._job_model = base_id
    current_id = dc_replace(base_id, build="mlx-0.25.1")
    h.m._identity = lambda: current_id
    async def noop_props(): return None
    h.m._props = noop_props
    await h.m._same_model()
    assert h.m._job_model == current_id
    other_id = dc_replace(current_id, model_path="/m/other.gguf")
    h.m._identity = lambda: other_id
    with pytest.raises(_Stop):
        await h.m._same_model()
