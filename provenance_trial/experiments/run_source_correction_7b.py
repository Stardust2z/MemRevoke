"""Real model integration worker: reads public inputs, never gold or scoring."""
import hashlib
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runs/source_correction_7b_20261110'
sys.path.insert(0, str(RUN / 'code'))
from memory_store import MemoryStore, MemoryUnavailable, checksum, new_id
from llm_bridge import ModelClient, TaskClient, summarize_memory, answer_task, builders_for
from verifier import verify_database, verify_snapshot

def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

class Tracked:
    def request(self, inputs):
        req = super().request(inputs)
        req.update(self.settings)
        return req

    def complete(self, request):
        start = time.perf_counter()
        item = {'id': new_id('http'), 'database': str(self.database), 'context': self.context,
                'operation': json.loads(request['messages'][1]['content'])['operation'],
                'request_sha256': checksum(request)}
        try:
            response = super().complete(request)
            item.update(response_sha256=checksum(response), usage=response.get('usage', {}))
            return response
        except Exception as exc:
            item['error'] = repr(exc)
            raise
        finally:
            item['seconds'] = time.perf_counter() - start
            with (RUN / 'actual_calls.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(item, ensure_ascii=False) + '\n')

class Summary(Tracked, ModelClient):
    pass

class Task(Tracked, TaskClient):
    pass

def client(store, context, case=None):
    m = load(RUN / 'manifest.json')
    kw = dict(endpoint=m['endpoint'], model=m['model'], max_tokens=m['max_tokens'], timeout=180)
    cl = Summary(**kw) if case is None else Task(case['question'], case['fields'], choices=case['choices'], **kw)
    cl.database, cl.context, cl.settings = store.path, context, m['settings']
    return cl

def audit(path, folder):
    before = sha(path)
    report, snapshot = verify_database(path)
    other = verify_snapshot(snapshot)
    equal = {k:v for k,v in report.items() if k != 'verified_at'} == {k:v for k,v in other.items() if k != 'verified_at'}
    save(folder / 'verification.json', report)
    save(folder / 'snapshot.json', snapshot)
    out = {'status': report['status'], 'findings': report['findings'],
           'read_only': before == sha(path), 'offline_same': equal}
    assert out['read_only'] and equal and not out['findings'], out
    return out

def evaluate(history, case, stage, tip, roots, retired):
    before = sha(history)
    for method in ('maintained', 'raw'):
        folder = RUN / 'evaluations' / case['id'] / stage / method
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / 'memory.sqlite'
        shutil.copy2(history, path)
        store = MemoryStore(path)
        result = {'case_id': case['id'], 'stage': stage, 'method': method, 'error': None,
                  'history_sha256_before': before}
        try:
            mids = [tip] if method == 'maintained' else roots
            result['selected_notes'] = [store.get(mid) for mid in mids]
            originals = store.raw_ancestors(mids, strict=True)
            result['input_original_ids'] = [i['id'] for i in originals]
            result['old_versions_excluded'] = not (set(result['input_original_ids']) & set(retired))
            assert result['old_versions_excluded']
            mid = answer_task(store, client(store, case['id'] + '/' + stage + '/' + method, case), mids)
            result['answer'] = store.inspect(mid)
            call = dict(store.db.execute('SELECT * FROM model_calls WHERE output_memory_id=?', (mid,)).fetchone())
            result['task_call_id'] = call['id']
            result['actual_inputs'] = json.loads(json.loads(call['request_json'])['messages'][1]['content'])['inputs']
            result['actual_input_ids_match_selected'] = [i['id'] for i in result['actual_inputs']] == mids
            assert result['actual_input_ids_match_selected']
        except Exception as exc:
            result['error'] = repr(exc)
            (folder / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
        finally:
            store.close()
            result['verification'] = audit(path, folder)
            result['history_unchanged'] = before == sha(history)
            assert result['history_unchanged']
            save(folder / 'result.json', result)
        print('TASK', case['id'], stage, method, result['error'] or 'done', flush=True)

def run_case(case):
    folder = RUN / 'histories' / case['id']
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / 'memory.sqlite'
    store = MemoryStore(path)
    result = {'case_id': case['id'], 'error': None, 'steps': []}
    try:
        rule = store.add_source('rules/' + case['id'], {'text': case['old_text']}, channel='manual')
        other = store.add_source('administrative/' + case['id'], {'text': case['other_text']})
        summary = summarize_memory(store, client(store, case['id'] + '/initial_rule'), [rule['memory_id']])
        tip = summarize_memory(store, client(store, case['id'] + '/initial_combined'), [summary, other['memory_id']])
        independent = store.derive_evidence([other['memory_id']])
        independent_before = store.inspect(independent)
        result.update(initial_rule=rule, other=other, initial_tip=tip, independent_id=independent)
        store.close()
        evaluate(path, case, 'before', tip, [rule['memory_id'], other['memory_id']], [])
        store = MemoryStore(path)
        retired = []
        if case['mode'] == 'withdraw_then_correct':
            out = store.revoke(source_id=rule['source_id'], reason='Withdraw pending supplied revision')
            rebuilt = store.rebuild(rule['memory_id'], builders=builders_for(store, client(store, case['id'] + '/withdraw_rebuild')))
            tip = rebuilt['replacements'][tip]
            retired.append(rule['memory_id'])
            result['withdrawal'] = {'revocation': out, 'rebuild': rebuilt}
            store.close()
            evaluate(path, case, 'withdrawn', tip, [other['memory_id']], retired)
            store = MemoryStore(path)
        for idx, revision in enumerate(case['revisions'], 1):
            stage = 'revision_' + str(idx)
            old_tip = tip
            out = store.correct_source(rule['memory_id'], {'text': revision},
                reason='Caller-supplied full revision ' + str(idx),
                builders=builders_for(store, client(store, case['id'] + '/' + stage + '/rebuild')))
            tip = out['rebuild']['replacements'][old_tip]
            retired.append(rule['memory_id'])
            new_rule = {'memory_id': out['new_memory_id'], 'source_id': out['new_source_id']}
            raw_ids = [i['id'] for i in store.raw_ancestors([tip], strict=True)]
            checks = {'workflow_complete': out['status'] == 'complete',
                'revision_in_lineage': new_rule['memory_id'] in raw_ids,
                'retired_roots_excluded': not (set(retired) & set(raw_ids)),
                'independent_memory_unchanged': store.inspect(independent) == independent_before,
                'other_source_preserved': other['memory_id'] in raw_ids,
                'source_version_has_no_read_edge': store.inspect(new_rule['memory_id'])['parents'] == []}
            blocked = True
            for old in set(retired + [old_tip]):
                try:
                    store.get(old)
                except MemoryUnavailable:
                    pass
                else:
                    blocked = False
            checks['old_versions_blocked'] = blocked
            result['steps'].append({'stage': stage, 'correction': out, 'new_tip': tip, 'checks': checks})
            assert all(checks.values()), checks
            rule = new_rule
            store.close()
            evaluate(path, case, stage, tip, [rule['memory_id'], other['memory_id']], retired)
            store = MemoryStore(path)
        save(folder / 'graph.json', store.export())
        (folder / 'graph.mmd').write_text(store.mermaid(), encoding='utf-8')
    except Exception as exc:
        result['error'] = repr(exc)
        (folder / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
    finally:
        try:
            store.close()
        except Exception:
            pass
        result['verification'] = audit(path, folder)
        save(folder / 'result.json', result)
    print('HISTORY', case['id'], result['error'] or 'done', flush=True)

def stored_task_probe(case):
    """Exercise the documented limitation without installing a new builder."""
    folder = RUN / 'stored_task_probe'
    folder.mkdir(exist_ok=False)
    original = RUN / 'evaluations/S01/before/maintained'
    initial = load(original / 'result.json')
    path = folder / 'memory.sqlite'
    shutil.copy2(original / 'memory.sqlite', path)
    history = load(RUN / 'histories/S01/result.json')
    store = MemoryStore(path)
    result = {'error': None, 'expected_limitation': 'No default llm_task_v1 builder'}
    try:
        out = store.correct_source(history['initial_rule']['memory_id'], {'text': case['revisions'][0]},
            reason='Stored real task-output limitation probe',
            builders=builders_for(store, client(store, 'stored_task_probe/rebuild')))
        old_answer = initial['answer']['id']
        checks = {'reports_partial': out['status'] == 'partial',
            'old_answer_stays_quarantined': store.inspect(old_answer)['status'] == 'quarantined',
            'unsupported_task_recipe_reported': {'id': old_answer, 'reason': 'unsupported_recipe'} in out['rebuild']['skipped']}
        result.update(correction=out, old_answer_id=old_answer, checks=checks)
        assert all(checks.values()), checks
    except Exception as exc:
        result['error'] = repr(exc)
        (folder / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
    finally:
        store.close()
        result['verification'] = audit(path, folder)
        save(folder / 'result.json', result)
    print('STORED_TASK_PROBE', result['error'] or 'expected partial', flush=True)

def main():
    manifest = load(RUN / 'manifest.json')
    for name, digest in manifest['core_sha256'].items():
        assert sha(RUN / 'code' / name) == digest
    for name, digest in manifest['protocol_sha256'].items():
        assert sha(RUN / 'protocol' / name) == digest
    cases = load(RUN / 'protocol/cases_public.json')['cases']
    for case in cases:
        run_case(case)
    stored_task_probe(cases[0])

if __name__ == '__main__':
    main()
