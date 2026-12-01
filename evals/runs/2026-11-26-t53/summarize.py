"""Read-only T53 accounting. Prints progress; --write emits derived summaries for review."""
import argparse
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics

from chat_harness.evaluation.judge import WRONG
from chat_harness.evaluation.report import EXPECTED_LABEL, outcome
from chat_harness.storage.evidence import sent_sources

ROOT = Path(__file__).resolve().parent


def read(path):
    rows = [json.loads(s) for s in path.read_text().splitlines()]
    return rows[0], [r for r in rows if r.get('record') == 'item']


def median(items, key):
    values = [i[key] for i in items if i.get(key) is not None]
    return None if not values else round(statistics.median(values), 3)


def is_good(item):
    return item['judge']['status'] == 'judged' and outcome(item) == EXPECTED_LABEL[item['question']['expected']]


def metric(items):
    judged = [i for i in items if i.get('judge', {}).get('status') == 'judged']
    checks = [i['harness']['check'] for i in items if i.get('harness', {}).get('check')]
    counted = [i for i in items if (t := i.get('server_timings')) and
               isinstance(t.get('prompt_n'), (int, float)) and isinstance(t.get('cache_n'), (int, float))]
    result = dict(items=len(items), statuses=dict(Counter(i['status'] for i in items)),
                  finish_reasons=dict(Counter(i.get('finish_reason') for i in items)),
                  blank_answers=sum(not i['text'].strip() for i in items),
                  good=sum(is_good(i) for i in judged),
                  outcomes=dict(Counter(outcome(i) for i in items)) if all('judge' in i for i in items) else None,
                  judge_statuses=dict(Counter(i.get('judge', {}).get('status', 'pending') for i in items)),
                  confidently_wrong=sum(outcome(i) in WRONG and not i['judge']['hedged'] for i in judged),
                  passed_over_candidates=sum(i['harness']['evidence_passed_over'] for i in items),
                  turns_passing_over=sum(bool(i['harness']['evidence_passed_over']) for i in items),
                  no_evidence=sum(not i['harness']['sources'] for i in items),
                  dispatches=sum(i['dispatches'] for i in items),
                  count_calls=sum(i['count_calls'] for i in items),
                  count_http_requests=sum(i['count_http_requests'] for i in items),
                  tokenizer_cache_hits=sum(i['tokenizer_cache_hits'] for i in items),
                  first_visible_text_median_s=median(items, 'first_visible_text_s'),
                  admission_median_s=median(items, 'admission_s'),
                  generation_median_s=median(items, 'generation_s'),
                  closing_think_in_visible_text=sum('</think>' in i['text'] for i in items),
                  answer_chars_median=None if not items else statistics.median(len(i['text']) for i in items),
                  answer_chars_max=max((len(i['text']) for i in items), default=0),
                  input_exactness=dict(Counter(i['harness']['context']['input']['exactness'] for i in items)),
                  admission_overruns=sum(i['harness']['context']['input']['value'] >
                                        i['harness']['context']['input_allowance'] for i in items),
                  server_input_observed=len(counted),
                  server_prompt_tokens_processed=sum(i['server_timings']['prompt_n'] for i in counted),
                  server_input_tokens_reused=sum(i['server_timings']['cache_n'] for i in counted),
                  turns_with_server_prefix_reuse=sum(i['server_timings']['cache_n'] > 0 for i in counted),
                  native_vs_server_mismatches=[i['question']['id'] for i in counted if
                      i['harness']['context']['input']['value'] !=
                      i['server_timings']['prompt_n'] + i['server_timings']['cache_n']],
                  answer_flags={k: sum(c.get(k, 0) for c in checks) for k in
                                ('unsupported', 'uncited', 'unknown_citations', 'unsent_links')})
    if items and items[0]['question']['id'].startswith('t53-'):
        result['by_kind'] = {k: dict(total=sum(i['question']['kind'] == k for i in items),
                                    good=sum(i['question']['kind'] == k and is_good(i) for i in judged))
                             for k in sorted({i['question']['kind'] for i in items})}
        result['failed_checks'] = [dict(case=i['case'], failed=[k for k, v in i['checks'].items() if not v])
                                   for i in items if not all(i['checks'].values())]
        result['fixture_search_dispatches'] = sum(i['fixture_search_dispatches'] for i in items)
        result['fixture_page_dispatches'] = sum(i['fixture_page_dispatches'] for i in items)
    return result


def evidence_hashes(path, items):
    result = {}
    with closing(sqlite3.connect(path.with_suffix('.db').as_uri()+'?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for item in items:
            passages = [dict(alias=s.alias, passage=asdict(s.passage))
                        for s in sent_sources(conn, item['harness']['turn_id'])]
            result[item['question']['id']] = hashlib.sha256(json.dumps(passages, sort_keys=True).encode()).hexdigest()
    return result


def main(write):
    rows, inputs, loaded = {}, {}, {}
    for path in sorted(ROOT.glob('*/*/*.jsonl')):
        if '.judged.' in path.name or '.diagnostic.' in path.name:
            continue
        judged = path.with_name(path.stem+'.judged.jsonl')
        _, raw = read(path)
        first_judged = judged
        repair = path.with_name(path.stem+'.judged.retry1.jsonl')
        if repair.exists() and len(read(repair)[1]) == len(raw):
            judged = repair
        _, items = read(judged) if judged.exists() else (None, raw)
        key = str(path.relative_to(ROOT))
        rows[key] = metric(items)
        rows[key]['generated_items'] = len(raw)
        rows[key]['judging_file'] = str(judged.relative_to(ROOT)) if judged.exists() else None
        rows[key]['first_judge_statuses'] = (dict(Counter(i['judge']['status'] for i in read(first_judged)[1]))
                                             if first_judged.exists() else None)
        loaded[key] = items
        print(key, 'answers', len(raw), 'judged', rows[key]['judge_statuses'],
              'good', rows[key]['good'], 'confidently_wrong', rows[key]['confidently_wrong'],
              'passed_over', rows[key]['turns_passing_over'])
        if write and '/t39/' in key and len(raw) == 30:
            inputs[key] = evidence_hashes(path, raw)
    if not write:
        return
    pairs = {}
    for key, values in loaded.items():
        if 'pass_over' not in key or len(values) != 30 or not all('judge' in r for r in values):
            continue
        baseline = key.replace('pass_over', 'stop')
        other = {r['question']['id']: r for r in loaded.get(baseline, [])}
        if len(other) != 30 or not all('judge' in r for r in other.values()):
            continue
        paired = [(other[r['question']['id']], r) for r in values]
        changed = {q for q, h in inputs[key].items() if inputs[baseline][q] != h}
        pairs[key] = dict(
            unscored_pairs=[b['question']['id'] for a, b in paired
                            if a['judge']['status'] != 'judged' or b['judge']['status'] != 'judged'],
            good_gains=[b['question']['id'] for a, b in paired if not is_good(a) and is_good(b)],
            good_losses=[b['question']['id'] for a, b in paired if is_good(a) and not is_good(b)],
            changed_evidence=sorted(changed),
            changed_evidence_good_gains=[b['question']['id'] for a, b in paired
                if b['question']['id'] in changed and not is_good(a) and is_good(b)],
            changed_evidence_good_losses=[b['question']['id'] for a, b in paired
                if b['question']['id'] in changed and is_good(a) and not is_good(b)],
            changed_input_counts=[b['question']['id'] for a, b in paired if
                                  a['harness']['context']['input'] != b['harness']['context']['input']])
    (ROOT/'summary.json').write_text(json.dumps(dict(rows=rows, pairs=pairs), indent=2)+'\n')
    review = []
    for key, items in loaded.items():
        for item in items:
            judge = item.get('judge')
            if judge is None:
                continue
            q = item['question']
            if q['id'].startswith('t53-') or not is_good(item):
                review.append(dict(arm=key, question=q, answer=item['text'], judge=judge,
                                   check=item['harness']['check'], citations=item['harness']['citations']))
    (ROOT/'answer-review.json').write_text(json.dumps(review, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true')
    main(parser.parse_args().write)
