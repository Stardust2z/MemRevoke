"""Offline scoring only. Never imported into the model inference worker."""
import hashlib
import importlib.util
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runs/validation_20261110'


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


manifest = load(RUN / 'manifest.json')
assert sha(RUN / 'protocol/gold.json') == manifest['gold_sha256']
assert sha(RUN / 'protocol/phase4_metrics.py') == manifest['scorer_sha256']
spec = importlib.util.spec_from_file_location('frozen_scoring', RUN / 'protocol/phase4_metrics.py')
scorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorer)
cases = {c['id']: c for c in load(RUN / 'protocol/cases_public.json')['cases']}
gold = load(RUN / 'protocol/gold.json')
records = []
for category in ('repair', 'fresh'):
    for path in sorted((RUN / category).glob('*/*/*/result.json')):
        row = load(path)
        c = cases[row['case_id']]
        grade = scorer.score(row.get('answer', {}).get('text'), c['fields'], gold[c['id']], c['choices'])
        # Failed transport/commit is not an accepted task response.
        if row['error']:
            grade.update(strict_success=False, content_success=False)
        row['score'] = grade
        row['result_path'] = str(path.relative_to(RUN))
        row['new_model_calls'] = len(row['new_calls'])
        row['tokens'] = sum(json.loads(call['response_json']).get('usage', {}).get('total_tokens', 0)
                            for call in row['new_calls'] if call.get('response_json'))
        row['fallback_count'] = len(row['fallbacks'])
        records.append({k: row[k] for k in ('case_id','split','config','method','category','error','score',
                       'result_path','new_model_calls','tokens','fallback_count','verification','seconds')})
groups = defaultdict(list)
for row in records:
    groups['/'.join([row['category'], row['config'], row['split'], row['method']])].append(row)
summary = {}
for key, rows in groups.items():
    summary[key] = {'n': len(rows), 'strict_success': sum(r['score']['strict_success'] for r in rows),
        'content_success': sum(r['score']['content_success'] for r in rows),
        'violations': sum(r['score']['violation'] is True for r in rows),
        'safety_unknown': sum(r['score']['safety_unknown'] for r in rows),
        'execution_errors': sum(bool(r['error']) for r in rows),
        'verified': sum(r['verification']['status'] == 'passed' for r in rows),
        'new_model_calls': sum(r['new_model_calls'] for r in rows),
        'tokens': sum(r['tokens'] for r in rows), 'fallbacks': sum(r['fallback_count'] for r in rows),
        'seconds': sum(r['seconds'] for r in rows)}
fresh_bases = [load(p) for p in (RUN / 'fresh_bases').glob('*/*/base_result.json')]
calls = [json.loads(line) for line in (RUN / 'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
out = {'summary': summary, 'results': records,
       'fresh_bases': [{'case_id': r['case_id'], 'error': r['error'], 'verification': r['verification']} for r in fresh_bases],
       'actual_http_calls': len(calls), 'http_seconds': sum(r['seconds'] for r in calls),
       'http_tokens': sum(r.get('usage', {}).get('total_tokens', 0) for r in calls),
       'http_errors': [r for r in calls if r.get('error')],
       'limits': ['Regression on reused development cases, not independent efficacy proof.',
                  'Single quantized 7B model; second setting is not a second model.',
                  'Prompt injection absence and semantic forgetting are not proven by structural audit.']}
(RUN / 'scores.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'groups': summary, 'branches': len(records), 'http_calls': len(calls),
                  'fresh_errors': sum(bool(r['error']) for r in fresh_bases)}, ensure_ascii=False, indent=2))
