"""Final read-only comparison, dispatch accounting and runtime/default checks."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import socket
from urllib.parse import urlparse

from chat_harness.config import ContextSettings, load_config

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
OLD = ROOT / 'evals/runs/2026-11-27-t54-v6'
audit = json.loads((OUT/'audit.json').read_text())
assert audit['complete'] and audit['answers'] == 84
focus = json.loads((OUT/'retry-audit.json').read_text())
assert len(focus) == 2 and sum(len(r['answers']) for r in focus) == 32
assert (OUT/'t37-cases.json').read_bytes() == (OLD/'t37-cases.json').read_bytes()
unchanged = changed = 0
for path in OUT.glob('*/t37/r*-recheck.jsonl'):
    previous = {r['question']['id'].removeprefix('t54-'): r for line in
                (OLD/path.relative_to(OUT)).read_text().splitlines()
                if (r:=json.loads(line)).get('record') == 'item'}
    for line in path.read_text().splitlines():
        r = json.loads(line)
        if r.get('record') != 'item':
            continue
        before = previous[r['question']['id'].removeprefix('t55-')]
        assert r['sources'] == before['sources']
        if r['question']['kind'] == 'mixed':
            assert r['messages'] != before['messages']
            changed += 1
        else:
            assert r['messages'] == before['messages']
            unchanged += 1
assert (unchanged, changed) == (72, 12)
primary, judge_attempts = Counter(), set()
for path in OUT.glob('*/t37/*.judged*.jsonl'):
    for line in path.read_text().splitlines():
        r = json.loads(line)
        if r.get('record') != 'item':
            continue
        judge = r['judge']
        judge_attempts.add(judge['attempt_id'])
        if path.name.endswith('.judged.jsonl'):
            primary[judge['status']] += 1
probes = [json.loads(p.read_text()) for p in OUT.glob('*/t37/counting.json')]
assert len(probes) == 2 and all(p['outcome'] == 'match' for p in probes)
assert all(v['native'] == v['prompt_n'] + v['cache_n'] for p in probes for v in p['probes'])
cfg = load_config(ROOT/'config.local.toml')
url = urlparse(cfg.binding(cfg.local_models.binding).connection.base_url)
try:
    with socket.create_connection((url.hostname, url.port), timeout=2):
        stopped = False
except ConnectionRefusedError:
    stopped = True
assert stopped, 'The local model endpoint is still running'
result = dict(non_mixed_requests_identical_to_T54=unchanged,
              mixed_sources_identical_only_guidance_changed=changed,
              primary_judge_statuses=dict(primary), distinct_judge_attempts=len(judge_attempts),
              local_answers=116, counting_probe_dispatches=sum(p['dispatches'] for p in probes),
              local_model_endpoint_stopped=stopped,
              config_sha256=hashlib.sha256((ROOT/'config.local.toml').read_bytes()).hexdigest(),
              defaults=dict(fresh_pages=cfg.web.fresh_pages, result_dates=cfg.web.result_dates,
                            evidence_fit=(cfg.context or ContextSettings()).evidence_fit,
                            web_endpoint=cfg.web.base_url))
(OUT/'completion.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
