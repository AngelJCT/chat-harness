"""One auditable retry of malformed/failed judge calls; no local generation or label selection."""
import asyncio
import hashlib
import json
from pathlib import Path

from chat_harness.config import load_config
from chat_harness.evaluation.records import JsonlWriter
from chat_harness.evaluation.steps import rejudge_step
from chat_harness.providers import make_adapter

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]


def read(path):
    rows = [json.loads(s) for s in path.read_text().splitlines()]
    return rows[0], [r for r in rows if r.get('record') == 'item']


async def main():
    cfg = load_config(ROOT / 'config.local.toml')
    adapter = make_adapter(cfg.binding('strong_hosted'))
    for old_path in sorted(OUT.glob('*/*/*.judged.jsonl')):
        raw_path = old_path.with_name(old_path.name.replace('.judged.jsonl', '.jsonl'))
        header, raw = read(raw_path)
        _, old = read(old_path)
        expected = 30 if old_path.parent.name == 't39' else 14
        if len(raw) != expected or len(old) != expected:
            continue
        assert [i['question']['id'] for i in raw] == [i['question']['id'] for i in old]
        redo = {i for i, item in enumerate(old) if item['judge']['status'] in ('failed', 'unparseable')}
        if not redo:
            continue
        target = old_path.with_name(old_path.name.replace('.judged.jsonl', '.judged.retry1.jsonl'))
        if target.exists():
            _, result = read(target)
            assert len(result) == expected, f'Partial judge repair retained: {target}'
            continue
        carried = dict(file=str(old_path), sha256=hashlib.sha256(old_path.read_bytes()).hexdigest(),
                       reason='One retry for malformed/failed judge calls only; valid verdicts retained',
                       retried_question_ids=[old[i]['question']['id'] for i in sorted(redo)])
        with JsonlWriter(target) as out:
            await rejudge_step(out, adapter, header, raw, old, redo, carried,
                               lambda line: print(old_path.relative_to(OUT), line, flush=True))


if __name__ == '__main__':
    asyncio.run(main())
