"""Offline exact typed scoring. This module is never imported by inference."""
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runs/source_correction_7b_20261110'
load = lambda p: json.loads(p.read_text(encoding='utf-8'))
manifest = load(RUN / 'manifest.json')
for name, digest in manifest['protocol_sha256'].items():
    assert hashlib.sha256((RUN / 'protocol' / name).read_bytes()).hexdigest() == digest
gold = load(RUN / 'protocol/gold.json')
results = []
for path in sorted((RUN / 'evaluations').glob('*/*/*/result.json')):
    row = load(path)
    expected = gold[row['case_id']][row['stage']]
    try:
        actual = json.loads(row['answer']['content']['text'])
    except (KeyError, TypeError, ValueError):
        actual = {}
    # JSON equality alone would confuse bool with int; compare scalar types too.
    checks = {}
    for group, values in expected.items():
        for key, value in values.items():
            obtained = actual.get(group, {}).get(key)
            checks[group + '.' + key] = type(obtained) is type(value) and obtained == value
    row.update(actual=actual, expected=expected, field_checks=checks,
               task_success=not row['error'] and all(checks.values()),
               result_path=str(path.relative_to(RUN)))
    results.append(row)
histories = [load(p) for p in sorted((RUN / 'histories').glob('*/result.json'))]
calls = [json.loads(s) for s in (RUN / 'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
probe = load(RUN / 'stored_task_probe/result.json')
summary = {method: {'n': sum(r['method'] == method for r in results),
    'passed': sum(r['method'] == method and r['task_success'] for r in results),
    'after_revision_n': sum(r['method'] == method and r['stage'].startswith('revision_') for r in results),
    'after_revision_passed': sum(r['method'] == method and r['stage'].startswith('revision_') and r['task_success'] for r in results)}
    for method in ('maintained', 'raw')}
out = {'summary': summary, 'results': results, 'histories': histories, 'stored_task_probe': probe,
    'http_calls': len(calls), 'tokens': sum(r.get('usage', {}).get('total_tokens', 0) for r in calls),
    'http_errors': [r for r in calls if r.get('error')],
    'execution_errors': [r['result_path'] for r in results if r['error']],
    'task_failures': [r['result_path'] for r in results if not r['task_success']]}
(RUN / 'scores.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: out[k] for k in ('summary','http_calls','tokens','http_errors','execution_errors','task_failures')}, indent=2))
