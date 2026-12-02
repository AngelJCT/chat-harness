"""The whole store exported as a copy and a JSONL dump (plan 2026-11-08 step 9.1). Synthetic content."""

from __future__ import annotations

import json
import sqlite3
import stat
from contextlib import closing

import pytest

from chat_harness import cli
from chat_harness.export import ExportRefused, export_store
from chat_harness.storage.memory import MemoryStore
from chat_harness.storage.store import ConversationStore
from chat_harness.storage import migrations


def filled(path) -> str:
    with ConversationStore.open(path, synthetic=True) as store:
        conversation = store.create_conversation("be brief").id
        MemoryStore(store).remember("The Zorvale ferry has 42 berths.", kind="note")
        return conversation


def test_the_export_is_an_openable_copy_and_a_dump_of_every_row(tmp_path):
    db = tmp_path / "chat.db"
    conversation = filled(db)
    before = db.read_bytes()
    copy, dump, counts = export_store(db, tmp_path / "out", stamp="20261112T000000Z")
    assert (copy.name, dump.name) == ("store-20261112T000000Z.db", "store-20261112T000000Z.jsonl")
    assert db.read_bytes() == before  # read, never changed
    for written in (copy, dump):
        assert stat.S_IMODE(written.stat().st_mode) == 0o600  # every conversation's text: owner only

    lines = [json.loads(line) for line in dump.read_text(encoding="utf-8").splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["chat_harness_store"] is True and header["schema_version"] == migrations.LATEST
    assert "conversations" in header["tables"] and "memory_items" in header["tables"]
    assert not [t for t in header["tables"] if t.startswith("memory_fts")]  # the index is derived, not dumped
    assert sum(counts.values()) == len(rows) and counts["conversations"] == 1 and counts["memory_items"] == 1
    assert [r["row"]["id"] for r in rows if r["table"] == "conversations"] == [conversation]
    assert [r["row"]["name"] for r in rows if r["table"] == "store_marks"] == ["synthetic"]
    with closing(sqlite3.connect(db)) as conn:  # every ordinary table's row count, against the store itself
        for table, n in counts.items():
            assert conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] == n

    with ConversationStore.open(copy) as restored:  # the copy opens as a store, with what the original held
        assert restored.synthetic and restored.get_conversation(conversation).system_prompt == "be brief"
        assert [m.original_text for m in MemoryStore(restored).items()] == ["The Zorvale ferry has 42 berths."]


def test_the_export_writes_over_nothing_and_needs_a_store(tmp_path):
    db = tmp_path / "chat.db"
    filled(db)
    export_store(db, tmp_path / "out", stamp="same")
    with pytest.raises(ExportRefused, match="already exists"):
        export_store(db, tmp_path / "out", stamp="same")
    with pytest.raises(ExportRefused, match="no store at"):
        export_store(tmp_path / "missing.db", tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["store-same.db", "store-same.jsonl"]


def test_the_command_says_where_the_files_are_and_what_they_hold(tmp_path, capsys):
    db = tmp_path / "chat.db"
    filled(db)
    assert cli.main(["export", "--db", str(db), "--out", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert "copied the store to" in said and "every conversation's text" in said and "--db " in said
    assert cli.main(["export", "--db", str(tmp_path / "missing.db"), "--out", str(tmp_path / "out")]) == 2


def test_export_handles_hash_in_path_cleans_partials_and_refuses_deleted_markdown(tmp_path, monkeypatch):
    from chat_harness import export as export_mod
    from chat_harness.export import conversation_markdown

    hashed = tmp_path / "dir#1"
    hashed.mkdir()
    db = hashed / "chat#1.db"
    cid = filled(db)
    out = tmp_path / "out#1"
    copy_path, dump_path, _ = export_store(db, out, stamp="20261130T000000Z")
    assert copy_path.is_file() and dump_path.is_file()

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(export_mod.json, "dumps", boom)
    with pytest.raises(ExportRefused, match="could not be exported"):
        export_store(db, out, stamp="20261130T000001Z")
    assert not (out / "store-20261130T000001Z.db").exists()
    assert not (out / "store-20261130T000001Z.jsonl").exists()

    with ConversationStore.open(db, synthetic=True) as store:
        store.delete_conversation(cid)
        with pytest.raises(ExportRefused):
            conversation_markdown(store, cid, exported_at="2026-11-30T00:00:00Z")
        with pytest.raises(ExportRefused):
            conversation_markdown(store, "conv_missing", exported_at="2026-11-30T00:00:00Z")
