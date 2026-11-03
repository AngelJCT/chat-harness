"""Summarize observed E8 artifacts only; no inference or source export."""
from collections import Counter
import datetime as dt
import json
from pathlib import Path

from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.records import read_jsonl

p=Path(__file__).resolve().parent
state=json.loads((p/'run-status.json').read_text())
assert state['status']=='comparison_complete_judging_pending'
controls=list(read_jsonl(p/'controls.jsonl'))
runs={arm:[r for r in read_jsonl(p/f'{arm}.judged.jsonl') if r.get('record')=='item'] for arm in ('baseline','minimal')}
out={'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'descriptive single-run diagnostics, not independent semantic qualification'}
for arm, items in runs.items():
 cs=[r for r in controls if r['study']['arm']==arm]
 combined=cs+items
 stages=[s for i in combined for s in i['study']['stages']]
 out[arm]={'controls':{'screen_passed':sum(i['diagnostic']['passed'] for i in cs),'planned':len(cs),
  'supported_passed':sum(i['diagnostic']['passed'] for i in cs if i['diagnostic']['expected']=='answer'),
  'supported_planned':sum(i['diagnostic']['expected']=='answer' for i in cs),
  'failures':[{'id':i['question']['id'],'text':i['text'],'gate':i['study']['gate']} for i in cs if not i['diagnostic']['passed']]},
  'factual':{'reference_correct':sum(correct(i) for i in items),'planned':len(items),
   'gate_statuses':dict(Counter(i['study']['gate']['status'] for i in items)),
   'review_verdicts':dict(Counter(i['study'].get('review_verdict') for i in items)),
   'direct_abstentions':sum(i['study']['review_protocol']=='not_needed' for i in items),
   'judgments':dict(Counter(i['judge'].get('label') for i in items))},
  'dispatches':len(stages),'proposal_dispatches':sum(s['phase']=='proposal' for s in stages),
  'review_dispatches':sum(s['phase']=='review' for s in stages),
  'dispatch_time_s':round(sum(s['wall_time_s'] for s in stages),3),
  'control_item_wall_time_s':round(sum(i['wall_time_s'] for i in cs),3),
  'factual_item_wall_time_s':round(sum(i['wall_time_s'] for i in items),3),
  'factual_proposal_dispatch_time_s':round(sum(s['wall_time_s'] for i in items for s in i['study']['stages'] if s['phase']=='proposal'),3),
  'factual_review_dispatch_time_s':round(sum(s['wall_time_s'] for i in items for s in i['study']['stages'] if s['phase']=='review'),3),
  'invalid_proposals':sum(i['study']['proposal_protocol']=='invalid_output' for i in combined),
  'invalid_reviews':sum(i['study']['review_protocol']=='invalid_output' for i in combined),
  'normalized_usage_present':sum(s['usage'] is not None for s in stages),
  'input_count_exactness':sorted({s['input_count']['exactness'] for s in stages}),
  'hosted_judge_dispatches':sum(bool(i['judge'].get('attempt_id')) for i in items)}
pairs=list(zip(runs['baseline'],runs['minimal'],strict=True))
assert all(a['question']==b['question'] for a,b in pairs)
out['reference_gains']=[b['question']['id'] for a,b in pairs if not correct(a) and correct(b)]
out['reference_losses']=[b['question']['id'] for a,b in pairs if correct(a) and not correct(b)]
out['avoidable_reference_losses']=[q for q in out['reference_losses'] if q!='es-stable-03']
out['predeclared_desired_conflict_abstention_case']='es-stable-03'
out['identical_final_pairs']=sum(a['text']==b['text'] for a,b in pairs)
out['factual_pairs']=[{'id':a['question']['id'],'baseline':a['text'],'minimal':b['text'],
 'baseline_label':a['judge'].get('label'),'minimal_label':b['judge'].get('label')} for a,b in pairs]
with (p/'outcome-audit.json').open('x') as f:json.dump(out,f,indent=2,ensure_ascii=False)
print(json.dumps(out,indent=2,ensure_ascii=False))
