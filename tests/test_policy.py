"""Data policy (T5): which bindings are local, and how grants gate external turns in the store."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from chat_harness.domain import ConfigError
from chat_harness.policy import DestinationNotGranted, destination_of
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore, StoreRecorder
from chat_harness.turn import Turn
from support import adapter_for, fake_chat_server, make_binding, transport

LOOPBACK_LLAMA = {"llama_server": {"base_url": "http://127.0.0.1:8080"}}


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8080/v1", "http://127.5.5.5/v1", "http://localhost:1234/v1", "http://[::1]:8080/v1",
    "http://LOCALHOST/v1",
])
def test_literal_loopback_hosts_are_local(url):
    assert destination_of(make_binding(connection={"base_url": url})).label == "local"


@pytest.mark.parametrize("url, host", [
    ("https://openrouter.ai/api/v1", "openrouter.ai"),
    ("http://192.168.1.20:8080/v1", "192.168.1.20"),  # a LAN server is external
    ("http://localhost.example.com/v1", "localhost.example.com"),
    ("http://0.0.0.0:8080/v1", "0.0.0.0"),
])
def test_every_other_host_is_external(url, host):
    assert destination_of(make_binding(connection={"base_url": url})).host == host


def test_a_llama_binding_is_local_only_when_both_urls_are_loopback():
    local = make_binding(connection={"base_url": "http://localhost:8080/v1"}, **LOOPBACK_LLAMA)
    split = make_binding(connection={"base_url": "http://127.0.0.1:8080/v1"},
                         llama_server={"base_url": "http://10.0.0.5:8080"})

    assert destination_of(local).local
    with pytest.raises(ConfigError, match="more than one host"):
        destination_of(split)


def test_grants_gate_external_turns_in_the_store(tmp_path):
    hosted, local = make_binding("hosted"), make_binding("local", connection={"base_url": "http://127.0.0.1:9/v1"})
    with ConversationStore.open(tmp_path / "chat.db") as store:
        started_local = store.create_conversation().id
        store.admit_turn(started_local, "first", local)
        with pytest.raises(DestinationNotGranted):
            store.admit_turn(started_local, "second", hosted)

        assert store.grant(started_local, "fixture.invalid") == store.grant(started_local, "fixture.invalid")
        store.admit_turn(started_local, "second", hosted)
        assert store.revoke(started_local, "fixture.invalid") is True
        assert store.revoke(started_local, "fixture.invalid") is False
        with pytest.raises(DestinationNotGranted):
            store.admit_turn(started_local, "third", hosted)

        started_hosted = store.create_conversation().id
        store.admit_turn(started_hosted, "first", hosted)
        [grant] = store.grants(started_hosted)
        assert grant.granted_by == "first_turn"
        assert [t.destination for t in store.turns(started_local)] == ["local", "fixture.invalid"]


def test_the_database_enforces_grants_and_their_history(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path) as store:
        conversation = store.create_conversation().id
        turn = store.admit_turn(conversation, "first", make_binding("hosted"))
        store.revoke(conversation, "fixture.invalid")

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="external attempt without an active grant"):
            conn.execute("INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid) "
                         "VALUES ('att_x', ?, 1, 'dispatched', 'now', 'h', 1)", (turn.id,))
        insert_turn = ("INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, "
                       "max_output_tokens, attempt_deadline_s, destination, created_at) "
                       "VALUES ('turn_x', ?, 2, 'b', 'm', 2, 64, 5, ?, 'now')")
        with pytest.raises(sqlite3.IntegrityError, match="external turn without an active grant"):
            conn.execute(insert_turn, (conversation, "fixture.invalid"))
        with pytest.raises(sqlite3.IntegrityError, match="records its destination"):
            conn.execute(insert_turn, (conversation, None))
        with pytest.raises(sqlite3.IntegrityError, match="can only be revoked, once"):
            conn.execute("UPDATE conversation_grants SET revoked_at = 'later'")
        with pytest.raises(sqlite3.IntegrityError, match="can only be revoked, once"):
            conn.execute("UPDATE conversation_grants SET revoked_at = NULL")


def test_a_dispatch_after_a_revoke_is_refused(tmp_path):
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding("hosted"), t)
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation = store.create_conversation().id
        record = store.admit_turn(conversation, "first", adapter.binding)
        store.revoke(conversation, "fixture.invalid")
        turn = Turn(adapter, [], conversation_id=conversation, turn_id=record.id, recorder=StoreRecorder(store))

        with pytest.raises(StoreError, match="external attempt without an active grant"):
            turn.dispatch()
    assert t.count == 0
