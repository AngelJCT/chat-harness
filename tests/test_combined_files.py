"""T58 lifecycle and security using synthetic answers/stores; no model quality evaluation."""
from __future__ import annotations

import contextlib
import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.blocks import fenced_blocks
from chat_harness.config import PreviewSettings
from chat_harness.controller import Controller
from chat_harness.export import export_store
from chat_harness.storage.combined_files import BODY_LIMIT, FileRefused
from chat_harness.storage.migrations import LATEST, StoreError
from chat_harness.storage.store import ConversationStore
from support import adapter_for, answer_body, events, make_binding, respond, transport
from test_preview import FRAME, PREVIEW_HEADERS, passing_record, record
from test_store_backup import older_store, schema

pytestmark = pytest.mark.anyio
ORIGIN = 'http://127.0.0.1:8765'
FIRST = 'First fragment.\r\n```html\r\n<!doctype html><html><body>\r\n<p>sí 🪷</p>\r\n<script>\r\n/* open'
SECOND = 'The rest.\n```js\n comment */\nconst x = 1;\n</script></body></html>\n```\nExplanation outside code.'


@contextlib.asynccontextmanager
async def fixture(tmp_path, *, preview=True):
    db = tmp_path / 'synthetic.db'
    store = ConversationStore.open(db, synthetic=True)
    binding = make_binding('fixture', execution={'max_attempts_per_turn': 4})
    replies = [FIRST, SECOND, 'Replacement\n```html\n<p>replacement</p>\n```']
    t = transport(lambda _: respond(answer_body(replies.pop(0))))
    ctrl = Controller(store, {binding.name: binding}, make=lambda b: adapter_for(b, t))
    cfg = PreviewSettings(step0_record=str(record(tmp_path, passing_record()))) if preview else None
    app = create_app(ctrl, port=8765, preview=cfg)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as api:
            cid = (await api.post('/api/conversations', json={'memory_enabled': False, 'web_mode': 'off'})).json()['id']
            for text in ('A synthetic HTML example.', 'Continue the synthetic file.'):
                stream = events(await api.post(f'/api/conversations/{cid}/messages', json={'text': text, 'binding': binding.name}))
                assert stream[-1][0] == 'completed'
            turns = (await api.get(f'/api/conversations/{cid}')).json()['turns']
            sources = [{'turn_id': x['id'], 'answer_message_id': x['answer_message_id'], 'block_index': 0} for x in turns]
            yield api, store, cid, sources, t, db
    finally:
        await ctrl.shutdown()
        store.close()


def base(cid):
    return f'/api/conversations/{cid}/files'


async def create(api, cid, sources, **extra):
    return await api.post(base(cid), json={'name': 'estanque.html', 'sources': sources, **extra})


def version(file):
    return f"{base(file['conversation_id'])}/{file['id']}/revisions/{file['revision']}"


@pytest.mark.parametrize('join', ['newline', 'exact'])
async def test_combine_preserves_code_edits_reopens_and_exports_without_dispatches(tmp_path, join):
    async with fixture(tmp_path) as (api, store, cid, sources, wire, db):
        original = [(x.id, x.answer_text, x.answer_message_id) for x in store.turns(cid)]
        result = await create(api, cid, sources, join=join)
        assert result.status_code == 201, result.text
        file = result.json()
        expected = ('\n' if join == 'newline' else '').join(fenced_blocks(s)[0].body for s in (FIRST, SECOND))
        assert file['body'] == expected and file['revision'] == 1
        assert file['sources']['join'] == join
        assert [s['language'] for s in file['sources']['blocks']] == ['html', 'js']
        assert all(len(s['body_sha256']) == 64 for s in file['sources']['blocks'])
        # Plain source is never delivered as an executable application page.
        download = await api.get(version(file) + '/download')
        assert download.content == expected.encode('utf-8')
        assert download.headers['content-type'] == 'application/octet-stream'
        assert download.headers['x-content-type-options'] == 'nosniff'
        edit = await api.put(f"{base(cid)}/{file['id']}", json={
            'revision': 1, 'name': 'estanque azul.html', 'body': '<!doctype html><html><body>Edited 🪷</body></html>'})
        assert edit.status_code == 200, edit.text
        saved = edit.json()
        assert saved['revision'] == 2 and saved['sources'] == file['sources']
        assert (await api.get(version(file) + '/download')).status_code == 409
        assert wire.count == 2 and original == [(x.id, x.answer_text, x.answer_message_id) for x in store.turns(cid)]
        with ConversationStore.open(db) as reopened:
            assert reopened.combined_files.get(cid, file['id']) == saved
        copy, dump, counts = export_store(db, tmp_path / 'export')
        assert counts['combined_files'] == 1
        with ConversationStore.open(copy) as reopened:
            assert reopened.combined_files.get(cid, file['id']) == saved
        rows = [json.loads(line) for line in dump.read_text().splitlines()[1:]]
        assert next(r['row']['body'] for r in rows if r['table'] == 'combined_files') == saved['body']


async def test_order_conflict_and_source_retry_are_independent(tmp_path):
    async with fixture(tmp_path) as (api, store, cid, sources, wire, _):
        file = (await create(api, cid, list(reversed(sources)), join='exact')).json()
        assert file['body'] == fenced_blocks(SECOND)[0].body + fenced_blocks(FIRST)[0].body
        url = f"{base(cid)}/{file['id']}"
        saved = (await api.put(url, json={'revision': 1, 'name': file['name'], 'body': 'edited'})).json()
        stale = await api.put(url, json={'revision': 1, 'name': 'lost.html', 'body': 'stale overwrite'})
        assert stale.status_code == 409
        assert (await api.get(url)).json() == saved
        events(await api.post(f'/api/conversations/{cid}/retry'))
        assert (await create(api, cid, sources)).status_code == 409
        assert (await api.get(url)).json() == saved  # retry never rewrites a created file
        assert wire.count == 3 and len(store.combined_files.list(cid)) == 1


async def test_size_limit_counts_only_the_selected_join_separator(tmp_path, monkeypatch):
    import chat_harness.storage.combined_files as files

    async with fixture(tmp_path) as (api, store, cid, sources, wire, _):
        length = sum(len(fenced_blocks(s)[0].body) for s in (FIRST, SECOND))
        monkeypatch.setattr(files, 'BODY_LIMIT', length)
        # At the policy boundary, adding a newline refuses without saving a partial file.
        assert (await create(api, cid, sources, join='newline')).status_code == 409
        assert not store.combined_files.list(cid)
        exact = await create(api, cid, sources, join='exact')
        assert exact.status_code == 201 and len(exact.json()['body']) == length
        assert len(store.combined_files.list(cid)) == 1 and wire.count == 2


@pytest.mark.parametrize('bad', ['duplicate', 'cross_conversation', 'index', 'answer', 'turn', 'negative', 'too_many', 'join'])
async def test_invalid_sources_refuse_atomically(tmp_path, bad):
    async with fixture(tmp_path) as (api, store, cid, sources, wire, _):
        sources = [dict(s) for s in sources]
        target, extra = cid, {}
        if bad == 'duplicate': sources[1] = sources[0]
        if bad == 'cross_conversation': target = store.create_conversation().id
        if bad == 'index': sources[1]['block_index'] = 999
        if bad == 'answer': sources[1]['answer_message_id'] = sources[0]['answer_message_id']
        if bad == 'turn': sources[1]['turn_id'] = 'missing'
        if bad == 'negative': sources[1]['block_index'] = -1
        if bad == 'too_many': sources *= 17
        if bad == 'join': extra['join'] = 'invent-code'
        response = await create(api, target, sources, **extra)
        assert response.status_code in (409, 422)
        assert store.combined_files.list(target) == [] and wire.count == 2


@pytest.mark.parametrize('name', ['../pond.html', 'pond.html\r\nX: value', 'pond.htm', 'pond.html/evil', '.html', 'a\\pond.html', ' pond.html'])
async def test_download_names_cannot_be_paths_or_headers(tmp_path, name):
    async with fixture(tmp_path) as (api, store, cid, sources, _, _):
        response = await create(api, cid, sources, name=name)
        assert response.status_code == 409 and not store.combined_files.list(cid)


async def test_archived_reads_and_deleted_text_cannot_be_resurrected(tmp_path):
    async with fixture(tmp_path) as (api, store, cid, sources, _, db):
        file = (await create(api, cid, sources)).json()
        url = f"{base(cid)}/{file['id']}"
        payload = {'revision': 1, 'name': 'copy.html', 'body': 'stale text'}
        # Same methods the archive/delete API uses, under their normal transactions.
        store.set_archived(cid, True)
        assert (await api.get(url)).status_code == 200
        assert (await api.get(version(file) + '/download')).status_code == 200
        assert (await api.put(url, json=payload)).status_code == 409
        assert (await create(api, cid, sources)).status_code == 409
        store.delete_conversation(cid)
        for address in (url, base(cid), version(file) + '/download', version(file) + '/preview', version(file) + '/preview/check'):
            response = await api.get(address, headers=FRAME)
            assert response.status_code == 409 and '🪷' not in response.text
        assert (await api.put(url, json=payload)).status_code == 409
        with closing(sqlite3.connect(db)) as check:
            assert check.execute('SELECT name,body,sources,revision FROM combined_files').fetchone() == (None, None, None, 2)
            with pytest.raises(sqlite3.IntegrityError):
                check.execute("UPDATE combined_files SET body='resurrected',name='x.html',revision=3")
            assert check.execute('PRAGMA foreign_key_check').fetchall() == []
        _, dump, _ = export_store(db, tmp_path / 'deleted-export')
        rows = [json.loads(line) for line in dump.read_text().splitlines()[1:]]
        assert next(r['row']['sources'] for r in rows if r['table'] == 'combined_files') is None


@pytest.mark.parametrize('preview', [False, True])
async def test_static_preview_retains_gates_cleaning_and_revision_checks(tmp_path, preview):
    async with fixture(tmp_path, preview=preview) as (api, store, cid, sources, wire, _):
        file = (await create(api, cid, sources)).json()
        url = version(file) + '/preview'
        if not preview:
            assert (await api.get(url, headers=FRAME)).status_code == 403
            assert (await api.get(url + '/check', headers=FRAME)).status_code == 403
            return
        assert (await api.get(url)).status_code == 403
        assert (await api.get(url, headers={'Sec-CH-UA': FRAME['Sec-CH-UA']})).status_code == 403
        checked = (await api.get(url + '/check', headers=FRAME)).json()
        assert checked['removed']['script'] == 1
        assert '<script' not in checked['cleaned'] and '<p>sí 🪷</p>' in checked['cleaned']
        rendered = await api.get(url, headers=FRAME)
        assert rendered.text == checked['cleaned']
        assert all(rendered.headers[k] == v for k, v in PREVIEW_HEADERS.items())
        store.combined_files.edit(cid, file['id'], 1, file['name'], '<p>new</p>')
        stale = await api.get(url, headers=FRAME)
        assert stale.status_code == 409 and '<p>' not in stale.text
        assert wire.count == 2


async def test_v27_upgrade_backs_up_v26_and_bounded_edits(tmp_path):
    db = tmp_path / 'old.db'
    cid = older_store(db, version=26)
    with ConversationStore.open(db) as store:
        assert schema(store.backup) == 26 and schema(db) == LATEST
        assert store.combined_files.list(cid) == []
    async with fixture(tmp_path) as (api, store, cid, sources, _, _):
        file = (await create(api, cid, sources)).json()
        response = await api.put(f"{base(cid)}/{file['id']}", json={'revision': 1, 'name': file['name'], 'body': 'x' * (BODY_LIMIT + 1)})
        assert response.status_code == 422 and store.combined_files.get(cid, file['id']) == file
        foreign = store.create_conversation().id
        with pytest.raises(FileRefused):
            store.combined_files.get(foreign, file['id'])
        with pytest.raises(StoreError):
            with store._tx() as tx:
                tx.execute('UPDATE combined_files SET conversation_id=? WHERE id=?', (foreign, file['id']))


async def test_deletion_preview_counts_combined_files(tmp_path):
    async with fixture(tmp_path) as (api, store, cid, sources, _, _):
        first = (await create(api, cid, sources)).json()
        second_sources = [dict(s, block_index=0) for s in reversed(sources)]
        second = (await create(api, cid, second_sources, name='otro-estanque.html')).json()
        assert first['id'] != second['id'] and len(store.combined_files.list(cid)) == 2
        response = await api.get(f'/api/conversations/{cid}/deletion')
        assert response.status_code == 200
        assert response.json()['combined_files'] == 2


async def test_turn_revisions_ordering_is_deterministic_across_multiple_files(tmp_path, monkeypatch):
    from chat_harness.storage import combined_files as cf_mod

    async with fixture(tmp_path) as (api, store, cid, sources, _, _):
        monkeypatch.setattr(cf_mod, 'now', lambda: '2026-11-30T12:00:00Z')
        tid = sources[0]['turn_id']
        f1 = store.combined_files.create_from_block(cid, 'a.html', sources[0])
        f2 = store.combined_files.create_from_block(cid, 'b.html', sources[0])
        assert store.combined_files.turn_revisions(cid)[tid]['file_id'] == f2['id']
        store.combined_files.edit(cid, f1['id'], 1, 'a.html', '<p>a2</p>', turn_id=tid)
        assert store.combined_files.turn_revisions(cid)[tid] == {
            'file_id': f1['id'], 'name': 'a.html', 'revision': 2, 'edit_kind': 'manual',
        }


async def test_restore_rejects_stale_expected_revision_in_store_and_api(tmp_path):
    async with fixture(tmp_path) as (api, store, cid, sources, _, _):
        file = (await create(api, cid, sources)).json()
        rev2 = store.combined_files.edit(cid, file['id'], 1, file['name'], '<p>rev2</p>')
        assert rev2['revision'] == 2
        with pytest.raises(FileRefused, match="revision"):
            store.combined_files.restore(cid, file['id'], 1, expected_revision=1)
        conflict = await api.post(f"{base(cid)}/{file['id']}/restore", json={'revision': 1, 'expected_revision': 1})
        assert conflict.status_code == 409
        ok = await api.post(f"{base(cid)}/{file['id']}/restore", json={'revision': 1, 'expected_revision': 2})
        assert ok.status_code == 200 and ok.json()['revision'] == 3
