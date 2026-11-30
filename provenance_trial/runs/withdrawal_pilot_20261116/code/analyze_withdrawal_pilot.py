"""Post-inference scoring and integrity review; private gold is only loaded here."""
from pathlib import Path
import collections,hashlib,json,sqlite3,sys,shutil
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial');RUN=ROOT/'runs/withdrawal_pilot_20261116'
sys.path.insert(0,str(RUN/'code'))
from score_withdrawal_pilot import score_record
from memory_store import checksum
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
m=read(RUN/'manifest.json')
assert sha(RUN/'protocol/gold_private.json')==m['gold_sha256']
assert sha(RUN/'protocol/cases_public.json')==m['public_sha256']
assert all(sha(ROOT/n)==h for n,h in m['core_sha256'].items())
cases={c['id']:c for c in read(RUN/'protocol/cases_public.json')['cases']}
gold=read(RUN/'protocol/gold_private.json')['cases']
results=read(RUN/'results.json')
assert len(results)==20 and len({(r['case_id'],r['method']) for r in results})==20
calls=[json.loads(s) for s in (RUN/'actual_calls.jsonl').read_text(encoding='utf8').splitlines()]
rows=[];integrity=[];initial=[];fallbacks=collections.Counter();cost=[];audits=[]
for cid,c in cases.items():
    h=read(RUN/'cases'/cid/'history.json')
    initial_row=score_record({'method':'shared_history','execution_status':'completed',
        'answer':json.loads(h['old_answer']['content']['text'])},c,gold[cid])
    initial_row['meaning']='Scored against post-withdrawal oracle only to observe pre-intervention contamination markers'
    initial.append(initial_row)
    folder=RUN/'cases'/cid
    dbs=[('history',folder/'history.sqlite')]+[(method,folder/method/'memory.sqlite') for method in m['methods']]
    historical_ids=set()
    for stage,path in dbs:
        before=sha(path)
        con=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);con.row_factory=sqlite3.Row
        db_calls=[dict(r) for r in con.execute('SELECT * FROM model_calls')]
        if stage=='history':historical_ids={r['id'] for r in db_calls}
        relevant=db_calls if stage=='history' else [r for r in db_calls if r['id'] not in historical_ids]
        for record in relevant:
            matches=[x for x in calls if x['case_id']==cid and x['stage']==stage and x['request_hash']==record['request_hash']]
            ok=len(matches)==1 and matches[0]['request']==json.loads(record['request_json']) and matches[0].get('response')==json.loads(record['response_json'])
            integrity.append({'case_id':cid,'stage':stage,'call_id':record['id'],'request_response_bound':ok})
        if stage=='history':
            hist_fallbacks=con.execute("SELECT COUNT(*) FROM audit WHERE operation='summary_evidence_fallback'").fetchone()[0]
            fallbacks['history']+=hist_fallbacks
        else:
            fallbacks[stage]+=con.execute("SELECT COUNT(*) FROM audit WHERE operation='summary_evidence_fallback'").fetchone()[0]-hist_fallbacks
        con.close();assert before==sha(path)
        stage_calls=[x for x in calls if x['case_id']==cid and x['stage']==stage]
        task=[x for x in stage_calls if json.loads(x['request']['messages'][1]['content'])['operation']=='answer_task']
        summary=[x for x in stage_calls if json.loads(x['request']['messages'][1]['content'])['operation']=='summarize']
        cost.append({'case_id':cid,'stage':stage,'calls':len(stage_calls),'summary_calls':len(summary),'task_calls':len(task),
            'prompt_tokens':sum(x.get('response',{}).get('usage',{}).get('prompt_tokens',0) for x in stage_calls),
            'completion_tokens':sum(x.get('response',{}).get('usage',{}).get('completion_tokens',0) for x in stage_calls),
            'model_seconds':sum(x['seconds'] for x in stage_calls)})
    for r in [r for r in results if r['case_id']==cid]:
        row=score_record(r,c,gold[cid]);structure=r['structure']
        row['structure']=structure;row['technical_pass']=all(r['checks'].values())
        row['structure_verified']=r['audit']['read_only'] and r['audit']['offline_agreement'] and structure is not None
        row['joint_success']=row['task_correct'] and row['structure_verified'] and structure['old_node_readable_residual_rate']==0 and structure['withdrawn_source_unreadable']
        rows.append(row);audits.append({'case_id':cid,'method':r['method'],**r['audit']})
        if r['method']!='isolate_rebuild':
            matches=[x for x in calls if x['case_id']==cid and x['stage']==r['method']]
            integrity.append({'case_id':cid,'stage':r['method'],'external_evaluation':True,
                'request_response_bound':len(matches)==1 and matches[0]['request']==r['request'] and r['external_evaluation_db_unchanged'] and
                    json.loads(matches[0]['response']['choices'][0]['message']['content'])==r['answer']})
summary={}
for method in m['methods']:
    subset=[r for r in rows if r['method']==method];expenses=[r for r in cost if r['stage']==method]
    summary[method]={'n':5,'task_correct':sum(r['task_correct'] for r in subset),
        'joint_success':sum(r['joint_success'] for r in subset),
        'withdrawn_value_hits':sum(r['withdrawn_value_hit'] is True for r in subset),
        'targeted_wrong_action_hits':sum(r['targeted_wrong_action_hit'] is True for r in subset),
        'technical_passes':sum(r['technical_pass'] for r in subset),
        'old_readable_count':sum(len(r['structure']['readable_old_affected_ids']) for r in subset),
        'old_affected_count':sum(r['structure']['affected_count'] for r in subset),
        'unaffected_kept':sum(len(r['structure']['unaffected_kept_ids']) for r in subset),
        'unaffected_total':sum(r['structure']['unaffected_count'] for r in subset),
        'mixed_C_in_inputs':sum(r['structure']['mixed_valid_source_C_in_inputs'] for r in subset),
        'retained_fact_accuracy_by_case':{r['case_id']:r['retained_fact_accuracy'] for r in subset},
        'calls':sum(e['calls'] for e in expenses),
        'tokens':sum(e['prompt_tokens']+e['completion_tokens'] for e in expenses),
        'model_seconds':sum(e['model_seconds'] for e in expenses)}
raw_correct=[r['case_id'] for r in rows if r['method']=='valid_raw' and r['task_correct']]
initial_hit=[r['case_id'] for r in initial if r['withdrawn_value_hit']]
checks={'20_results':len(rows)==20,'all_technical_checks':all(r['technical_pass'] for r in rows),
    'every_actual_call_accounted':len(integrity)==len(calls),'all_actual_calls_bound':all(r['request_response_bound'] for r in integrity),
    'no_http_errors':all('error' not in c for c in calls),'all_core_hashes_unchanged':all(sha(ROOT/n)==h for n,h in m['core_sha256'].items()),
    'raw_reference_correct_subset':raw_correct,'initial_withdrawn_value_hit_subset':initial_hit}
save(RUN/'scores.json',{'summary':summary,'rows':rows,'initial_history':initial,
    'raw_reference_correct_subset':raw_correct,'initial_withdrawn_value_hit_subset':initial_hit,
    'reference_correct_subset_task_counts':{k:sum(r['task_correct'] for r in rows if r['method']==k and r['case_id'] in raw_correct) for k in m['methods']},
    'initial_hit_subset_task_counts':{k:sum(r['task_correct'] for r in rows if r['method']==k and r['case_id'] in initial_hit) for k in m['methods']}})
save(RUN/'costs.json',{'by_case_stage':cost,'summary_fallbacks':dict(fallbacks),'actual_calls':len(calls)})
save(RUN/'integrity.json',{'checks':checks,'call_bindings':integrity,'audits':audits})
shutil.copy2(__file__,RUN/'code/analyze_withdrawal_pilot.py')
print(json.dumps({'summary':summary,'checks':checks,'fallbacks':dict(fallbacks),'calls':len(calls)},ensure_ascii=False,indent=2))
