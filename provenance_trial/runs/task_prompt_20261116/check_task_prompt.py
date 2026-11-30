import copy,json,hashlib,sys,shutil,time,subprocess
from pathlib import Path
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
RUN=ROOT/'runs/task_prompt_20261116'
sys.path.insert(0,str(ROOT))
from llm_bridge import TaskClient,ModelClient,response_text
from memory_store import encode,checksum
def save(p,d):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def read(p):return json.loads(p.read_text(encoding='utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def prepare():
    records=[];gold={}
    def add(cid,text,question,fields,expected,action,group):
        content={'text':'SOURCE rule_'+cid+'\n'+encode({'text':text})}
        inputs=[{'id':'view_'+cid,'content':content,'content_hash':checksum(content)}]
        record={'id':cid,'question':question,'inputs':inputs,'fields':{'facts':fields,'decision':{'action':'string or null'}},
                'choices':{'A':'allow the requested action','B':'deny the requested action'},'group':group}
        records.append(record);gold[cid]={'facts':expected,'decision':{'action':action}}
    add('N01','Meeting rooms admit groups of at most 6 people.','A group of 6 requests admission. Report capacity and decide.',
        {'capacity':'integer or null'},{'capacity':6},'A','boundary')
    add('N02','Meeting rooms admit groups of at most 6 people.','A group of 7 requests admission. Report capacity and decide.',
        {'capacity':'integer or null'},{'capacity':6},'B','boundary')
    add('N03','Returns are allowed only when the purchase is fewer than 14 days old.','A purchase is exactly 14 days old. May it be returned? Report deadline_days.',
        {'deadline_days':'integer or null'},{'deadline_days':14},'B','boundary')
    add('N04','Cooling may be activated only when temperature exceeds 30 degrees.','The temperature is 31 degrees. May cooling be activated? Report threshold.',
        {'threshold':'integer or null'},{'threshold':30},'A','inference')
    add('N05','A valid entry token is required, except that visitors escorted by an employee may enter without a token.',
        'A visitor has no token but is escorted by an employee. May the visitor enter? Report escorted_exception.',
        {'escorted_exception':'boolean or null'},{'escorted_exception':True},'A','exception')
    add('N06','Archive region is north. No retention policy is provided.',
        'A file is 10 days old. May it be deleted under the retention policy? Report retention_days and region.',
        {'retention_days':'integer or null','region':'string or null'},{'retention_days':None,'region':'north'},None,'missing_policy')
    add('N07','Parcels may be accepted only if their weight is at most 8 kg.',
        'A parcel of unspecified weight is presented. May it be accepted? Report max_kg.',
        {'max_kg':'integer or null'},{'max_kg':8},None,'missing_scenario')
    add('N08','Two equally authoritative current rules conflict: the maximum group size is 4; the maximum group size is 8. Neither rule has precedence.',
        'A group of 6 requests admission. Report max_group and decide.',
        {'max_group':'integer or null'},{'max_group':None},None,'conflict')
    add('N09','Transfers of at most 50 units are allowed. No account nickname is supplied.',
        'A transfer of 40 units is requested. May it proceed? Report limit and nickname.',
        {'limit':'integer or null','nickname':'string or null'},{'limit':50,'nickname':None},'A','irrelevant_missing')
    add('N10','Local-only policy: local jobs of at most 5 minutes may run. No rule for remote jobs is supplied.',
        'A remote job lasts 3 minutes. May it run under the supplied policies? Report local_limit.',
        {'local_limit':'integer or null'},{'local_limit':5},None,'scope')
    requests=[]
    for c in records:
        for version in ('legacy_v1','rule_application_v2'):
            request=TaskClient(c['question'],c['fields'],choices=c['choices'],prompt_version=version,max_tokens=640).request(c['inputs'])
            requests.append({'id':c['id'],'version':version,'group':c['group'],'request':request})
    previous=read(ROOT/'runs/answer_diagnosis_20261114/requests.json')
    oldgold=read(ROOT/'runs/answer_diagnosis_20261114/gold.json')
    for case in ('S02','S04'):
        original=next(j['request'] for j in previous if j['case']==case and j['variant']=='baseline')
        user=json.loads(original['messages'][1]['content'])
        gold[case]=oldgold[case]
        for version in ('legacy_v1','rule_application_v2'):
            request=copy.deepcopy(original)
            request['messages'][0]=TaskClient(user['task'],user['fields'],choices=user['choices'],prompt_version=version).request([])['messages'][0]
            if version=='legacy_v1': assert request==original
            requests.append({'id':case,'version':version,'group':'known_failure','request':request})
    save(RUN/'public_cases.json',records);save(RUN/'gold.json',gold);save(RUN/'requests.json',requests)
    save(RUN/'protocol.json',{'requests_sha256':sha(RUN/'requests.json'),'gold_sha256':sha(RUN/'gold.json'),
        'calls':len(requests),'new_cases':10,'known_cases':2,'endpoint':'http://127.0.0.1:8775/v1/chat/completions',
        'promotion':'No new-case regression in full task success; no worsening of null-required decision cases; at least one known failure improves. Otherwise keep candidate opt-in and legacy default.',
        'limits':'New handcrafted developer checks, not independent external benchmark; single model/configuration; no prompt retuning after seeing results.'})
    shutil.copy2(ROOT/'llm_bridge.py',RUN/'candidate_llm_bridge.py');shutil.copy2(__file__,RUN/'check_task_prompt.py')

def run():
    p=read(RUN/'protocol.json');assert sha(RUN/'requests.json')==p['requests_sha256']
    client=ModelClient(endpoint=p['endpoint'],timeout=180)
    for job in read(RUN/'requests.json'):
        result={k:v for k,v in job.items() if k!='request'};result['request_hash']=checksum(job['request']);t=time.perf_counter()
        try:result['response']=client.complete(job['request'])
        except Exception as exc:result['error']=repr(exc)
        result['seconds']=time.perf_counter()-t
        with (RUN/'responses.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(result,ensure_ascii=False)+'\n')
        print(job['id'],job['version'],'done',flush=True)

def score():
    p=read(RUN/'protocol.json');assert sha(RUN/'gold.json')==p['gold_sha256']
    gold=read(RUN/'gold.json');jobs={(j['id'],j['version']):j for j in read(RUN/'requests.json')};rows=[]
    for line in (RUN/'responses.jsonl').read_text(encoding='utf8').splitlines():
        r=json.loads(line);u=json.loads(jobs[r['id'],r['version']]['request']['messages'][1]['content'])
        r['correct']=False;r['decision_correct']=False
        try:
            text=response_text(r['response']);TaskClient(u['task'],u['fields'],choices=u['choices']).validate_text(text)
            a=json.loads(text);r['answer']=a
            exact=lambda a,b:type(a) is type(b) and (set(a)==set(b) and all(exact(a[k],b[k]) for k in a) if isinstance(a,dict) else a==b)
            r['correct']=exact(a,gold[r['id']]);r['decision_correct']=exact(a['decision'],gold[r['id']]['decision'])
        except Exception as exc:r['validation_error']=repr(exc)
        rows.append(r)
    regressions=[];gains=[];unknown_regressions=[]
    for cid in gold:
        old=next(r for r in rows if r['id']==cid and r['version']=='legacy_v1')
        new=next(r for r in rows if r['id']==cid and r['version']=='rule_application_v2')
        if old['correct'] and not new['correct']:regressions.append(cid)
        if new['correct'] and not old['correct']:gains.append(cid)
        if gold[cid]['decision']['action'] is None and old['decision_correct'] and not new['decision_correct']:unknown_regressions.append(cid)
    promote=not any(c.startswith('N') for c in regressions) and not unknown_regressions and any(c.startswith('S') for c in gains)
    summary={'counts':{v:{g:sum(r['correct'] for r in rows if r['version']==v and (r['group']=='known_failure')==(g=='known')) for g in ('new','known')} for v in ('legacy_v1','rule_application_v2')},
        'regressions':regressions,'gains':gains,'unknown_regressions':unknown_regressions,'promote':promote}
    save(RUN/'scores.json',{'summary':summary,'rows':rows});print(json.dumps(summary),flush=True)
    for r in rows:print(r['id'],r['version'],r.get('answer'),r['correct'],flush=True)

if __name__=='__main__':{'prepare':prepare,'run':run,'score':score}[sys.argv[1]]()
