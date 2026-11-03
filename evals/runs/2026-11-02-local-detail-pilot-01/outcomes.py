"""Summarize the frozen E7 run; reads artifacts, never dispatches inference."""
import datetime as dt
import json
from pathlib import Path
from collections import Counter

from chat_harness.evaluation.records import read_jsonl
from chat_harness.evaluation.claim_gate_study import correct

p = Path(__file__).resolve().parent
state = json.loads((p / 'run-status.json').read_text())
assert state['status'] == 'diagnostics_complete_judging_pending'
controls = list(read_jsonl(p / 'controls.jsonl'))
runs = {arm: [r for r in read_jsonl(p / f'{arm}.judged.jsonl') if r.get('record') == 'item'] for arm in ('e6', 'e7')}
result = {'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'scope': 'descriptive paired diagnostic results, not independent semantic qualification'}
for arm, items in runs.items():
    rows = [r for r in controls if r['arm'] == arm]
    stats = {}
    for cohort in ('short', 'long'):
        cs = [r for r in rows if r['cohort'] == cohort]
        positive = [r for r in cs if r['expected_verdict'] == 'SUPPORTED']
        adverse = [r for r in cs if r['expected_verdict'] != 'SUPPORTED']
        stats[cohort] = {'cases': len(cs), 'expected_verdicts': sum(r['passed'] for r in cs),
            'supported_preserved': sum(r['status'] == 'released' for r in positive), 'supported_planned': len(positive),
            'adverse_released': sum(r['status'] == 'released' for r in adverse), 'adverse_planned': len(adverse),
            'adverse_valid_abstentions': sum(r['status'] == 'abstained' for r in adverse),
            'positive_failures': sum(r['status'] == 'failed' for r in positive),
            'adverse_failures': sum(r['status'] == 'failed' for r in adverse),
            'errors': dict(Counter(r.get('error') for r in cs if r['status'] == 'failed'))}
    all_rows = rows + [i['study'] for i in items]
    stages = [r['stage'] for r in all_rows if r['stage']]
    result[arm] = {'controls': stats,
        'factual': {'planned': len(items), 'reference_correct': sum(correct(i) for i in items),
            'outcomes': dict(Counter(i['judge'].get('label') for i in items)),
            'gate_status': dict(Counter(i['study']['status'] for i in items)),
            'verdicts': dict(Counter(i['study']['verdict'] for i in items)),
            'errors': {i['question']['id']: i['study'].get('error') for i in items if i['study']['status'] == 'failed'},
            'unchanged_saved_abstentions': sum(i['study']['review_protocol'] == 'not_needed' for i in items)},
        'dispatches': len(stages), 'dispatch_time_s': round(sum(s['wall_time_s'] for s in stages), 3),
        'control_dispatch_time_s': round(sum(r['stage']['wall_time_s'] for r in rows if r['stage']), 3),
        'factual_dispatch_time_s': round(sum(i['study']['stage']['wall_time_s'] for i in items if i['study']['stage']), 3),
        'normalized_usage_present': sum(s['usage'] is not None for s in stages),
        'input_count_exactness': sorted({s['input_count']['exactness'] for s in stages}),
        'judge_dispatches': sum(bool(i['judge'].get('attempt_id')) for i in items)}
pairs = list(zip(runs['e6'], runs['e7'], strict=True))
assert all(a['question'] == b['question'] for a, b in pairs)
result['paired_reference_gains'] = [b['question']['id'] for a, b in pairs if not correct(a) and correct(b)]
result['paired_reference_losses'] = [b['question']['id'] for a, b in pairs if correct(a) and not correct(b)]
result['identical_final_pairs'] = sum(a['text'] == b['text'] for a, b in pairs)
result['changed_answers'] = [{'id': b['question']['id'], 'e6_verdict': a['study']['verdict'], 'e7_verdict': b['study']['verdict'],
                            'e7_status': b['study']['status']} for a, b in pairs if a['text'] != b['text']]
with (p / 'outcome-audit.json').open('x') as f:
    json.dump(result, f, indent=2)
    f.write('\n')
print(json.dumps(result, indent=2))
