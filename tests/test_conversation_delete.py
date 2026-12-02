"""Archive and delete conversations (T16, D27), on fixture transports and a synthetic store.

Delete keeps every row and clears the text the conversation produced; the database refuses any other edit.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness import cli
from chat_harness.controller import Busy, ConversationDeleted
from chat_harness.storage import migrations
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore
from support import adapter_for, fake_chat_server, fake_llama_server, make_binding, occurrences, transport
from test_extraction import by_message, extract_server, harness
from test_web_api import LOCAL, events, serving
from web_support import fake_tavily, result

pytestmark = pytest.mark.anyio

MARK = "quillwort"  # in the title, system prompt, messages, answer, query, notice, and an error
PAGE_MARK = "fernspire"  # in a fetched page's title and text
PAGE = "https://pages.fixture.example/quillwort"
HTML = f"""<!doctype html><html><head><title>The {PAGE_MARK} notes</title></head>
<body><main><p>The {PAGE_MARK} release added 12 widgets to the b11669 build of the greenhouse tools.</p>
<p>It shipped on a Tuesday after two weeks of {PAGE_MARK} testing.</p></main></body></html>"""
SEARCH = fake_tavily([result(PAGE, f"The {PAGE_MARK} notes", f"The {PAGE_MARK} release added 12 widgets.")])
PAGES = {PAGE: HTML}


def hosted_reply(body: dict) -> str:
    return f"The {MARK} release added 9137 widgets [S1]."


def hosted_handler():
    """Fails a message containing FAILME with an error that quotes it (as a provider's moderation error can)."""
    ok = fake_chat_server(reply=hosted_reply)

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if any("FAILME" in m["content"] for m in body["messages"] if m["role"] == "user"):
            return httpx.Response(400, json={"error": {"message": f"rejected input: FAILME {MARK}"}})
        return await ok(request)

    return handler


async def full_conversation(h, *, system: bool = True) -> str:
    """A conversation whose text is in every column delete clears."""
    cid = await h.conversation(web_mode="on", memory_enabled=False,
                               **({"system_prompt": f"Answer about {MARK} plainly."} if system else {}))
    assert events(await h.send(cid, f"What did the {MARK} release add?", "hosted"))[-1][0] == "completed"
    turn = h.store.last_turn(cid)
    h.store.record_notices(turn.id, 1, [f"loaded model changed ({MARK} fixture)"])
    failed = events(await h.send(cid, f"FAILME {MARK} again", "hosted"))
    assert failed[-1][0] == "failed"
    return cid


# --- what delete clears and keeps ------------------------------------------------------------------


async def test_delete_leaves_no_text_on_disk_and_keeps_the_bookkeeping(tmp_path):
    path = tmp_path / "chat.db"
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES,
                       hosted=hosted_handler()) as h:
        cid = await full_conversation(h)
        first = h.store.turns(cid)[0]
        assert MARK in first.web.query and first.web.passages_sent > 0
        assert MARK in str(first.web.coverage)  # the message's words are in the coverage record too
        assert h.store.answer_check(first.answer_attempt_id).unsupported >= 1
        conn = h.store._conn
        before = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("turns", "attempts", "messages", "turn_web", "turn_notices", "answer_flags",
                            "evidence", "evidence_passages", "turn_evidence", "answer_checks")}
        statuses = conn.execute("SELECT id, status FROM attempts ORDER BY id").fetchall()
        h.store.checkpoint()
        assert occurrences(path, MARK.encode()) > 0 and occurrences(path, PAGE_MARK.encode()) > 0  # the control

        response = await h.client.delete(f"/api/conversations/{cid}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["turns"], body["messages_cleared"], body["snapshots_cleared"], body["snapshots_kept"]) == (
            2, 3, 1, 0)

        assert occurrences(path, MARK.encode()) == 0
        assert occurrences(path, PAGE_MARK.encode()) == 0
        assert {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before} == before
        assert conn.execute("SELECT id, status FROM attempts ORDER BY id").fetchall() == statuses
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        assert (row["title"], row["system_prompt"], row["memory_enabled"]) == (None, None, 0)
        assert row["deleted_at"] is not None
        for sql in ("SELECT content FROM messages", "SELECT text FROM turn_notices", "SELECT detail FROM answer_flags",
                    "SELECT error_message FROM attempts", "SELECT url FROM evidence", "SELECT title FROM evidence",
                    "SELECT text FROM evidence_passages",
                    "SELECT reason || query || search_error || no_source_reason || coverage FROM turn_web"):
            assert {r[0] for r in conn.execute(sql)} == {None}, sql


async def test_the_keep_rules_still_hold_and_only_a_deleted_conversation_is_cleared(tmp_path):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES, hosted=hosted_handler()) as h:
        live = await full_conversation(h)
        gone = await full_conversation(h, system=False)
        assert (await h.client.delete(f"/api/conversations/{gone}")).status_code == 200
        conn = h.store._conn
        for table in ("conversations", "turns", "messages", "attempts", "turn_web", "turn_notices", "answer_flags",
                      "evidence", "evidence_passages", "turn_evidence", "turn_snapshots", "answer_checks"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"DELETE FROM {table}")
        live_turns = f"(SELECT id FROM turns WHERE conversation_id = '{live}')"
        for sql in (f"UPDATE messages SET content = NULL WHERE conversation_id = '{live}'",
                    f"UPDATE turn_notices SET text = NULL WHERE turn_id IN {live_turns}",
                    f"UPDATE turn_web SET reason = NULL, query = NULL, search_error = NULL, no_source_reason = NULL, "
                    f"coverage = NULL WHERE turn_id IN {live_turns}",
                    f"UPDATE attempts SET error_message = NULL WHERE turn_id IN {live_turns} AND error_message IS NOT NULL",
                    "UPDATE evidence SET url = NULL, title = NULL",
                    "UPDATE evidence_passages SET text = NULL",
                    f"UPDATE messages SET content = 'rewritten' WHERE conversation_id = '{gone}'",
                    f"UPDATE messages SET role = 'user' WHERE conversation_id = '{gone}'",
                    f"UPDATE conversations SET deleted_at = NULL WHERE id = '{gone}'",
                    f"UPDATE conversations SET archived_at = 'x' WHERE id = '{gone}'",
                    f"UPDATE conversations SET deleted_at = 'x' WHERE id = '{live}'"):  # without clearing it
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)
        record = h.store.get_conversation(gone)
        with pytest.raises(sqlite3.IntegrityError, match="the conversation was deleted"):
            conn.execute("INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, "
                         "max_output_tokens, attempt_deadline_s, created_at) "
                         "VALUES ('turn_late', ?, 99, 'hosted', 'm', 1, 1, 1, 'now')", (gone,))
        with pytest.raises(sqlite3.IntegrityError, match="the conversation was deleted"):
            conn.execute("INSERT INTO conversation_grants (id, conversation_id, host, granted_by, granted_at) "
                         "VALUES ('grant_late', ?, 'example.invalid', 'user', 'now')", (gone,))
        with pytest.raises(sqlite3.IntegrityError, match="the conversation was deleted"):
            conn.execute("INSERT INTO attempts (id, turn_id, seq, status, started_at) "
                         "VALUES ('att_late', ?, 99, 'dispatched', 'now')", (h.store.turns(gone)[0].id,))
        with pytest.raises(StoreError, match="already deleted"):
            h.store.delete_conversation(gone)
        assert record.deleted_at is not None
        assert h.store.get_turn(h.store.turns(live)[0].id).user_text == f"What did the {MARK} release add?"


async def test_a_snapshot_another_conversation_uses_is_kept_until_that_one_is_deleted(tmp_path):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES, hosted=hosted_handler()) as h:
        a, b = await h.conversation(web_mode="on", memory_enabled=False), await h.conversation(
            web_mode="on", memory_enabled=False)
        for cid in (a, b):
            assert events(await h.send(cid, "What did the release add?", "hosted"))[-1][0] == "completed"
        conn = h.store._conn
        assert conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 1  # one snapshot, shared

        first = (await h.client.delete(f"/api/conversations/{a}")).json()
        assert (first["snapshots_cleared"], first["snapshots_kept"]) == (0, 1)
        assert conn.execute("SELECT url FROM evidence").fetchone()[0] == PAGE
        assert (await h.client.get(f"/api/turns/{h.store.turns(b)[0].id}/sources")).status_code == 200

        second = (await h.client.delete(f"/api/conversations/{b}")).json()
        assert (second["snapshots_cleared"], second["snapshots_kept"]) == (1, 0)
        assert {r[0] for r in conn.execute("SELECT text FROM evidence_passages")} == {None}

        c = await h.conversation(web_mode="on", memory_enabled=False)  # the same page, fetched again
        assert events(await h.send(c, "What did the release add?", "hosted"))[-1][0] == "completed"
        assert conn.execute("SELECT COUNT(*) FROM evidence WHERE url = ?", (PAGE,)).fetchone()[0] == 1


async def test_delete_leaves_no_discarded_snapshot_or_raw_source_dates_on_disk(tmp_path):
    discarded = "https://pages.fixture.example/discarded-quartz"
    snippet = "Alpine saffron folklore."
    published, modified = "fixture-raw-published", "fixture-raw-modified"
    search = fake_tavily([result(PAGE, "Fernspire notes", "The fernspire release added 12 widgets."),
                          result(discarded, "Saffron", snippet)])
    page = HTML.replace("</head>", f'<meta property="article:published_time" content="{published}">'
                        f'<meta property="article:modified_time" content="{modified}"></head>')
    path = tmp_path / "chat.db"
    async with serving(tmp_path, synthetic=True, search=search, pages={PAGE: page}, hosted=hosted_handler()) as h:
        first, last = [await h.conversation(web_mode="on", memory_enabled=False) for _ in range(2)]
        for cid in (first, last):
            assert events(await h.send(cid, "What did the fernspire release add?", "hosted"))[-1][0] == "completed"
            turn = h.store.last_turn(cid)
            assert [s.passage.url for s in h.store.turn_sources(turn.id)] == [PAGE]
            assert turn.web.results == 2
        conn = h.store._conn
        assert conn.execute("SELECT COUNT(*) FROM turn_evidence te JOIN evidence_passages p ON p.id = te.passage_id "
                            "JOIN evidence e ON e.id = p.evidence_id WHERE e.url = ?", (discarded,)).fetchone()[0] == 0
        h.store.checkpoint()
        markers = (discarded, snippet, published, modified)
        assert all(occurrences(path, value.encode()) > 0 for value in markers)

        response = await h.client.delete(f"/api/conversations/{first}")
        assert response.status_code == 200, response.text
        assert (response.json()["snapshots_cleared"], response.json()["snapshots_kept"]) == (0, 2)
        assert all(occurrences(path, value.encode()) > 0 for value in markers)
        response = await h.client.delete(f"/api/conversations/{last}")
        assert response.status_code == 200, response.text
        assert (response.json()["snapshots_cleared"], response.json()["snapshots_kept"]) == (2, 0)
        assert [tuple(r) for r in conn.execute("SELECT url, title, published, modified FROM evidence")] == [
            (None, None, None, None), (None, None, None, None)]
        assert all(occurrences(path, value.encode()) == 0 for value in markers)


# --- memory and extraction -------------------------------------------------------------------------


async def test_notes_and_examples_are_kept_by_default_and_forgotten_when_asked(tmp_path):
    path = tmp_path / "chat.db"
    async with serving(tmp_path, synthetic=True) as h:
        keep, drop = await h.conversation(web_mode="off"), await h.conversation(web_mode="off")
        kept = h.controller.remember("The greenhouse key is under the blue pot", conversation_id=keep)
        dropped = h.controller.remember(f"The {MARK} shed opens at nine", conversation_id=drop)

        preview = (await h.client.get(f"/api/conversations/{keep}/deletion")).json()
        assert (preview["notes"], preview["examples"], preview["hosts"]) == (1, 0, [])
        body = (await h.client.delete(f"/api/conversations/{keep}")).json()
        assert (body["notes_kept"], body["forgotten"]) == (1, 0)
        assert h.controller.memory.get(kept.id).status == "active"
        memory = {m["id"]: m for m in (await h.client.get("/api/memory")).json()["memory"]}
        assert memory[kept.id]["source_deleted"] is True and memory[dropped.id]["source_deleted"] is False

        body = (await h.client.request("DELETE", f"/api/conversations/{drop}", json={"forget_memory": True})).json()
        assert (body["notes_kept"], body["forgotten"]) == (0, 1)
        assert h.controller.memory.get(dropped.id).status == "deleted"
        assert occurrences(path, MARK.encode()) == 0


async def test_delete_withdraws_suggestions_and_its_messages_are_never_read(tmp_path):
    reply = by_message({"oolong": "Note: Prefers oolong tea\nKind: preference",
                        "mat": "Note: The spare key is under the mat\nKind: environment_fact"})
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        h = harness(store, "local", handler=extract_server(reply=reply))
        cid = store.create_conversation(web_mode="off").id
        await h.say(cid, "I prefer oolong")
        await h.say(cid, "Remember that the spare key is under the mat")
        await h.m.run_pass()
        rejected, pending = sorted(h.x.candidates(), key=lambda c: c.text)
        h.controller.reject(rejected.id)
        await h.say(cid, "From now on, oolong please")  # queued, not read yet
        bodies = len(h.extraction_bodies())

        result = await h.controller.delete_conversation(cid)
        assert result.deletion.messages == 3
        rows = {r["id"]: (r["status"], r["text"]) for r in store._conn.execute("SELECT id, status, text FROM candidates")}
        assert rows == {rejected.id: ("erased", None), pending.id: ("withdrawn", None)}
        await h.m.run_pass()
        assert len(h.extraction_bodies()) == bodies  # the queued message was not read
        await h.controller.shutdown()


# --- refusals -------------------------------------------------------------------------------------


async def test_delete_is_refused_while_an_answer_or_a_job_runs(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        cid, other = await h.conversation(web_mode="off"), await h.conversation(web_mode="off")
        turn = await h.controller.new_turn(other, "hello", "hosted")  # claimed: an answer is in progress
        response = await h.client.delete(f"/api/conversations/{cid}")
        assert response.status_code == 409 and "an answer is in progress" in response.json()["error"]["message"]
        h.controller.release(turn)
        assert (await h.client.delete(f"/api/conversations/{cid}")).status_code == 200

    with ConversationStore.open(tmp_path / "jobs.db", synthetic=True) as store:
        h = harness(store, "local")
        cid = store.create_conversation(web_mode="off").id
        await h.say(cid, "Remember that the spare key is under the mat")
        claim = h.x.claim("general", binding_name="local", model_id="fixture-model", destination="local",
                          max_messages=5)
        assert claim is not None
        with pytest.raises(Busy, match="a suggestions job .* is running"):
            await h.controller.delete_conversation(cid)
        assert store.get_conversation(cid).deleted_at is None
        await h.controller.shutdown()


async def test_a_local_retry_prepared_by_another_controller_cannot_dispatch_after_delete(tmp_path):
    async with serving(tmp_path, synthetic=True) as answering, serving(tmp_path, synthetic=True) as deleting:
        cid = await answering.conversation(web_mode="off", memory_enabled=False)
        assert events(await answering.send(cid, "synthetic text to delete", "local"))[-1][0] == "completed"
        record = answering.store.last_turn(cid)
        retry = await answering.controller.retry_turn(cid)
        response = await deleting.client.delete(f"/api/conversations/{cid}")
        assert response.status_code == 200, response.text
        assert response.json()["server_cache_erased"] is True
        transport = answering.transports["local"]
        requests = list(transport.requests)

        with pytest.raises(ConversationDeleted, match="was deleted"):
            running = answering.controller.start(retry)
            await running.task

        assert transport.requests == requests
        assert [attempt.status for attempt in answering.store.attempts(record.id)] == ["completed"]
        assert not answering.store.answers_in_progress()


async def test_store_refuses_delete_if_another_connection_already_recorded_a_dispatch(tmp_path):
    async with serving(tmp_path, synthetic=True) as answering, serving(tmp_path, synthetic=True) as deleting:
        cid = await answering.conversation(web_mode="off", memory_enabled=False)
        other = await answering.conversation(web_mode="off", memory_enabled=False)
        running = answering.controller.start(await answering.controller.new_turn(other, "synthetic text", "local"))
        try:
            with pytest.raises(Busy, match="an answer is in progress"):
                deleting.store.delete_conversation(cid)
            assert deleting.store.get_conversation(cid).deleted_at is None
        finally:
            await running.task
        assert (await deleting.client.delete(f"/api/conversations/{cid}")).status_code == 200


async def test_a_deleted_conversation_answers_410_everywhere_and_is_never_listed(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        cid = await h.conversation(web_mode="off", memory_enabled=False)
        assert events(await h.send(cid, "hello", "hosted"))[-1][0] == "completed"
        turn = h.store.last_turn(cid).id
        assert (await h.client.delete(f"/api/conversations/{cid}")).status_code == 200
        c = h.client
        for response in (
            await c.get(f"/api/conversations/{cid}"),
            await c.patch(f"/api/conversations/{cid}", json={"web_mode": "auto"}),
            await c.patch(f"/api/conversations/{cid}", json={"archived": True}),
            await c.post(f"/api/conversations/{cid}/messages", json={"text": "again", "binding": "hosted"}),
            await c.post(f"/api/conversations/{cid}/retry"),
            await c.post(f"/api/conversations/{cid}/suggest"),
            await c.post(f"/api/conversations/{cid}/grants", json={"host": "example.invalid"}),
            await c.delete(f"/api/conversations/{cid}/grants/example.invalid"),
            await c.get(f"/api/conversations/{cid}/deletion"),
            await c.delete(f"/api/conversations/{cid}"),
            await c.get(f"/api/turns/{turn}/diagnostics"),
            await c.get(f"/api/turns/{turn}/sources"),
        ):
            assert response.status_code == 410, response.request.url
            assert response.json()["error"]["code"] == "conversation_deleted"
        for archived in ("false", "true"):
            listed = (await c.get(f"/api/conversations?archived={archived}")).json()["conversations"]
            assert cid not in [x["id"] for x in listed]
        assert h.store.latest_conversation() is None
        with pytest.raises(ConversationDeleted):
            await h.controller.new_turn(cid, "again", "hosted")


# --- archive --------------------------------------------------------------------------------------


def test_the_chat_does_not_resume_a_deleted_conversation(tmp_path):
    binding = make_binding("local", **LOCAL)
    sent = transport(fake_llama_server())
    out: list[str] = []
    with ConversationStore.open(tmp_path / "chat.db") as store:
        cid = store.create_conversation().id
        store.admit_turn(cid, "hello there", binding, context=binding.context_policy())
        store.delete_conversation(cid)
        with pytest.raises(ConversationDeleted, match="was deleted"):
            cli.run_chat(adapter_for(binding, sent), store, cid, read_line=lambda _: None, write=out.append,
                         handle_sigint=False)
    assert out == [] and sent.requests == []  # refused before anything was printed or the server was asked


async def test_archive_only_changes_which_list_shows_it(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        cid = await h.conversation(web_mode="off", memory_enabled=False)
        archived = (await h.client.patch(f"/api/conversations/{cid}", json={"archived": True})).json()
        assert archived["archived_at"] is not None

        def ids(listing):
            return [x["id"] for x in listing.json()["conversations"]]

        assert cid not in ids(await h.client.get("/api/conversations"))
        assert ids(await h.client.get("/api/conversations?archived=true")) == [cid]
        assert events(await h.send(cid, "still answers", "hosted"))[-1][0] == "completed"
        assert (await h.client.get(f"/api/conversations/{cid}")).json()["turns"][0]["answer_text"]

        await h.client.patch(f"/api/conversations/{cid}", json={"archived": False})
        assert cid in ids(await h.client.get("/api/conversations"))
        assert ids(await h.client.get("/api/conversations?archived=true")) == []


async def test_conversation_pages_reach_older_active_and_archived_rows_with_tied_dates(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        expected = {}
        for archived in (False, True):
            ids = [h.store.create_conversation().id for _ in range(53)]
            with h.store._tx() as tx:
                tx.executemany("UPDATE conversations SET updated_at = ?, archived_at = ? WHERE id = ?",
                               [("2026-11-08T12:00:00+00:00", "now" if archived else None, cid) for cid in ids])
                tx.execute("UPDATE conversations SET updated_at = '2026-11-07T12:00:00+00:00' WHERE id = ?",
                           (ids[-1],))
            expected[archived] = [*sorted(ids[:-1]), ids[-1]]

        for archived, ids in expected.items():
            params = {"archived": str(archived).lower()}
            first = (await h.client.get("/api/conversations", params=params)).json()
            assert [c["id"] for c in first["conversations"]] == ids[:50]
            cursor = first["next_cursor"]
            assert cursor
            h.store.delete_conversation(ids[49])  # the boundary row need not still be listed
            rest = (await h.client.get("/api/conversations", params={**params, "cursor": cursor})).json()
            assert [c["id"] for c in rest["conversations"]] == ids[50:]
            assert rest["next_cursor"] is None


# --- runtime state --------------------------------------------------------------------------------


async def test_delete_erases_the_local_slot_or_says_why_not(tmp_path):
    async with serving(tmp_path, synthetic=True) as h:
        cid = await h.conversation(web_mode="off", memory_enabled=False)
        assert events(await h.send(cid, "hello", "local"))[-1][0] == "completed"
        body = (await h.client.delete(f"/api/conversations/{cid}")).json()
        assert body["server_cache_erased"] is True
        assert ("POST", "/slots/0?action=erase") in h.transports["local"].requests

    def unreachable(request: httpx.Request):
        if request.url.path.startswith("/slots/"):
            raise httpx.ConnectError("fixture: nothing listens", request=request)
        return fake_llama_server()(request)

    async with serving(tmp_path / "down", synthetic=True, local=unreachable) as h:
        cid = await h.conversation(web_mode="off", memory_enabled=False)
        body = (await h.client.delete(f"/api/conversations/{cid}")).json()
        assert body["server_cache_erased"] is False
        assert any("not erased" in line for line in body["lines"])


# --- migration and the triggers' column lists -----------------------------------------------------


def at_version(source, path, version: int) -> None:
    """A store at schema `version` holding the rows of the store at `source`, which current code wrote: each
    table's columns that the older schema has. Current code cannot write an older schema itself (T18 writes a
    v15 column at every dispatch). The older store's triggers are dropped while the rows go in, then restored;
    an FTS index is copied through its shadow tables."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:version])
        m.setattr(migrations, "LATEST", version)
        ConversationStore.open(path).close()
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("ATTACH DATABASE ? AS source", (str(source),))
        triggers = db.execute("SELECT name, sql FROM main.sqlite_master WHERE type = 'trigger'").fetchall()
        tables = [r[0] for r in db.execute(
            "SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name != 'schema_migrations' AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'")]
        db.execute("BEGIN")
        for name, _ in triggers:
            db.execute(f'DROP TRIGGER main."{name}"')
        for table in tables:
            columns = ", ".join(f'"{r[1]}"' for r in db.execute(f'PRAGMA main.table_info("{table}")'))
            db.execute(f'DELETE FROM main."{table}"')
            db.execute(f'INSERT INTO main."{table}" ({columns}) SELECT {columns} FROM source."{table}"')
        for _, sql in triggers:
            db.execute(sql)
        db.execute("COMMIT")
        db.execute("DETACH DATABASE source")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("version", [13, 14, 15, 16, 17, 18])
async def test_an_older_store_migrates_with_its_data_unchanged(tmp_path, version):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES, hosted=hosted_handler()) as h:
        cid = await full_conversation(h)
        first_turn = h.store.turns(cid)[0].id
        h.store.checkpoint()
    path = tmp_path / f"v{version}.db"
    at_version(tmp_path / "chat.db", path, version)
    tables = ("conversations", "turns", "messages", "attempts", "turn_web", "turn_notices", "answer_checks",
              "answer_flags", "evidence", "evidence_passages", "turn_evidence")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == version
        columns = {t: [r[1] for r in db.execute(f'PRAGMA table_info("{t}")')] for t in tables}
        before = {t: db.execute(f"SELECT {', '.join(columns[t])} FROM {t} ORDER BY 1, 2").fetchall() for t in tables}
    with ConversationStore.open(path) as store:
        conn = store._conn
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == migrations.LATEST
        after = {t: [tuple(r) for r in conn.execute(f"SELECT {', '.join(columns[t])} FROM {t} ORDER BY 1, 2")]
                 for t in tables}
        assert after == before
        added = []
        if version < 15:
            added += [("answer_checks", "unsent_links"), ("attempts", "no_lookup_note")]  # v15 (T18)
        if version < 14:
            added += [("conversations", "archived_at"), ("conversations", "deleted_at")]
        if version < 17:
            added += [("turn_web", "coverage")]  # v17 (T19)
        added += [("evidence", "file_bytes"), ("evidence", "file_sha256")]  # v19 (T21): no file source before it
        added += [("attempts", "answered_by")]  # v20 (T25): every earlier attempt was a model's
        assert conn.execute("SELECT COUNT(*) FROM turn_library").fetchone()[0] == 0
        assert store.get_turn(first_turn).library is None  # a turn from before v19 has no library record
        for table, column in added:
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NOT NULL").fetchone()[0] == 0
        if version < 17:
            assert store.get_turn(first_turn).web.coverage is None  # a row from before v17 records none
        for table in ("answer_flags", "evidence"):  # v18: the kinds are listed in code
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
            assert "CHECK (kind != '')" in sql and "kind IN" not in sql
        assert before["answer_flags"]  # the conversation's answer was flagged, so the rebuilt table held rows
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


async def test_v16_scrubs_unowned_legacy_snapshots_and_preserves_live_sources(tmp_path):
    async with serving(tmp_path, synthetic=True, search=SEARCH, pages=PAGES, hosted=hosted_handler()) as h:
        cid = await h.conversation(web_mode="on", memory_enabled=False)
        assert events(await h.send(cid, "What did the fernspire release add?", "hosted"))[-1][0] == "completed"
        turn_id = h.store.last_turn(cid).id
        sources = h.store.turn_sources(turn_id)
        h.store.checkpoint()

    path = tmp_path / "legacy.db"
    at_version(tmp_path / "chat.db", path, 15)
    orphan_url = "https://legacy.fixture.example/orphan"
    orphan_text = "legacy orphan snippet fixture"
    legacy_date = "legacy metadata in a cleared snapshot"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("INSERT INTO evidence (id, url, kind, content_hash, truncated, created_at, published) "
                   "VALUES ('ev_orphan', ?, 'snippet', 'fixture', 0, 'now', NULL), "
                   "('ev_cleared', 'https://legacy.fixture.example/cleared', 'snippet', 'fixture', 0, 'now', ?)",
                   (orphan_url, legacy_date))
        db.execute("INSERT INTO evidence_passages (id, evidence_id, ordinal, text) "
                   "VALUES ('psg_orphan', 'ev_orphan', 1, ?)", (orphan_text,))
        db.execute("UPDATE evidence SET url = NULL, title = NULL WHERE id = 'ev_cleared'")
    markers = (orphan_url, orphan_text, legacy_date)
    assert all(occurrences(path, value.encode()) > 0 for value in markers)

    with ConversationStore.open(path) as store:
        conn = store._conn
        assert store.synthetic
        assert store.turn_sources(turn_id) == sources
        assert [tuple(r) for r in conn.execute("SELECT turn_id, evidence_id FROM turn_snapshots")] == [
            (turn_id, sources[0].evidence_id)]
        assert [tuple(r) for r in conn.execute("SELECT url, published FROM evidence "
                                               "WHERE id IN ('ev_cleared', 'ev_orphan')")] == [(None, None), (None, None)]
        assert conn.execute("SELECT text FROM evidence_passages WHERE id = 'psg_orphan'").fetchone()[0] is None
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert all(occurrences(path, value.encode()) == 0 for value in markers)


# Columns a written-once rule leaves out on purpose: the ones delete clears.
CLEARABLE = {"messages": {"content"}, "turn_web": {"reason", "query", "search_error", "no_source_reason", "coverage"},
             "turn_notices": {"text"}, "answer_flags": {"detail"}, "evidence": {"url", "title", "published", "modified"},
             "evidence_passages": {"text"}, "extraction_attempts": {"error_message", "invalid_reason"},
             "extraction_results": {"detail"},
             "attempts": {"error_message", "base_messages_fingerprint", "producing_gguf_fingerprint"}}
GUARDS = {"messages": "messages_fixed", "turn_web": "turn_web_recorded_once", "turn_notices": "turn_notices_fixed",
          "answer_flags": "answer_flags_written_once", "evidence": "evidence_written_once",
          "evidence_passages": "evidence_passages_written_once", "attempts": "attempts_finished_are_final",
          "extraction_attempts": "extraction_attempts_finished_are_final",
          "extraction_results": "extraction_results_written_once"}


def test_each_written_once_rule_names_every_column_except_the_cleared_ones(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conn = store._conn
        for table, trigger in GUARDS.items():
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                               (trigger,)).fetchone()[0]
            named = {c.strip() for c in re.search(r"UPDATE OF (.*?) ON", sql, re.S).group(1).split(",")}
            if table == "attempts":
                parent_guard = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE name = 'attempts_continuation_parent_fixed'"
                ).fetchone()[0]
                named.update(re.search(r"UPDATE OF (.*?) ON", parent_guard).group(1).split(","))
            columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert named == columns - CLEARABLE[table], table


def test_v29_kept_and_integrity_triggers_cover_v21_to_v29_tables(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        conn = store._conn
        cid = store.create_conversation(web_mode="off").id
        foreign = store.create_conversation(web_mode="off").id
        doc_cid = store.create_conversation(web_mode="off").id
        binding = make_binding("hosted")
        with store._tx() as tx:
            tx.execute("INSERT INTO document_jobs (conversation_id, task, binding, launch, limits, "
                       "ceiling, state, revision, draft) VALUES (?, 'topic', 'hosted', NULL, '{}', 1, 'outline', 1, NULL)", (doc_cid,))
            tx.execute("INSERT INTO document_parts (conversation_id, position, title, purpose, turn_id, accepted_id) "
                       "VALUES (?, 0, 'Sec', 'text', NULL, NULL)", (doc_cid,))
            tx.execute("INSERT INTO combined_files (id, conversation_id, name, body, sources, revision, created_at, updated_at) "
                       "VALUES ('cf1', ?, 'index.html', '<p>hi</p>', '{}', 1, 'now', 'now')", (cid,))
            tx.execute("INSERT INTO combined_file_revisions (file_id, conversation_id, revision, name, body, "
                       "edit_kind, turn_id, created_at) VALUES ('cf1', ?, 1, 'index.html', '<p>hi</p>', 'created', NULL, 'now')", (cid,))
            tx.execute("INSERT INTO conversation_workspace (conversation_id, active_file_id, updated_at) "
                       "VALUES (?, 'cf1', 'now')", (cid,))
            tx.execute("INSERT INTO combined_files (id, conversation_id, name, body, sources, revision, created_at, updated_at) "
                       "VALUES ('cf_other', ?, 'other.html', '<p>o</p>', '{}', 1, 'now', 'now')", (foreign,))

        # *_kept triggers prevent direct DELETE on V26-V28 tables
        for table in ("document_jobs", "document_parts", "combined_files", "combined_file_revisions", "conversation_workspace"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"DELETE FROM {table}")

        # document_jobs state must move forward only (outline -> writing -> complete)
        conn.execute("UPDATE document_jobs SET state = 'writing' WHERE conversation_id = ?", (doc_cid,))
        with pytest.raises(sqlite3.IntegrityError, match="forward only"):
            conn.execute("UPDATE document_jobs SET state = 'outline' WHERE conversation_id = ?", (doc_cid,))

        # combined_file_revisions must match current file revision & active conversation
        with pytest.raises(sqlite3.IntegrityError, match="current active file revision"):
            conn.execute("INSERT INTO combined_file_revisions (file_id, conversation_id, revision, name, body, "
                         "edit_kind, turn_id, created_at) VALUES ('cf1', ?, 99, 'index.html', '<p>x</p>', 'manual', NULL, 'now')", (cid,))

        # conversation_workspace cannot point to another conversation's file or change owner
        with pytest.raises(sqlite3.IntegrityError, match="workspace conversation is fixed"):
            conn.execute("UPDATE conversation_workspace SET conversation_id = ? WHERE conversation_id = ?", (foreign, cid))
        with pytest.raises(sqlite3.IntegrityError, match="live file of this active conversation"):
            conn.execute("UPDATE conversation_workspace SET active_file_id = 'cf_other' WHERE conversation_id = ?", (cid,))

        # turns workspace snapshot is fixed until conversation deletion clears it
        turn = store.admit_turn(cid, "hi", binding, workspace_file_id="cf1",
                                workspace_base_revision=1, workspace_auto_capture=True)
        with pytest.raises(sqlite3.IntegrityError, match="workspace snapshot is fixed"):
            conn.execute("UPDATE turns SET workspace_base_revision = 2 WHERE id = ?", (turn.id,))
        store.delete_conversation(cid)
        row = conn.execute("SELECT workspace_file_id, workspace_base_revision, workspace_auto_capture "
                           "FROM turns WHERE id = ?", (turn.id,)).fetchone()
        assert tuple(row) == (None, None, 0)
