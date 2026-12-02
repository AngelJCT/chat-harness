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

from chat_harness.code_edit import (apply_model_edit, code_continuation_block, compact_truncated_history, compact_workspace_history,
                                    has_closed_complete_html_block, stitch_code_continuation, suggest_filename, truncated_code_block)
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


def test_truncated_code_detection_context_and_compaction():
    partial = '<!doctype html>\n<html><body>\n<script>\nconst alpha = 1;'
    assert truncated_code_block(f'before\n```html\n{partial}') == (0, 'html', partial)
    closed = f'```html\n{HTML}```'
    assert truncated_code_block(closed) is None
    assert truncated_code_block('plain answer') is None

    block = code_continuation_block('html', partial)
    assert 'Code written so far (ending at the exact cutoff):' in block and partial in block
    assert 'Continue writing ONLY the remaining code' in block and '<!DOCTYPE html>' in block
    large = '\n'.join(f'line {i}' for i in range(150))
    large_block = code_continuation_block('html', large)
    assert 'Opening and final lines written so far' in large_block and '... [middle omitted] ...' in large_block

    from chat_harness.domain import Message, Role
    old_big = '```html\n' + '\n'.join(f'<p>{i}</p>' for i in range(12))
    user = Message(Role.USER, 'make it')
    assistant = Message(Role.ASSISTANT, old_big)
    compacted = compact_truncated_history([(user, assistant)])
    assert '[Earlier truncated code omitted' in compacted[0][1].content and '<p>5</p>' not in compacted[0][1].content
    assert assistant.content == old_big


def test_stitch_code_continuation_overlap_joins_and_fallbacks():
    partial = '<html>\nconst longValue = "abcdefg';
    exact = stitch_code_continuation(partial, '"abcdefghi";\n</html>')
    assert exact.body == '<html>\nconst longValue = "abcdefghi";\n</html>' and exact.overlap_chars >= 8

    partial_lines = '<html>\nconst alphaValue = 1\nconst betaValue = 2'
    repeated = 'const alphaValue = 1\nconst betaValue = 2\nconst gammaValue = 3\n</html>'
    line = stitch_code_continuation(partial_lines, repeated)
    assert line.body == '<html>\nconst alphaValue = 1\nconst betaValue = 2\nconst gammaValue = 3\n</html>'
    assert line.kind == 'complete' and line.overlap_chars >= 8

    cut_line = '<html>\nconst geometry = new THREE.CylinderGeometry'
    continued = '(0.15, 0.4, 1.2, 32);\n</html>'
    mid = stitch_code_continuation(cut_line, continued)
    assert 'CylinderGeometry(0.15' in mid.body and mid.kind == 'complete'

    partial_line = '<html>\n  const material = new THREE.MeshStandardMaterial'
    repeated_line = 'const material = new THREE.MeshStandardMaterial({ color: 0x336699 });\n</html>'
    pl = stitch_code_continuation(partial_line, repeated_line)
    assert pl.body.count('MeshStandardMaterial') == 1 and pl.kind == 'complete'

    complete = HTML.replace('blue', 'red')
    replaced = stitch_code_continuation('<html><body>cut', f'```html\n{complete}```')
    assert replaced.kind == 'replace' and replaced.body == complete.rstrip('\n')

    incomplete = stitch_code_continuation('<html>\nconst x = 1;', '\nconst y = 2;')
    assert incomplete.kind == 'partial' and 'const y = 2;' in incomplete.body
    assert stitch_code_continuation('<html>', '   \n').kind == 'none'


def test_restarted_and_unlabeled_html_continuations_are_safe():
    partial = '<!doctype html>\n<html><body>\nconst alphaValue = 1;'

    restarted_incomplete = stitch_code_continuation(
        partial, '<!DOCTYPE html>\n<html><body>\nconst alphaValue = 1;\nconst betaValue =')
    assert restarted_incomplete.kind == 'none' and restarted_incomplete.body is None
    assert 'restarted from <!DOCTYPE html>' in (restarted_incomplete.error or '')
    assert restarted_incomplete.error and 'no duplicate code was saved' in restarted_incomplete.error

    rewritten = '<!DOCTYPE html>\n<html><body>rewritten</body>\n</html>\n'
    restarted_complete = stitch_code_continuation(partial, f'```html\n{rewritten}')  # fence itself was cut off
    assert restarted_complete.kind == 'replace' and restarted_complete.body == rewritten
    assert restarted_complete.lines_added >= 0

    unlabeled = truncated_code_block('```\n<!DOCTYPE html>\n<html><body>\nconst scene =')
    assert unlabeled is not None and unlabeled[1] == 'html'
    assert unlabeled[2].startswith('<!DOCTYPE html>')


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


async def post_continue_code(client, cid, turn):
    return events(await client.post(f'/api/conversations/{cid}/continue-code', json={
        'turn_id': turn['id'], 'answer_message_id': turn['answer_message_id'], 'binding': 'hosted'}))


async def test_continue_code_completes_truncated_html_and_activates_workspace(tmp_path):
    partial = '<!doctype html>\n<html><head><title>Sea</title></head><body>\n<script>\nconst alphaValue = 1;'
    finish = '\n</script>\n</body>\n</html>'
    replies = iter([
        lambda: respond(answer_body(f'```html\n{partial}', finish='length')),
        lambda: respond(answer_body(finish, finish='length')),  # finish may itself be capped; stitching still applies
    ])
    async with capture_serving(tmp_path, replies) as (client, wire, store, controller):
        cid = (await client.post('/api/conversations', json={})).json()['id']
        await post_turn(client, cid, 'make a sea scene')
        view = (await client.get(f'/api/conversations/{cid}')).json()
        source = view['turns'][0]
        done = await post_continue_code(client, cid, source)
        update = done[-1][1]['workspace_update']
        assert update['status'] == 'created' and update['mode'] == 'continue' and update['complete'] is True
        fid = update['file']['id']
        file = (await client.get(f'/api/conversations/{cid}/files/{fid}')).json()
        assert '</html>' in file['body'] and 'const alphaValue = 1;' in file['body']
        view = (await client.get(f'/api/conversations/{cid}')).json()
        assert view['active_file']['id'] == fid
        assert view['turns'][1]['file_revision']['revision'] == 1
        assert 'continuing a truncated code block' in view['turns'][1]['web']['reason']
        prompt = wire.bodies[-1]['messages'][-1]['content']
        assert '[Continue truncated html code]' in prompt and 'Continue writing ONLY the remaining code' in prompt
        assert '[Active workspace file:' not in prompt


async def test_continue_code_supports_multiple_steps_before_activation(tmp_path):
    partial = '<!doctype html>\n<html><head><title>Sea</title></head><body>\n<script>\nconst alphaValue = 1;'
    middle = '\nconst betaValue = 2;\nconst gammaValue ='
    finish = ' 3;\n</script>\n</body>\n</html>'
    replies = iter([
        lambda: respond(answer_body(f'```html\n{partial}', finish='length')),
        lambda: respond(answer_body(middle, finish='length')),
        lambda: respond(answer_body(finish, finish='length')),
    ])
    async with capture_serving(tmp_path, replies) as (client, wire, store, controller):
        cid = (await client.post('/api/conversations', json={})).json()['id']
        await post_turn(client, cid, 'make a sea scene')
        first_source = (await client.get(f'/api/conversations/{cid}')).json()['turns'][0]
        first = (await post_continue_code(client, cid, first_source))[-1][1]['workspace_update']
        assert first['status'] == 'created' and first['complete'] is False and first['file']['revision'] == 1
        view = (await client.get(f'/api/conversations/{cid}')).json()
        assert view['active_file'] is None
        second_source = view['turns'][1]
        second = (await post_continue_code(client, cid, second_source))[-1][1]['workspace_update']
        assert second['status'] == 'applied' and second['mode'] == 'continue' and second['complete'] is True
        assert second['file']['revision'] == 2
        file = (await client.get(f"/api/conversations/{cid}/files/{second['file']['id']}")).json()
        assert 'const gammaValue = 3;' in file['body'] and '</html>' in file['body']
        assert (await client.get(f'/api/conversations/{cid}')).json()['active_file']['id'] == second['file']['id']


async def test_continue_code_refuses_archived_and_non_truncated_answers(tmp_path):
    replies = iter([
        lambda: respond(answer_body('plain complete answer')),
        lambda: respond(answer_body('unused')),
    ])
    async with capture_serving(tmp_path, replies) as (client, wire, store, controller):
        cid = (await client.post('/api/conversations', json={})).json()['id']
        await post_turn(client, cid, 'say something plain')
        turn = (await client.get(f'/api/conversations/{cid}')).json()['turns'][0]
        refused = await client.post(f'/api/conversations/{cid}/continue-code', json={
            'turn_id': turn['id'], 'answer_message_id': turn['answer_message_id']})
        assert refused.status_code == 409 and 'no truncated code block' in refused.json()['error']['message']
        archived = await client.patch(f'/api/conversations/{cid}', json={'archived': True})
        assert archived.status_code == 200
        refused = await client.post(f'/api/conversations/{cid}/continue-code', json={
            'turn_id': turn['id'], 'answer_message_id': turn['answer_message_id']})
        assert refused.status_code == 409
        assert len(wire.bodies) == 1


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


def test_t61_code_edit_parsing_fixes():
    from chat_harness.domain import Message, Role

    # CRLF + duplicate earlier block + unclosed trailing block: only closed complete HTML matches.
    crlf_html = HTML.replace('\n', '\r\n')
    crlf_dup = f"```html\r\n{crlf_html}```\r\n```html\r\n{crlf_html}"
    assert has_closed_complete_html_block(crlf_dup) == (0, HTML.rstrip('\n'))
    assert has_closed_complete_html_block(f"```html\r\n{crlf_html}") is None

    # D50: inline backticks opening ```html``` must not swallow subsequent prose during history compaction.
    inline_prose = "Note that ```html``` works inline.\nKeep this sentence.\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE"
    compacted = compact_workspace_history(
        [(Message(Role.USER, "q"), Message(Role.ASSISTANT, inline_prose))],
        name="water-drop.html", revision=2,
    )
    assert "Keep this sentence." in compacted[0][1].content

    # _patch_blocks ignores SEARCH/REPLACE inside html fences & flags truncated patch as failed.
    inside_html = '```html\n<!doctype html><html><body>\n<<<<<<< SEARCH\nblue\n=======\nred\n>>>>>>> REPLACE\n</body></html>\n```'
    assert apply_model_edit(HTML, inside_html).kind == "replace"
    truncated = '<<<<<<< SEARCH\n<p>blue</p>\n=======\n<p>red</p>\n>>>>>>> REPLACE\n<<<<<<< SEARCH\n<body>'
    assert apply_model_edit(HTML, truncated).kind == "failed"

    # Tier-4 indentation adjustment avoids stripping/double-indenting shallower replacement lines.
    shallow_src = "<div>\n        <p>one</p>\n      <span>two</span>\n</div>\n"
    shallow_patch = "<<<<<<< SEARCH\n  <p>one</p>\n<span>two</span>\n=======\n  <p>ONE</p>\n<span>TWO</span>\n>>>>>>> REPLACE"
    tier4 = apply_model_edit(shallow_src, shallow_patch)
    assert tier4.kind == "patch" and tier4.new_body == "<div>\n        <p>ONE</p>\n      <span>TWO</span>\n</div>\n"


async def test_workspace_retry_continue_and_oversized_web_for(tmp_path):
    from test_continue import Chat
    from test_web_api import serving as web_serving
    from web_support import fake_tavily, result

    patch = '<<<<<<< SEARCH\n<p>blue</p>\n=======\n<p>red</p>\n>>>>>>> REPLACE'
    half1 = '<<<<<<< SEARCH\n<p>blue</p>\n=======\n'
    half2 = '<p>purple</p>\n>>>>>>> REPLACE'
    replies = iter([
        lambda: respond(answer_body(f'```html\n{HTML}```')),
        lambda: respond(answer_body('<<<<<<< SEARCH\nmissing\n=======\nx\n>>>>>>> REPLACE')),  # fails -> retry_turn()
        lambda: respond(answer_body(patch)),                                                   # retry applies v2
    ])
    async def reply_handler(_req):
        return next(replies)()

    search = fake_tavily([result("https://pages.fixture.example/x", "Fixture", "Details")])
    async with web_serving(tmp_path, search=search, hosted=reply_handler,
                           execution={"max_attempts_per_turn": 4, "evidence_limit_tokens": 2048}) as h:
        cid = await h.conversation(web_mode="auto")
        assert events(await h.send(cid, "make a scene", "hosted"))[-1][0] == "completed"
        t0 = h.store.last_turn(cid)
        fid = h.store.combined_files.create_from_block(cid, "water-drop.html", {
            "turn_id": t0.id, "answer_message_id": t0.answer_message_id, "block_index": 0,
        })["id"]
        await h.client.put(f"/api/conversations/{cid}/active-file", json={"file_id": fid})

        # Turn 2 fails to patch -> route names workspace file (not attachment), retry_turn preserves workspace file & patches to v2.
        r1 = await post_turn(h.client, cid, "make the page match current weather", fid)
        turn1 = next(d for k, d in r1 if k == "turn")
        assert "workspace file" in turn1["web"]["reason"] and "attached" not in turn1["web"]["reason"]
        assert r1[-1][1]["workspace_update"]["status"] == "failed"

        retried = events(await h.client.post(f"/api/conversations/{cid}/retry"))
        assert retried[-1][1]["workspace_update"]["status"] == "applied"
        assert retried[-1][1]["workspace_update"]["file"]["revision"] == 2
        assert "[Active workspace file: water-drop.html (revision 1)]" in h.transports["hosted"].bodies[-1]["messages"][-1]["content"]

    # Cutoff workspace turn + Continue joins partial SEARCH/REPLACE across continuation and applies it.
    chat_dir = tmp_path / "cont"
    chat_dir.mkdir()
    ch = Chat(chat_dir, continuations=2, attempts=4)
    ch.replies.extend([(f"```html\n{HTML}```", "stop"), (half1, "length"), (half2, "stop")])
    async with ch.open() as (store, _ctrl, client):
        cid = (await client.post("/api/conversations", json={"web_mode": "off"})).json()["id"]
        assert events(await client.post(f"/api/conversations/{cid}/messages", json={"text": "make", "binding": "local"}))[-1][0] == "completed"
        t0 = store.last_turn(cid)
        fid = store.combined_files.create_from_block(cid, "water-drop.html", {
            "turn_id": t0.id, "answer_message_id": t0.answer_message_id, "block_index": 0,
        })["id"]
        cut = events(await client.post(f"/api/conversations/{cid}/messages",
                                       json={"text": "purple", "binding": "local", "edit_file_id": fid}))
        assert cut[-1][1]["finish_reason"] == "length"
        t1 = store.last_turn(cid)
        cont = events(await client.post(
            f"/api/conversations/{cid}/continue",
            json={"answer_message_id": t1.answer_message_id, "attempt_id": t1.answer_attempt_id},
        ))
        assert cont[-1][1]["workspace_update"]["status"] == "applied"
        assert "<p>purple</p>" in (await client.get(f"/api/conversations/{cid}/files/{fid}")).json()["body"]

    # Oversized workspace file refuses in _web_for() before dispatching a Tavily search.
    async def small_handler(_req):
        return respond(answer_body(f"```html\n{HTML}```"))

    huge = HTML.replace('<p>blue</p>', '<p>' + ('water ' * 2500) + '</p>')
    async with web_serving(tmp_path / "big", search=fake_tavily([]),
                           hosted=small_handler,
                           execution={"working_limit_tokens": 2000, "safety_margin_tokens": 8,
                                      "evidence_limit_tokens": 64}) as h2:
        cid = await h2.conversation(web_mode="on")
        assert events(await h2.send(cid, "make small", "hosted"))[-1][0] == "completed"
        t0 = h2.store.last_turn(cid)
        cf = h2.store.combined_files.create_from_block(cid, "huge.html", {
            "turn_id": t0.id, "answer_message_id": t0.answer_message_id, "block_index": 0,
        })
        h2.store.combined_files.edit(cid, cf["id"], 1, "huge.html", huge)
        before_searches = len(h2.searches.requests)
        refused = await h2.client.post(f"/api/conversations/{cid}/messages",
                                       json={"text": "edit this", "binding": "hosted", "edit_file_id": cf["id"]})
        assert refused.status_code == 422 and refused.json()["error"]["code"] == "context_refused"
        assert len(h2.searches.requests) == before_searches
