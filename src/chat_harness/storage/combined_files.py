"""User-created HTML files, isolated from model history and owned by one conversation."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import unicodedata

from chat_harness.blocks import fenced_blocks
from chat_harness.domain import HarnessError, new_id

BODY_LIMIT = 1_000_000  # editable file size policy, in characters; not a model limit
SOURCE_LIMIT = 32


class FileRefused(HarnessError):
    pass


def filename(name: str) -> str:
    if (not 6 <= len(name) <= 160 or name != name.strip() or not name.lower().endswith('.html')
            or name.startswith('.') or any(c in '<>:"/\\|?*' or unicodedata.category(c).startswith('C') for c in name)):
        raise FileRefused('Use a plain filename ending in .html, without paths or control characters (up to 160 characters).')
    return name


def check_body(body: str) -> None:
    if len(body) > BODY_LIMIT:
        raise FileRefused(f'The combined file exceeds the {BODY_LIMIT:,}-character editing limit.')
    try:
        body.encode('utf-8')
    except UnicodeEncodeError:
        raise FileRefused('The file must contain valid Unicode text.') from None


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


class CombinedFiles:
    def __init__(self, connection, transaction):
        self.db, self.transaction = connection, transaction

    def conversation(self, cid: str, *, write: bool = False):
        row = self.db.execute('SELECT deleted_at,archived_at FROM conversations WHERE id=?', (cid,)).fetchone()
        if row is None or row['deleted_at'] is not None:
            raise FileRefused('This conversation is unavailable.')
        if write and row['archived_at'] is not None:
            raise FileRefused('Unarchive the conversation before creating or editing a file.')

    @staticmethod
    def payload(row) -> dict:
        return {**dict(row), 'sources': json.loads(row['sources'])}

    def list(self, cid: str) -> list[dict]:
        self.conversation(cid)
        return [dict(r) for r in self.db.execute(
            '''SELECT f.id,f.name,f.revision,f.created_at,f.updated_at FROM combined_files f
                JOIN conversations c ON c.id=f.conversation_id
                WHERE f.conversation_id=? AND c.deleted_at IS NULL ORDER BY f.created_at,f.id''',
            (cid,))]

    def get(self, cid: str, fid: str, revision: int | None = None) -> dict:
        self.conversation(cid)
        row = self.db.execute('''SELECT f.* FROM combined_files f JOIN conversations c ON c.id=f.conversation_id
            WHERE f.id=? AND f.conversation_id=? AND c.deleted_at IS NULL''', (fid, cid)).fetchone()
        if row is None:
            raise FileRefused('This file is unavailable in this conversation.')
        if revision is not None and row['revision'] != revision:
            raise FileRefused('This file changed. Reopen its latest saved revision.')
        return self.payload(row)

    def create(self, cid: str, name: str, sources: list[dict], join: str) -> dict:
        filename(name)
        keys = [(s['turn_id'], s['answer_message_id'], s['block_index']) for s in sources]
        if not 2 <= len(keys) <= SOURCE_LIMIT or len(set(keys)) != len(keys) or join not in ('newline', 'exact'):
            raise FileRefused('Select 2 to 32 distinct code blocks and a supported join method.')
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            bodies, provenance = [], []
            body_length = 0
            for source in sources:
                row = tx.execute('''SELECT t.conversation_id,t.answer_message_id,m.content FROM turns t
                    LEFT JOIN messages m ON m.id=t.answer_message_id WHERE t.id=?''', (source['turn_id'],)).fetchone()
                if (row is None or row['conversation_id'] != cid or row['content'] is None
                        or row['answer_message_id'] != source['answer_message_id']):
                    raise FileRefused('A source answer changed or is unavailable in this conversation. Reopen the block selection.')
                blocks = fenced_blocks(row['content'])
                index = source['block_index']
                if not 0 <= index < len(blocks):
                    raise FileRefused('A selected code block is unavailable. Reopen the block selection.')
                block = blocks[index]
                body_length += len(block.body) + (1 if bodies and join == 'newline' else 0)
                bodies.append(block.body)
                if body_length > BODY_LIMIT:
                    raise FileRefused(f'The selected blocks exceed the {BODY_LIMIT:,}-character editing limit.')
                provenance.append({**source, 'language': block.lang,
                    'body_sha256': hashlib.sha256(block.body.encode('utf-8')).hexdigest()})
            body = ('\n' if join == 'newline' else '').join(bodies)
            check_body(body)
            fid, stamp = new_id('file'), now()
            tx.execute('''INSERT INTO combined_files(id,conversation_id,name,body,sources,revision,created_at,updated_at)
                VALUES(?,?,?,?,?,1,?,?)''', (fid, cid, name, body, json.dumps({'join': join, 'blocks': provenance}), stamp, stamp))
            tx.execute('INSERT INTO combined_file_revisions(file_id,conversation_id,revision,name,body,edit_kind,turn_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (fid, cid, 1, name, body, 'created', None, stamp))
            tx.execute('INSERT INTO conversation_workspace(conversation_id,active_file_id,updated_at) VALUES(?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET active_file_id=excluded.active_file_id,updated_at=excluded.updated_at',
                       (cid, fid, stamp))
            return self.get(cid, fid)

    def edit(self, cid: str, fid: str, revision: int, name: str, body: str, *, edit_kind: str = 'manual', turn_id: str | None = None) -> dict:
        filename(name)
        check_body(body)
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            self.get(cid, fid, revision)
            stamp = now()
            tx.execute('''UPDATE combined_files SET name=?,body=?,revision=revision+1,updated_at=?
                WHERE id=? AND conversation_id=? AND revision=?''', (name, body, stamp, fid, cid, revision))
            tx.execute('INSERT INTO combined_file_revisions(file_id,conversation_id,revision,name,body,edit_kind,turn_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (fid, cid, revision + 1, name, body, edit_kind, turn_id, stamp))
            return self.get(cid, fid)

    def create_from_text(self, cid: str, name: str, body: str, *, turn_id: str | None = None,
                         sources: list[dict] | None = None, activate: bool = True) -> dict:
        """Create one HTML workspace file from already-assembled continuation text."""
        filename(name)
        check_body(body)
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            fid, stamp = new_id('file'), now()
            tx.execute('INSERT INTO combined_files(id,conversation_id,name,body,sources,revision,created_at,updated_at) VALUES(?,?,?,?,?,1,?,?)',
                       (fid, cid, name, body, json.dumps({'join': 'continue', 'blocks': sources or []}), stamp, stamp))
            tx.execute('INSERT INTO combined_file_revisions(file_id,conversation_id,revision,name,body,edit_kind,turn_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (fid, cid, 1, name, body, 'created', turn_id, stamp))
            if activate:
                tx.execute('INSERT INTO conversation_workspace(conversation_id,active_file_id,updated_at) VALUES(?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET active_file_id=excluded.active_file_id,updated_at=excluded.updated_at',
                           (cid, fid, stamp))
            return self.get(cid, fid)

    def create_from_block(self, cid: str, name: str, source: dict) -> dict:
        filename(name)
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            row = tx.execute('''SELECT t.conversation_id,t.answer_message_id,m.content FROM turns t
                LEFT JOIN messages m ON m.id=t.answer_message_id WHERE t.id=?''', (source['turn_id'],)).fetchone()
            if (row is None or row['conversation_id'] != cid or row['content'] is None
                    or row['answer_message_id'] != source['answer_message_id']):
                raise FileRefused('A source answer changed or is unavailable in this conversation. Reopen the block selection.')
            blocks = fenced_blocks(row['content']); index = source['block_index']
            if not 0 <= index < len(blocks):
                raise FileRefused('A selected code block is unavailable. Reopen the block selection.')
            block = blocks[index]; body = block.body; check_body(body)
            provenance = {**source, 'language': block.lang, 'body_sha256': hashlib.sha256(body.encode('utf-8')).hexdigest()}
            fid, stamp = new_id('file'), now()
            tx.execute('INSERT INTO combined_files(id,conversation_id,name,body,sources,revision,created_at,updated_at) VALUES(?,?,?,?,?,1,?,?)',
                       (fid, cid, name, body, json.dumps({'join': 'single', 'blocks': [provenance]}), stamp, stamp))
            tx.execute('INSERT INTO combined_file_revisions(file_id,conversation_id,revision,name,body,edit_kind,turn_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (fid, cid, 1, name, body, 'created', source['turn_id'], stamp))
            tx.execute('INSERT INTO conversation_workspace(conversation_id,active_file_id,updated_at) VALUES(?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET active_file_id=excluded.active_file_id,updated_at=excluded.updated_at',
                       (cid, fid, stamp))
            return self.get(cid, fid)

    def turn_revisions(self, cid: str) -> dict[str, dict]:
        """The latest non-deleted file revision each turn wrote, keyed by that turn's id."""
        self.conversation(cid)
        rows = self.db.execute("""SELECT file_id,name,revision,edit_kind,turn_id FROM combined_file_revisions
            WHERE conversation_id=? AND turn_id IS NOT NULL AND body IS NOT NULL ORDER BY created_at ASC, revision ASC, rowid ASC""", (cid,))
        out = {}
        for row in rows:
            out[row['turn_id']] = {'file_id': row['file_id'], 'name': row['name'], 'revision': row['revision'],
                                   'edit_kind': row['edit_kind']}
        return out

    def revisions(self, cid: str, fid: str) -> list[dict]:
        self.get(cid, fid)
        return [dict(r) for r in self.db.execute('''SELECT revision,name,edit_kind,turn_id,created_at FROM combined_file_revisions
            WHERE file_id=? AND conversation_id=? ORDER BY revision DESC''', (fid, cid))]

    def get_revision(self, cid: str, fid: str, revision: int) -> dict | None:
        self.conversation(cid)
        row = self.db.execute(
            '''SELECT r.name, r.body, r.revision FROM combined_file_revisions r
               JOIN conversations c ON c.id = r.conversation_id
               WHERE r.file_id = ? AND r.conversation_id = ? AND r.revision = ?
                 AND c.deleted_at IS NULL AND r.name IS NOT NULL AND r.body IS NOT NULL''',
            (fid, cid, revision),
        ).fetchone()
        if row is None:
            return None
        return {'id': fid, 'name': row['name'], 'revision': row['revision'], 'body': row['body']}

    def restore(self, cid: str, fid: str, target_revision: int, *, expected_revision: int | None = None) -> dict:
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            current = self.get(cid, fid, expected_revision)
            row = tx.execute('SELECT name,body FROM combined_file_revisions WHERE file_id=? AND conversation_id=? AND revision=?',
                             (fid, cid, target_revision)).fetchone()
            if row is None or row['name'] is None or row['body'] is None:
                raise FileRefused('This revision is unavailable.')
            filename(row['name'])
            check_body(row['body'])
            stamp = now()
            tx.execute('UPDATE combined_files SET name=?,body=?,revision=revision+1,updated_at=? WHERE id=? AND conversation_id=? AND revision=?',
                       (row['name'], row['body'], stamp, fid, cid, current['revision']))
            tx.execute('INSERT INTO combined_file_revisions(file_id,conversation_id,revision,name,body,edit_kind,turn_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                       (fid, cid, current['revision'] + 1, row['name'], row['body'], 'restore', None, stamp))
        return self.get(cid, fid)

    def active_file(self, cid: str) -> dict | None:
        self.conversation(cid)
        row = self.db.execute('''SELECT f.id,f.name,f.revision,f.updated_at FROM conversation_workspace w
            JOIN combined_files f ON f.id=w.active_file_id AND f.conversation_id=w.conversation_id
            JOIN conversations c ON c.id=w.conversation_id
            WHERE w.conversation_id=? AND c.deleted_at IS NULL AND f.name IS NOT NULL''', (cid,)).fetchone()
        return None if row is None else dict(row)

    def set_active_file(self, cid: str, fid: str | None) -> dict | None:
        with self.transaction() as tx:
            self.conversation(cid, write=True)
            if fid is not None:
                self.get(cid, fid)
            tx.execute('INSERT INTO conversation_workspace(conversation_id,active_file_id,updated_at) VALUES(?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET active_file_id=excluded.active_file_id,updated_at=excluded.updated_at',
                       (cid, fid, now()))
        return self.active_file(cid)
