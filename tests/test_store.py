"""Conversation store: restart, canonical history, finality, and counting (T4)."""

from __future__ import annotations

import dataclasses
import os
import sqlite3
import stat
from contextlib import closing

import pytest

from chat_harness.domain import AttemptCeilingReached, Exactness, Message, Role, TextDelta, TokenCount
from chat_harness.storage import migrations
from chat_harness.storage.migrations import LATEST, StoreError
from chat_harness.storage.store import ConversationStore, StoreRecorder, TurnRecord
from chat_harness.turn import Turn
from support import (
    adapter_for, answer_body, chunk, crash_mid_attempt, drain, fake_chat_server, finished_pid, make_binding,
    make_v1_database, respond, sse, streamed, transport,
)

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes and process checks")

BUSY = (b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})


def turn_for(store: ConversationStore, adapter, record: TurnRecord, recorder=None) -> Turn:
    history = store.history(record.conversation_id, before_seq=record.seq)
    return Turn(
        adapter,
        [*history, Message(Role.USER, record.user_text)],
        conversation_id=record.conversation_id,
        turn_id=record.id,
        budget=record.budget,
        prior_attempts=record.attempts,
        recorder=recorder or StoreRecorder(store),
    )


async def ask(store: ConversationStore, adapter, conversation_id: str, text: str) -> TurnRecord:
    record = store.admit_turn(conversation_id, text, adapter.binding)
    await drain(turn_for(store, adapter, record).dispatch())
    return store.get_turn(record.id)


async def retry(store: ConversationStore, adapter, turn_id: str, *, cancel_on_text: bool = False):
    stream = turn_for(store, adapter, store.get_turn(turn_id)).dispatch()
    async for event in stream:
        if cancel_on_text and isinstance(event, TextDelta):
            stream.cancel()
    return stream.result


def raw(path) -> closing[sqlite3.Connection]:
    """A plain connection that bypasses the store, closed on exit."""
    return closing(sqlite3.connect(path, isolation_level=None))


def query(path, sql: str, params: tuple = ()) -> list[tuple]:
    with raw(path) as conn:
        return conn.execute(sql, params).fetchall()


def sequence(*responses):
    pending = iter(responses)
    return transport(lambda request: next(pending)())


# --- migrations ----------------------------------------------------------------


def test_migrations_apply_once_and_are_recorded(tmp_path):
    path = tmp_path / "chat.db"
    ConversationStore.open(path).close()
    ConversationStore.open(path).close()

    assert query(path, "SELECT version FROM schema_migrations") == [
        (v,) for v in range(1, LATEST + 1)
    ]


def test_a_database_from_a_newer_harness_is_refused(tmp_path):
    path = tmp_path / "chat.db"
    ConversationStore.open(path).close()
    query(path, "INSERT INTO schema_migrations VALUES (?, 'later')", (LATEST + 1,))

    with pytest.raises(StoreError, match="newer than this harness supports"):
        ConversationStore.open(path)


def test_a_failed_migration_leaves_no_trace(tmp_path, monkeypatch):
    path = tmp_path / "chat.db"
    ConversationStore.open(path).close()
    broken = "CREATE TABLE half_done (x INTEGER);\nINSERT INTO no_such_table VALUES (1);"
    monkeypatch.setattr(migrations, "MIGRATIONS", (*migrations.MIGRATIONS, broken))
    monkeypatch.setattr(migrations, "LATEST", LATEST + 1)

    with pytest.raises(StoreError, match=f"migration v{LATEST + 1} failed"):
        ConversationStore.open(path)

    assert query(path, "SELECT MAX(version) FROM schema_migrations") == [(LATEST,)]
    assert query(path, "SELECT name FROM sqlite_master WHERE name = 'half_done'") == []


# --- restart and canonical history -------------------------------------------------


@pytest.mark.anyio
async def test_after_a_restart_the_next_request_carries_the_same_history(tmp_path):
    path = tmp_path / "chat.db"
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding(), t)
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation("be brief").id
        await ask(store, adapter, conversation_id, "first")
        await ask(store, adapter, conversation_id, "second")
        before = store.history(conversation_id)

    with ConversationStore.open(path) as store:
        assert store.history(conversation_id) == before
        await ask(store, adapter, conversation_id, "third")

    assert t.bodies[2]["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "fixture reply 1"},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "fixture reply 2"},
        {"role": "user", "content": "third"},
    ]


@pytest.mark.anyio
async def test_failed_and_cancelled_retries_never_replace_the_answer(tmp_path):
    path = tmp_path / "chat.db"
    t = sequence(
        lambda: respond(answer_body("kept ", "answer")),
        lambda: respond(*BUSY),
        lambda: respond(streamed(sse(chunk("partial-sentinel")), hang=30)()),
    )
    adapter = adapter_for(make_binding(execution={"max_attempts_per_turn": 3}), t)
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        turn = await ask(store, adapter, conversation_id, "question")
        await retry(store, adapter, turn.id)
        cancelled = await retry(store, adapter, turn.id, cancel_on_text=True)

        assert cancelled.interrupted
        assert store.get_turn(turn.id).answer_text == "kept answer"
        assert store.history(conversation_id)[-1] == Message(Role.ASSISTANT, "kept answer")
        assert [a.status for a in store.attempts(turn.id)] == ["completed", "failed", "cancelled"]

    with raw(path) as conn:
        dump = "\n".join(conn.iterdump())
    assert "partial-sentinel" not in dump  # only the delivered character count is kept
    assert '"choices"' not in dump and '"stream"' not in dump  # no provider bodies


@pytest.mark.anyio
async def test_a_regenerated_answer_supersedes_and_the_old_one_stays_stored(tmp_path):
    path = tmp_path / "chat.db"
    t = sequence(lambda: respond(answer_body("answer one")), lambda: respond(answer_body("answer two")))
    adapter = adapter_for(make_binding(), t)
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        turn = await ask(store, adapter, conversation_id, "question")
        await retry(store, adapter, turn.id)

        assert store.history(conversation_id) == [
            Message(Role.USER, "question"),
            Message(Role.ASSISTANT, "answer two"),
        ]

    stored = query(path, "SELECT content FROM messages WHERE role = 'assistant' ORDER BY created_at")
    assert stored == [("answer one",), ("answer two",)]


@pytest.mark.anyio
async def test_an_unanswered_turn_is_kept_but_left_out_of_the_history(tmp_path):
    server = fake_chat_server()
    calls: list[object] = []

    def handler(request):
        calls.append(request)
        return respond(*BUSY) if len(calls) == 1 else server(request)

    t = transport(handler)
    adapter = adapter_for(make_binding(), t)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation_id = store.create_conversation().id
        await ask(store, adapter, conversation_id, "lost question")
        await ask(store, adapter, conversation_id, "second question")

        assert t.bodies[1]["messages"] == [{"role": "user", "content": "second question"}]
        assert store.history(conversation_id) == [
            Message(Role.USER, "second question"),
            Message(Role.ASSISTANT, "fixture reply 1"),
        ]
        [summary] = store.list_conversations()
        assert (summary.turns, summary.answered, summary.title) == (2, 1, "lost question")


def empty_completion(finish: str = "length") -> bytes:
    """A stream that finishes without a single content delta (seen live: reasoning used the whole output cap)."""
    return sse(chunk(reasoning_content="thinking..."), chunk(finish=finish),
               chunk(usage={"prompt_tokens": 5, "completion_tokens": 64}, choices=[]), "[DONE]")


@pytest.mark.anyio
async def test_a_completion_with_no_text_is_recorded_but_is_not_the_turns_answer(tmp_path):
    """T14: the attempt is complete (the provider finished), the turn is not answered, and a retry may answer it."""
    path = tmp_path / "chat.db"
    t = sequence(lambda: respond(empty_completion()), lambda: respond(answer_body("real ", "answer")))
    adapter = adapter_for(make_binding(), t)
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        turn = await ask(store, adapter, conversation_id, "question")

        [attempt] = store.attempts(turn.id)
        assert (attempt.status, attempt.finish_reason, attempt.delivered_chars, attempt.interrupted) == (
            "completed", "length", 0, False)
        assert (turn.answer_text, turn.answer_message_id, turn.answer_attempt_id) == (None, None, None)
        assert store.answer_check(attempt.id) is None
        assert store.history(conversation_id) == []  # no blank assistant message reaches a later prompt
        assert store.exchanges(conversation_id) == []
        [summary] = store.list_conversations()
        assert (summary.turns, summary.answered) == (1, 0)

        result = await retry(store, adapter, turn.id)
        assert result.has_answer
        assert store.get_turn(turn.id).answer_text == "real answer"
        assert store.history(conversation_id) == [Message(Role.USER, "question"), Message(Role.ASSISTANT, "real answer")]
        assert [a.status for a in store.attempts(turn.id)] == ["completed", "completed"]
    assert query(path, "SELECT COUNT(*) FROM messages WHERE role = 'assistant'") == [(1,)]


@pytest.mark.anyio
async def test_two_empty_completions_spend_the_ceiling(tmp_path):
    t = sequence(lambda: respond(empty_completion()), lambda: respond(empty_completion("stop")),
                 lambda: respond(answer_body("never sent")))
    adapter = adapter_for(make_binding(), t)  # max_attempts_per_turn 2
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation_id = store.create_conversation().id
        turn = await ask(store, adapter, conversation_id, "question")
        await retry(store, adapter, turn.id)
        with pytest.raises(AttemptCeilingReached):
            turn_for(store, adapter, store.get_turn(turn.id)).dispatch()
        assert store.get_turn(turn.id).answer_text is None and t.count == 2
        assert [a.status for a in store.attempts(turn.id)] == ["completed", "completed"]


# --- finality, enforced by the code and by the database ------------------------------


@pytest.mark.anyio
async def test_a_finished_attempt_cannot_be_rewritten(tmp_path):
    path = tmp_path / "chat.db"
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        record = store.admit_turn(conversation_id, "question", adapter.binding)
        stream = turn_for(store, adapter, record).dispatch()
        await drain(stream)

        with pytest.raises(StoreError, match="not a dispatched attempt"):
            store.record_outcome(record.id, stream.result)  # a late duplicate outcome

    with pytest.raises(sqlite3.IntegrityError, match="attempt already finished"):
        query(path, "UPDATE attempts SET status = 'failed' WHERE id = ?", (stream.attempt_id,))


@pytest.mark.anyio
async def test_the_database_refuses_an_answer_without_a_completed_attempt_of_that_turn(tmp_path):
    path = tmp_path / "chat.db"
    t = sequence(lambda: respond(answer_body("ok")), lambda: respond(*BUSY))
    adapter = adapter_for(make_binding(), t)
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        answered = await ask(store, adapter, conversation_id, "answered")
        failed = await ask(store, adapter, conversation_id, "failed")
        turn_for(store, adapter, store.get_turn(failed.id)).dispatch()  # dispatched, never finished

    attempts = dict(query(path, "SELECT status, id FROM attempts WHERE turn_id = ?", (failed.id,)))
    [(completed_elsewhere,)] = query(path, "SELECT id FROM attempts WHERE turn_id = ?", (answered.id,))
    for attempt_id in (attempts["failed"], attempts["dispatched"], completed_elsewhere):
        with pytest.raises(sqlite3.IntegrityError, match="without a completed attempt"):
            query(
                path,
                "INSERT INTO messages (id, conversation_id, turn_id, role, content, attempt_id, created_at) "
                "VALUES ('msg_x', ?, ?, 'assistant', 'injected', ?, 'now')",
                (conversation_id, failed.id, attempt_id),
            )
    [(user_message,)] = query(path, "SELECT id FROM messages WHERE turn_id = ? AND role = 'user'", (failed.id,))
    with pytest.raises(sqlite3.IntegrityError, match="answer must be an assistant message"):
        query(path, "UPDATE turns SET answer_message_id = ? WHERE id = ?", (user_message, failed.id))


# --- counting ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_stored_counts_keep_method_and_exactness_and_unknown_stays_null(tmp_path):
    path = tmp_path / "chat.db"
    reporting = adapter_for(make_binding(capabilities={"stream_usage": "supported"}), transport(fake_chat_server()))
    silent = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        reported = await ask(store, reporting, conversation_id, "with usage")
        unreported = await ask(store, silent, conversation_id, "without usage")

        [with_usage] = store.attempts(reported.id)
        [without_usage] = store.attempts(unreported.id)
        assert with_usage.input_tokens == TokenCount(11, "provider_reported", Exactness.ESTIMATE)
        assert with_usage.output_tokens == TokenCount(3, "provider_reported", Exactness.ESTIMATE)
        assert (without_usage.input_tokens, without_usage.output_tokens) == (None, None)

    # A count without its exactness is refused by the database, even with a method.
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        query(
            path,
            "INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid, input_tokens, "
            "input_tokens_method) VALUES ('att_x', ?, 9, 'dispatched', 'now', 'host', 1, 5, 'provider_reported')",
            (reported.id,),
        )


@pytest.mark.anyio
async def test_a_dispatch_is_recorded_before_any_request_and_counts_after_a_restart(tmp_path):
    path = tmp_path / "chat.db"
    t = transport(fake_chat_server())
    with ConversationStore.open(path) as store:
        adapter = adapter_for(make_binding(), t)  # ceiling 2
        record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
        turn_for(store, adapter, record).dispatch()  # the process dies before the request goes out
        assert [a.status for a in store.attempts(record.id)] == ["dispatched"]

    seen_at_dispatch: list[int] = []

    class Spy(StoreRecorder):
        def attempt_dispatched(self, request, context):
            seen_at_dispatch.append(t.count)
            super().attempt_dispatched(request, context)

    with ConversationStore.open(path) as store:
        # The config now allows more attempts; the turn keeps the budget it was admitted with.
        adapter = adapter_for(make_binding(execution={"max_attempts_per_turn": 5}), t)
        record = store.get_turn(record.id)
        turn = turn_for(store, adapter, record, recorder=Spy(store))
        await drain(turn.dispatch())
        with pytest.raises(AttemptCeilingReached, match=r"\(2/2\)"):
            turn.dispatch()

        assert seen_at_dispatch == [0] and t.count == 1
        assert [a.status for a in store.attempts(record.id)] == ["dispatched", "completed"]
        assert store.get_turn(record.id).attempts == 2


@pytest.mark.anyio
async def test_if_the_dispatch_cannot_be_recorded_nothing_is_sent(tmp_path):
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding(), t)
    store = ConversationStore.open(tmp_path / "chat.db")
    record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
    turn = turn_for(store, adapter, record)
    store.close()

    with pytest.raises(StoreError):
        turn.dispatch()
    assert (t.count, turn.attempts_used) == (0, 0)


@pytest.mark.anyio
async def test_an_outcome_that_cannot_be_recorded_is_an_error_not_silence(tmp_path):
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    store = ConversationStore.open(tmp_path / "chat.db")
    record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
    stream = turn_for(store, adapter, record).dispatch()
    store.close()

    with pytest.raises(StoreError):
        await drain(stream)
    assert stream.result.text == "fixture reply 1"


def test_turn_order_holds_across_two_connections(tmp_path):
    path = tmp_path / "chat.db"
    binding = make_binding()
    with ConversationStore.open(path) as a, ConversationStore.open(path) as b:
        conversation_id = a.create_conversation().id
        for i in range(4):
            (a if i % 2 == 0 else b).admit_turn(conversation_id, f"m{i}", binding)
        assert (a.last_turn(conversation_id).seq, b.last_turn(conversation_id).user_text) == (4, "m3")

    rows = query(path, "SELECT t.seq, m.content FROM turns t JOIN messages m ON m.turn_id = t.id ORDER BY t.seq")
    assert rows == [(1, "m0"), (2, "m1"), (3, "m2"), (4, "m3")]


# --- privacy ---------------------------------------------------------------------


def mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


@posix_only
@pytest.mark.anyio
async def test_database_files_are_readable_only_by_their_owner(tmp_path):
    path = tmp_path / "private" / "chat.db"
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        await ask(store, adapter, store.create_conversation().id, "something personal")
        files = [path, path.with_name("chat.db-wal"), path.with_name("chat.db-shm")]
        assert {f: mode(f) for f in files} == {f: 0o600 for f in files}
    assert mode(path.parent) == 0o700


@posix_only
def test_an_existing_database_is_made_private(tmp_path):
    path = tmp_path / "chat.db"
    ConversationStore.open(path).close()
    os.chmod(path, 0o644)

    ConversationStore.open(path).close()

    assert mode(path) == 0o600


# --- abandoned attempts --------------------------------------------------------------


@posix_only
@pytest.mark.anyio
async def test_an_attempt_whose_process_died_is_abandoned_and_still_counts(tmp_path):
    path = tmp_path / "chat.db"
    crash_mid_attempt(path)
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))

    with ConversationStore.open(path) as store:
        record = store.last_turn(store.latest_conversation().id)
        [abandoned] = store.attempts(record.id)
        assert (abandoned.status, abandoned.interrupted, abandoned.finished_at) == ("abandoned", None, None)
        assert record.attempts == 1

        turn = turn_for(store, adapter, record)
        await drain(turn.dispatch())
        with pytest.raises(AttemptCeilingReached, match=r"\(2/2\)"):
            turn.dispatch()
        assert store.get_turn(record.id).answer_text == "fixture reply 1"


@posix_only
@pytest.mark.anyio
async def test_an_attempt_of_a_running_process_is_not_abandoned(tmp_path):
    path = tmp_path / "chat.db"
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
        stream = turn_for(store, adapter, record).dispatch()

        with ConversationStore.open(path) as second_window:
            assert [a.status for a in second_window.attempts(record.id)] == ["dispatched"]

        await drain(stream)
        assert [a.status for a in store.attempts(record.id)] == ["completed"]


@posix_only
@pytest.mark.anyio
async def test_a_late_outcome_cannot_revive_an_abandoned_attempt(tmp_path):
    path = tmp_path / "chat.db"
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
        stream = turn_for(store, adapter, record).dispatch()
        query(path, "UPDATE attempts SET owner_pid = ? WHERE id = ?", (finished_pid(), stream.attempt_id))
        ConversationStore.open(path).close()  # another process starts and finds the owner gone

        with pytest.raises(StoreError, match="not a dispatched attempt"):
            await drain(stream)
        assert store.get_turn(record.id).answer_text is None
        assert [a.status for a in store.attempts(record.id)] == ["abandoned"]


def test_an_attempt_owned_on_another_machine_is_left_unknown(tmp_path):
    path = tmp_path / "chat.db"
    adapter = adapter_for(make_binding(), transport(fake_chat_server()))
    with ConversationStore.open(path) as store:
        record = store.admit_turn(store.create_conversation().id, "question", adapter.binding)
        stream = turn_for(store, adapter, record).dispatch()
    query(path, "UPDATE attempts SET owner_host = 'elsewhere', owner_pid = ? WHERE id = ?",
          (finished_pid(), stream.attempt_id))

    with ConversationStore.open(path) as store:
        assert [a.status for a in store.attempts(record.id)] == ["dispatched"]


# --- migration v2 (T6) ---------------------------------------------------------------


def test_a_v1_database_upgrades_in_place_and_keeps_its_conversations(tmp_path):
    path = tmp_path / "chat.db"
    make_v1_database(path)

    with ConversationStore.open(path) as store:
        assert store.history("conv_v1") == [Message(Role.USER, "old question"), Message(Role.ASSISTANT, "old answer")]
        legacy = store.get_turn("turn_v1")
        assert (legacy.context, legacy.attempts) == (None, 1)
        conversation = store.get_conversation("conv_v1")
        assert (conversation.project, conversation.memory_enabled) == (None, True)  # v5 (T9) defaults
        assert store.attempts("turn_v1")[0].admitted_input is None

    assert query(path, "SELECT version FROM schema_migrations ORDER BY version") == [
        (v,) for v in range(1, LATEST + 1)
    ]


def test_the_database_refuses_an_incomplete_policy_or_count(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path) as store:
        conversation_id = store.create_conversation().id
        record = store.admit_turn(conversation_id, "question", make_binding())

    with pytest.raises(sqlite3.IntegrityError, match="needs a working limit and a margin"):
        query(
            path,
            "INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, max_output_tokens, "
            "attempt_deadline_s, working_limit_tokens, destination, created_at) "
            "VALUES ('turn_x', ?, 9, 'b', 'm', 2, 64, 5, 4096, 'local', 'now')",
            (conversation_id,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="needs its method and exactness"):
        query(
            path,
            "INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid, admitted_input_tokens, "
            "admitted_input_method) VALUES ('att_x', ?, 9, 'dispatched', 'now', 'h', 1, 50, 'utf8_bytes')",
            (record.id,),
        )


def test_a_turns_policy_reserves_its_own_output_cap(tmp_path):
    binding = make_binding()
    mismatched = dataclasses.replace(binding.context_policy(), reserve_tokens=1)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation_id = store.create_conversation().id
        with pytest.raises(StoreError, match="reserve"):
            store.admit_turn(conversation_id, "question", binding, context=mismatched)


@pytest.mark.anyio
async def test_a_web_turns_coverage_is_stored_as_json_and_reads_back(tmp_path):
    from chat_harness.context import pack_context
    from chat_harness.search.coverage import Coverage
    from chat_harness.storage.store import WebRecord
    from test_web_api import candidates, policy, words

    message = "What is the population of Zorvale?"
    web_turn = candidates("Zorvale counted 13500 souls", "nothing about it")
    pack = await pack_context(words, policy(evidence=2048), system=None, history=(), current=message,
                              web=web_turn)
    assert pack.coverage is not None and pack.coverage.passages == len(pack.evidence)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation = store.create_conversation(web_mode="on")
        record = store.admit_turn(conversation.id, message, make_binding(), web=WebRecord.of(pack))
        stored = store.get_turn(record.id).web
        assert stored.coverage == pack.coverage.to_dict()
        assert Coverage.from_dict(stored.coverage) == pack.coverage
        row = store._conn.execute("SELECT coverage FROM turn_web WHERE turn_id = ?", (record.id,)).fetchone()
        assert row[0] is not None

        bare = store.admit_turn(store.create_conversation().id, "question", make_binding())
        assert bare.web is None


def test_deleted_conversation_operations_raise_and_missing_verification_returns_none(tmp_path):
    from chat_harness.storage.store import ConversationDeleted
    from chat_harness.storage.verification import VerificationStore

    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        cid = store.create_conversation().id
        store.delete_conversation(cid)
        for fn in (
            lambda: store.set_archived(cid, True),
            lambda: store.set_memory_enabled(cid, False),
            lambda: store.set_web_mode(cid, "on"),
            lambda: store.grant(cid, "api.example.invalid"),
            lambda: store.admit_turn(cid, "hi", make_binding()),
        ):
            with pytest.raises(ConversationDeleted):
                fn()
        assert VerificationStore(store).get("verify_missing") is None
