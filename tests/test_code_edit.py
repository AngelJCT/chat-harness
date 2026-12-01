"""T60/D65 workspace file edit parsing, storage and API workflow."""
from __future__ import annotations

import contextlib, json, sqlite3
from contextlib import closing

import httpx, pytest

from chat_harness.api import create_app
from chat_harness.config import PreviewSettings
from chat_harness.controller import Controller
from chat_harness.storage.migrations import LATEST
from chat_harness.storage.store import ConversationStore

from chat_harness.code_edit import apply_model_edit, compact_workspace_history, has_closed_complete_html_block, suggest_filename
from support import adapter_for, answer_body, events, make_binding, respond, transport
from test_preview import CHROME, passing_record, record, serving
from test_store_backup import older_store, schema

pytestmark = pytest.mark.anyio
HTML = '<!doctype html>\n<html><head><title>Water Drop</title></head><body>\n<p>blue</p>\n</body></html>\n'


def test_apply_model_edit_patch_fallback_none_and_filename():
    current = 'one\ntwo\nthree\n'
    answer = 'Here.\n<<<<<<< SEARCH\ntwo\n=======\nTWO\n>>>>>>> REPLACE\n'
    out = apply_model_edit(current, answer)
    assert out.kind == 'patch' and out.new_body == 'one\nTWO\nthree\n' and out.blocks_applied == 1
    fenced = '```diff\n<<<<<<< SEARCH\none\n=======\nzero\n>>>>>>> REPLACE\n```'
    assert apply_model_edit(current, fenced).new_body == 'zero\ntwo\nthree\n'
    bad = apply_model_edit(current, '<<<<<<< SEARCH\nmissing\n=======\nx\n>>>>>>> REPLACE')
    assert bad.kind == 'failed' and bad.new_body is None and 'did not match' in bad.error
    multi = '<<<<<<< SEARCH\ntwo\n=======\nx\n>>>>>>> REPLACE\n<<<<<<< SEARCH\nabsent\n=======\ny\n>>>>>>> REPLACE'
    assert apply_model_edit(current, multi).kind == 'failed'
    full = apply_model_edit(current, f'```html\n{HTML}```\n')
    assert full.kind == 'replace' and full.new_body == HTML.rstrip('\n')
    assert apply_model_edit(current, 'ordinary prose').kind == 'none'
    assert suggest_filename(HTML) == 'water-drop.html'
    assert has_closed_complete_html_block(f'```html\n{HTML}```') == (0, HTML.rstrip('\n'))
    crlf = apply_model_edit('<p>one</p>\r\n<p>two</p>\r\n<p>three</p>\r\n',
        '<<<<<<< SEARCH\n<p>two</p>\n<p>three</p>\n=======\n<p>2</p>\n<p>3</p>\n>>>>>>> REPLACE')
    assert crlf.kind == 'patch' and crlf.new_body == '<p>one</p>\r\n<p>2</p>\r\n<p>3</p>\r\n'
    eof = apply_model_edit('<p>one</p>\n<p>two</p>', '<<<<<<< SEARCH\n<p>two</p>\n=======\n<p>2</p>\n>>>>>>> REPLACE')
    assert eof.new_body == '<p>one</p>\n<p>2</p>'
    eof_ws = apply_model_edit('<p>one</p>   \n<p>two</p>', '<<<<<<< SEARCH\n<p>one</p>\n<p>two</p>\n=======\n<p>1</p>\n<p>2</p>\n>>>>>>> REPLACE')
    assert eof_ws.new_body == '<p>1</p>\n<p>2</p>'
    indented = apply_model_edit('def x():\n        alpha\n        omega\n',
        '<<<<<<< SEARCH\nalpha\nomega\n=======\nbeta\nomega\n>>>>>>> REPLACE')
    assert indented.new_body == 'def x():\n        beta\n        omega\n'
    ambiguous = apply_model_edit('    alpha\nend\n        alpha\nend\n', '<<<<<<< SEARCH\nalpha\nend\n=======\nx\nend\n>>>>>>> REPLACE')
    assert ambiguous.kind == 'failed' and ambiguous.new_body is None
    assert '--- before' in out.diff or '--- before' in indented.diff
    huge_after = '\n'.join(f'line{i}' for i in range(220))
    huge = apply_model_edit('', f'```html\n<!doctype html>\n{huge_after}\n</html>\n```')
    assert 'more diff lines omitted' in huge.diff and len(huge.diff.splitlines()) <= 201


def test_compact_workspace_history_collapses_only_stale_html():
    from chat_harness.domain import Message, Role
    big = '<!doctype html>\n' + '\n'.join(f'<p>{i}</p>' for i in range(19)) + '\n</html>'
    answer = ('before\n```html\n' + big + '\n```\nafter\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE')
    user = Message(Role.USER, 'make it')
    assistant = Message(Role.ASSISTANT, answer)
    compacted = compact_workspace_history([(user, assistant)], name='water-drop.html', revision=2)
    assert compacted[0][0] is user
    assert compacted[0][1] is not assistant and assistant.content == answer
    text = compacted[0][1].content
    assert '<p>5</p>' not in text and 'before' in text and 'after' in text and '<<<<<<< SEARCH' in text
    assert '[Earlier HTML code omitted — current version is in Active workspace file: water-drop.html (revision 2)]' in text


@contextlib.asynccontextmanager
async def capture_serving(tmp_path, replies, *, execution=None):
    binding = make_binding("hosted", execution={"max_attempts_per_turn": 4, **(execution or {})})
    t = transport(lambda request: next(replies)())
    store = ConversationStore.open(tmp_path / "workspace.db", synthetic=True)
    controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, t))
    settings = PreviewSettings(step0_record=str(record(tmp_path, passing_record())))
    app = create_app(controller, port=8765, preview=settings)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765") as client:
            yield client, t, store, controller
        await controller.shutdown()
    finally:
        store.close()


async def post_turn(client, cid, text, edit_file_id=None):
    body = {'text': text, 'binding': 'hosted'}
    if edit_file_id: body['edit_file_id'] = edit_file_id
    return events(await client.post(f'/api/conversations/{cid}/messages', json=body))


async def test_workspace_auto_create_patch_replace_failure_restore_and_pause(tmp_path):
    patch = '<<<<<<< SEARCH\n<p>blue</p>\n=======\n<p>red</p>\n>>>>>>> REPLACE'
    rewrite = HTML.replace('blue', 'green')
    bad = '<<<<<<< SEARCH\nmissing\n=======\nx\n>>>>>>> REPLACE'
    replies = iter([
        lambda: respond(answer_body(f'```html\n{HTML}```')),
        lambda: respond(answer_body(patch)),
        lambda: respond(answer_body(f'```html\n{rewrite}```')),
        lambda: respond(answer_body(bad)),
        lambda: respond(answer_body('plain')),
    ])
    async with serving(tmp_path, replies) as client:
        cid = (await client.post('/api/conversations', json={})).json()['id']
        first = post_turn(client, cid, 'make a scene')
        created = (await first)[-1][1]['workspace_update']
        assert created['status'] == 'created'
        fid = created['file']['id']
        view = (await client.get(f'/api/conversations/{cid}')).json()
        assert view['active_file']['id'] == fid

        applied = (await post_turn(client, cid, 'make it red', fid))[-1][1]['workspace_update']
        assert applied['status'] == 'applied' and applied['mode'] == 'patch' and applied['file']['revision'] == 2
        file = (await client.get(f'/api/conversations/{cid}/files/{fid}')).json()
        assert '<p>red</p>' in file['body']

        replaced = (await post_turn(client, cid, 'make it green', fid))[-1][1]['workspace_update']
        assert replaced['status'] == 'applied' and replaced['mode'] == 'replace' and replaced['file']['revision'] == 3
        failed = (await post_turn(client, cid, 'bad edit', fid))[-1][1]['workspace_update']
        assert failed['status'] == 'failed'
        file = (await client.get(f'/api/conversations/{cid}/files/{fid}')).json()
        assert file['revision'] == 3 and '<p>green</p>' in file['body']

        revisions = (await client.get(f'/api/conversations/{cid}/files/{fid}/revisions')).json()['revisions']
        assert [r['edit_kind'] for r in revisions] == ['ai_replace', 'ai_patch', 'created']
        view = (await client.get(f'/api/conversations/{cid}')).json()
        expected = [('created', 1), ('ai_patch', 2), ('ai_replace', 3)]
        for turn, (kind, revision) in zip(view['turns'], expected):
            assert turn['file_revision'] == {'file_id': fid, 'name': 'water-drop.html', 'revision': revision,
                                             'edit_kind': kind}
        assert 'file_revision' not in view['turns'][3]  # the failed patch wrote no revision
        restored = await client.post(f'/api/conversations/{cid}/files/{fid}/restore', json={'revision': 1})
        assert restored.status_code == 200 and restored.json()['revision'] == 4 and '<p>blue</p>' in restored.json()['body']
        paused = await client.put(f'/api/conversations/{cid}/active-file', json={'file_id': None})
        assert paused.status_code == 200 and paused.json() == {'active_file': None}
        assert 'workspace_update' not in (await post_turn(client, cid, 'plain question'))[-1][1]


def test_v28_backfills_revisions_and_deletion_clears_them_immutably(tmp_path):
    db = tmp_path / "old-workspace.db"
    cid = older_store(db, version=27)
    with closing(sqlite3.connect(db)) as raw:
        raw.row_factory = sqlite3.Row
        raw.execute("INSERT INTO combined_files(id,conversation_id,name,body,sources,revision,created_at,updated_at) VALUES(?,?,?,?,?,1,?,?)",
                    ("file_old", cid, "old.html", "<p>old</p>", json.dumps({"join": "single", "blocks": []}), "fixture", "fixture"))
        raw.commit()
    with ConversationStore.open(db) as store:
        assert store.backup is not None and schema(store.backup) == 27 and schema(db) == LATEST
        row = store._conn.execute("SELECT * FROM combined_file_revisions WHERE file_id='file_old'").fetchone()
        assert row["revision"] == 1 and row["body"] == "<p>old</p>" and row["edit_kind"] == "created"
        store._conn.execute("INSERT INTO conversation_workspace(conversation_id,active_file_id,updated_at) VALUES(?,?,?)", (cid, "file_old", "fixture"))
        store._conn.commit()
        store.delete_conversation(cid)
        row = store._conn.execute("SELECT name,body FROM combined_file_revisions WHERE file_id='file_old'").fetchone()
        assert row["name"] is None and row["body"] is None
        workspace = store._conn.execute("SELECT active_file_id FROM conversation_workspace WHERE conversation_id=?", (cid,)).fetchone()
        assert workspace is not None and workspace["active_file_id"] is None
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute("DELETE FROM combined_file_revisions WHERE file_id='file_old'")
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute("UPDATE combined_file_revisions SET body='resurrected' WHERE file_id='file_old'")


async def test_workspace_prompt_transport_preview_revocation_from_block_and_context_refusal(tmp_path):
    patch = '<<<<<<< SEARCH\n<p>blue</p>\n=======\n<p>red</p>\n>>>>>>> REPLACE'
    replies = iter([
        lambda: respond(answer_body(f'```html\n{HTML}```')),
        lambda: respond(answer_body(patch)),
        lambda: respond(answer_body('plain')),
    ])
    async with capture_serving(tmp_path, replies) as (client, wire, store, controller):
        cid = (await client.post('/api/conversations', json={})).json()['id']
        created = (await post_turn(client, cid, 'make a scene'))[-1][1]['workspace_update']
        fid = created['file']['id']
        start = await client.post('/api/interactive-preview/sessions', headers={'sec-ch-ua': CHROME}, json={
            'kind': 'file', 'conversation_id': cid, 'file_id': fid, 'revision': 1})
        assert start.status_code == 201, start.text
        applied = (await post_turn(client, cid, 'make it red', fid))[-1][1]['workspace_update']
        assert applied['status'] == 'applied'
        assert '[Active workspace file:' in wire.bodies[-1]['messages'][-1]['content']
        assert '<p>blue</p>' in wire.bodies[-1]['messages'][-1]['content']
        await post_turn(client, cid, 'keep going', fid)
        packed = wire.bodies[-1]['messages'][-1]['content']
        assert '[Active workspace file: water-drop.html (revision 2)]' in packed
        assistants = [m['content'] for m in wire.bodies[-1]['messages'] if m['role'] == 'assistant']
        assert any('[Earlier HTML code omitted — current version is in Active workspace file:' in m for m in assistants)
        assert all('<title>Water Drop</title>' not in m for m in assistants)
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(start.json()['url'], headers={'Sec-Fetch-Dest': 'iframe'})).status_code == 404

        start2 = await client.post('/api/interactive-preview/sessions', headers={'sec-ch-ua': CHROME}, json={
            'kind': 'file', 'conversation_id': cid, 'file_id': fid, 'revision': 2})
        assert start2.status_code == 201
        restored = await client.post(f'/api/conversations/{cid}/files/{fid}/restore', json={'revision': 1})
        assert restored.status_code == 200
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(start2.json()['url'], headers={'Sec-Fetch-Dest': 'iframe'})).status_code == 404

        # from-block promotes one block, activates it, and rejects document-job conversations.
        turns = (await client.get(f'/api/conversations/{cid}')).json()['turns']
        source = {'turn_id': turns[0]['id'], 'answer_message_id': turns[0]['answer_message_id'], 'block_index': 0}
        promoted = await client.post(f'/api/conversations/{cid}/files/from-block', json={'source': source})
        assert promoted.status_code == 201, promoted.text
        assert (await client.get(f'/api/conversations/{cid}')).json()['active_file']['id'] == promoted.json()['id']
        doccid = store.create_conversation().id
        store._conn.execute("INSERT INTO document_jobs(conversation_id,task,binding,launch,limits,ceiling,state,revision,draft) VALUES(?,?,?,?,?,?,?,?,?)",
                            (doccid, 'task', 'hosted', None, '{}', 1, 'outline', 1, None))
        store._conn.commit()
        refused = await client.post(f'/api/conversations/{doccid}/files/from-block', json={'source': source})
        assert refused.status_code == 409


async def test_oversized_workspace_file_refuses_before_admission(tmp_path):
    huge = HTML.replace('<p>blue</p>', '<p>' + ('water ' * 100) + '</p>')
    replies = iter([lambda: respond(answer_body(f'```html\n{huge}```'))])
    async with capture_serving(tmp_path, replies, execution={'working_limit_tokens': 180, 'safety_margin_tokens': 8}) as (client, wire, store, controller):
        cid = (await client.post('/api/conversations', json={})).json()['id']
        created = (await post_turn(client, cid, 'make a scene'))[-1][1]['workspace_update']
        fid = created['file']['id']
        before = len((await client.get(f'/api/conversations/{cid}')).json()['turns'])
        refused = await client.post(f'/api/conversations/{cid}/messages', json={'text': 'edit it', 'binding': 'hosted', 'edit_file_id': fid})
        assert refused.status_code == 422 and refused.json()['error']['code'] == 'context_refused'
        after = len((await client.get(f'/api/conversations/{cid}')).json()['turns'])
        assert after == before and len(wire.bodies) == 1
