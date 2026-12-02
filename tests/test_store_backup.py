"""A store is copied before an upgrade, and never upgraded without its copy (Angel, 2026-11-09:
"automatic, kept"). Synthetic stores; no provider is involved."""

from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import closing

import pytest

from chat_harness import cli
from chat_harness.storage import migrations
from chat_harness.storage import store as store_module
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore

OLD = 14


def older_store(path, version=OLD) -> str:
    """A store at schema `version` holding one conversation, written by the code of that version's schema."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:version])
        m.setattr(migrations, "LATEST", version)
        with ConversationStore.open(path) as store, store._tx() as tx:
            tx.execute("INSERT INTO conversations (id, system_prompt, created_at, updated_at) "
                       "VALUES ('conv_old', 'synthetic system prompt', 'fixture', 'fixture')")
            return "conv_old"


def schema(path) -> int:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]


def test_an_upgrade_copies_the_store_first_and_keeps_the_copy(tmp_path):
    path = tmp_path / "chat.db"
    cid = older_store(path)
    with ConversationStore.open(path) as store:
        copy = store.backup
        assert copy is not None and copy.parent == tmp_path
        assert copy.name.startswith(f"chat.db.backup-v{OLD}-") and copy.suffix == ".db"
        assert store.get_conversation(cid) is not None
    assert stat.S_IMODE(os.stat(copy).st_mode) == 0o600
    assert schema(copy) == OLD  # the copy is the store as it was
    assert schema(path) == migrations.LATEST
    with closing(sqlite3.connect(copy)) as db:
        assert db.execute("SELECT id FROM conversations").fetchall() == [(cid,)]
    with ConversationStore.open(path) as again:  # nothing left to upgrade: no second copy
        assert again.backup is None
    assert sorted(p.name for p in tmp_path.glob("chat.db.backup-*")) == [copy.name]


def test_a_new_or_current_store_is_not_copied(tmp_path):
    with ConversationStore.open(tmp_path / "new.db") as store:
        assert store.backup is None
    with ConversationStore.open(tmp_path / "new.db") as store:
        assert store.backup is None
    with ConversationStore.open(":memory:") as store:
        assert store.backup is None
    assert list(tmp_path.glob("*.backup-*")) == []


def test_two_upgrades_in_the_same_second_never_overwrite_a_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_stamp", lambda: "20261109T000000Z")
    first, second = tmp_path / "a" / "chat.db", tmp_path / "b" / "chat.db"
    older_store(first)
    taken = first.with_name(f"chat.db.backup-v{OLD}-20261109T000000Z.db")
    taken.write_bytes(b"an earlier copy")
    with ConversationStore.open(first) as store:
        assert store.backup == first.with_name(f"chat.db.backup-v{OLD}-20261109T000000Z-2.db")
    assert taken.read_bytes() == b"an earlier copy"
    older_store(second)
    with ConversationStore.open(second) as store:
        assert store.backup.name == f"chat.db.backup-v{OLD}-20261109T000000Z.db"


def test_no_copy_means_no_upgrade(tmp_path, monkeypatch):
    path = tmp_path / "chat.db"
    older_store(path)
    real_open = os.open

    def refuse_copies(name, flags, mode=0o777):  # as a full or read-only disk would, for the copy only
        if ".backup-" in str(name):
            raise PermissionError(13, "Permission denied")
        return real_open(name, flags, mode)

    monkeypatch.setattr(os, "open", refuse_copies)
    with pytest.raises(StoreError, match=f"before upgrading it from v{OLD}.*not upgraded"):
        ConversationStore.open(path)
    assert schema(path) == OLD


def test_the_cli_says_where_the_copy_is_and_that_deletes_do_not_reach_it(tmp_path, capsys):
    path = tmp_path / "chat.db"
    older_store(path)
    with cli.open_store(path) as store:
        copy = store.backup
    err = capsys.readouterr().err
    assert str(copy) in err and f"schema v{migrations.LATEST}" in err
    assert "Deleting a conversation does not reach that copy" in err
    with cli.open_store(path):
        pass
    assert capsys.readouterr().err == ""


def test_backup_before_upgrade_writes_delete_mode_copy_and_cleans_up_on_error(tmp_path, monkeypatch):
    path = tmp_path / "chat.db"
    older_store(path)
    with closing(sqlite3.connect(path)) as conn:
        backup = store_module.backup_before_upgrade(conn, path)
    assert backup is not None and backup.is_file()
    with closing(sqlite3.connect(backup)) as bconn:
        assert bconn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"

    path2 = tmp_path / "chat2.db"
    older_store(path2)
    real_connect = store_module.sqlite3.connect

    class FailingConn(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if "journal_mode" in str(sql):
                raise sqlite3.OperationalError("simulated pragma failure")
            return super().execute(sql, *args, **kwargs)

    def fake_connect(target, *args, **kwargs):
        if ".backup-" in str(target):
            return real_connect(target, *args, factory=FailingConn, **kwargs)
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(store_module.sqlite3, "connect", fake_connect)
    with closing(sqlite3.connect(path2)) as conn2:
        with pytest.raises(StoreError, match="cannot copy the store"):
            store_module.backup_before_upgrade(conn2, path2)
    assert list(tmp_path.glob("chat2.db.backup-*")) == []
