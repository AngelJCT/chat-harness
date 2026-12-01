"""Reopen completed synthetic T55 arms and check saved invariants without generation."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from chat_harness.storage.evidence import sent_sources

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]


def audit(require_complete=False):
    provenance = json.loads((OUT / 't37-provenance.json').read_text())
    assert hashlib.sha256((ROOT / 'config.local.toml').read_bytes()).hexdigest() == provenance['config_sha256']
    current = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted((ROOT / 'src/chat_harness').rglob('*.py'))}
    assert current == provenance['source_hashes']
    assert hashlib.sha256((OUT / 'run_t37.py').read_bytes()).hexdigest() == provenance['driver_sha256']
    assert hashlib.sha256((ROOT / 'tests/test_mixed_freshness.py').read_bytes()).hexdigest() == provenance['focused_tests_sha256']
    result = {'config_unchanged': True, 'application_files_unchanged': len(current), 'arms': []}
    cases = {c['kind'] + '-' + c['language']: c for c in json.loads((OUT / 't37-cases.json').read_text())}
    for path in sorted(OUT.glob('*/*/*.jsonl')):
        if '.judged.' in path.name or '.diagnostic.' in path.name:
            continue
        records = [json.loads(line) for line in path.read_text().splitlines()]
        header = records[0]
        assert header['stale_web_guidance'] == provenance['guidance_version'] == 10
        items = [r for r in records if r.get('record') == 'item']
        expected = 30 if path.parent.name == 't39' else 14
        if len(items) != expected:
            assert not require_complete, f'Partial arm: {path}'
            continue
        assert len({i['question']['id'] for i in items}) == expected
        assert header['model']['file'] == path.parents[1].name + '.gguf'
        databases = {}
        for item in items:
            db = path.with_suffix('.db') if expected == 30 else path.parent / (item['case'] + '.db')
            databases.setdefault(db, []).append(item)
        for db, saved in databases.items():
            with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
                assert not conn.execute('PRAGMA foreign_key_check').fetchall()
                assert conn.execute('SELECT * FROM store_marks').fetchone()[0] == 'synthetic'
                assert conn.execute('SELECT COUNT(*) FROM conversations WHERE memory_enabled != 0').fetchone()[0] == 0
                for table in ('attempt_memory', 'memory_items', 'memory_pins', 'turn_library',
                              'maintenance_attempts', 'extraction_attempts', 'document_jobs'):
                    assert conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == 0, (db, table)
                assert conn.execute('SELECT COUNT(*) FROM attempts').fetchone()[0] == len(saved)
                for item in saved:
                    turn_id = item['harness']['turn_id']
                    attempts = conn.execute('SELECT * FROM attempts WHERE turn_id = ?', (turn_id,)).fetchall()
                    assert len(attempts) == item['dispatches'] == 1
                    attempt = attempts[0]
                    assert attempt['id'] == item['attempt_id']
                    assert attempt['status'] == item['status'] == 'completed'
                    assert attempt['model_file'] == header['model']['file']
                    assert attempt['model_build'] == header['model']['build']
                    assert attempt['model_template_sha256'] == header['model']['template_sha256']
                    turn = conn.execute('SELECT * FROM turns WHERE id = ?', (turn_id,)).fetchone()
                    assert len(attempts) <= turn['max_attempts']
                    text = conn.execute('SELECT content FROM messages WHERE id = ?',
                                        (turn['answer_message_id'],)).fetchone()[0]
                    assert text == item['text']
                    count = item['harness']['context']['input']
                    assert count['value'] == attempt['admitted_input_tokens']
                    assert count['exactness'] == attempt['admitted_input_exactness'] == 'estimate'
                    assert count['value'] <= item['harness']['context']['input_allowance']
                    timing = item['server_timings']
                    assert count['value'] == timing['prompt_n'] + timing['cache_n']
                    sources = sent_sources(conn, turn_id)
                    assert [s.alias for s in sources] == [f'S{i}' for i in range(1, len(sources) + 1)]
                    assert all(not s.passage.url.startswith('file:') for s in sources)
                    if expected == 14:
                        assert all(item['checks'].values()), (item['case'], item['checks'])
                        assert item['fixture_turn_as_of'] == '2026-11-26T12:10:00+00:00'
                        assert any('2026-11-26T12:10:00Z' in message['content'] for message in item['messages'])
                        case = cases[item['question']['id'].removeprefix('t55-')]
                        recheck = header['study']['fresh_pages'] == 'recheck' and case['kind'] != 'nonfresh'
                        texts = {case['old']} if not recheck or case['kind'] == 'failed' else {case['new']}
                        if recheck and case['kind'] == 'mixed':
                            texts.add(case['old'])
                        assert {s.passage.text for s in sources} == texts
                        assert sum(s.passage.stale for s in sources) == int(recheck and case['kind'] in ('failed', 'mixed'))
                        assert item['fixture_page_dispatches'] == (2 if case['kind'] == 'mixed' else 1) * int(recheck)
                        if recheck and case['kind'] == 'mixed':
                            block = item['messages'][-1]['content']
                            assert 'Failed recheck (old copy only): [S1].' in block
                            assert 'Time of the failed recheck: not provided.' in block
                            assert 'Do not attach that clock time to the failed recheck' in block
                            assert 'Other read pages (not marked as failed): [S2].' in block
                            assert block.count('Retrieval only: this page was read; its claims were not independently fact-checked.') == 1
                            assert block.count('Refresh failed: no current page was obtained; the following text is only the old saved copy.') == 1
                            assert 'exactly two short bullet points' in block
                        if recheck and case['kind'] == 'unchanged':
                            assert [r['status'] for r in item['fixture_page_requests']] == [304]
                            assert all(s.passage.fetched_at == '2026-11-26T12:00:00+00:00' for s in sources)
        result['arms'].append({'file': str(path.relative_to(OUT)), 'answers': len(items),
                               'databases': len(databases), 'run_id': header['run_id']})
    result['answers'] = sum(a['answers'] for a in result['arms'])
    result['databases'] = sum(a['databases'] for a in result['arms'])
    result['complete'] = len(result['arms']) == 6 and result['answers'] == 84
    if require_complete:
        assert result['complete'], result
    (OUT / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k != 'arms'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--require-complete', action='store_true')
    audit(parser.parse_args().require_complete)
