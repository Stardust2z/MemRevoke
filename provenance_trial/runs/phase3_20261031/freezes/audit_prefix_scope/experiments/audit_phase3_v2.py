"""Read-only audit v2: historical clone prefixes are not new HTTP calls."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ast
import hashlib
import json
import sqlite3
from collections import Counter
from experiments.phase3_common import load,save,sha,CORE,CONFIGS
from memory_store import checksum
from llm_bridge import SUMMARY_SYSTEM,TaskClient
from verifier import verify_database,verify_snapshot

def main():
    run=ROOT/'runs/phase3_20261031'
    assert load(run/'inference_complete.json')['completed']
    data=ROOT/'data/phase3';case_map={c['id']:c for c in load(data/'cases_public.json')['cases']}
    historical_prefix = {}
    for old_path in (ROOT/'runs/frozen_validation_20261027/run_01/cases').glob('N*/shared_initial.sqlite'):
        connection=sqlite3.connect(old_path.resolve().as_uri()+'?mode=ro',uri=True)
        connection.row_factory=sqlite3.Row
        for row in connection.execute('SELECT * FROM model_calls'):
            historical_prefix[row['id']]={'request_sha256':row['request_hash'],
                'response_sha256':checksum(json.loads(row['response_json'])) if row['response_json'] else None}
        connection.close()
    historical_seen=set()
    ledger=[json.loads(s) for s in (run/'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
    actual=Counter(r['request_sha256'] for r in ledger)
    events_by_hash={}
    for event in ledger:events_by_hash.setdefault(event['request_sha256'],[]).append(event)
    database_records={};dbchecks=[];unexpected=[];task_contract_errors=[]
    for index,p in enumerate(sorted(run.rglob('*.sqlite'))):
        before=sha(p)
        connection=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
        connection.row_factory=sqlite3.Row
        unique_local=0
        for row in connection.execute('SELECT * FROM model_calls'):
            key=row['id'];request=json.loads(row['request_json'])
            if key in historical_prefix:
                expected_old=historical_prefix[key]
                assert row['request_hash']==expected_old['request_sha256']
                assert (checksum(json.loads(row['response_json'])) if row['response_json'] else None)==expected_old['response_sha256']
                historical_seen.add(key)
                continue

            if key not in database_records:
                database_records[key]={'request_sha256':row['request_hash'],'status':row['status']}
                unique_local+=1
                user=json.loads(request['messages'][1]['content'])
                matching=events_by_hash.get(row['request_hash'],[])
                expected_configs={event['config'] for event in matching}
                if len(expected_configs)!=1 or not any(request.get('temperature')==CONFIGS[c]['temperature'] and request.get('seed')==CONFIGS[c]['seed'] for c in expected_configs):
                    task_contract_errors.append({'db':str(p),'id':key,'error':'decoding configuration mismatch'})
                if request.get('max_tokens')!=640 or request.get('stream') is not False or request.get('cache_prompt') is not False:
                    task_contract_errors.append({'db':str(p),'id':key,'error':'generation contract changed'})
                if checksum(request)!=row['request_hash']:
                    task_contract_errors.append({'db':str(p),'id':key,'error':'request hash'})
                if user['operation']=='summarize':
                    if request['messages'][0]['content']!=SUMMARY_SYSTEM:
                        task_contract_errors.append({'db':str(p),'id':key,'error':'summary prompt changed'})
                else:
                    # Recover the case from the actual original database path where this call was executed.
                    cid=None
                    for event in matching:
                        for segment in Path(event['database']).parts:
                            token=segment.split('_')[0]
                            if token in case_map:cid=token;break
                        if cid:break
                    if cid:
                        case=case_map[cid]
                        expected=TaskClient(case['question'],case['fields']).request([])
                        if user['task']!=case['question'] or user['fields']!=case['fields'] or request['response_format']!=expected['response_format'] or request['messages'][0]['content']!=expected['messages'][0]['content']:
                            task_contract_errors.append({'db':str(p),'id':key,'error':'task/prompt/schema mismatch','case':cid})
                    else:task_contract_errors.append({'db':str(p),'id':key,'error':'case could not be attributed'})
            else:
                assert database_records[key]['request_sha256']==row['request_hash']
        connection.close()
        record,snapshot=verify_database(p)
        offline=verify_snapshot(snapshot)
        is_naive='/root_only/' in p.as_posix()
        ok=not record['findings'] and record['snapshot_sha256']==offline['snapshot_sha256']
        if not ok and not is_naive:
            unexpected.append({'database':str(p),'findings':record['findings']})
        dbchecks.append({'database':str(p.relative_to(run)),'sha256':before,'unchanged_after_read':sha(p)==before,
            'verification_status':record['status'],'finding_codes':dict(Counter(v['code'] for v in record['findings'])),
            'offline_snapshot_matches':record['snapshot_sha256']==offline['snapshot_sha256'],
            'declared_naive_root_only':is_naive,'new_unique_calls':unique_local})
        if (index+1)%40==0:print('AUDIT_DATABASES',index+1,flush=True)
    recorded=Counter(v['request_sha256'] for v in database_records.values())
    calls_match=recorded==actual
    freezes={}
    for p in (run/'freezes').glob('*/manifest.json'):
        frozen=load(p)
        freezes[p.parent.name]={n:sha(ROOT/n)==h for n,h in frozen['files'].items()}
    core={n:sha(ROOT/n)==h for n,h in load(run/'manifest.json')['core_sha256'].items()}
    historical=load(ROOT/'archive/layout_classified_20261030/plan.json')['runs']
    history_unchanged=all(sha(ROOT/'runs'/n)==h for n,h in historical.items())
    model=load(run/'environment/model_manifest.json')
    weights=[]
    for file in model['files']:
        path=ROOT.parent/'models/Qwen2.5-7B-Instruct-GGUF'/file['name']
        expected=file.get('sha256') or file.get('expected_sha256')
        actual_weight=sha(path)
        weights.append({'name':file['name'],'actual_sha256':actual_weight,'expected_sha256':expected,
                        'matches':actual_weight==expected if expected else None})
    ledger_config_checks=[]
    for r in ledger:
        expected=CONFIGS[r['config']]
        ledger_config_checks.append(r['config'] in CONFIGS)
    result={'database_count':len(dbchecks),'actual_calls':len(ledger),'unique_database_calls':len(database_records),
        'cloned_history_calls_deduplicated':True,'call_accounting_matches':calls_match,
        'preexisting_legacy_prefix_calls_excluded_from_new_call_ledger':len(historical_seen),
        'legacy_prefix_bindings_verified_against_original':True,
        'legacy_prefix_still_included_in_structural_verification':True,
        'audit_version':'v2_explicit_old_prefix_scope',

        'call_accounting_difference':{'missing_db':dict(actual-recorded),'extra_db':dict(recorded-actual)},
        'all_database_reads_unchanged':all(r['unchanged_after_read'] for r in dbchecks),
        'unexpected_non_naive_findings':unexpected,'task_contract_errors':task_contract_errors,
        'naive_baseline_databases':sum(r['declared_naive_root_only'] for r in dbchecks),
        'core_unchanged':core,'freeze_checks':freezes,'historical_results_unchanged':history_unchanged,
        'model_weight_checks':weights,'task_scores_not_used_for_structural_audit':True}
    result['passed']=(calls_match and result['all_database_reads_unchanged'] and not unexpected and not task_contract_errors
        and all(core.values()) and all(all(v.values()) for v in freezes.values()) and history_unchanged
        and all(w['matches'] for w in weights))
    save(run/'audit/databases.json',dbchecks);save(run/'audit/summary.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('freeze_checks','model_weight_checks')},ensure_ascii=False))
    if not result['passed']:raise SystemExit(2)

def streaming_sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

if __name__=='__main__':
    sha=streaming_sha
    main()

