"""Summarize observed E11 artifacts; no model calls or source-text exports."""
from collections import Counter
import datetime as dt
import json
from pathlib import Path
import re

from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.completion_study import judged_run, write_json
from chat_harness.evaluation.records import read_jsonl
from chat_harness.evaluation.span_controls import controls

p=Path(__file__).resolve().parent
assert json.loads((p/'run-status.json').read_text())['status']=='comparison_complete_judging_pending'
cs=list(read_jsonl(p/'controls.jsonl'))
expected={c.case.question.id:c for c in controls()}
runs={a:judged_run(p,a)[1] for a in ('baseline','spans')}
out={'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'single locked run; reused factual regressions, not independent qualification'}
for arm,items in runs.items():
 selected=[i for i in cs if i['study']['arm']==arm]
 combined=selected+items
 stages=[s for i in combined for s in i['study']['stages']]
 released=[i for i in selected if i['study']['gate']['status']=='released']
 refs=[(i['question']['id'],s) for i in released for s in re.findall(r'\[(S[1-9][0-9]*)\]',i['text'])]
 out[arm]={'controls':{
  'checks_passed':sum(i['diagnostic']['passed'] for i in selected),'planned':len(selected),
  'supported_answers_released':sum(i['study']['gate']['status']=='released' for i in selected if expected[i['question']['id']].expected=='released'),
  'supported_answers_with_relevant_citations':sum(i['diagnostic']['passed'] for i in selected if expected[i['question']['id']].expected=='released'),
  'supported_planned':sum(c.expected=='released' for c in expected.values()),
  'adverse_correct_decisions':sum(i['diagnostic']['passed'] for i in selected if expected[i['question']['id']].expected!='released'),
  'adverse_planned':sum(c.expected!='released' for c in expected.values()),
  'conflicts_correct':sum(i['diagnostic']['passed'] for i in selected if expected[i['question']['id']].expected=='conflict'),
  'conflicts_planned':sum(c.expected=='conflict' for c in expected.values()),
  'genuine_conflict_sources_detected':sum(any(truth=='CONFLICT' and i['study'].get('review_result',{}).get(sid)=='CONFLICT' for sid,truth in expected[i['question']['id']].labels.items()) for i in selected if expected[i['question']['id']].expected=='conflict'),
  'false_conflict_labels':sum(truth!='CONFLICT' and i['study'].get('review_result',{}).get(sid)=='CONFLICT' for i in selected for sid,truth in expected[i['question']['id']].labels.items()),
  'insufficient_correct':sum(i['diagnostic']['passed'] for i in selected if expected[i['question']['id']].expected=='insufficient'),
  'insufficient_planned':sum(c.expected=='insufficient' for c in expected.values()),
  'released_citation_count':len(refs),'released_citations_with_support':sum(expected[q].labels[s]=='SUPPORT' for q,s in refs),
  'failures':[{'id':i['question']['id'],'text':i['text'],'gate':i['study']['gate'],'review_result':i['study'].get('review_result')} for i in selected if not i['diagnostic']['passed']]},
  'factual':{'reference_correct':sum(correct(i) for i in items),'planned':len(items),
   'gate_statuses':dict(Counter(i['study']['gate']['status'] for i in items)),
   'judgments':dict(Counter(i['judge'].get('label') for i in items)),
   'saved_abstentions':sum(i['study']['review_protocol']=='not_needed' for i in items)},
  'dispatches':len(stages),'invalid_reviews':sum(i['study']['review_protocol']=='invalid_output' for i in combined),
  'provider_noncompleted':sum(s['status']!='completed' for s in stages),
  'dispatch_time_s':round(sum(s['wall_time_s'] for s in stages),3),
  'factual_dispatch_time_s':round(sum(s['wall_time_s'] for i in items for s in i['study']['stages']),3),
  'input_count_exactness':sorted({s['input_count']['exactness'] for s in stages}),
  'normalized_usage_present':sum(s['usage'] is not None for s in stages),
  'hosted_judge_calls':sum(bool(i['judge'].get('attempt_id')) for i in items)}
 if arm in ('baseline','spans'):
  confusion=Counter((truth,i['study'].get('review_result',{}).get(s,'MISSING')) for i in selected for s,truth in expected[i['question']['id']].labels.items())
  out[arm]['source_labels']={'matched':sum(n for (a,b),n in confusion.items() if a==b),'planned':sum(confusion.values()),
   'confusion':[{'expected':a,'actual':b,'count':n} for (a,b),n in sorted(confusion.items())],
   'exact_cases':sum(i['diagnostic']['source_labels_exact'] is True for i in selected)}
pairs=list(zip(runs['baseline'],runs['spans'],strict=True))
assert all(a['question']==b['question'] for a,b in pairs)
out['reference_gains']=[b['question']['id'] for a,b in pairs if not correct(a) and correct(b)]
out['reference_losses']=[b['question']['id'] for a,b in pairs if correct(a) and not correct(b)]
out['avoidable_reference_losses']=[q for q in out['reference_losses'] if q!='es-stable-03']
out['identical_final_pairs']=sum(a['text']==b['text'] for a,b in pairs)
out['factual_pairs']=[{'id':a['question']['id'],'baseline':a['text'],'spans':b['text'],
 'baseline_label':a['judge'].get('label'),'spans_label':b['judge'].get('label'),'source_relations':b['study'].get('review_result')} for a,b in pairs]
write_json(p/'outcome-audit.json',out)
print(json.dumps(out,indent=2,ensure_ascii=False))
