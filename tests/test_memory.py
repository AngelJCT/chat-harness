"""Explicit memory (T9) in the store: revisions, forgetting, triggers, retrieval, and packing."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from chat_harness.context import pack_context
from chat_harness.domain import ContextPolicy, Exactness, Message, Role, TokenCount
from chat_harness.memory import (
    InvalidMemory,
    MemoryConflict,
    MemoryForgotten,
    MemoryOff,
    UnknownMemory,
    match_query,
    with_attachment,
)
from chat_harness.storage.memory import MemoryStore
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio


@pytest.fixture
def store(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as s:
        yield s


@pytest.fixture
def memory(store):
    return MemoryStore(store)


def raw(store: ConversationStore, sql: str, params=()) -> None:
    store._conn.execute(sql, params)


# --- remember, edit, revisions ------------------------------------------------------------


def test_every_change_writes_a_whole_revision_and_keeps_the_identity(memory):
    item = memory.remember("My laptop has 24 GB of unified memory", kind="environment_fact", language="en",
                           aliases=["RAM", "memoria"])
    edited = memory.edit(item.id, revision=1, text="My laptop has 36 GB of unified memory",
                         aliases=["RAM", "memoria unificada"])

    assert (edited.id, edited.revision, edited.provenance) == (item.id, 2, "explicit_user_statement")
    assert [(r.revision, r.reason, r.payload) for r in memory.revisions(item.id)] == [
        (1, "remember", {"kind": "environment_fact", "project": None, "original_language": "en",
                         "original_text": "My laptop has 24 GB of unified memory", "canonical_text_en": None,
                         "aliases": ["RAM", "memoria"], "canonical_derived": False, "aliases_derived": False}),
        (2, "edit", {"kind": "environment_fact", "project": None, "original_language": "en",
                     "original_text": "My laptop has 36 GB of unified memory", "canonical_text_en": None,
                     "aliases": ["RAM", "memoria unificada"], "canonical_derived": False, "aliases_derived": False}),
    ]


def test_an_edit_from_a_stale_revision_is_refused(memory):
    item = memory.remember("first wording")
    memory.edit(item.id, revision=1, text="second wording")

    with pytest.raises(MemoryConflict, match="is at revision 2, not 1"):
        memory.edit(item.id, revision=1, text="a late correction")
    assert memory.get(item.id).original_text == "second wording"


def test_changing_the_text_drops_derived_canonical_text_and_aliases_unless_given_again(memory):
    item = memory.remember("certificado de salud del perro", language="es",
                           canonical_en="the dog's health certificate", aliases=["health certificate"])

    kept = memory.edit(item.id, revision=1, kind="decision")
    assert (kept.canonical_text_en, kept.aliases) == ("the dog's health certificate", ("health certificate",))

    moved = memory.edit(item.id, revision=2, text="certificado de vacunas del perro")
    assert (moved.canonical_text_en, moved.aliases, moved.original_language) == (None, (), "es")

    supplied = memory.edit(item.id, revision=3, text="certificado de vacunas de la gata",
                           canonical_en="the cat's vaccination certificate", aliases=["vaccination certificate"])
    assert (supplied.canonical_text_en, supplied.aliases) == ("the cat's vaccination certificate",
                                                              ("vaccination certificate",))


def test_an_edit_that_changes_nothing_writes_no_revision(memory):
    item = memory.remember("same text", aliases=["alias"])

    assert memory.edit(item.id, revision=1, text="  same text ", aliases=["alias"]).revision == 1
    assert len(memory.revisions(item.id)) == 1


def test_a_note_needs_text_and_a_known_kind_and_language_tag(memory):
    for call, message in (
        (lambda: memory.remember("   "), "needs text"),
        (lambda: memory.remember("x", kind="secret"), "kind 'secret' is not one of"),
        (lambda: memory.remember("x", language="spanish please"), "not a language tag"),
    ):
        with pytest.raises(InvalidMemory, match=message):
            call()
    assert memory.items() == []


def test_remembering_from_a_conversation_with_memory_off_is_refused(store, memory):
    off = store.create_conversation(memory_enabled=False)

    with pytest.raises(MemoryOff):
        memory.remember("not kept", source_conversation_id=off.id)
    with pytest.raises(sqlite3.Error, match="memory is off for the source conversation"):
        raw(store, "INSERT INTO memory_items (id, kind, original_text, provenance, source_conversation_id, status, "
                   "revision, created_at, updated_at) VALUES ('mem_x', 'note', 'x', 'explicit_user_statement', ?, "
                   "'active', 1, 't', 't')", (off.id,))
    assert memory.items() == []


def test_memory_ids_resolve_from_a_unique_prefix(memory):
    item = memory.remember("a note")

    assert memory.resolve(item.id) == item.id
    assert memory.resolve(item.id[:12]) == item.id
    with pytest.raises(UnknownMemory, match="at least 12 characters"):
        memory.resolve(item.id[:6])
    with pytest.raises(UnknownMemory, match="no memory"):
        memory.resolve("mem_00000000ffff")


# --- forgetting ------------------------------------------------------------------------------


def test_forgetting_redacts_the_memory_and_every_revision_and_is_final(memory):
    item = memory.remember("my locker code is in the blue notebook", canonical_en="x", aliases=["locker"])
    memory.edit(item.id, revision=1, text="my locker code is in the red notebook")

    forgotten = memory.forget(item.id)

    left = forgotten.item
    assert (left.status, left.revision, left.original_text, left.canonical_text_en, left.aliases) == (
        "deleted", 3, None, None, ())
    assert left.deleted_at is not None and left.kind == "note"
    assert [(r.reason, r.payload) for r in memory.revisions(item.id)] == [
        ("remember", None), ("edit", None), ("forget", None)]
    assert memory.retrieve("locker notebook", project=None) == []
    assert memory._conn.execute("SELECT COUNT(*) FROM memory_fts").fetchone()[0] == 0  # no empty row left behind
    for again in (lambda: memory.forget(item.id), lambda: memory.edit(item.id, revision=3, text="back")):
        with pytest.raises(MemoryForgotten):
            again()


def test_a_forgotten_note_leaves_no_copy_in_the_database_files(tmp_path):
    path = tmp_path / "chat.db"
    secret = "zanzibarite-7731 is my backup phrase"
    with ConversationStore.open(path) as store:
        memory = MemoryStore(store)
        for i in range(40):  # enough rows that the index has more than one leaf
            memory.remember(f"filler note {i} about cats and gardens")
        item = memory.remember(secret, aliases=["zanzibarite-7731"])
        memory.edit(item.id, revision=1, canonical_en=f"English: {secret}")
        store.checkpoint()
        assert _occurrences(path, b"zanzibarite") > 0  # the control: the text is on disk before forgetting

        forgotten = memory.forget(item.id)

    assert forgotten.log_truncated is True
    assert _occurrences(path, b"zanzibarite") == 0
    assert _occurrences(path, b"backup phrase") == 0


def _occurrences(path, needle: bytes) -> int:
    files = [path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")]
    return sum(f.read_bytes().count(needle) for f in files if f.exists())


def test_a_reader_holding_the_log_is_reported(tmp_path):
    path = tmp_path / "chat.db"
    with ConversationStore.open(path) as store:
        memory = MemoryStore(store)
        item = memory.remember("held text")
        store._conn.execute("PRAGMA busy_timeout = 50")  # the checkpoint waits this long for the reader
        with closing(sqlite3.connect(path, isolation_level=None)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM memory_items").fetchone()
            forgotten = memory.forget(item.id)
            reader.execute("COMMIT")

    assert forgotten.log_truncated is False


# --- database triggers ----------------------------------------------------------------------


@pytest.mark.parametrize("sql, message", [
    ("DELETE FROM memory_items", "forgotten, not deleted"),
    ("DELETE FROM memory_revisions", "revisions are kept"),
    ("UPDATE memory_items SET original_text = 'quiet change'", "needs the next revision"),
    ("UPDATE memory_items SET original_text = 'skip', revision = 3", "needs the next revision"),
    ("INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at) "
     "VALUES ((SELECT id FROM memory_items), 2, 'edit', '{}', 't');"
     "UPDATE memory_items SET project = 'elsewhere', revision = 2", "keeps its identity, scope"),
    ("UPDATE memory_revisions SET payload = NULL", "never edited"),
    ("UPDATE memory_revisions SET payload = '{}'", "never edited"),
    ("INSERT INTO memory_items (id, kind, original_text, provenance, status, revision, created_at, updated_at) "
     "VALUES ('mem_y', 'note', 'y', 'explicit_user_statement', 'active', 2, 't', 't')", "starts active at revision 1"),
])
def test_the_database_refuses_changes_that_bypass_revisions(store, memory, sql, message):
    memory.remember("guarded note")

    with pytest.raises(sqlite3.Error, match=message):
        store._conn.executescript(f"BEGIN; {sql}; COMMIT;")
    store._conn.execute("ROLLBACK")


def test_a_forgotten_memory_cannot_be_revived_in_the_database(store, memory):
    item = memory.remember("gone")
    memory.forget(item.id)

    with pytest.raises(sqlite3.Error, match="never edited"):
        raw(store, """UPDATE memory_revisions SET payload = '{"original_text": "gone"}' WHERE revision = 1""")

    raw(store, "INSERT INTO memory_revisions (memory_id, revision, reason, payload, created_at) "
               "VALUES (?, 3, 'edit', '{}', 't')", (item.id,))
    with pytest.raises(sqlite3.Error, match="cannot change"):
        raw(store, "UPDATE memory_items SET status = 'active', original_text = 'back', revision = 3, "
                   "deleted_at = NULL WHERE id = ?", (item.id,))


# --- synthetic stores ---------------------------------------------------------------------


def test_only_a_new_empty_store_can_be_marked_synthetic_and_the_mark_stays(tmp_path):
    with ConversationStore.open(tmp_path / "fixtures.db", synthetic=True) as store:
        assert store.synthetic
        with pytest.raises(sqlite3.Error, match="permanent"):
            raw(store, "DELETE FROM store_marks")
    with ConversationStore.open(tmp_path / "fixtures.db") as store:
        assert store.synthetic

    with ConversationStore.open(tmp_path / "real.db") as store:
        store.create_conversation()
    with pytest.raises(StoreError, match="only a new, empty store can be marked synthetic"):
        ConversationStore.open(tmp_path / "real.db", synthetic=True)
    with ConversationStore.open(tmp_path / "real.db") as store:
        assert not store.synthetic


# --- retrieval ------------------------------------------------------------------------------


def test_retrieval_covers_general_and_the_conversations_own_project_only(memory):
    general = memory.remember("the garden faces north")
    mine = memory.remember("the garden plan uses raised beds", project="garden")
    memory.remember("the garden of the office needs a permit", project="office")

    assert {m.id for m in memory.retrieve("garden", project="garden")} == {general.id, mine.id}
    assert [m.id for m in memory.retrieve("garden", project=None)] == [general.id]


def test_a_spanish_message_finds_an_english_note_only_through_its_alias(memory):
    with_alias = memory.remember("The dog needs a health certificate before the flight",
                                 aliases=["certificado de salud"])
    memory.remember("The cat needs a health certificate too")

    found = memory.retrieve("¿Qué necesita el perro? ¿Un certificado de salud?", project=None)
    assert [m.id for m in found] == [with_alias.id]


def test_accents_do_not_block_a_match(memory):
    accented = memory.remember("La reunión es en la biblioteca")
    plain = memory.remember("Cafe con leche")

    assert [m.id for m in memory.retrieve("reunion", project=None)] == [accented.id]
    assert [m.id for m in memory.retrieve("café", project=None)] == [plain.id]


def test_function_words_alone_match_nothing(memory):
    memory.remember("what is the plan for the week")

    assert match_query("what is the? ¿qué es el?") is None
    assert memory.retrieve("what is the", project=None) == []


def test_query_operators_in_a_message_are_plain_words(memory):
    note = memory.remember("NEAR the river")

    assert match_query('river OR "NOT" near*') == '"river" OR "not" OR "near"'
    assert [m.id for m in memory.retrieve("NOT near OR", project=None)] == [note.id]


def test_better_matches_come_first_and_duplicate_text_is_dropped(memory, monkeypatch):
    clock = iter(f"2026-10-25T00:00:0{i}.000+00:00" for i in range(10))
    monkeypatch.setattr("chat_harness.storage.memory._now", lambda: next(clock))
    weak = memory.remember("tea is fine")
    memory.remember("green tea with ginger in the morning")
    newer = memory.remember("Green tea with ginger in the morning ")

    found = memory.retrieve("green tea ginger", project=None)
    assert [m.id for m in found] == [newer.id, weak.id]  # of equal matches, the most recently changed

    weaker_but_newer = memory.remember("ginger biscuits")
    assert [m.id for m in memory.retrieve("green tea ginger", project=None)][:2] == [newer.id, weaker_but_newer.id]


def test_a_correction_is_reindexed_in_the_same_change(memory):
    item = memory.remember("the meeting is on Tuesday")
    memory.edit(item.id, revision=1, text="the meeting moved to Thursday")

    assert memory.retrieve("Tuesday", project=None) == []
    assert [m.revision for m in memory.retrieve("Thursday", project=None)] == [2]


# --- packing -----------------------------------------------------------------------------------


async def words(messages) -> TokenCount:
    return TokenCount(sum(len(m.content.split()) for m in messages), "fixture_words", Exactness.EXACT)


def policy(memory_limit: int | None, *, working: int = 200, soft: int | None = None) -> ContextPolicy:
    return ContextPolicy(working_limit_tokens=working, soft_limit_tokens=soft, safety_margin_tokens=0,
                         reserve_tokens=10, memory_limit_tokens=memory_limit)


async def test_memories_are_added_in_rank_order_until_the_first_that_does_not_fit(memory):
    first = memory.remember("alpha one")
    second = memory.remember("alpha two three four five six seven eight nine ten")
    third = memory.remember("alpha small")
    items = [first, second, third]
    first_and_third = len(with_attachment("q", [first, third]).split()) - 1  # the second is larger than the third

    pack = await pack_context(words, policy(first_and_third), system=None, history=[], current="q", memory=items)

    assert pack.memory == (first.ref,)  # the second does not fit, so the smaller third is not tried
    assert pack.messages[-1].content == with_attachment("q", [first])
    assert pack.memory_label() == f"{first.ref.label()} (2 more matched but did not fit)"


async def test_memory_has_its_own_allowance_and_history_fills_the_rest(memory):
    note = memory.remember("alpha note")
    history = [(Message(Role.USER, f"old {i}"), Message(Role.ASSISTANT, f"reply {i}")) for i in range(30)]

    pack = await pack_context(words, policy(50, working=60), system="sys", history=history, current="q",
                              memory=[note])

    assert pack.memory == (note.ref,)
    assert pack.input_count.value <= 50 and 0 < pack.exchanges < 30
    assert pack.messages[-1].content.startswith("q\n\n[Saved notes")
    assert all("Saved notes" not in m.content for m in pack.messages[:-1])  # only the current message carries it


async def test_a_request_over_the_soft_allowance_gets_no_memory(memory):
    note = memory.remember("alpha note")

    pack = await pack_context(words, policy(500, working=200, soft=12), system=None, history=[],
                              current="one two", memory=[note])

    assert pack.memory == ()
    assert pack.memory_label() == "1 matched, none fit the memory allowance"


async def test_without_an_allowance_no_memory_is_packed(memory):
    note = memory.remember("alpha note")

    pack = await pack_context(words, policy(None), system=None, history=[], current="q", memory=[note])

    assert pack.memory == () and pack.messages == (Message(Role.USER, "q"),)
