"""Read-only historical failure diagnosis. Experimental responses never enter memory."""
import copy, hashlib, json, re, shutil, sqlite3, sys, time, traceback
from pathlib import Path
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
BASE=ROOT/'runs/task_rebuild_7b_20261114_repaired'
RUN=ROOT/'runs/answer_diagnosis_20261114'
sys.path.insert(0,str(BASE/'code'))
from memory_store import checksum, encode
from llm_bridge import ModelClient, TaskClient, response_text
def read(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,d):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def prepare():
    RUN.mkdir(exist_ok=False)
    calls=[json.loads(s) for s in (BASE/'actual_calls.jsonl').read_text(encoding='utf8').splitlines()]
    gold=read(BASE/'protocol/gold.json')
    private={c:gold[c]['revision_1'] for c in ('S02','S04')}
    save(RUN/'gold.json',private)
    jobs=[]
    audit={}
    for case in ('S02','S04'):
        event=next(c for c in calls if c['case']==case and c['stage']=='revision_1')
        req=event['request']; user=json.loads(req['messages'][1]['content'])
        text=user['inputs'][0]['content']['text']
        raw=[{'id':mid,'content':json.loads(body)} for mid,body in re.findall(r'SOURCE ([^\n]+)\n(.*?)(?=\n\nSOURCE |\Z)',text,re.S)]
        for r in raw: r['content_hash']=checksum(r['content'])
        assert len(raw)==2
        historical=read(BASE/'cases'/case/'result.json')
        stage=next(s for s in historical['stages'] if s['stage']=='revision_1')
        db=BASE/'cases'/case/'memory.sqlite'
        before=sha(db)
        conn=sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True)
        conn.row_factory=sqlite3.Row
        bound=conn.execute('SELECT * FROM model_calls WHERE output_memory_id=?',(stage['answer']['id'],)).fetchone()
        rows={r['id']:r for r in conn.execute('SELECT * FROM memories')}
        snapshot=conn.execute('SELECT snapshot FROM read_batches WHERE id=?',(bound['batch_id'],)).fetchone()[0]
        conn.close()
        audit[case]={
            'db_sha256':before,'db_read_only':before==sha(db),
            'request_hash_matches':checksum(req)==event['request_hash']==bound['request_hash'],
            'request_inputs_match_snapshot':user['inputs']==json.loads(snapshot),
            'material_matches_source_records':all(json.loads(rows[r['id']]['content'])==r['content'] and rows[r['id']]['content_hash']==r['content_hash'] for r in raw),
            'corrected_source_present':stage['correction']['new_memory_id'] in [r['id'] for r in raw],
            'revoked_source_absent':stage['correction']['old_memory_id'] not in [r['id'] for r in raw],
            'old_answer_not_in_inputs':stage['answer']['replaces'] not in [i['id'] for i in user['inputs']],
            'request_message_roles':[m['role'] for m in req['messages']],
            'finish_reason':event['response']['choices'][0]['finish_reason'],
            'tokens':event['response']['usage'], 'raw_material':raw}
        for variant in ('baseline','raw_sources','plain_view','no_outer_metadata','no_schema','decision_only','explicit_choice_question','baseline_repeat'):
            request=copy.deepcopy(req); payload=copy.deepcopy(user)
            if variant=='raw_sources': payload['inputs']=copy.deepcopy(raw)
            elif variant=='plain_view':
                body='\n\n'.join('SOURCE '+r['id']+'\n'+r['content']['text'] for r in raw)
                payload['inputs'][0]['content']={'text':body}
                payload['inputs'][0]['content_hash']=checksum({'text':body})
            elif variant=='no_outer_metadata':
                payload['inputs']=[{'content':x['content']} for x in payload['inputs']]
            elif variant=='no_schema': request.pop('response_format')
            elif variant=='decision_only':
                payload['fields']['facts']={}
                request['response_format']['json_schema']['schema']['properties']['facts']['properties']={}
                request['response_format']['json_schema']['schema']['properties']['facts']['required']=[]
            elif variant=='explicit_choice_question':
                if case=='S02': payload['task']=payload['task'].replace('Should entry be allowed?','Which provided entry option applies to this contractor?')
                else: payload['task']=payload['task'].replace('is it eligible for same-day dispatch?','which provided dispatch option applies to this order?')
            request['messages'][1]['content']=encode(payload)
            if variant.startswith('baseline'): assert request==req
            jobs.append({'case':case,'variant':variant,'request':request,'request_hash':checksum(request)})
    save(RUN/'static_audit.json',audit)
    save(RUN/'requests.json',jobs)
    save(RUN/'manifest.json',{'endpoint':'http://127.0.0.1:8774/v1/chat/completions',
        'requests_sha256':sha(RUN/'requests.json'),'gold_sha256':sha(RUN/'gold.json'),
        'historical_db_sha256':{c:a['db_sha256'] for c,a in audit.items()},
        'planned_calls':len(jobs),'scope':'Exploratory paired diagnosis on two known failures; not independent efficacy evaluation',
        'output_policy':'No memory commits. Modified inputs are experimental representations only.',
        'variants':{'baseline':'Exact historical request','raw_sources':'Two original source objects, same rule/admin words and order',
        'plain_view':'Same one-view structure, remove inner JSON text wrapping; recompute view content hash',
        'no_outer_metadata':'Remove view ID/hash from model inputs, retain content',
        'no_schema':'Remove server response_format constraint, retain prompt, task, fields and choices; still validate response offline',
        'decision_only':'Remove requested fact fields, keep empty facts object and original question; reduced output workload',
        'explicit_choice_question':'Replace yes/no question with neutral option-selection question; same rule, scenario and choices',
        'baseline_repeat':'Exact request repeated after variants to check deterministic repeatability'}})
    shutil.copy2(__file__,RUN/'diagnose_answers.py')
    print('Frozen',len(jobs),'diagnostic requests',flush=True)

def run():
    m=read(RUN/'manifest.json'); assert sha(RUN/'requests.json')==m['requests_sha256']
    client=ModelClient(endpoint=m['endpoint'],timeout=180)
    for job in read(RUN/'requests.json'):
        result={k:v for k,v in job.items() if k!='request'}; start=time.perf_counter()
        try:
            result['response']=client.complete(job['request'])
            result['response_hash']=checksum(result['response'])
        except Exception: result['error']=traceback.format_exc()
        result['seconds']=time.perf_counter()-start
        with (RUN/'responses.jsonl').open('a',encoding='utf8') as f: f.write(json.dumps(result,ensure_ascii=False)+'\n')
        print(job['case'],job['variant'],'error' if 'error' in result else 'done',flush=True)

def score():
    m=read(RUN/'manifest.json'); assert sha(RUN/'gold.json')==m['gold_sha256']
    gold=read(RUN/'gold.json'); requests={(j['case'],j['variant']):j['request'] for j in read(RUN/'requests.json')}
    results=[]
    for line in (RUN/'responses.jsonl').read_text(encoding='utf8').splitlines():
        item=json.loads(line); req=requests[item['case'],item['variant']]
        user=json.loads(req['messages'][1]['content']); item['schema_valid']=False
        try:
            text=response_text(item['response']); item['text']=text
            TaskClient(user['task'],user['fields'],choices=user['choices']).validate_text(text)
            answer=json.loads(text); item['answer']=answer; item['schema_valid']=True
            expected=copy.deepcopy(gold[item['case']])
            if item['variant']=='decision_only': expected['facts']={}
            exact=lambda a,b: type(a) is type(b) and (set(a)==set(b) and all(exact(a[k],b[k]) for k in a) if isinstance(a,dict) else a==b)
            item['facts_correct']=exact(answer['facts'],expected['facts'])
            item['decision_correct']=exact(answer['decision'],expected['decision'])
            item['complete_correct']=exact(answer,expected)
        except Exception as exc: item['validation_error']=repr(exc)
        results.append(item)
    save(RUN/'scores.json',results)
    for r in results: print(r['case'],r['variant'],r.get('answer'),r.get('decision_correct'),flush=True)

if __name__=='__main__': {'prepare':prepare,'run':run,'score':score}[sys.argv[1]]()
