"""Candidate extraction (T10b): cue rules, the reply, the queue, candidates, and their review.

The exit condition, through a hosted and a llama-server fixture binding:
nothing becomes memory without acceptance (an accepted candidate is the
user's statement, with a remember revision and an event); only user messages
are read, and never one stored while memory was off; switching memory off
during a job stores nothing and erases pending candidates; rejected text is
suppressed until erased; a forgotten note's source message is never read
again; exact duplicates and candidates with numbers not in the message are
not stored; and T10a's queue guarantees hold for extraction jobs.

Messages and replies are synthetic. The extraction call also runs live with
`pytest --binding=<name>` (opt-in), on a synthetic store.
"""

from __future__ import annotations

import asyncio
import json
import socket
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from chat_harness import cli, extraction
from chat_harness.api import create_app
from chat_harness.config import ExtractionSettings, MaintenanceSettings, load_config, parse_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError, Exactness, FinishReason, TokenCount
from chat_harness.extraction import InvalidReply, Proposal, cue, grounded, normalize, parse
from chat_harness.maintenance import SYSTEM as DERIVE_SYSTEM
from chat_harness.maintenance import MaintenanceRefused
from chat_harness.memory import MemoryOff
from chat_harness.providers import make_adapter
from chat_harness.storage.extraction import KIND as EXTRACT
from chat_harness.storage.extraction import CandidateRefused, MessageOutcome
from chat_harness.storage.maintenance import KIND as DERIVE
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from support import (
    CountingTransport,
    _pieces,
    adapter_for,
    chunk,
    fake_llama_server,
    finished_pid,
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
LIMIT = 3


def settings(binding: str, *, extract: bool = True, **overrides) -> MaintenanceSettings:
    # Fixture policy values, not measurements.
    values = dict(binding=binding, max_input_tokens=1024, max_output_tokens=64, attempt_deadline_s=5,
                  max_attempts_per_note=2, max_notes_per_job=10, poll_s=0.02,
                  extraction=ExtractionSettings(max_candidates_per_message=LIMIT) if extract else None)
    return MaintenanceSettings(**{**values, **overrides})


def is_extraction(body: dict) -> bool:
    return body["messages"][0]["content"].startswith("You read one message")


def message_of(user: str) -> str:
    return user.split("\n", 1)[1]


def echo(message: str) -> str:
    """The fixture extractor: the whole message as one preference."""
    return f"Note: {message}\nKind: preference"


class Gate:
    """Holds a call's reply until released, and says when the call arrived."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()


def extract_server(*, reply=echo, gates: dict[str, Gate] | None = None):
    """A synthetic server: llama-server's native endpoints, extraction calls answered with `reply(message)`,
    derive calls (T10a) with tagged lines, and answers with a fixed text. A gate whose key is in the user
    message holds that reply."""
    native = fake_llama_server()

    async def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/chat/completions"):
            return await native(request)
        body = json.loads(request.content)
        user = body["messages"][-1]["content"]
        if is_extraction(body):
            text = reply(message_of(user))
        elif body["messages"][0]["content"] == DERIVE_SYSTEM:
            text = "Language: en\nEnglish: fixture\nAliases: fixture alias"
        else:
            text = "fixture answer zephyrine"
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


def by_message(replies: dict[str, str], default: str = "None"):
    """A reply chosen by a key the message contains."""
    return lambda message: next((r for key, r in replies.items() if key in message), default)


@dataclass
class Harness:
    controller: Controller
    transport: CountingTransport
    binding: str

    @property
    def m(self):
        return self.controller.maintenance

    @property
    def x(self):
        return self.controller.maintenance.extracts

    def extraction_bodies(self) -> list[dict]:
        return [b for b in self.transport.bodies if is_extraction(b)]

    def messages_sent(self) -> list[str]:
        return [message_of(b["messages"][-1]["content"]) for b in self.extraction_bodies()]

    async def say(self, conversation_id: str, text: str, *, answer: bool = False):
        """Store a user message through a new turn (and answer it when asked)."""
        turn = await self.controller.new_turn(conversation_id, text, self.binding)
        if answer:
            await self.controller.start(turn).task
        else:
            self.controller.release(turn)
        return self.controller.store.get_turn(turn.turn_id)

    def message_id(self, text: str) -> str:
        return self.controller.store._conn.execute(
            "SELECT id FROM messages WHERE role = 'user' AND content = ?", (text,)).fetchone()["id"]


def harness(store: ConversationStore, name: str, handler=None, **overrides) -> Harness:
    t = transport(handler or extract_server())
    bindings = {"local": make_binding("local", **LOCAL), "hosted": make_binding("hosted")}
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, t), maintenance=settings(name, **overrides))
    return Harness(controller, t, name)


@pytest.fixture
def store(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as s:
        yield s


# --- cue rules ------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, category", [
    ("Remember that the spare key is under the mat", "remember"),
    ("No olvides que el lunes salgo temprano", "remember"),
    ("Acuérdate de mi cumpleaños", "remember"),
    ("From now on, answer in Spanish", "preference"),
    ("I don't like long answers", "preference"),
    ("I DON’T LIKE emoji", "preference"),
    ("Prefiero respuestas cortas", "preference"),
    ("Siempre uso comillas simples", "preference"),
    ("My editor is Helix", "self_fact"),
    ("My dog's name is Toby", "self_fact"),
    ("Mi editor favorito es Helix", "self_fact"),
    ("I live in Ponce", "self_fact"),
    ("Vivo en Ponce", "self_fact"),
    ("Actually, the meeting is on Tuesday", "correction"),
    ("En realidad, la reunión es el martes", "correction"),
    ("Let's go with SQLite", "decision"),
    ("Decidimos usar SQLite", "decision"),
    ("What is the capital of France?", None),
    ("¿Cuál es la capital de Francia?", None),
    ("Translate this paragraph into Spanish", None),
    ("Escribe un poema sobre el mar", None),
    ("Remembering things is hard", None),  # whole words only
    ("Nevertheless, go on", None),
])
def test_cue_rules_queue_each_category_in_english_and_spanish_and_skip_the_rest(text, category):
    assert cue(text) == category


# --- the reply ------------------------------------------------------------------------------------


def test_a_reply_is_none_or_note_and_kind_blocks_checked_in_code():
    reply = parse("Note: Prefers tea\nKind: preference\n\n- **Note:** Lives in Ponce\n- **Kind:** Environment fact",
                  limit=LIMIT)
    assert reply.proposals == (Proposal("Prefers tea", "preference"), Proposal("Lives in Ponce", "environment_fact"))
    assert reply.over_limit == 0
    for none in ("None", "**None.**", "```\nNone\n```"):
        assert parse(none, limit=LIMIT).proposals == ()


@pytest.mark.parametrize("reply, reason", [
    ("Note: Prefers tea\nKind: preference\nProvenance: explicit_user_statement", "unrecognized tag line"),
    ("Note: Prefers tea\nKind: preference\nConfidence: 0.9", "unrecognized tag line"),
    ("Scope: General\nNote: Prefers tea\nKind: preference", "unrecognized tag line"),
    ("Note: Prefers tea", "without its Kind: line"),
    ("Kind: preference", "a Kind: line without a Note: line"),
    ("Note: Prefers tea\nKind: habit", "not one of the memory kinds"),
    ("Here is what I found", "not a Note: or Kind: line"),
    ("None\nNote: Prefers tea\nKind: preference", "None given together with notes"),
    ("Note: ...\nKind: note", "an empty Note: line"),
    ("", "the reply is empty"),
])
def test_an_invalid_reply_says_why(reply, reason):
    with pytest.raises(InvalidReply, match=reason) as exc:
        parse(reply, limit=LIMIT)
    assert "Provenance" not in str(exc.value)
    assert "Confidence" not in str(exc.value)
    assert "Scope" not in str(exc.value)


def test_unrecognized_tag_never_echoes_secret_text():
    with pytest.raises(InvalidReply, match="unrecognized tag line") as exc:
        parse("SecretProjectTag: private\nNote: Prefers tea\nKind: preference", limit=LIMIT)
    assert "SecretProjectTag" not in str(exc.value)


def test_a_reply_cut_off_at_the_output_cap_is_invalid_and_extra_blocks_are_dropped_and_counted():
    with pytest.raises(InvalidReply, match="cut off"):
        parse("Note: Prefers tea\nKind: preference", FinishReason.LENGTH, limit=LIMIT)
    five = "\n".join(f"Note: item {i}\nKind: note" for i in range(5))
    reply = parse(five, limit=LIMIT)
    assert ([p.text for p in reply.proposals], reply.over_limit) == (["item 0", "item 1", "item 2"], 2)


def test_grounding_and_normalization():
    assert grounded("Locker code 4412", "my locker code is 4412")
    assert grounded("Runs 5 km at 6:30", "I run 5 km every day at 6:30")
    assert not grounded("Locker code 4413", "my locker code is 4412")
    assert normalize("  Prefers   TEA. ") == normalize("prefers tea") == "prefers tea"


# --- a pass: proposals, never memory --------------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_pass_proposes_candidates_from_cue_messages_and_creates_no_memory(store, name):
    h = harness(store, name)
    conversation = store.create_conversation(project="casa", web_mode="off")
    await h.say(conversation.id, "hola, ¿qué tal?", answer=True)  # no cue: not queued; its answer is stored
    await h.say(conversation.id, "I prefer green tea in the morning")
    await h.say(conversation.id, "Recuerda que mi perro se llama Toby")

    [report] = await h.m.run_pass()

    assert (report.job.kind, report.job.status, report.job.scope_key) == (EXTRACT, "committed", "project:casa")
    assert [r.outcome for r in report.results] == ["proposed", "proposed"]
    pending = h.x.candidates()
    assert [(c.text, c.kind, c.project, c.status) for c in pending] == [
        ("I prefer green tea in the morning", "preference", "casa", "pending"),
        ("Recuerda que mi perro se llama Toby", "preference", "casa", "pending")]
    assert all(c.model_id == "fixture-model" and c.source_text == c.text for c in pending)
    assert h.controller.memory.items(include_forgotten=True) == []
    # Only the user's own message goes out: no history, no answer, no memory.
    for body in h.extraction_bodies():
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        assert "zephyrine" not in json.dumps(body)
    assert h.messages_sent() == ["I prefer green tea in the morning", "Recuerda que mi perro se llama Toby"]
    queued = store._conn.execute("SELECT reason, cue FROM extraction_queue ORDER BY seq").fetchall()
    assert [tuple(r) for r in queued] == [("cue", "preference"), ("cue", "remember")]
    [attempt] = h.x.attempts_for(report.job.id, pending[0].message_id)
    assert attempt["status"] == "completed" and attempt["admitted_input_exactness"] in ("exact", "estimate")
    assert (attempt["admitted_input_method"] == "llama_server_tokenize") == (name == "local")
    for table in ("extraction_jobs", "extraction_attempts", "extraction_results"):
        rows = json.dumps([list(r) for r in store._conn.execute(f"SELECT * FROM {table}")])
        assert "green tea" not in rows and "Toby" not in rows


async def test_without_the_extraction_section_nothing_is_queued_and_suggest_is_refused(store):
    h = harness(store, "local", extract=False)
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer green tea")

    assert store._conn.execute("SELECT COUNT(*) FROM extraction_queue").fetchone()[0] == 0
    with pytest.raises(MaintenanceRefused, match=r"no \[maintenance.extraction\] section"):
        h.controller.suggest(conversation.id)


async def test_suggest_notes_queues_the_rest_of_a_conversation_once(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    for text in ("my locker code is 4412", "the weather is nice today", "who wrote Hamlet?"):
        await h.say(conversation.id, text)

    assert h.controller.suggest(conversation.id) == 2  # the cue message is already queued
    assert h.controller.suggest(conversation.id) == 0
    reasons = [tuple(r) for r in store._conn.execute("SELECT reason, cue FROM extraction_queue ORDER BY seq")]
    assert reasons == [("cue", "self_fact"), ("request", None), ("request", None)]


# --- accept, reject, erase ------------------------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_accepting_saves_the_users_statement_through_the_remember_path(store, name):
    h = harness(store, name)
    conversation = store.create_conversation(project="casa", web_mode="off")
    await h.say(conversation.id, "I prefer green tea in the morning")
    await h.say(conversation.id, "Vivo en Ponce")
    await h.m.run_pass()
    first, second = h.x.candidates()

    candidate, item = h.controller.accept(first.id)
    edited, other = h.controller.accept(second.id, text="Lives in Ponce", kind="environment_fact", project=None)

    assert (item.provenance, item.original_text, item.project, item.kind, item.source_conversation_id) == (
        "explicit_user_statement", "I prefer green tea in the morning", "casa", "preference", conversation.id)
    assert (other.original_text, other.project, other.kind) == ("Lives in Ponce", None, "environment_fact")
    assert [r.reason for r in h.controller.memory.revisions(item.id)] == ["remember"]
    assert (candidate.status, candidate.text, candidate.memory_id) == ("accepted", None, item.id)
    assert (edited.status, edited.memory_id) == ("accepted", other.id)
    events = [tuple(r) for r in store._conn.execute("SELECT memory_id, scope_key FROM memory_events ORDER BY seq")]
    assert events == [(item.id, "project:casa"), (other.id, "general")]  # T10a derives them next
    with pytest.raises(CandidateRefused, match="is accepted; only a pending candidate can be accepted"):
        h.controller.accept(first.id)
    with pytest.raises(CandidateRefused, match="only a pending candidate can be rejected"):
        h.controller.reject(first.id)
    assert h.x.candidates() == []


async def test_a_rejected_candidate_is_suppressed_until_erased(tmp_path):
    path = tmp_path / "chat.db"
    reply = by_message({"oolong": "Note: Prefers oolong qzx tea\nKind: preference"})
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, "local", handler=extract_server(reply=reply))
        conversation = store.create_conversation(web_mode="off")
        await h.say(conversation.id, "I prefer oolong")
        await h.m.run_pass()
        [candidate] = h.x.candidates()
        h.controller.reject(candidate.id)

        await h.say(conversation.id, "From now on, oolong please")
        [report] = await h.m.run_pass()
        [result] = report.results
        assert (result.outcome, result.stored, result.suppressed) == ("proposed", 0, 1)

        erased, lines = h.controller.erase(candidate.id)
        assert (erased.status, erased.text) == ("erased", None)
        assert "the same text may be suggested again" in lines[0]
        assert occurrences(path, b"qzx") == 0

        await h.say(conversation.id, "I like oolong, always")
        [report] = await h.m.run_pass()
        assert [(r.stored, r.suppressed) for r in report.results] == [(1, 0)]
        with pytest.raises(CandidateRefused, match="only a rejected candidate's text is erased"):
            h.controller.erase(h.x.candidates()[0].id)


async def test_duplicates_ungrounded_numbers_and_extra_blocks_are_not_stored(store):
    replies = {
        "tea": "Note: Prefers oolong tea.\nKind: preference",
        "locker": "Note: Locker code 4413\nKind: environment_fact\nNote: Has a locker\nKind: environment_fact",
        "many": "\n".join(f"Note: many item {c}\nKind: note" for c in "abcde"),
    }
    h = harness(store, "local", handler=extract_server(reply=by_message(replies)))
    conversation = store.create_conversation(project="casa", web_mode="off")
    h.controller.remember("prefers OOLONG tea")  # a General note: a duplicate for every project
    await h.say(conversation.id, "I prefer tea")
    await h.say(conversation.id, "my locker code is 4412")
    await h.say(conversation.id, "remember these, many of them")
    await h.say(conversation.id, "remember the locker again")  # the same reply: its pending twin is a duplicate

    reports = await h.m.run_pass()

    results = [r for report in reports if report.job.kind == EXTRACT for r in report.results]
    counts = [(r.stored, r.duplicate, r.ungrounded, r.over_limit) for r in results]
    assert counts == [(0, 1, 0, 0), (1, 0, 1, 0), (3, 0, 0, 2), (0, 1, 1, 0)]
    assert sorted(c.text for c in h.x.candidates()) == ["Has a locker", "many item a", "many item b", "many item c"]


# --- memory off ---------------------------------------------------------------------------------


async def test_a_message_stored_while_memory_was_off_is_never_read(store):
    h = harness(store, "local")
    conversation = store.create_conversation(memory_enabled=False, web_mode="off")
    await h.say(conversation.id, "I prefer green tea")
    await h.controller.set_memory_enabled(conversation.id, True)

    assert store._conn.execute("SELECT COUNT(*) FROM extraction_queue").fetchone()[0] == 0
    assert h.controller.suggest(conversation.id) == 0
    message_id = h.message_id("I prefer green tea")
    with pytest.raises(sqlite3.IntegrityError, match="stored with memory on"):
        store._conn.execute("INSERT INTO extraction_queue (message_id, conversation_id, scope_key, reason, queued_at) "
                            "VALUES (?, ?, 'general', 'request', 't')", (message_id, conversation.id))
    off = store.create_conversation(memory_enabled=False, web_mode="off")
    with pytest.raises(MemoryOff):
        h.controller.suggest(off.id)
    assert await h.m.run_pass() == []
    assert h.extraction_bodies() == []


async def test_the_database_refuses_a_dispatch_once_memory_is_off(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer green tea")
    claim = h.x.claim("general", binding_name="local", model_id="fixture-model", destination="local", max_messages=5)
    store.set_memory_enabled(conversation.id, False)

    with pytest.raises(StoreError, match="memory is now off for its conversation"):
        h.x.dispatch(claim.job.id, claim.messages[0].message_id, seq=1, attempt_id="matt_x",
                     admitted=TokenCount(10, Exactness.ESTIMATE, "fixture"))


async def test_a_message_whose_memory_went_off_before_the_job_is_not_even_counted(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await h.controller.set_memory_enabled(conversation.id, False)
    before = len(h.transport.requests)

    [report] = await h.m.run_pass()

    [result] = report.results
    assert (result.outcome, result.detail) == ("memory_off", "memory was off for its conversation when the job read it")
    assert h.transport.requests[before:] == []  # not sent to llama-server's /tokenize either


@pytest.mark.parametrize("name", BINDINGS)
async def test_switching_memory_off_during_a_job_stores_nothing_and_erases_pending_candidates(tmp_path, name):
    path = tmp_path / "chat.db"
    gate = Gate()
    reply = by_message({"oolong": "Note: Prefers oolong vbq tea\nKind: preference",
                        "wasabi": "Note: Gate code wasabi qpf\nKind: environment_fact",
                        "Ponce": "Note: I live in Ponce\nKind: environment_fact"})
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, name, handler=extract_server(reply=reply, gates={"wasabi": gate}))
        conversation = store.create_conversation(web_mode="off")
        other = store.create_conversation(web_mode="off")
        await h.say(conversation.id, "I prefer oolong")
        await h.m.run_pass()
        await h.say(conversation.id, "remember the wasabi gate")
        await h.say(other.id, "I live in Ponce")

        job = asyncio.create_task(h.m.run_pass())
        await gate.entered.wait()
        _, lines = await h.controller.set_memory_enabled(conversation.id, False)
        [report] = await job

        assert "its extraction call was cancelled; the job gets nothing from this conversation" in lines
        assert report.job.status == "committed"
        assert [(r.outcome, r.stored) for r in report.results] == [("memory_off", 0), ("proposed", 1)]
        [cancelled] = h.x.attempts_for(report.job.id, h.message_id("remember the wasabi gate"))
        assert cancelled["status"] == "cancelled"
        statuses = [(c.conversation_id, c.status, c.text) for c in h.x.candidates(status=None)]
        assert statuses == [(conversation.id, "withdrawn", None), (other.id, "pending", "I live in Ponce")]
        with pytest.raises(CandidateRefused, match="is withdrawn"):
            h.controller.accept(h.x.candidates(status="withdrawn")[0].id)
    for word in (b"vbq", b"qpf"):
        assert occurrences(path, word) == 0


# --- forget -----------------------------------------------------------------------------------------


async def test_a_forgotten_notes_source_message_is_never_read_again(tmp_path):
    path = tmp_path / "chat.db"
    reply = by_message({"locker": "Note: Locker code 4412 at the kmw gym\nKind: environment_fact"})
    with ConversationStore.open(path, synthetic=True) as store:
        h = harness(store, "local", handler=extract_server(reply=reply))
        conversation = store.create_conversation(web_mode="off")
        await h.say(conversation.id, "my locker code is 4412 at the gym")
        await h.m.run_pass()
        [candidate] = h.x.candidates()
        _, item = h.controller.accept(candidate.id)
        await h.controller.forget(item.id)
        sent = len(h.extraction_bodies())

        assert h.controller.suggest(conversation.id) == 0
        await h.m.run_pass()

        assert len(h.extraction_bodies()) == sent == 1
        kept = h.x.get(candidate.id)
        assert (kept.status, kept.text, kept.memory_id, kept.message_id) == (
            "accepted", None, item.id, h.message_id("my locker code is 4412 at the gym"))
    assert occurrences(path, b"kmw") == 0


# --- T10a's queue guarantees, for extraction ---------------------------------------------------------


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_paused_job_commits_nothing_and_the_next_job_reads_the_same_messages(store, name):
    gate = Gate()
    h = harness(store, name, handler=extract_server(gates={"oolong": gate}))
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await h.say(conversation.id, "I live in Ponce")

    job = asyncio.create_task(h.m.run_pass())
    await gate.entered.wait()
    h.m.pause()
    gate.release.set()
    [cancelled] = await job

    assert (cancelled.job.status, cancelled.job.error) == ("cancelled", "paused")
    assert h.x.watermark("general") == 0 and h.x.candidates() == []
    h.m.resume()
    [report] = await h.m.run_pass()
    assert (report.job.after_event, report.job.through_event, report.job.status) == (0, 2, "committed")
    assert h.messages_sent() == ["I prefer oolong", "I prefer oolong", "I live in Ponce"]


async def test_a_job_whose_process_died_is_reaped_and_its_messages_run_again(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    store._conn.execute(
        "INSERT INTO extraction_jobs (id, kind, scope_key, after_event, through_event, binding_name, model_id, "
        "destination, status, owner_host, owner_pid, started_at) VALUES ('job_dead', 'extract_candidates', "
        "'general', 0, 1, 'local', 'fixture-model', 'local', 'running', ?, ?, 't')",
        (socket.gethostname(), finished_pid()))

    [report] = await h.m.run_pass()

    dead = h.x.job("job_dead")
    assert (dead.status, dead.error) == ("cancelled", "interrupted: its process ended")
    assert (report.job.after_event, report.job.through_event, report.job.status) == (0, 1, "committed")


@pytest.mark.parametrize("name", BINDINGS)
async def test_a_message_queued_during_a_job_stays_pending_and_a_second_commit_changes_nothing(store, name):
    gate = Gate()
    h = harness(store, name, handler=extract_server(gates={"oolong": gate}))
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")

    job = asyncio.create_task(h.m.run_job("general", kind=EXTRACT))
    await gate.entered.wait()
    store.admit_turn(conversation.id, "I live in Ponce", h.controller.binding(name), extraction_cue="self_fact")
    gate.release.set()
    report = await job

    assert (report.job.through_event, [r.outcome for r in report.results]) == (1, ["proposed"])
    assert [b.pending_events for b in h.x.backlog()] == [1]
    again = h.x.commit(report.job.id, {})
    assert again == list(report.results)
    assert len(h.x.candidates()) == 1
    claim = h.x.claim("general", binding_name=name, model_id="fixture-model",
                      destination="local" if name == "local" else "fixture.invalid", max_messages=5)
    with pytest.raises(StoreError, match="outcomes for other messages"):
        h.x.commit(claim.job.id, {"msg_other": MessageOutcome("nothing_found")})


async def test_a_hosted_extractor_never_reads_a_store_that_is_not_synthetic(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        h = harness(store, "hosted")
        conversation = store.create_conversation(web_mode="off")
        await h.say(conversation.id, "I prefer oolong")

        with pytest.raises(MaintenanceRefused, match="sends to fixture.invalid"):
            await h.m.run_job("general", kind=EXTRACT)
        with pytest.raises(MaintenanceRefused):
            await h.m.run_pass()
        with pytest.raises(StoreError, match="messages from a store that is not synthetic never go"):
            h.x.claim("general", binding_name="hosted", model_id="fixture-model", destination="fixture.invalid",
                      max_messages=5)
        assert h.extraction_bodies() == []
        assert h.m.status()["extraction"]["problem"].startswith("hosted sends to fixture.invalid")


@pytest.mark.parametrize("name", BINDINGS)
async def test_invalid_replies_are_retried_within_the_ceiling_then_recorded(store, name):
    h = harness(store, name, handler=extract_server(reply=lambda m: "Sure! I'd be happy to help."))
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")

    [report] = await h.m.run_pass()

    [result] = report.results
    assert (result.outcome, result.detail) == ("invalid_output", "2 attempts; the last: a line that is not a Note: "
                                                                 "or Kind: line")
    attempts = h.x.attempts_for(report.job.id, h.message_id("I prefer oolong"))
    assert [(a["seq"], a["status"], a["invalid_reason"] is not None) for a in attempts] == [
        (1, "completed", True), (2, "completed", True)]
    assert h.x.watermark("general") == 1


async def test_too_long_a_message_is_recorded_without_a_call(store):
    h = harness(store, "local", max_input_tokens=60)
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer " + "oolong " * 80)

    [report] = await h.m.run_pass()

    assert [r.outcome for r in report.results] == ["too_long"]
    assert h.extraction_bodies() == []


async def test_an_answer_waits_only_for_the_current_extraction_call(store):
    gate = Gate()
    h = harness(store, "local", handler=extract_server(gates={"oolong": gate}))
    conversation = store.create_conversation(web_mode="off")
    quiet = store.create_conversation(memory_enabled=False, web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await h.say(conversation.id, "I live in Ponce")

    maintaining = asyncio.create_task(h.m.run_pass())
    await gate.entered.wait()
    admitting = asyncio.create_task(h.controller.new_turn(quiet.id, "hola", "local"))
    await until(lambda: h.controller.pool.answers_waiting == 1)
    gate.release.set()
    turn = await admitting
    await until(lambda: h.m.status()["state"] == "waiting for the local pool")
    await h.controller.start(turn).task
    [report] = await maintaining

    order = ["answer" if not is_extraction(b) else message_of(b["messages"][-1]["content"]) for b in h.transport.bodies]
    assert order == ["I prefer oolong", "answer", "I live in Ponce"]
    assert report.job.status == "committed"


async def test_the_worker_takes_the_oldest_pending_entry_of_either_kind(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await asyncio.sleep(0.005)  # entries are stamped to the millisecond; a tie has no order to test
    h.controller.remember("una nota")

    reports = await h.m.run_pass()

    assert [r.job.kind for r in reports] == [EXTRACT, DERIVE]
    status = h.m.status()
    assert (status["pending_events"], status["extraction"]["pending_messages"]) == (0, 0)
    assert status["extraction"]["pending_candidates"] == 1


@pytest.mark.parametrize("sql, message", [
    ("INSERT INTO candidates (id, scope_key, conversation_id, message_id, job_id, binding_name, model_id, kind, "
     "text, norm, status, created_at) SELECT 'cnd_x', scope_key, conversation_id, message_id, job_id, binding_name, "
     "model_id, kind, 'x', 'x', 'pending', 't' FROM candidates LIMIT 1", "when its running job commits"),
    ("UPDATE candidates SET status = 'pending', decided_at = NULL WHERE status = 'rejected'", "decided once"),
    ("UPDATE candidates SET text = 'other', norm = 'other' WHERE status = 'rejected'", "decided once"),
    ("UPDATE candidates SET kind = 'note' WHERE status = 'pending'", "decided once"),
    ("DELETE FROM candidates", "candidates rows are kept"),
    ("UPDATE extraction_queue SET reason = 'request', cue = NULL", "written once"),
    ("DELETE FROM extraction_queue", "rows are kept"),
    ("UPDATE message_memory SET memory_on = 1 - memory_on", "written once"),
    ("UPDATE extraction_scopes SET processed_through = 0", "only advances"),
    ("UPDATE extraction_results SET stored = 9", "written once"),
])
async def test_the_database_refuses_changes_that_would_skip_or_rewrite_extraction(store, sql, message):
    h = harness(store, "local", handler=extract_server(reply=lambda m: f"Note: {m}\nKind: note\nNote: also {m}\n"
                                                                       "Kind: note"))
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await h.m.run_pass()
    h.controller.reject(h.x.candidates()[0].id)

    with pytest.raises(sqlite3.IntegrityError, match=message):
        store._conn.execute(sql)


def test_the_extraction_section_is_a_policy_value():
    binding = {"connection": {"base_url": "http://127.0.0.1:8080/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
               "model": {"model_id": "m", "context_limit_tokens": 4096, "context_limit_source": "fixture"},
               "execution": {"max_attempts_per_turn": 1, "max_output_tokens": 64, "attempt_deadline_s": 5}}
    base = {"binding": "b", "max_input_tokens": 1024, "max_output_tokens": 64, "attempt_deadline_s": 5,
            "max_attempts_per_note": 1, "max_notes_per_job": 1, "poll_s": 1}
    config = parse_config({"bindings": {"b": binding},
                           "maintenance": {**base, "extraction": {"max_candidates_per_message": 3}}})
    assert config.maintenance.extraction.max_candidates_per_message == 3
    assert parse_config({"bindings": {"b": binding}, "maintenance": base}).maintenance.extraction is None
    for wrong in ({"max_candidates_per_message": 0}, {}, {"max_candidates_per_message": 3, "cues": False}):
        with pytest.raises(ConfigError):
            parse_config({"bindings": {"b": binding}, "maintenance": {**base, "extraction": wrong}})


def test_the_example_config_has_the_extraction_section():
    config = load_config(Path(__file__).parent.parent / "config.example.toml")
    assert config.maintenance.extraction.max_candidates_per_message >= 1


# --- the API and the CLI --------------------------------------------------------------------------------


async def test_the_api_lists_accepts_rejects_erases_and_suggests(store):
    reply = by_message({"oolong": "Note: Prefers oolong\nKind: preference\nNote: Drinks tea\nKind: preference"})
    h = harness(store, "local", handler=extract_server(reply=reply))
    conversation = store.create_conversation(project="casa", web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    await h.say(conversation.id, "the weather is nice")
    await h.m.run_pass()
    app = create_app(h.controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as client:
        listed = (await client.get("/api/candidates", params={"conversation_id": conversation.id})).json()["candidates"]
        assert [(c["text"], c["scope"], c["label"], c["source_text"]) for c in listed] == [
            ("Prefers oolong", "project casa", "suggested by fixture-model from your message", "I prefer oolong"),
            ("Drinks tea", "project casa", "suggested by fixture-model from your message", "I prefer oolong")]
        assert (await client.get("/api/candidates", params={"general": True})).json()["candidates"] == []

        accepted = (await client.post(f"/api/candidates/{listed[0]['id']}/accept",
                                      json={"text": "Prefers oolong tea", "project": None})).json()
        assert (accepted["memory"]["original_text"], accepted["memory"]["scope"], accepted["memory"]["provenance"]) == (
            "Prefers oolong tea", "General", "explicit_user_statement")
        assert accepted["candidate"]["status"] == "accepted"
        again = await client.post(f"/api/candidates/{listed[0]['id']}/accept", json={})
        assert (again.status_code, again.json()["error"]["code"]) == (409, "candidate_refused")
        unknown = await client.post("/api/candidates/cnd_nope/reject")
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "unknown_candidate")

        rejected = (await client.post(f"/api/candidates/{listed[1]['id']}/reject")).json()["candidate"]
        assert (rejected["status"], rejected["text"]) == ("rejected", "Drinks tea")
        assert len((await client.get("/api/candidates", params={"status": "rejected"})).json()["candidates"]) == 1
        erased = (await client.post(f"/api/candidates/{listed[1]['id']}/erase")).json()
        assert (erased["candidate"]["status"], erased["candidate"]["text"]) == ("erased", None)
        assert len((await client.get("/api/candidates", params={"status": "all"})).json()["candidates"]) == 2

        suggested = await client.post(f"/api/conversations/{conversation.id}/suggest")
        assert (suggested.status_code, suggested.json()["queued"]) == (202, 1)
        status = (await client.get("/api/maintenance")).json()["extraction"]
        assert (status["configured"], status["pending_messages"], status["pending_candidates"]) == (True, 1, 0)

        await h.m.run_pass()  # "the weather is nice": the fixture reply is None
        await h.say(conversation.id, "I prefer oolong, always")
        await h.m.run_pass()
        again = (await client.get("/api/candidates")).json()["candidates"]
        # The note is the edited text, so "Prefers oolong" is no duplicate; "Drinks tea" was erased.
        assert [c["text"] for c in again] == ["Prefers oolong", "Drinks tea"]
        off = (await client.patch(f"/api/conversations/{conversation.id}", json={"memory_enabled": False})).json()
        assert off["memory_enabled"] is False and off["lines"] == []
        assert (await client.get("/api/candidates")).json()["candidates"] == []
        refused = await client.post(f"/api/conversations/{conversation.id}/suggest")
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "memory_off")
    await h.controller.shutdown()


async def test_the_chat_suggests_lists_accepts_rejects_and_erases(store):
    reply = by_message({"oolong": "Note: Prefers oolong\nKind: preference\nNote: Drinks tea\nKind: preference"})
    h = harness(store, "local", handler=extract_server(reply=reply))
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "the oolong is good")
    out: list[str] = []
    run = lambda line: cli._candidate_command(h.controller, conversation.id, line, out.append)  # noqa: E731

    run("/suggest")
    await h.m.run_pass()
    first, second = h.x.candidates()
    run("/candidates")
    run(f"/accept {first.short_id} Prefers oolong tea")
    run(f"/reject {second.short_id}")
    run(f"/erase {second.short_id}")
    run(f"/accept {second.short_id}")
    assert not run("/remember x")

    text = "".join(out)
    assert "[1 message queued for suggested notes" in text
    assert "[2 suggested notes waiting for review]" in text
    assert f"{first.short_id} · General · preference · Prefers oolong" in text
    assert "suggested by fixture-model from your message: the oolong is good" in text
    assert "· General · preference · revision 1 from" in text
    assert "is not suggested again in General" in text
    assert "erased the text of" in text
    assert "is erased; only a pending candidate can be accepted" in text
    assert h.controller.memory.items()[0].original_text == "Prefers oolong tea"


def test_the_chat_says_when_switching_memory_off_withdraws_suggestions(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    asyncio.run(h.say(conversation.id, "I prefer oolong"))
    asyncio.run(h.m.run_pass())
    out: list[str] = []

    cli._memory_command(h.controller, conversation.id, "/memory off", out.append)

    assert "[1 suggested note from it withdrawn, their text erased]" in "".join(out)
    assert h.x.candidates() == []


async def test_maintain_reports_extraction_jobs(store):
    h = harness(store, "local")
    conversation = store.create_conversation(web_mode="off")
    await h.say(conversation.id, "I prefer oolong")
    [report] = await h.m.run_pass()

    lines = cli.report_lines(report)
    assert lines[0].startswith(f"extraction job {report.job.id[:12]} on general, queue entries 1-1: committed")
    assert lines[1].endswith("proposed: 1 stored, 0 duplicate, 0 suppressed, 0 ungrounded, 0 over the limit")
    status = "\n".join(cli.status_lines(h.m.status()))
    assert "extraction: up to 3 candidates per message · 1 pending your review" in status


# --- the extraction call against a binding (fixture, or live with --binding) ---------------------------


@pytest.fixture
async def extract_binding(request):
    name = request.config.getoption("--binding")
    if name is None:
        binding = make_binding("fixture")
        yield binding, transport(extract_server()), False
        return
    binding = load_config(request.config.getoption("--harness-config")).binding(name)
    inner = httpx.AsyncHTTPTransport(retries=0)
    try:
        yield binding, CountingTransport(inner), True
    finally:
        await inner.aclose()


SYNTHETIC_MESSAGES = (
    "From now on, please answer me in Spanish.",  # synthetic
    "Recuerda que mi bicicleta es azul y la guardo en el sótano.",
    "Actually, I'm only thinking about moving to Mayagüez; I haven't decided.",
)


async def test_an_extraction_pass_through_a_binding_records_every_dispatch(tmp_path, extract_binding):
    binding, t, live = extract_binding
    execution = binding.execution
    chosen = settings(binding.name, max_output_tokens=execution.max_output_tokens if live else 64,
                      attempt_deadline_s=execution.attempt_deadline_s if live else 5)
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        adapter = make_adapter(binding, transport=t) if live else adapter_for(binding, t)
        controller = Controller(store, {binding.name: binding}, make=lambda _: adapter, maintenance=chosen)
        conversation = store.create_conversation(web_mode="off")
        for text in SYNTHETIC_MESSAGES:
            assert extraction.cue(text) is not None
            store.admit_turn(conversation.id, text, binding, extraction_cue=extraction.cue(text))

        reports = await controller.maintenance.run_pass()

        [report] = reports
        assert report.job.status == "committed", report.job.error
        x = controller.maintenance.extracts
        dispatched = sum(len(x.attempts_for(report.job.id, r.message_id)) for r in report.results)
        assert dispatched == len(t.bodies) <= len(SYNTHETIC_MESSAGES) * chosen.max_attempts_per_note
        for r in report.results:
            assert r.outcome in ("proposed", "nothing_found", "invalid_output")
            for a in x.attempts_for(report.job.id, r.message_id):
                assert a["admitted_input_exactness"] in ("exact", "estimate")
        assert controller.memory.items(include_forgotten=True) == []
        assert all(c.status == "pending" for c in x.candidates(status=None))
        if not live:
            assert [r.outcome for r in report.results] == ["proposed"] * 3


async def test_v29_scrubs_deleted_extraction_diagnostics_and_delete_clears_new_ones(tmp_path):
    from contextlib import closing
    from support import occurrences
    from test_store_backup import older_store

    db = tmp_path / "upgrade.db"
    cid = older_store(db, version=28)
    with closing(sqlite3.connect(db, isolation_level=None)) as raw:
        raw.execute(
            "INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, "
            "max_output_tokens, attempt_deadline_s, created_at, destination) "
            "VALUES ('t_del', ?, 1, 'local', 'm', 1, 64, 5, '2026-11-30T00:00:00Z', 'local')",
            (cid,),
        )
        raw.execute(
            "INSERT INTO messages (id, conversation_id, turn_id, role, content, created_at) "
            "VALUES ('m_del', ?, 't_del', 'user', 'remember tea', '2026-11-30T00:00:00Z')",
            (cid,),
        )
        mid = "m_del"
        raw.execute(
            "INSERT INTO extraction_jobs (id, kind, scope_key, after_event, through_event, binding_name, "
            "model_id, destination, status, owner_host, owner_pid, started_at) "
            "VALUES ('j_del', 'extract_candidates', 'general', 0, 1, 'local', 'm', 'local', 'running', 'h', 1, 't')"
        )
        raw.execute(
            "INSERT INTO extraction_attempts (id, job_id, message_id, seq, status, started_at, "
            "admitted_input_tokens, admitted_input_method, admitted_input_exactness) "
            "VALUES ('ea_del', 'j_del', ?, 1, 'dispatched', 't', 1, 'm', 'exact')",
            (mid,),
        )
        raw.execute(
            "UPDATE extraction_attempts SET status = 'completed', finished_at = 't', "
            "invalid_reason = 'leakedtag1' WHERE id = 'ea_del'"
        )
        raw.execute(
            "INSERT INTO extraction_results (job_id, message_id, outcome, stored, duplicate, suppressed, "
            "ungrounded, over_limit, detail) VALUES ('j_del', ?, 'invalid_output', 0, 0, 0, 0, 0, 'leakedtag2')",
            (mid,),
        )
        raw.execute("INSERT OR IGNORE INTO extraction_scopes (scope_key, processed_through) VALUES ('general', 1)")
        raw.execute("UPDATE extraction_jobs SET status = 'committed', finished_at = 't' WHERE id = 'j_del'")
        raw.execute("UPDATE conversations SET memory_enabled = 0, title = NULL, system_prompt = NULL, "
                    "deleted_at = '2026-11-30T01:00:00Z' WHERE id = ?", (cid,))
        raw.execute("UPDATE messages SET content = NULL WHERE conversation_id = ?", (cid,))

    with ConversationStore.open(db) as store:
        conn = store._conn
        assert conn.execute("SELECT invalid_reason FROM extraction_attempts WHERE id = 'ea_del'").fetchone()[0] is None
        assert conn.execute("SELECT detail FROM extraction_results WHERE message_id = ?", (mid,)).fetchone()[0] is None
        store.checkpoint()
        assert occurrences(db, b"leakedtag1") == 0 and occurrences(db, b"leakedtag2") == 0

    # Deleting a new conversation under V29 also clears extraction invalid_reason and result detail.
    with ConversationStore.open(tmp_path / "fresh.db", synthetic=True) as fresh:
        h = harness(fresh, "local", handler=extract_server(
            reply=lambda _: "SecretTagEcho: private\nNote: Prefers coffee\nKind: preference"), max_attempts_per_note=2)
        c2 = fresh.create_conversation(web_mode="off")
        await h.say(c2.id, "I prefer black coffee")
        await h.m.run_pass()
        fresh.delete_conversation(c2.id)
        fconn = fresh._conn
        m2 = fconn.execute("SELECT id FROM messages WHERE conversation_id = ?", (c2.id,)).fetchone()[0]
        assert fconn.execute("SELECT invalid_reason FROM extraction_attempts WHERE message_id = ?", (m2,)).fetchone()[0] is None
        assert fconn.execute("SELECT detail FROM extraction_results WHERE message_id = ?", (m2,)).fetchone()[0] is None


async def test_extraction_cumulative_attempt_cap_across_jobs(store):
    from chat_harness.domain import AttemptError, AttemptResult, AttemptStatus, ErrorKind

    h = harness(store, "local", handler=extract_server(reply=lambda _: "not tagged"), max_attempts_per_note=3)
    c = store.create_conversation(web_mode="off")
    await h.say(c.id, "I prefer jasmine tea")
    claim = h.x.claim("general", binding_name="local", model_id="fixture-model", destination="local", max_messages=10)
    assert claim is not None
    mid = claim.messages[0].message_id
    for seq in (1, 2):
        aid = f"prior_ext_{seq}"
        h.x.dispatch(claim.job.id, mid, seq=seq, attempt_id=aid,
                     admitted=TokenCount(10, "t", Exactness.EXACT), identity=None)
        h.x.finish_attempt(
            aid,
            AttemptResult(attempt_id=aid, status=AttemptStatus.FAILED, text="", interrupted=False,
                          finish_reason=None, usage=None, error=AttemptError(ErrorKind.TIMEOUT, "timeout"),
                          client_closed=False, remote_stopped=False, diagnostics=None),
        )
    h.x.finish(claim.job.id, "failed", "stopped")

    [report] = await h.m.run_pass()
    assert len(h.extraction_bodies()) == 1  # only 3 - 2 = 1 attempt remaining
    assert report.results[0].outcome == "invalid_output" and "2 prior" in report.results[0].detail
