"""T53 frozen T39 evaluation. Run from the repository root with uv run python.

No application code/config edits. Complete files can be resumed; partial files
are retained and refused, never silently regenerated. Judge payload is D12's.
"""
import asyncio
import hashlib
import json
from pathlib import Path

from chat_harness.config import ContextSettings, load_config
from chat_harness.evaluation.questions import gold_oldest, load_question_set
from chat_harness.evaluation.recording import WebRecording, replayed_web
from chat_harness.evaluation.records import JsonlWriter, identity_fields
from chat_harness.evaluation.row import counting_check, extra_launch_args, find_model
from chat_harness.evaluation.steps import harness_step, judge_step
from chat_harness.local_models import LocalModels
from chat_harness.providers import make_adapter
from chat_harness.storage.store import ConversationStore, default_db_path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
SET = ROOT / 'evals/current/questions-2026-11.toml'
RECORDING = ROOT / 'evals/runs/2026-11-17-local-web_auto-59f6017f.web'
MODELS = ('TwIL-8B-Q8_0-verbose.gguf', 'Qwen3.8-27B-UD-IQ3_XXS.gguf')


def read_complete(path, count):
    rows = [json.loads(s) for s in path.read_text().splitlines()]
    items = [r for r in rows if r.get('record') == 'item']
    assert len(items) == count and len({r['question']['id'] for r in items}) == count, f'Partial file retained: {path}'
    assert not any(r.get('record') == 'stopped' for r in rows), f'Stopped file retained: {path}'
    return rows[0], items


async def judge_worker(queue, cfg):
    adapter = make_adapter(cfg.binding('strong_hosted'))
    while (path := await queue.get()) is not None:
        header, items = read_complete(path, 30)
        target = path.with_name(path.stem + '.judged.jsonl')
        if target.exists():
            read_complete(target, 30)
            continue
        with JsonlWriter(target) as out:
            await judge_step(out, adapter, header, items, lambda _: None)
        _, judged = read_complete(target, 30)
        print('JUDGED', path.relative_to(OUT),
              {s: sum(r['judge']['status'] == s for r in judged) for s in ('judged', 'failed', 'unparseable')}, flush=True)


async def main():
    cfg_path = ROOT / 'config.local.toml'
    config_hash = hashlib.sha256(cfg_path.read_bytes()).hexdigest()
    cfg = load_config(cfg_path)
    extra, settings = extra_launch_args(cfg.local_models, '--reasoning off')
    binding = cfg.binding(settings.binding)
    questions, sha = load_question_set(SET)
    recording = WebRecording.load(RECORDING)
    assert recording.manifest['question_set_sha256'] == sha
    selected, expired = questions.runnable(recording.date())
    assert len(selected) == 30 and not expired
    assert (recording.date() - gold_oldest(selected)).days <= 7
    manifest = OUT / 't39-provenance.json'
    if not manifest.exists():
        manifest.write_text(json.dumps({'config_sha256': config_hash, 'set_sha256': sha,
            'recording': recording.label(), 'extra_args': list(extra), 'repeats': 3,
            'source_hashes': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted((ROOT / 'src/chat_harness').rglob('*.py'))}}, indent=2)+'\n')
    else:
        assert json.loads(manifest.read_text())['config_sha256'] == config_hash
    queue = asyncio.Queue()
    judge_task = asyncio.create_task(judge_worker(queue, cfg))
    shared = LocalModels(settings, binding, data_dir=default_db_path().parent)
    try:
        with shared.switch_lock():
            for name in MODELS:
                folder = OUT / name.removesuffix('.gguf') / 't39'
                folder.mkdir(parents=True, exist_ok=True)
                models = LocalModels(settings, binding, data_dir=folder / 'runtime')
                peers = [LocalModels(s, cfg.binding(s.binding), data_dir=folder / 'runtime')
                         for s in (cfg.mlx_models, cfg.lamq_models) if s]
                model = find_model(models, name)
                try:
                    for line in await models.load(model, peers=peers): print(line, flush=True)
                    adapter = make_adapter(binding)
                    await adapter.prepare()
                    assert adapter.identity.model_path == model.path
                    check_path = folder / 'counting.json'
                    if not check_path.exists():
                        check = await counting_check(adapter, lambda s: print(s, flush=True))
                        check_path.write_text(json.dumps(check, indent=2)+'\n')
                    check = json.loads(check_path.read_text())
                    launch = {'launch_args': list(models.started.argv[3:]), 'launch_extra': list(extra)}
                    for budget in (binding.execution.evidence_limit_tokens, 512):
                        arm_binding = binding.model_copy(update={'execution': binding.execution.model_copy(
                            update={'evidence_limit_tokens': budget})})
                        for repetition in (1, 2, 3):
                            for fit in (('pass_over', 'stop') if repetition == 2 else ('stop', 'pass_over')):
                                run_id = f't53-{name.removesuffix(".gguf")}-b{budget}-r{repetition}-{fit}'
                                path = folder / f'b{budget}-r{repetition}-{fit}.jsonl'
                                if not path.exists():
                                    replay = WebRecording.load(RECORDING)
                                    web = replayed_web(cfg.web.model_copy(update={'coverage_trigger': 'off', 'local_roots': []}), replay)
                                    header = dict(run_id=run_id, set_path=SET, set_sha256=sha, questions=30,
                                                  repo_root=ROOT, arm='web_auto', model_launch=launch)
                                    def progress(done, record):
                                        if record.get('record') == 'stopped': raise RuntimeError(record['detail'])
                                        if done % 5 == 0: print(name, budget, repetition, fit, done, '/30', flush=True)
                                    with ConversationStore.open(path.with_suffix('.db'), synthetic=True) as store, JsonlWriter(path) as out:
                                        identity = await harness_step(out, store, arm_binding, web, 'web_auto', selected,
                                            header, progress, database=path.with_suffix('.db'),
                                            context=ContextSettings(evidence_fit=fit), now=lambda: replay.recorded_at,
                                            misses=lambda: replay.misses,
                                            extra={'web_source': 'recording', 'web_recording': replay.label(),
                                                   'counting_check': check, 'study': {'ticket': 'T53', 'budget': budget,
                                                       'repeat': repetition, 'fit': fit, 'synthetic': True}})
                                        assert identity.model_path == model.path and not replay.misses
                                        assert store._conn.execute('SELECT COUNT(*) FROM attempts').fetchone()[0] <= 30
                                read_complete(path, 30)
                                await queue.put(path)
                                if judge_task.done(): await judge_task
                finally:
                    await models.shutdown()
    finally:
        await queue.put(None)
        await judge_task
        assert hashlib.sha256(cfg_path.read_bytes()).hexdigest() == config_hash


if __name__ == '__main__':
    asyncio.run(main())
