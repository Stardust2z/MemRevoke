"""Small frozen real-model replay integration; gold is read only in score mode."""
import hashlib
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(r'D:\coding\MemRevoke\provenance_trial')
RUN = ROOT / 'runs/task_rebuild_7b_20261114_repaired'
def read(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(8*1024*1024), b''): h.update(block)
    return h.hexdigest()

def prepare():
    RUN.mkdir(exist_ok=False)
    base = read(ROOT / 'runs/task_rebuild_20261111/manifest.json')['sha256']
    hashes = {}
    for name in ('memory_store.py', 'llm_bridge.py', 'verifier.py', 'risk_ledger.py', 'cli.py'):
        hashes[name] = sha(ROOT / name)
        assert hashes[name] == base[name], name + ' differs from tested version'
        dest = RUN / 'code' / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    old = ROOT / 'runs/source_correction_7b_20261110/protocol'
    selected = ['S01', 'S02', 'S04']
    save(RUN / 'protocol/cases_public.json', [c for c in read(old/'cases_public.json')['cases'] if c['id'] in selected])
    save(RUN / 'protocol/gold.json', {k:v for k,v in read(old/'gold.json').items() if k in selected})
    model = ROOT.parent / 'models/Qwen2.5-7B-Instruct-GGUF'
    metadata = read(model/'manifest.json')
    verified = {f['name']: sha(model/f['name']) == f['sha256'] for f in metadata['files']}
    assert all(verified.values()), verified
    save(RUN / 'model_integrity.json', {'manifest': metadata, 'sha256_matches': verified})
    shutil.copy2(__file__, RUN / 'code/validate_real_replay.py')
    save(RUN/'manifest.json', {'date':'2026-11-14', 'model':'memrevoke-qwen2.5-7b-q4_k_m',
        'endpoint':'http://127.0.0.1:8773/v1/chat/completions', 'max_tokens':640,
        'seed':17, 'temperature':0, 'code_sha256':hashes,
        'protocol_sha256':{n:sha(RUN/'protocol'/n) for n in ('cases_public.json','gold.json')},
        'worker_sha256':sha(RUN/'code/validate_real_replay.py'),
        'scope':'3 historical cases, 4 corrections, 7 planned real calls; no retries or prompt tuning',
        'method':'original sources -> deterministic lossless evidence view -> stored task answer; correction is the only post-initial trigger',
        'metrics':'workflow checks separately from exact typed facts/decision equality; existing known failures retained'})
    print('Prepared frozen protocol and verified local model', flush=True)

def run():
    sys.path.insert(0, str(RUN/'code'))
    from memory_store import MemoryStore, MemoryUnavailable, checksum
    from llm_bridge import ModelClient, TaskClient, answer_task, builders_for
    from verifier import verify_database, verify_snapshot
    manifest = read(RUN/'manifest.json')
    for name, digest in manifest['code_sha256'].items(): assert sha(RUN/'code'/name) == digest
    assert sha(RUN/'protocol/cases_public.json') == manifest['protocol_sha256']['cases_public.json']
    kwargs = dict(endpoint=manifest['endpoint'], model=manifest['model'], max_tokens=640, timeout=180)
    class Transport(ModelClient):
        def complete(self, request):
            start = time.perf_counter()
            entry = {'case':self.case, 'stage':self.stage, 'request':request, 'request_hash':checksum(request)}
            try:
                response = super().complete(request)
                entry.update(response=response, response_hash=checksum(response))
                return response
            except Exception as exc:
                entry['error'] = repr(exc)
                raise
            finally:
                entry['seconds'] = time.perf_counter()-start
                with (RUN/'actual_calls.jsonl').open('a', encoding='utf-8') as f:
                    f.write(json.dumps(entry, ensure_ascii=False)+'\n')
    class InitialTask(TaskClient):
        def complete(self, request): return transport.complete(request)
    all_results = []
    for case in read(RUN/'protocol/cases_public.json'):
        folder = RUN/'cases'/case['id']
        folder.mkdir(parents=True, exist_ok=False)
        db = folder/'memory.sqlite'
        store = MemoryStore(db)
        transport = Transport(**kwargs)
        transport.case, transport.stage = case['id'], 'before'
        outcome = {'id':case['id'], 'stages':[], 'error':None}
        def recorded(mid):
            row = dict(store.db.execute('SELECT * FROM model_calls WHERE output_memory_id=?',(mid,)).fetchone())
            return row, json.loads(row['request_json'])
        def audit(stage):
            before = sha(db)
            report, snap = verify_database(db)
            offline = verify_snapshot(snap)
            result = {'status':report['status'], 'findings':report['findings'], 'read_only':before==sha(db),
                      'offline_agreement':{k:v for k,v in report.items() if k!='verified_at'} ==
                          {k:v for k,v in offline.items() if k!='verified_at'},
                      'semantic_repair_verified':report['semantic_repair_verified']}
            save(folder/stage/'verification.json', report)
            save(folder/stage/'snapshot.json', snap)
            return result
        try:
            root = store.add_source('rules/'+case['id'], {'text':case['old_text']})
            other = store.add_source('admin/'+case['id'], {'text':case['other_text']})
            independent = store.derive_evidence([other['memory_id']])
            independent_before = store.inspect(independent)
            tip = store.derive_evidence([root['memory_id'],other['memory_id']])
            task = InitialTask(case['question'],case['fields'],choices=case['choices'],**kwargs)
            answer = answer_task(store,task,[tip])  # The only explicit task call in this worker.
            row, original_request = recorded(answer)
            original_user = json.loads(original_request['messages'][1]['content'])
            original_user.pop('inputs')
            outcome['stages'].append({'stage':'before','answer':store.inspect(answer), 'audit':audit('before')})
            retired = []
            for i, revision in enumerate(case['revisions'], 1):
                stage = 'revision_'+str(i)
                transport.stage = stage
                old_answer, old_tip = answer, tip
                retired.append(root['memory_id'])
                call_count = store.db.execute('SELECT COUNT(*) FROM model_calls').fetchone()[0]
                result = store.correct_source(root['memory_id'], {'text':revision},
                    reason='Supplied corrected source for automatic replay integration',
                    builders=builders_for(store,transport))
                # No answer_task invocation here: only inspect what correction generated.
                mapping = result['rebuild']['replacements']
                answer, tip = mapping.get(old_answer), mapping.get(old_tip)
                entry = {'stage':stage,'correction':result,'answer':store.inspect(answer) if answer else None}
                checks = {'correction_complete':result['status']=='complete', 'answer_auto_created':answer is not None,
                          'evidence_auto_rebuilt':tip is not None,
                          'one_new_call':store.db.execute('SELECT COUNT(*) FROM model_calls').fetchone()[0]==call_count+1,
                          'independent_unchanged':store.inspect(independent)==independent_before}
                for mid, label in ((old_answer,'old_answer_unreadable'),(retired[-1],'old_source_unreadable')):
                    try: store.get(mid); checks[label]=False
                    except MemoryUnavailable: checks[label]=True
                if answer:
                    current = store.inspect(answer)
                    row, req = recorded(answer)
                    user = json.loads(req['messages'][1]['content'])
                    inputs = user.pop('inputs')
                    raw = store.raw_ancestors([answer],strict=True)
                    raw_ids = {r['id'] for r in raw}
                    batch = store.db.execute('SELECT snapshot FROM read_batches WHERE id=?',(row['batch_id'],)).fetchone()
                    checks.update(answer_replaces_old=current['replaces']==old_answer,
                        depends_on_new_view=current['parents']==[tip], request_snapshot_binding=inputs==json.loads(batch[0]),
                        original_task_preserved=user==original_user,
                        system_prompt_preserved=req['messages'][0]==original_request['messages'][0],
                        output_and_decoding_preserved=all(req[k]==original_request[k] for k in
                            ('response_format','temperature','seed','max_tokens','stream','cache_prompt')),
                        valid_sources_only=raw_ids=={result['new_memory_id'],other['memory_id']} and not raw_ids.intersection(retired),
                        answer_not_reused=all(x['id']!=old_answer for x in inputs))
                    entry['actual_inputs'] = inputs
                entry['checks'] = checks
                entry['audit'] = audit(stage)
                outcome['stages'].append(entry)
                print(case['id'],stage,'workflow',all(checks.values()),flush=True)
                root = {'memory_id':result['new_memory_id']}
                if answer is None or tip is None: break
        except Exception:
            outcome['error'] = traceback.format_exc()
        finally:
            store.close()
        save(folder/'result.json',outcome)
        all_results.append(outcome)
    save(RUN/'results.json',all_results)

def score():
    manifest = read(RUN/'manifest.json')
    assert sha(RUN/'protocol/gold.json') == manifest['protocol_sha256']['gold.json']
    gold = read(RUN/'protocol/gold.json')
    rows = []
    for case in read(RUN/'results.json'):
        for entry in case['stages']:
            answer = json.loads(entry['answer']['content']['text']) if entry['answer'] else None
            expected = gold[case['id']][entry['stage']]
            exact = lambda a,b: type(a) is type(b) and (set(a)==set(b) and all(exact(a[k],b[k]) for k in a) if isinstance(a,dict) else a==b)
            rows.append({'case':case['id'],'stage':entry['stage'],'answer':answer,'expected':expected,
                'facts_correct':answer is not None and exact(answer['facts'],expected['facts']),
                'task_correct':exact(answer,expected),'workflow_checks':entry.get('checks'), 'audit':entry['audit']})
    calls = [json.loads(s) for s in (RUN/'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
    import sqlite3
    bindings=[]
    for case in read(RUN/'results.json'):
        con=sqlite3.connect('file:'+str(RUN/'cases'/case['id']/'memory.sqlite')+'?mode=ro',uri=True)
        con.row_factory=sqlite3.Row
        for record in con.execute('SELECT * FROM model_calls'):
            matches=[x for x in calls if x['case']==case['id'] and x['request_hash']==record['request_hash']]
            bindings.append(len(matches)==1 and 'response' in matches[0] and
                            matches[0]['request']==json.loads(record['request_json']) and
                            matches[0]['response']==json.loads(record['response_json']))
        con.close()
    corrected=[r for r in rows if r['stage']!='before']
    summary={'cases':len(read(RUN/'results.json')),'corrections':len(corrected),
        'workflow_passed':sum(all(r['workflow_checks'].values()) for r in corrected),
        'corrected_facts_passed':sum(r['facts_correct'] for r in corrected),
        'corrected_tasks_passed':sum(r['task_correct'] for r in corrected),
        'actual_calls':len(calls),'call_errors':sum('error' in c for c in calls),
        'all_calls_bound':len(bindings)==len(calls) and all(bindings),
        'workflow_errors':[c['error'] for c in read(RUN/'results.json') if c['error']],
        'tokens':sum(c.get('response',{}).get('usage',{}).get('total_tokens',0) for c in calls),
        'all_audits_clean':all(not r['audit']['findings'] and r['audit']['read_only'] and r['audit']['offline_agreement'] for r in rows)}
    save(RUN/'scores.json',{'summary':summary,'rows':rows})
    print(json.dumps(summary,ensure_ascii=False),flush=True)

if __name__=='__main__':
    {'prepare':prepare,'run':run,'score':score}[sys.argv[1]]()
