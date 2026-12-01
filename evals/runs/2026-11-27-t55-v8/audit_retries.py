"""Read-only audit of live fixture-test answers and their retained synthetic stores."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from chat_harness.storage.evidence import sent_sources

OUT = Path(__file__).resolve().parent
results = []
for log in sorted(OUT.glob('*/t37/mixed-retry-tests.log')):
    verdict = log.with_name('mixed-retry-tests-result.json')
    if not verdict.exists():
        continue
    assert json.loads(verdict.read_text())['exit_code'] == 0
    answers = []
    for line in log.read_text().splitlines():
        if '{"language":' in line:
            answers.append(json.loads(line[line.index('{'):]))
    assert len(answers) == 16 and len({a['attempt_id'] for a in answers}) == 16
    assert len({(a['language'], a['reverse'], a['unchanged'], a['retry']) for a in answers}) == 16
    checked = set()
    dbs = sorted({p.resolve() for p in log.parent.glob('retry-stores/*/synthetic.db')})
    assert len(dbs) == 8
    for db in dbs:
        with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not conn.execute('PRAGMA foreign_key_check').fetchall()
            assert conn.execute('SELECT * FROM store_marks').fetchone()[0] == 'synthetic'
            assert conn.execute('SELECT COUNT(*) FROM conversations WHERE memory_enabled != 0').fetchone()[0] == 0
            for table in ('attempt_memory','memory_items','memory_pins','turn_library','maintenance_attempts','extraction_attempts'):
                assert conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == 0
            attempts = conn.execute('SELECT * FROM attempts').fetchall()
            assert len(attempts) == 2
            for attempt in attempts:
                answer = next(a for a in answers if a['attempt_id'] == attempt['id'])
                assert attempt['status'] == 'completed'
                assert attempt['model_file'] == log.parents[1].name + '.gguf'
                assert attempt['admitted_input_tokens'] == answer['input'] == answer['server_input']
                assert attempt['admitted_input_exactness'] == 'estimate'
                turn = conn.execute('SELECT * FROM turns WHERE id=?', (answer['turn_id'],)).fetchone()
                assert turn['max_attempts'] >= 2
                saved = conn.execute('SELECT content FROM messages WHERE attempt_id=? AND role=?',
                                     (attempt['id'],'assistant')).fetchone()
                assert saved['content'] == answer['answer']
                sources = sent_sources(conn, answer['turn_id'])
                assert len(sources) == 2 and sum(s.passage.stale for s in sources) == 1
                assert next(s.alias for s in sources if s.passage.stale) == ('S2' if answer['reverse'] else 'S1')
                old = next(s.passage for s in sources if s.passage.stale)
                other = next(s.passage for s in sources if not s.passage.stale)
                assert '5' in old.text and '9' in other.text
                assert old.fetched_at == '2026-11-15T12:00:00+00:00'
                assert other.fetched_at == ('2026-11-15T12:00:00+00:00' if answer['unchanged']
                                            else '2026-11-15T12:10:00+00:00')
                checked.add(attempt['id'])
    assert len(checked) == 16
    results.append(dict(model=log.parents[1].name, databases=8, answers=answers))
(OUT/'retry-audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'models':len(results),'databases':sum(r['databases'] for r in results),
                  'answers':sum(len(r['answers']) for r in results)}))
