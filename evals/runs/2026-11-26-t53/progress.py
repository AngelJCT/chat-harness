"""Compact, read-only progress for the long T53 run."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent
files = [p for p in root.glob('*/*/*.jsonl')
         if '.judged.' not in p.name and '.diagnostic.' not in p.name]
total = judged_total = complete = 0
judge_statuses = Counter()
current = None
for path in sorted(files, key=lambda p: p.stat().st_mtime):
    raw = [r for line in path.read_text().splitlines() if (r := json.loads(line)).get('record') == 'item']
    total += len(raw)
    expected = 30 if path.parent.name == 't39' else 14
    complete += len(raw) == expected
    current = f'{path.relative_to(root)} ({len(raw)}/{expected})'
    judged = path.with_name(path.stem+'.judged.jsonl')
    if judged.exists():
        items = [r for line in judged.read_text().splitlines() if (r := json.loads(line)).get('record') == 'item']
        judged_total += len(items)
        judge_statuses.update(r['judge']['status'] for r in items)
print(f'Answers {total}/888; arms complete {complete}/36; first judge records {judged_total}: {dict(judge_statuses)}')
print('Latest:', current)
