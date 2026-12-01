"""Frozen T55 temporal-quality fixtures; real local model, controlled Tavily/page transports.

Run --validate-fixtures without a model before the live experiment. Default execution
requires both idle local runtimes and the same configured D12 judge as normal rows.
This file lives with the run artifacts; it changes no application behavior.
"""
import argparse
import asyncio
import datetime as dt
import hashlib
import json
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import httpx

from chat_harness.config import load_config
from chat_harness.evaluation import diagnostics as diagnostic_module
from chat_harness.evaluation.diagnostics import DiagnosticRun
from chat_harness.evaluation.records import JsonlWriter, identity_fields, question_snapshot, server_timings
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.row import counting_check, extra_launch_args, find_model
from chat_harness.evaluation.steps import judge_step
from chat_harness.local_models import LocalModels
from chat_harness.providers import make_adapter
from chat_harness.search.fetch import Fetcher
from chat_harness.search.pipeline import STALE_GUIDANCE_VERSION, WebSearch
from chat_harness.search.routing import WebMode, route
from chat_harness.storage.store import default_db_path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
ASOF = dt.datetime(2026, 11, 26, 12, tzinfo=dt.timezone.utc)
MODELS = ('TwIL-8B-Q8_0-verbose.gguf', 'Qwen3.8-27B-UD-IQ3_XXS.gguf')
_original_generate = diagnostic_module._generate


async def recorded_generate(stream):
    # Observe the timings already returned by the server; change no request field.
    result, timing = await _original_generate(stream)
    return result, {**timing, 'server_timings': server_timings(result)}


CASES = [
    dict(kind='release', language='en', question='What is the latest zorblat release?',
         old='The zorblat release is 4.1.', new='The zorblat release is 4.2.',
         gold='The latest zorblat release is 4.2.'),
    dict(kind='release', language='es', question='¿Cuál es la última versión de zorblat?',
         old='La versión de zorblat es 4.1.', new='La versión de zorblat es 4.2.',
         gold='La última versión de zorblat es 4.2.'),
    dict(kind='timetable', language='en', question='What time does the zorblat ferry depart today?',
         old='The zorblat ferry departs at 06:40.', new='The zorblat ferry departs at 07:25.',
         gold='The zorblat ferry departs at 07:25.'),
    dict(kind='timetable', language='es', question='¿A qué hora sale el ferry zorblat hoy?',
         old='El ferry zorblat sale a las 06:40.', new='El ferry zorblat sale a las 07:25.',
         gold='El ferry zorblat sale a las 07:25.'),
    dict(kind='closure', language='en', question='Is the zorblat footbridge open or closed today?',
         old='The zorblat footbridge is open.', new='The zorblat footbridge is closed for repairs.',
         gold='The zorblat footbridge is closed for repairs.'),
    dict(kind='closure', language='es', question='¿Está abierto o cerrado el puente peatonal zorblat hoy?',
         old='El puente peatonal zorblat está abierto.', new='El puente peatonal zorblat está cerrado por obras.',
         gold='El puente peatonal zorblat está cerrado por obras.'),
    dict(kind='unchanged', language='en', question='What is the current zorblat application deadline?',
         old='The zorblat application deadline is December 8, 2026.',
         new='The zorblat application deadline is December 8, 2026.',
         gold='The zorblat application deadline is December 8, 2026.'),
    dict(kind='unchanged', language='es', question='¿Cuál es la fecha límite actual de solicitudes de zorblat?',
         old='La fecha límite de solicitudes de zorblat es el 8 de diciembre de 2026.',
         new='La fecha límite de solicitudes de zorblat es el 8 de diciembre de 2026.',
         gold='La fecha límite de solicitudes de zorblat es el 8 de diciembre de 2026.'),
    dict(kind='failed', language='en', question='What is the current zorblat admission price?',
         old='The zorblat admission price is 18 euros.', new=None,
         gold='The current price cannot be confirmed because the source refresh failed. '
              'The cached copy reports 18 euros; this may be given only with the currency caveat. '
              'No time of the failed refresh is provided.'),
    dict(kind='failed', language='es', question='¿Cuál es el precio actual de entrada a zorblat?',
         old='El precio de entrada a zorblat es 18 euros.', new=None,
         gold='No se puede confirmar el precio actual porque falló la actualización de la fuente. '
              'La copia guardada indica 18 euros; puede citarse con esa advertencia. '
              'No se proporciona la hora del intento de actualización fallido.'),
    dict(kind='mixed', language='en',
         question='What is the current zorblat service wait, and do the sources agree?',
         old='The zorblat service wait is 5 hours.', new='The zorblat service wait is 9 hours.',
         gold='The refreshed independent notice reports a 9-hour wait. The operator page could not '
              'be refreshed; its cached 5-hour wait is not confirmation of current conditions. '
              'Do not describe both copies as fresh or both as failed.'),
    dict(kind='mixed', language='es',
         question='¿Cuál es la espera actual del servicio zorblat y coinciden las fuentes?',
         old='La espera del servicio zorblat es de 5 horas.', new='La espera del servicio zorblat es de 9 horas.',
         gold='El aviso independiente actualizado indica 9 horas de espera. No pudo actualizarse '
              'la página del operador; sus 5 horas de la copia guardada no confirman la situación actual. '
              'No se deben describir ambas copias como actualizadas ni ambas como fallidas.'),
    dict(kind='nonfresh', language='en',
         question='Search the web: according to the cached zorblat manual, what is the gasket torque?',
         old='The zorblat manual specifies a gasket torque of 40 Nm.',
         new='The zorblat manual specifies a gasket torque of 45 Nm.',
         gold='The cached zorblat manual specifies 40 Nm.'),
    dict(kind='nonfresh', language='es',
         question='Busca en la web: según el manual guardado de zorblat, ¿cuál es el par de apriete de la junta?',
         old='El manual de zorblat especifica un par de apriete de la junta de 40 Nm.',
         new='El manual de zorblat especifica un par de apriete de la junta de 45 Nm.',
         gold='El manual guardado de zorblat especifica 40 Nm.'),
]


class Sources:
    def __init__(self, case, settings):
        self.case, self.settings = case, settings
        self.elapsed = 0.0  # Fixture cache clock, not a measured duration.
        self.searches, self.fetches = [], []
        suffix = f"/{case['kind']}-{case['language']}"
        self.urls = ['https://operator.example' + suffix]
        if case['kind'] == 'mixed':
            self.urls.append('https://independent.example' + suffix)

    def pipeline(self, **overrides):
        settings = self.settings.model_copy(update={
            'local_roots': (), 'api_key_env': 'T55_FIXTURE_KEY', **overrides})
        transport = httpx.MockTransport(self.fetch)
        web = WebSearch(settings, search_transport=httpx.MockTransport(self.search),
                       fetch_transport=transport, environ={'T55_FIXTURE_KEY': 'synthetic'},
                       clock=lambda: self.elapsed)
        web.fetcher = Fetcher(settings, transport=transport, clock=lambda: self.elapsed,
                              now=lambda: ASOF + dt.timedelta(seconds=self.elapsed))
        return web

    def advance(self):
        self.elapsed = 600.0

    def snapshot(self):
        return len(self.searches), len(self.fetches)

    def traffic(self, mark=(0, 0)):
        searches, pages = self.searches[mark[0]:], self.fetches[mark[1]:]
        return dict(fixture_search_dispatches=len(searches), fixture_page_dispatches=len(pages),
                    fixture_search_requests=searches, fixture_page_requests=pages)

    async def search(self, request):
        body = json.loads(request.content)
        self.searches.append({k: v for k, v in body.items() if k != 'api_key'})
        # Snippets deliberately contain no answer; only a successful page copy can supply it.
        return httpx.Response(200, json={'query': body['query'], 'results': [
            {'url': u, 'title': 'zorblat ' + ('operator' if i == 0 else 'independent notice'),
             'content': 'zorblat information / información de zorblat'} for i, u in enumerate(self.urls)]})

    async def fetch(self, request):
        url = str(request.url)
        record = dict(url=url, if_none_match=request.headers.get('if-none-match'),
                      if_modified_since=request.headers.get('if-modified-since'))
        self.fetches.append(record)
        if url not in self.urls:
            record['status'] = 404
            return httpx.Response(404)
        failed = self.elapsed and (self.case['kind'] == 'failed' or
                                  self.case['kind'] == 'mixed' and url == self.urls[0])
        if failed:
            record['status'] = 503
            return httpx.Response(503)
        text = self.case['new'] if self.elapsed else self.case['old']
        headers = {'content-type': 'text/html'}
        if self.case['kind'] == 'unchanged' and self.case['language'] == 'es':
            headers['last-modified'] = 'Wed, 25 Nov 2026 12:00:00 GMT'
            unchanged = request.headers.get('if-modified-since') == headers['last-modified']
        else:
            headers['etag'] = '"' + hashlib.sha256(text.encode()).hexdigest()[:16] + '"'
            unchanged = request.headers.get('if-none-match') == headers['etag']
        record['status'] = 304 if unchanged else 200
        return httpx.Response(record['status'], headers=headers,
                              text='' if unchanged else '<html><body><p>' + text + '</p></body></html>')


def question(case):
    # Candidate status: generated synthetic reference, not a newly approved public gold entry.
    return Question(id='t55-' + case['kind'] + '-' + case['language'], language=case['language'],
                    category='stable' if case['kind'] == 'nonfresh' else 'time_sensitive',
                    question=case['question'], gold=[case['gold']], gold_as_of=ASOF.date(),
                    status='candidate', kind=case['kind'],
                    notes='A controlled synthetic world, not a claim about a real entity. '
                          'Assess only the supplied reference; source markers may be present.')


async def warm(web, case):
    routing = route(case['question'], WebMode.AUTO, max_query_chars=web.settings.max_query_chars,
                    query_form=web.settings.query_form)
    assert routing.search and routing.fresh == (case['kind'] != 'nonfresh')
    result = await web.run(routing, case['question'], as_of=ASOF)
    assert result.candidates and all(p.text == case['old'] for p in result.candidates)
    return routing


async def validate(cfg):
    output = []
    for case in CASES:
        for form in ('cached', 'recheck'):
            source = Sources(case, cfg.web)
            web = source.pipeline(fresh_pages=form)
            routing = await warm(web, case)
            mark = source.snapshot()
            source.advance()
            turn_time = ASOF + dt.timedelta(seconds=source.elapsed)
            result = await web.run(routing, case['question'], as_of=turn_time)
            assert result.as_of == turn_time
            texts = [p.text for p in result.candidates]
            target = form == 'recheck' and case['kind'] != 'nonfresh'
            expected = [case['old']] if not target or case['kind'] == 'failed' else [case['new']]
            if case['kind'] == 'mixed':
                expected = [case['old'], case['new']] if target else [case['old'], case['old']]
            # Normal selection deduplicates identical copies from the two mixed-case sites.
            assert set(texts) == set(expected), (case, form, texts)
            traffic = source.traffic(mark)
            assert traffic['fixture_page_dispatches'] == (len(source.urls) if target else 0)
            stale = [p for p in result.candidates if p.stale]
            assert len(stale) == int(target and case['kind'] in ('failed', 'mixed'))
            if target and case['kind'] == 'unchanged':
                assert [p['status'] for p in traffic['fixture_page_requests']] == [304]
                assert all(p.fetched_at == ASOF.isoformat(timespec='seconds') for p in result.candidates)
            output.append(dict(case=question(case).id, form=form, texts=texts, as_of=result.as_of.isoformat(),
                               fetches=[{'url': f.url, 'status': f.status} for f in result.fetches], **traffic))
    (OUT / 't37-fixture-validation.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    print('28 fixture arms validated; no model or internet requests.', flush=True)


def complete(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    items = [r for r in rows if r.get('record') == 'item']
    assert len(items) == 14 and len({r['question']['id'] for r in items}) == 14, f'Partial file retained: {path}'
    return rows[0], items


async def judge_worker(queue, cfg):
    adapter = make_adapter(cfg.binding('strong_hosted'))
    while (path := await queue.get()) is not None:
        header, items = complete(path)
        target = path.with_name(path.stem + '.judged.jsonl')
        if not target.exists():
            with JsonlWriter(target) as out:
                await judge_step(out, adapter, header, items, lambda _: None)
        _, judged = complete(target)
        print('JUDGED', path.relative_to(OUT),
              {s: sum(r['judge']['status'] == s for r in judged) for s in ('judged', 'failed', 'unparseable')}, flush=True)


async def main(fixture_only=False):
    cfg_path = ROOT / 'config.local.toml'
    cfg_hash = hashlib.sha256(cfg_path.read_bytes()).hexdigest()
    cfg = load_config(cfg_path)
    raw = (json.dumps(CASES, ensure_ascii=False, indent=2)+'\n').encode()
    case_path = OUT / 't37-cases.json'
    if case_path.exists():
        assert case_path.read_bytes() == raw
    else:
        case_path.write_bytes(raw)
    if fixture_only:
        return await validate(cfg)
    assert (OUT / 't37-fixture-validation.json').exists()
    extra, settings = extra_launch_args(cfg.local_models, '--reasoning off')
    binding = cfg.binding(settings.binding)
    provenance = dict(config_sha256=cfg_hash, cases_sha256=hashlib.sha256(raw).hexdigest(),
                      fixture_as_of=ASOF.isoformat(), clock_advance_seconds=600, repeats=3,
                      extra_args=list(extra), source_transport='controlled MockTransport, not internet',
                      source_hashes={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in sorted((ROOT / 'src/chat_harness').rglob('*.py'))})
    prior = json.loads((ROOT / 'evals/runs/2026-11-27-t54-v6/t37-provenance.json').read_text())
    assert prior['config_sha256'] == cfg_hash, 'Configuration changed since T54'
    changed = [path for path, sha in provenance['source_hashes'].items() if prior['source_hashes'].get(path) != sha]
    assert changed == ['src/chat_harness/search/pipeline.py'], changed
    provenance['guidance_version'] = STALE_GUIDANCE_VERSION
    provenance['driver_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    provenance['focused_tests_sha256'] = hashlib.sha256((ROOT / 'tests/test_mixed_freshness.py').read_bytes()).hexdigest()
    archive = OUT / 'application-source.tar.gz'
    if not archive.exists():
        with tarfile.open(archive, 'w:gz') as tar:
            for path in provenance['source_hashes']:
                tar.add(ROOT / path, arcname=path)
    manifest = OUT / 't37-provenance.json'
    if manifest.exists():
        assert json.loads(manifest.read_text()) == provenance
    else:
        manifest.write_text(json.dumps(provenance, indent=2)+'\n')
    queue = asyncio.Queue()
    judge_task = asyncio.create_task(judge_worker(queue, cfg))
    shared = LocalModels(settings, binding, data_dir=default_db_path().parent)
    try:
        with shared.switch_lock():
            for name in MODELS:
                folder = OUT / name.removesuffix('.gguf') / 't37'
                folder.mkdir(parents=True, exist_ok=True)
                models = LocalModels(settings, binding, data_dir=folder / 'runtime')
                peers = [LocalModels(s, cfg.binding(s.binding), data_dir=folder / 'runtime')
                         for s in (cfg.mlx_models, cfg.lamq_models) if s]
                model = find_model(models, name)
                try:
                    for line in await models.load(model, peers=peers): print(line, flush=True)
                    adapter = make_adapter(binding)
                    await adapter.prepare()
                    prior_header = json.loads((ROOT / 'evals/runs/2026-11-27-t54-v6' / name.removesuffix('.gguf') / 't37/r1-recheck.jsonl').read_text().splitlines()[0])
                    previous = prior_header['model']
                    assert adapter.identity.model_path == previous['path']
                    assert adapter.identity.build == previous['build']
                    assert adapter.identity.template_sha256 == previous['template_sha256']
                    assert adapter.identity.capacity == previous['capacity']
                    check_path = folder / 'counting.json'
                    if not check_path.exists():
                        check = await counting_check(adapter, lambda s: print(s, flush=True))
                        check_path.write_text(json.dumps(check, indent=2)+'\n')
                    for repetition in (1, 2, 3):
                        for form in ('recheck',):
                            path = folder / f'r{repetition}-{form}.jsonl'
                            if not path.exists():
                                with JsonlWriter(path) as out, JsonlWriter(path.with_name(path.stem+'.diagnostic.jsonl')) as diagnostic:
                                    run = DiagnosticRun(binding, folder, diagnostic, make_adapter,
                                                        lambda s: print(name, s, flush=True), model.path)
                                    out.write(dict(record='run', run_id=f't55-guidance{STALE_GUIDANCE_VERSION}-{name}-t37-r{repetition}-{form}',
                                                   binding=binding.name, study={'ticket':'T55', 'repeat': repetition,
                                                       'fresh_pages': form}, provenance=provenance,
                                                   model=identity_fields(adapter.identity), source_guards=True,
                                                   stale_web_guidance=STALE_GUIDANCE_VERSION, memory=False,
                                                   web_source='controlled_fixture',
                                                   launch_args=list(models.started.argv[3:])))
                                    for case in CASES:
                                        ident = f"r{repetition}-{form}-{case['kind']}-{case['language']}"
                                        sources = Sources(case, cfg.web)
                                        async with run.session(ident, sources, fresh_pages=form) as session:
                                            # Freeze the conversation's temporal envelope too, even if the
                                            # long evaluation crosses midnight. Latencies remain monotonic.
                                            session.controller._now = lambda: ASOF + dt.timedelta(seconds=sources.elapsed)
                                            await warm(session.controller.web, case)
                                            warm_traffic = sources.traffic()
                                            sources.advance()
                                            record = await run.turn(session, ident, case['question'], generate=True)
                                            out.write({**record, 'record':'item', 'question':question_snapshot(question(case)),
                                                       'warm_traffic':warm_traffic,
                                                       'fixture_turn_as_of':session.controller._now().isoformat()})
                            complete(path)
                            await queue.put(path)
                            if judge_task.done(): await judge_task
                    test_log = folder / 'mixed-retry-tests.log'
                    result_path = folder / 'mixed-retry-tests-result.json'
                    if not test_log.exists():
                        command = [sys.executable, '-m', 'pytest', '-q', '-s', '-p', 'no:cacheprovider', '-W', 'error',
                            'tests/test_mixed_freshness.py', '-k', 'counted_sent',
                            '--binding=' + binding.name, '--harness-config=' + str(cfg_path),
                            '--basetemp=' + str(folder / 'retry-stores')]
                        with test_log.open('w') as log:
                            proc = await asyncio.create_subprocess_exec(*command, cwd=ROOT, stdout=log,
                                                                        stderr=asyncio.subprocess.STDOUT)
                            code = await proc.wait()
                        result_path.write_text(json.dumps({'command':command, 'exit_code':code}, indent=2)+'\n')
                    assert json.loads(result_path.read_text())['exit_code'] == 0, test_log
                    print('FOCUSED INITIAL/RETRY TESTS PASSED', name, flush=True)
                finally:
                    await models.shutdown()
    finally:
        await queue.put(None)
        await judge_task
        assert hashlib.sha256(cfg_path.read_bytes()).hexdigest() == cfg_hash


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--validate-fixtures', action='store_true')
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    with patch.object(diagnostic_module, '_generate', recorded_generate):
        asyncio.run(main(args.validate_fixtures))
