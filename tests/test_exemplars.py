"""Exemplars and feedback (T12a, D11): Correct, Mark good, retrieval, admission, and forgetting.

Through the controller and the HTTP API on fixture transports, plus the
packer, the database triggers, and the v9 -> v10 migration. All content is
synthetic. Whether an exemplar improves an answer is not tested here; that is
T12's held-out evaluation.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass

import httpx
import pytest

from chat_harness import extraction
from chat_harness.api import create_app
from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.domain import AttemptStatus, ContextPolicy, Exactness, Message, Role, TokenCount
from chat_harness.memory import EXEMPLAR, KINDS, InvalidMemory, MemoryItem, attachment, with_attachment
from chat_harness.storage import feedback as feedback_module
from chat_harness.storage import migrations
from chat_harness.storage.feedback import MEMORY_OFF
from chat_harness.storage.memory import MemoryStore
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from chat_harness.turn import Turn
from support import CountingTransport, adapter_for, fake_chat_server, fake_llama_server, make_binding, transport

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
EXECUTION = {"memory_limit_tokens": 512, "exemplar_limit_tokens": 256}  # fixture policy, not measurements
QUESTION = "When should I water the raised beds?"
ANSWER = "Water them whenever the soil looks dry."
CORRECTION = "Early morning, before 8. One short line, with the time of day."
PHRASE = "water raised beds"
MATCHING = "When should I water the raised beds this week?"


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

    async def send(self, conversation_id: str, text: str, binding: str = "local") -> list[tuple[str, dict]]:
        response = await self.client.post(f"/api/conversations/{conversation_id}/messages",
                                          json={"text": text, "binding": binding})
        return events(response)

    async def answered(self, text: str = QUESTION, binding: str = "local", **conversation) -> tuple[str, dict]:
        """A new conversation with one answered turn, and that turn as the conversation view shows it."""
        cid = await self.conversation(**conversation)
        await self.send(cid, text, binding)
        return cid, await self.turn(cid)

    async def turn(self, conversation_id: str, index: int = -1) -> dict:
        return (await self.client.get(f"/api/conversations/{conversation_id}")).json()["turns"][index]

    async def feedback(self, **body) -> httpx.Response:
        return await self.client.post("/api/feedback", json=body)

    async def saved(self, **body) -> dict:
        response = await self.feedback(**body)
        assert response.status_code == 201, response.text
        return response.json()

    def last_user(self, binding: str = "local") -> str:
        return [m["content"] for m in self.transports[binding].bodies[-1]["messages"] if m["role"] == "user"][-1]

    def count(self, table: str) -> int:
        return self.store._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@contextlib.asynccontextmanager
async def serving(tmp_path, *, synthetic: bool = True, execution: dict | None = None, **handlers):
    execution = EXECUTION if execution is None else execution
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


def events(response: httpx.Response) -> list[tuple[str, dict]]:
    assert response.status_code == 200, response.text
    out = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((fields["event"], json.loads(fields["data"])))
    return out


def turn_event(evs: list[tuple[str, dict]]) -> dict:
    return next(d for k, d in evs if k == "turn")


def local(reply: str = ANSWER) -> dict:
    return {"local": fake_llama_server(reply=lambda body: reply)}


def flag(store: ConversationStore, attempt_id: str, kind: str) -> None:
    """Stands in for a D8 check of an evidence turn (the check itself is tested in test_grounding.py)."""
    store._conn.execute(
        "INSERT INTO answer_checks (attempt_id, checked, unsupported, uncited, unknown_citations) VALUES (?, 1, ?, ?, ?)",
        (attempt_id, int(kind == "unsupported"), int(kind == "uncited"), int(kind == "unknown_citation")))
    store._conn.execute("INSERT INTO answer_flags (attempt_id, ordinal, span_start, span_end, kind, detail) "
                        "VALUES (?, 1, 0, 5, ?, 'fixture flag')", (attempt_id, kind))


def ref(item: dict) -> dict:
    return {"id": item["id"], "revision": item["revision"], "label": f"{item['short_id']} r{item['revision']}",
            "kind": item["kind"]}


# --- Correct and Mark good ------------------------------------------------------------------------


async def test_a_correction_saved_as_an_example_is_active_at_once_and_sent_to_a_matching_request(tmp_path):
    async with serving(tmp_path, **local()) as h:
        cid, turn = await h.answered(project="home")
        saved = await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                              text=CORRECTION, applicability=PHRASE)
        stored = h.store.get_turn(turn["id"])
        later = await h.send(await h.conversation(project="home"), MATCHING)
        sent = h.last_user()
        packed = h.controller.memory.get(saved["memory"]["id"])

    item, given = saved["memory"], saved["feedback"]
    assert (item["kind"], item["status"], item["revision"], item["outcome"], item["provenance"]) == (
        "exemplar", "active", 1, "corrected", "explicit_user_statement")
    assert (item["request_text"], item["original_text"], item["applicability"], item["project"]) == (
        QUESTION, CORRECTION, PHRASE, "home")
    assert (item["source_message_id"], item["source_conversation_id"]) == (turn["answer_message_id"], cid)
    assert given == {
        "id": given["id"], "feedback_type": "correction", "saved_as": "exemplar", "memory_id": item["id"],
        "message_id": turn["answer_message_id"], "turn_id": turn["id"], "attempt_id": stored.answer_attempt_id,
        "conversation_id": cid, "binding_name": "local", "model_id": "fixture-model",
        "created_at": item["created_at"],
    }
    memory = turn_event(later)["memory"]
    assert memory["used"] == [] and memory["exemplars"] == [ref(item)]
    assert memory["exemplar_label"] == f"{item['short_id']} r1"
    assert sent == MATCHING + "\n\n" + attachment([], [packed])
    assert f"Request: {QUESTION}" in sent and f"Answer: {CORRECTION}" in sent


async def test_a_correction_saved_as_a_note_is_an_ordinary_note_that_maintenance_sees(tmp_path):
    async with serving(tmp_path, **local()) as h:
        cid, turn = await h.answered()
        saved = await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="note",
                              text="The raised beds get morning sun only", kind="environment_fact")
        events_for = h.store._conn.execute("SELECT COUNT(*) FROM memory_events WHERE memory_id = ?",
                                           (saved["memory"]["id"],)).fetchone()[0]
        later = await h.send(await h.conversation(), "Which sun do the raised beds get?")

    item = saved["memory"]
    assert (item["kind"], item["provenance"], item["source_conversation_id"]) == (
        "environment_fact", "explicit_user_statement", cid)
    assert (item["request_text"], item["applicability"], item["source_message_id"], item["outcome"]) == (None,) * 4
    assert (saved["feedback"]["feedback_type"], saved["feedback"]["saved_as"]) == ("correction", "note")
    assert events_for == 1  # maintenance derives it as any note
    assert turn_event(later)["memory"]["used"] == [ref(item)]


async def test_mark_good_saves_the_answer_unchanged_and_keeps_it_as_approved(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        saved = await h.saved(message_id=turn["answer_message_id"], type="approval")
        item = saved["memory"]
        rewrite = await h.client.patch(f"/api/memory/{item['id']}", json={"revision": 1, "text": "Something else"})
        narrowed = await h.client.patch(f"/api/memory/{item['id']}", json={"revision": 1, "applicability": PHRASE})
        again = await h.feedback(message_id=turn["answer_message_id"], type="approval")
        view = await h.turn(saved["feedback"]["conversation_id"])

    assert (item["original_text"], item["outcome"], item["provenance"]) == (ANSWER, "approved", "explicit_user_approval")
    assert item["applicability"] == QUESTION  # the request, until the user narrows it
    assert (rewrite.status_code, rewrite.json()["error"]["code"]) == (400, "invalid_memory")
    assert "correct the answer instead" in rewrite.json()["error"]["message"]
    assert (narrowed.json()["revision"], narrowed.json()["applicability"]) == (2, PHRASE)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "feedback_refused")
    assert view["feedback"]["mark_good_refused"].startswith("this answer is already marked good")
    assert view["feedback"]["correct_refused"] is None
    assert [f["feedback_type"] for f in view["feedback"]["given"]] == ["approval"]


@pytest.mark.parametrize("kind", ["unsupported", "uncited", "unknown_citation"])
async def test_mark_good_is_refused_for_an_answer_carrying_a_d8_flag_but_it_can_be_corrected(tmp_path, kind):
    async with serving(tmp_path, **local()) as h:
        cid, turn = await h.answered()
        flag(h.store, h.store.get_turn(turn["id"]).answer_attempt_id, kind)
        view = await h.turn(cid)
        refused = await h.feedback(message_id=turn["answer_message_id"], type="approval")
        written = h.count("memory_items"), h.count("feedback")
        corrected = await h.feedback(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                                     text=CORRECTION)

    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "feedback_refused")
    assert f"1 {kind.replace('_', ' ')}" in refused.json()["error"]["message"]
    assert view["feedback"]["mark_good_refused"] == refused.json()["error"]["message"]
    assert written == (0, 0)
    assert corrected.status_code == 201


async def test_with_memory_off_neither_action_is_offered_or_taken(tmp_path):
    async with serving(tmp_path, **local()) as h:
        cid, turn = await h.answered(memory_enabled=False)
        view = await h.turn(cid)
        approval = await h.feedback(message_id=turn["answer_message_id"], type="approval")
        correction = await h.feedback(message_id=turn["answer_message_id"], type="correction", save_as="note",
                                      text="a fact")

        assert view["feedback"]["correct_refused"] == view["feedback"]["mark_good_refused"] == MEMORY_OFF
        assert [(r.status_code, r.json()["error"]["code"]) for r in (approval, correction)] == [(409, "memory_off")] * 2
        assert (h.count("memory_items"), h.count("feedback")) == (0, 0)


async def test_feedback_names_the_current_stored_answer_and_a_phrase_with_a_content_word(tmp_path):
    async with serving(tmp_path, **local()) as h:
        cid, first = await h.answered()
        events(await h.client.post(f"/api/conversations/{cid}/retry"))  # the turn is answered again
        current = await h.turn(cid)
        replaced = await h.feedback(message_id=first["answer_message_id"], type="approval")
        unknown = await h.feedback(message_id="msg_missing", type="approval")
        empty = await h.feedback(message_id=current["answer_message_id"], type="approval",
                                 applicability="the of and")
        note_phrase = await h.feedback(message_id=current["answer_message_id"], type="correction", save_as="note",
                                       text="a fact", applicability=PHRASE)
        approval_text = await h.feedback(message_id=current["answer_message_id"], type="approval", text="other")
        kind = await h.feedback(message_id=current["answer_message_id"], type="praise")
        as_note = await h.client.post("/api/memory", json={"text": "x", "kind": EXEMPLAR})

        assert current["answer_message_id"] != first["answer_message_id"]
        assert (replaced.status_code, replaced.json()["error"]["code"]) == (409, "feedback_refused")
        assert "no longer its turn's answer" in replaced.json()["error"]["message"]
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "unknown_answer")
        assert (empty.status_code, empty.json()["error"]["code"]) == (400, "invalid_memory")
        assert [r.status_code for r in (note_phrase, approval_text, kind)] == [409, 409, 409]
        assert (as_note.status_code, as_note.json()["error"]["code"]) == (400, "invalid_memory")
        assert (h.count("memory_items"), h.count("feedback")) == (0, 0)


async def test_the_item_and_its_feedback_row_commit_together_or_not_at_all(tmp_path, monkeypatch):
    real = feedback_module.new_id
    monkeypatch.setattr(feedback_module, "new_id", lambda prefix: "fb_fixed" if prefix == "fb" else real(prefix))
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="note", text="first fact")
        clash = await h.feedback(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                                 text=CORRECTION)  # its feedback row cannot be written

        assert (clash.status_code, clash.json()["error"]["code"]) == (500, "store_error")
        assert [i.original_text for i in h.controller.memory.items()] == ["first fact"]
        assert h.count("feedback") == 1


# --- the database ---------------------------------------------------------------------------------


async def test_the_database_refuses_an_approval_of_a_flagged_answer_even_without_the_controller(tmp_path):
    async with serving(tmp_path, **local()) as h:
        cid, turn = await h.answered()
        flag(h.store, h.store.get_turn(turn["id"]).answer_attempt_id, "unsupported")

        with pytest.raises(sqlite3.IntegrityError, match="cannot be marked good"):
            h.store._conn.execute(
                """INSERT INTO memory_items (id, kind, original_text, provenance, source_conversation_id, status,
                                             revision, created_at, updated_at, request_text, applicability,
                                             source_message_id, outcome)
                   VALUES ('mem_x', 'exemplar', ?, 'explicit_user_approval', ?, 'active', 1, 't', 't', ?, ?, ?,
                           'approved')""",
                (ANSWER, cid, QUESTION, PHRASE, turn["answer_message_id"]))


async def test_feedback_rows_are_kept_as_written_and_kinds_do_not_cross(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        approved = (await h.saved(message_id=turn["answer_message_id"], type="approval"))["memory"]
        note = (await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="note",
                              text="a fact"))["memory"]
        conn = h.store._conn

        with pytest.raises(sqlite3.IntegrityError, match="written once"):
            conn.execute("UPDATE feedback SET model_id = 'other'")
        with pytest.raises(sqlite3.IntegrityError, match="kept"):
            conn.execute("DELETE FROM feedback")
        for item, change in ((note, "kind = 'exemplar'"), (approved, "kind = 'note'"),
                             (approved, "original_text = 'rewritten'")):
            # The next revision is recorded first, so only the kind and approval triggers can refuse.
            conn.execute("INSERT OR IGNORE INTO memory_revisions (memory_id, revision, reason, payload, created_at) "
                         "VALUES (?, 2, 'edit', '{}', 't')", (item["id"],))
            with pytest.raises(sqlite3.IntegrityError, match="never becomes an exemplar|kept as approved"):
                conn.execute(f"UPDATE memory_items SET {change}, revision = 2 WHERE id = ?", (item["id"],))


# --- retrieval ------------------------------------------------------------------------------------


async def test_every_word_of_the_phrase_must_be_in_the_message(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        item = (await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                              text=CORRECTION, applicability=PHRASE))["memory"]
        missing = await h.send(await h.conversation(), "When should I water the tomatoes?")
        accented = await h.send(await h.conversation(), "WATER the RAISED béds now?")
        covered = await h.send(await h.conversation(), "Raised beds: should I water them?")

    assert turn_event(missing)["memory"]["exemplar_label"] == "none matched"
    assert turn_event(accented)["memory"]["exemplars"] == [ref(item)]  # case and accents fold, as the index does
    assert turn_event(covered)["memory"]["exemplars"] == [ref(item)]  # order does not matter


async def test_an_exemplar_is_matched_in_general_and_in_its_own_project_only(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, home_turn = await h.answered(project="home")
        _, general_turn = await h.answered("Which hose should I buy for the raised beds?")
        home = (await h.saved(message_id=home_turn["answer_message_id"], type="approval",
                              applicability=PHRASE))["memory"]
        general = (await h.saved(message_id=general_turn["answer_message_id"], type="correction", save_as="exemplar",
                                 text="A soaker hose, laid along each bed.", applicability="raised beds"))["memory"]
        in_home = await h.send(await h.conversation(project="home"), MATCHING)
        in_work = await h.send(await h.conversation(project="work"), MATCHING)

    assert (home["project"], general["project"]) == ("home", None)
    assert turn_event(in_home)["memory"]["exemplars"] == [ref(home), ref(general)]  # more phrase words first
    assert turn_event(in_work)["memory"]["exemplars"] == [ref(general)]


async def test_at_most_two_exemplars_are_sent(tmp_path):
    async with serving(tmp_path, **local()) as h:
        saved = []
        for phrase in ("water", "water raised", "water raised beds"):
            _, turn = await h.answered()
            saved.append((await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                                        text=f"{CORRECTION} ({phrase})", applicability=phrase))["memory"])
        evs = await h.send(await h.conversation(), MATCHING)
        sent = h.last_user()

    memory = turn_event(evs)["memory"]
    assert memory["exemplars"] == [ref(saved[2]), ref(saved[1])]
    assert memory["exemplar_label"].endswith("(1 more matched: at most 2 per turn)")
    assert sent.count("  Request: ") == 2


async def test_notes_and_exemplars_are_retrieved_apart(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        item = (await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                              text="Morning watering keeps raised beds healthy", applicability=PHRASE))["memory"]
        num = h.store._conn.execute("SELECT num FROM memory_items WHERE id = ?", (item["id"],)).fetchone()[0]
        indexed = h.store._conn.execute("SELECT COUNT(*) FROM memory_fts WHERE rowid = ?", (num,)).fetchone()[0]
        notes = h.controller.memory.retrieve("morning watering healthy raised beds", project=None)
        queued = h.store._conn.execute("SELECT COUNT(*) FROM memory_events WHERE memory_id = ?",
                                       (item["id"],)).fetchone()[0]

    assert indexed == 0 and notes == []
    assert queued == 0  # maintenance never derives an exemplar
    assert EXEMPLAR not in KINDS and EXEMPLAR not in extraction.SYSTEM  # extraction never proposes one


# --- admission ------------------------------------------------------------------------------------


async def words(messages) -> TokenCount:
    return TokenCount(sum(len(m.content.split()) for m in messages), "fixture_words", Exactness.EXACT)


def example(n: int, answer: str = "Early morning.", updated: str = "2026-10-29T08:00:00+00:00") -> MemoryItem:
    return MemoryItem(
        id=f"mem_{n:08d}aaaa", kind=EXEMPLAR, project=None, original_text=answer, original_language=None,
        canonical_text_en=None, aliases=(), provenance="explicit_user_statement", source_conversation_id="conv_x",
        status="active", revision=1, created_at=updated, updated_at=updated, deleted_at=None,
        request_text="When do I water?", applicability="water", source_message_id="msg_x", outcome="corrected",
    )


def note(text: str) -> MemoryItem:
    return MemoryItem(
        id="mem_note0000aaaa", kind="note", project=None, original_text=text, original_language=None,
        canonical_text_en=None, aliases=(), provenance="explicit_user_statement", source_conversation_id=None,
        status="active", revision=1, created_at="2026-10-28T08:00:00+00:00", updated_at="2026-10-28T08:00:00+00:00",
        deleted_at=None,
    )


def policy(memory: int | None, exemplars: int | None, *, working: int = 400) -> ContextPolicy:
    return ContextPolicy(working_limit_tokens=working, soft_limit_tokens=None, safety_margin_tokens=0,
                         reserve_tokens=10, memory_limit_tokens=memory, exemplar_limit_tokens=exemplars)


def test_the_attachment_puts_examples_after_notes_in_their_own_block():
    text = attachment([note("The beds face north")], [example(1, "Early morning.\nBefore 8.")])

    assert text == (
        "[Saved notes: the user saved these earlier. Use them where they are relevant to the message above.]\n"
        "- (mem_note0000, saved 2026-10-28) The beds face north\n"
        "[End of saved notes]\n"
        "\n"
        "[Saved examples: answers the user approved for earlier requests like the message above. They show how the "
        "user wants such a request answered; they are not facts about this message.]\n"
        "- (mem_00000001, saved 2026-10-29)\n"
        "  Request: When do I water?\n"
        "  Answer: Early morning.\n"
        "    Before 8.\n"
        "[End of saved examples]"
    )
    assert attachment([note("The beds face north")]) == attachment([note("The beds face north")], [])


async def test_the_exemplar_allowance_bounds_what_examples_add():
    one = len(with_attachment("q", [], [example(1)]).split()) - 1

    pack = await pack_context(words, policy(500, one), system=None, history=[], current="q",
                              exemplars=[example(1), example(2)])

    assert pack.exemplars == (example(1).ref,)
    assert pack.exemplar_label() == f"{example(1).ref.label()} (1 more matched: did not fit)"
    assert pack.messages[-1].content == with_attachment("q", [], [example(1)])


async def test_examples_fit_in_what_the_notes_leave_of_the_memory_allowance_and_never_displace_a_note():
    with_note = len(with_attachment("q", [note("n")]).split()) - 1

    pack = await pack_context(words, policy(with_note, 200), system=None, history=[], current="q",
                              memory=[note("n")], exemplars=[example(1)])

    assert pack.memory == (note("n").ref,) and pack.exemplars == ()
    assert pack.exemplar_label() == "1 matched, none fit the room left for examples"


async def test_without_an_exemplar_allowance_no_example_is_packed():
    pack = await pack_context(words, policy(500, None), system=None, history=[], current="q",
                              exemplars=[example(1)])

    assert pack.exemplars == () and pack.messages == (Message(Role.USER, "q"),)


async def test_a_binding_without_an_exemplar_allowance_says_so_and_the_turn_freezes_the_allowance(tmp_path):
    async with serving(tmp_path, execution={"memory_limit_tokens": 512}, **local()) as h:
        _, turn = await h.answered()
        await h.saved(message_id=turn["answer_message_id"], type="approval", applicability=PHRASE)
        evs = await h.send(await h.conversation(), MATCHING)
        frozen = (await h.client.get(f"/api/turns/{turn['id']}/diagnostics")).json()["context"]

    assert turn_event(evs)["memory"]["exemplar_label"] == (
        "local has no exemplar allowance (execution.exemplar_limit_tokens)")
    assert "examples: local has no exemplar allowance" in turn_event(evs)["context"]
    assert (frozen["memory_limit"], frozen["exemplar_limit"]) == (512, None)


def test_the_exemplar_allowance_fits_inside_the_memory_allowance():
    with pytest.raises(ValueError, match="inside memory_limit_tokens"):
        make_binding(execution={"memory_limit_tokens": 100, "exemplar_limit_tokens": 200})
    with pytest.raises(ValueError, match="inside memory_limit_tokens"):
        make_binding(execution={"exemplar_limit_tokens": 50})
    assert make_binding(execution=EXECUTION).context_policy().exemplar_limit_tokens == 256


async def test_exemplars_are_counted_by_each_bindings_own_counter(tmp_path):
    hosted = fake_chat_server(reply=lambda body: ANSWER)
    roomy = {"memory_limit_tokens": 2048, "exemplar_limit_tokens": 1024}  # the hosted estimate counts UTF-8 bytes
    async with serving(tmp_path, execution=roomy, local=fake_llama_server(reply=lambda body: ANSWER),
                       hosted=hosted) as h:
        _, turn = await h.answered()
        item = (await h.saved(message_id=turn["answer_message_id"], type="approval", applicability=PHRASE))["memory"]
        sent = {}
        for binding in ("local", "hosted"):
            evs = await h.send(await h.conversation(), MATCHING, binding)
            attempt = (await h.client.get(f"/api/turns/{turn_event(evs)['turn_id']}/diagnostics")).json()["attempts"][0]
            sent[binding] = (attempt["admitted_input"]["method"], attempt["memory_sent"], h.last_user(binding))

    assert sent["local"][0] != sent["hosted"][0]  # each pack used its binding's counter
    for method, memory_sent, user in sent.values():
        assert memory_sent == [ref(item)] and "[Saved examples" in user


# --- forgetting, data policy ----------------------------------------------------------------------


async def test_forgetting_an_exemplar_redacts_it_everywhere_and_keeps_the_feedback_ids(tmp_path):
    secrets = {"request": "zanzibarite request text", "text": "quillfeather corrected answer", "phrase": "marrowlight"}
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        item = (await h.saved(message_id=turn["answer_message_id"], type="correction", save_as="exemplar",
                              text=secrets["text"], request=secrets["request"], applicability=secrets["phrase"]))["memory"]
        h.store.checkpoint()
        before = {k: _occurrences(tmp_path / "chat.db", v.split()[0].encode()) for k, v in secrets.items()}
        forgot = (await h.client.delete(f"/api/memory/{item['id']}")).json()
        after = {k: _occurrences(tmp_path / "chat.db", v.split()[0].encode()) for k, v in secrets.items()}
        shown = (await h.client.get(f"/api/memory/{item['id']}")).json()
        kept = h.controller.feedback.for_memory(item["id"])
        later = await h.send(await h.conversation(), "Is marrowlight ready?")

    assert all(n > 0 for n in before.values())  # the control: the text was on disk before forgetting
    assert after == {"request": 0, "text": 0, "phrase": 0}
    assert (shown["status"], shown["original_text"], shown["request_text"], shown["applicability"]) == (
        "deleted", None, None, None)
    assert shown["source_message_id"] == turn["answer_message_id"]  # a reference, kept like the source conversation
    assert [r["payload"] for r in shown["revisions"]] == [None, None]
    assert "request, answer, and phrase are gone" in forgot["lines"][0]
    assert "keeps only ids" in forgot["lines"][1]
    assert (kept.memory_id, kept.message_id) == (item["id"], turn["answer_message_id"])
    assert turn_event(later)["memory"]["exemplars"] == []


def _occurrences(path, needle: bytes) -> int:
    files = [path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")]
    return sum(f.read_bytes().count(needle) for f in files if f.exists())


async def test_an_exemplar_forgotten_after_packing_refuses_the_dispatch(tmp_path):
    async with serving(tmp_path, **local()) as h:
        _, turn = await h.answered()
        item = (await h.saved(message_id=turn["answer_message_id"], type="approval", applicability=PHRASE))["memory"]
        sent_before = h.transports["local"].count
        packed = await h.controller.new_turn(await h.conversation(), MATCHING, "local")
        assert [r.id for r in packed.context.exemplars] == [item["id"]]
        await h.controller.forget(item["id"])

        with pytest.raises(StoreError, match="changed or forgotten after this message was packed"):
            h.controller.start(packed)
        assert h.transports["local"].count == sent_before


async def test_a_store_that_is_not_synthetic_sends_no_exemplar_to_a_hosted_binding(tmp_path):
    hosted = fake_chat_server(reply=lambda body: ANSWER)
    async with serving(tmp_path, synthetic=False, local=fake_llama_server(reply=lambda body: ANSWER),
                       hosted=hosted) as h:
        _, turn = await h.answered()
        await h.saved(message_id=turn["answer_message_id"], type="approval", applicability=PHRASE)
        away = await h.send(await h.conversation(), MATCHING, "hosted")
        home = await h.send(await h.conversation(), MATCHING, "local")

        assert h.last_user("hosted") == MATCHING
        assert turn_event(away)["memory"]["exemplar_label"] == "stays on this machine; not sent to fixture.invalid"
        assert len(turn_event(home)["memory"]["exemplars"]) == 1


# --- provider-facing ------------------------------------------------------------------------------


async def test_a_turn_carrying_exemplars_completes(provider):
    text = with_attachment("When should I water the raised beds? Reply in one short line.", [], [example(1)])

    stream = Turn(provider.adapter, [Message(Role.USER, text)], conversation_id="conv_compat").dispatch()
    _ = [event async for event in stream]

    assert stream.result.status is AttemptStatus.COMPLETED, stream.result.error
    assert stream.result.text.strip()
    assert provider.transport.bodies[0]["messages"][-1]["content"] == text
    assert provider.transport.count == 1


# --- migration ------------------------------------------------------------------------------------


def test_v10_rebuilds_memory_and_keeps_every_note_revision_index_row_and_reference(tmp_path):
    path = tmp_path / "v9.db"
    _make_v9_database(path)
    with closing(sqlite3.connect(path)) as conn:
        before = conn.execute("SELECT num, id, kind, status, revision, original_text FROM memory_items ORDER BY num").fetchall()
        revisions = conn.execute("SELECT * FROM memory_revisions ORDER BY memory_id, revision").fetchall()
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'trigger'")}

    with ConversationStore.open(path) as store:
        conn = store._conn
        memory = MemoryStore(store)
        after = conn.execute("SELECT num, id, kind, status, revision, original_text FROM memory_items ORDER BY num").fetchall()
        assert [tuple(r) for r in after] == before
        assert [tuple(r) for r in conn.execute("SELECT * FROM memory_revisions ORDER BY memory_id, revision")] == revisions
        assert [m.id for m in memory.retrieve("cold frame", project=None)] == ["mem_a"]
        assert [m.id for m in memory.retrieve("tomatoes", project=None)] == ["mem_b"]  # its revision 2's text
        assert memory.retrieve("forgotten secret", project=None) == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA legacy_alter_table").fetchone()[0] == 0
        now = {r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'trigger'")}
        assert triggers <= now and {"memory_exemplar_source", "memory_approval_unflagged",
                                    "feedback_names_its_answer"} <= now
        assert conn.execute("SELECT memory_id FROM candidates").fetchone()[0] == "mem_a"
        assert conn.execute("SELECT memory_id FROM attempt_memory").fetchone()[0] == "mem_a"
        edited = memory.edit("mem_a", revision=1, text="The cold frame stays shut at night")
        assert edited.revision == 2
        with pytest.raises(InvalidMemory):
            memory.remember("x", kind=EXEMPLAR)


def _make_v9_database(path) -> None:
    """A store as T10b left it (schema v9): notes with revisions, a forgotten one, an accepted candidate, and
    an attempt that sent a note. Synthetic content, written with the v9 schema's own triggers in force."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        for version, script in enumerate(migrations.MIGRATIONS[:9], 1):
            conn.executescript(f"BEGIN; {script}\nINSERT INTO schema_migrations VALUES ({version}, 'then'); COMMIT;")
        conn.executescript("""
            BEGIN;
            INSERT INTO conversations (id, created_at, updated_at, memory_enabled) VALUES ('conv_9', 't0', 't0', 1);
            INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, max_output_tokens,
                               attempt_deadline_s, destination, created_at)
                VALUES ('turn_9', 'conv_9', 1, 'local', 'm', 2, 64, 30, 'local', 't0');
            INSERT INTO messages (id, conversation_id, turn_id, role, content, created_at)
                VALUES ('msg_9', 'conv_9', 'turn_9', 'user', 'I keep a cold frame', 't0');
            INSERT INTO memory_items (num, id, kind, original_text, aliases, provenance, source_conversation_id,
                                      status, revision, created_at, updated_at)
                VALUES (1, 'mem_a', 'note', 'The cold frame opens at 9', '["cold frame"]',
                        'explicit_user_statement', 'conv_9', 'active', 1, 't1', 't1');
            INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at)
                VALUES ('mem_a', 1, 'remember', '{"original_text": "The cold frame opens at 9"}', 't1');
            INSERT INTO memory_items (num, id, kind, original_text, provenance, status, revision, created_at,
                                      updated_at)
                VALUES (2, 'mem_b', 'preference', 'Peppers first', 'explicit_user_statement', 'active', 1, 't2', 't2');
            INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at)
                VALUES ('mem_b', 1, 'remember', '{"original_text": "Peppers first"}', 't2');
            INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at)
                VALUES ('mem_b', 2, 'edit', '{"original_text": "Tomatoes first"}', 't3');
            UPDATE memory_items SET original_text = 'Tomatoes first', revision = 2, updated_at = 't3' WHERE id = 'mem_b';
            INSERT INTO memory_items (num, id, kind, original_text, provenance, status, revision, created_at,
                                      updated_at)
                VALUES (3, 'mem_c', 'note', 'A forgotten secret', 'explicit_user_statement', 'active', 1, 't4', 't4');
            INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at)
                VALUES ('mem_c', 1, 'remember', '{"original_text": "A forgotten secret"}', 't4');
            INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at)
                VALUES ('mem_c', 2, 'forget', NULL, 't5');
            UPDATE memory_revisions SET payload = NULL WHERE memory_id = 'mem_c';
            UPDATE memory_items SET status = 'deleted', deleted_at = 't5', updated_at = 't5', revision = 2,
                                    original_text = NULL WHERE id = 'mem_c';
            INSERT INTO extraction_jobs (id, kind, scope_key, after_event, through_event, binding_name, model_id,
                                         destination, status, owner_host, owner_pid, started_at)
                VALUES ('job_9', 'extract_candidates', 'general', 0, 1, 'local', 'm', 'local', 'running', 'h', 1, 't6');
            INSERT INTO candidates (num, id, scope_key, conversation_id, message_id, job_id, binding_name, model_id,
                                    kind, text, norm, status, created_at)
                VALUES (1, 'cand_9', 'general', 'conv_9', 'msg_9', 'job_9', 'local', 'm', 'note', 'I keep a cold frame',
                        'i keep a cold frame', 'pending', 't6');
            UPDATE candidates SET status = 'accepted', memory_id = 'mem_a', text = NULL, norm = NULL, decided_at = 't7'
                WHERE id = 'cand_9';
            INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid)
                VALUES ('att_9', 'turn_9', 1, 'dispatched', 't8', 'h', 1);
            INSERT INTO attempt_memory (attempt_id, memory_id, revision) VALUES ('att_9', 'mem_a', 1);
            UPDATE attempts SET status = 'completed', finished_at = 't9' WHERE id = 'att_9';
            COMMIT;""")
