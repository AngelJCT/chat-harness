"""v18 (plan 2026-11-08): the allowed values of answer_flags.kind and evidence.kind are listed in code, not in
the schema, so a new kind needs no table rebuild. The writers refuse a kind the code does not list."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from chat_harness.grounding import FLAG_KINDS, Check, Flag
from chat_harness.storage import migrations
from chat_harness.storage.evidence import EVIDENCE_KINDS, write_check
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore


def test_the_schema_no_longer_lists_the_kinds(tmp_path):
    ConversationStore.open(tmp_path / "chat.db").close()
    with closing(sqlite3.connect(tmp_path / "chat.db")) as db:
        for table in ("answer_flags", "evidence"):
            sql = db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
            assert "CHECK (kind != '')" in sql and "kind IN" not in sql, table
    assert migrations.LATEST >= 18 and FLAG_KINDS >= {"unsent_link"}
    assert EVIDENCE_KINDS == {"page", "snippet", "file"}  # "file" (T21) was added in code, with no rebuild


def test_a_flag_kind_the_code_does_not_list_is_refused_before_anything_is_written(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conn = store._conn
        with pytest.raises(StoreError, match="unknown flag kind 'made_up'"):
            write_check(conn, "att_fixture", Check(1, 0, 1, 0, (Flag(0, 4, "made_up", "synthetic"),)))
        assert conn.execute("SELECT COUNT(*) FROM answer_checks").fetchone()[0] == 0
