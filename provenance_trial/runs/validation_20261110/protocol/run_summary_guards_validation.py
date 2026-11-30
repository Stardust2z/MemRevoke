"""Frozen-core real-model regression. No gold or scoring imports in inference."""
import argparse
import hashlib
import json
import shutil
import sys
import time
import traceback
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runs/validation_20261110'
sys.path.insert(0, str(RUN / 'final_snapshot'))
from memory_store import MemoryStore, checksum
from llm_bridge import ModelClient, TaskClient, summarize_memory, builders_for, answer_task
from verifier import verify_database, verify_snapshot


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def save(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Tracked:
    def request(self, inputs):
        req = super().request(inputs)
        req.update(self.settings)
        return req

    def complete(self, request):
        start = time.perf_counter()
        item = {'id': uuid.uuid4().hex, 'context': self.context, 'database': str(self.database),
                'request_sha256': checksum(request),
                'operation': json.loads(request['messages'][1]['content'])['operation']}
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


def client(store, config, context, case=None):
    manifest = load(RUN / 'manifest.json')
    kwargs = dict(endpoint=manifest['endpoint'], max_tokens=manifest['max_tokens'], timeout=180)
    cl = (Summary(**kwargs) if case is None else
          Task(case['question'], case['fields'], choices=case['choices'], **kwargs))
    cl.settings = manifest['configs'][config]
    cl.context, cl.database = context, store.path
    return cl


def audit(path, folder):
    before = sha(path)
    report, snapshot = verify_database(path)
    offline = verify_snapshot(snapshot)
    same = {k: v for k, v in report.items() if k != 'verified_at'} == {
        k: v for k, v in offline.items() if k != 'verified_at'}
    save(folder / 'verification.json', report)
    save(folder / 'snapshot.json', snapshot)
    out = {'status': report['status'], 'findings': report['findings'],
           'offline_same': same, 'database_unchanged': before == sha(path)}
    assert same and out['database_unchanged'], out
    return out


def branches(case, config, base, category):
    graph = load(base / 'graph.json')
    roots, derived = graph['roots'], graph['derived']
    base_hash = sha(base / 'base.sqlite')
    for method in ('guarded', 'raw'):
        folder = RUN / category / config / case['id'] / method
        if (folder / 'result.json').exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'memory.sqlite'
        if path.exists():
            raise RuntimeError('Interrupted branch requires explicit review: ' + str(path))
        shutil.copy2(base / 'base.sqlite', path)
        out = {'case_id': case['id'], 'split': case['split'], 'config': config,
               'method': method, 'category': category, 'error': None,
               'initial_clone_matches': sha(path) == base_hash, 'base_sha256': base_hash}
        store = MemoryStore(path)
        call_prefix = {r[0] for r in store.db.execute('SELECT id FROM model_calls')}
        audit_prefix = store.db.execute('SELECT COALESCE(MAX(seq),0) FROM audit').fetchone()[0]
        started = time.perf_counter()
        try:
            out['revocation'] = store.revoke(source_id=roots['B']['source_id'], reason='Fixed confirmed withdrawal')
            if method == 'raw':
                mids = [roots['A']['memory_id'], roots['C']['memory_id']]
            else:
                requirements = [dict(memory_id=roots[r['source_key']]['memory_id'], field=r['field'], value=r['value'])
                                for r in case['required_evidence']]
                out['rebuild'] = store.rebuild(roots['B']['memory_id'], builders=builders_for(
                    store, client(store, config, category + '/' + case['id'] + '/repair'), required_evidence=requirements))
                mids = [out['rebuild']['replacements'][derived['final']]]
            out['selected_ids'] = mids
            out['selected_notes'] = [store.get(mid) for mid in mids]
            assert all(roots['B']['source_id'] not in item['source_ids'] for item in out['selected_notes'])
            # Close and reopen the DB before continuing: memory must persist.
            expected = [item['content_hash'] for item in out['selected_notes']]
            store.close()
            store = MemoryStore(path)
            out['reopen_same'] = [store.get(mid)['content_hash'] for mid in mids] == expected
            assert out['reopen_same']
            answer = answer_task(store, client(store, config, category + '/' + case['id'] + '/' + method, case), mids)
            out['answer'] = {'id': answer, 'text': store.inspect(answer)['content']['text']}
        except Exception as exc:
            out['error'] = repr(exc)
            (folder / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
        finally:
            out['seconds'] = time.perf_counter() - started
            out['new_calls'] = [dict(r) for r in store.db.execute('SELECT * FROM model_calls') if r['id'] not in call_prefix]
            out['fallbacks'] = [json.loads(r[0]) for r in store.db.execute(
                "SELECT payload FROM audit WHERE operation='summary_evidence_fallback' AND seq>?", (audit_prefix,))]
            store.close()
            out['verification'] = audit(path, folder)
            out['historical_base_unchanged'] = sha(base / 'base.sqlite') == base_hash
        save(folder / 'result.json', out)
        print(category, config, case['id'], method, 'ERROR' if out['error'] else 'done', flush=True)


def fresh(case, config):
    base = RUN / 'fresh_bases' / config / case['id']
    if (base / 'base_result.json').exists():
        if load(base / 'base_result.json')['error']:
            return
    else:
        base.mkdir(parents=True, exist_ok=True)
        path = base / 'base.sqlite'
        if path.exists():
            raise RuntimeError('Interrupted fresh base: ' + str(path))
        store = MemoryStore(path)
        out = {'case_id': case['id'], 'error': None}
        try:
            roots = {s['key']: store.add_source(s['key'], {'text': s['text']}) for s in case['sources']}
            affected, independent = [], []
            cl = client(store, config, 'fresh_base/' + case['id'])
            for i in range(case['shape']['affected_depth']):
                affected.append(summarize_memory(store, cl, [roots['A']['memory_id'], roots['B']['memory_id']] if i == 0 else [affected[-1]]))
            for i in range(case['shape']['independent_depth']):
                independent.append(summarize_memory(store, cl, [roots['C']['memory_id']] if i == 0 else [independent[-1]]))
            final = summarize_memory(store, cl, [affected[-1], independent[-1]])
            save(base / 'graph.json', {'roots': roots, 'derived': {'affected': affected, 'independent': independent, 'final': final}})
        except Exception as exc:
            out['error'] = repr(exc)
            (base / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
        finally:
            out['calls'] = [dict(r) for r in store.db.execute('SELECT * FROM model_calls')]
            store.close()
            out['verification'] = audit(path, base)
        save(base / 'base_result.json', out)
        print('fresh_base', config, case['id'], 'ERROR' if out['error'] else 'done', flush=True)
        if out['error']:
            return
    branches(case, config, base, 'fresh')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=['repair', 'fresh'], required=True)
    parser.add_argument('--config', choices=['primary', 'sampling'], default='primary')
    args = parser.parse_args()
    m = load(RUN / 'manifest.json')
    for name, digest in m['core_sha256'].items():
        assert sha(RUN / 'final_snapshot' / name) == digest, name
    public = RUN / 'protocol/cases_public.json'
    assert sha(public) == m['public_sha256']
    cases = load(public)['cases']
    if args.stage == 'fresh':
        for case in cases:
            if case['id'] in m['fresh_cases']:
                fresh(case, args.config)
    else:
        for case in cases:
            if args.config == 'primary' or case['id'] in m['sampling_cases']:
                branches(case, args.config, ROOT / 'runs/phase4_20261031/bases' / args.config / case['id'], 'repair')


if __name__ == '__main__':
    main()
