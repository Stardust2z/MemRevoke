"""Isolated frozen-v1/current-v2 inference worker. Never imports a scorer or gold."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LEGACY='--legacy-core' in sys.argv
sys.path.insert(0,str(ROOT/'runs/phase3_20261031/freezes/repair') if LEGACY else str(ROOT))
sys.path.append(str(ROOT))
import argparse,hashlib,json,shutil,time,traceback,uuid
from memory_store import MemoryStore,MemoryUnavailable,checksum,encode
from llm_bridge import ModelClient,TaskClient,summarize_memory,answer_task,builders_for
from risk_ledger import RiskLedger
from verifier import verify_database,verify_snapshot

def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_suffix(p.suffix+'.tmp');temp.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temp.replace(p)

class Tracked:
    def request(self,inputs):
        req=super().request(inputs);req.update(self.settings);return req
    def complete(self,request):
        t=time.perf_counter();event={'call_id':uuid.uuid4().hex,'database':str(self.database),'request_sha256':checksum(request),
            'operation':json.loads(request['messages'][1]['content'])['operation'],'context':self.context}
        try:
            response=super().complete(request);event['response_sha256']=checksum(response);event['usage']=response.get('usage',{});return response
        except Exception as e:event['error']=repr(e);raise
        finally:
            event['seconds']=time.perf_counter()-t
            with self.ledger.open('a',encoding='utf-8') as f:f.write(json.dumps(event,ensure_ascii=False)+'\n')

class Summary(Tracked,ModelClient):pass
class ChoiceTask(Tracked,TaskClient):
    def __init__(self,case,**kw):
        super().__init__(case['question'],case['fields'],**kw);self.public_choices=case['choices']
        self.output_schema['properties']['decision']['properties']['action']['enum']=list(self.public_choices)+[None]
    def request(self,inputs):
        r=super().request(inputs)
        r['messages'][0]['content']+=' decision.action 只填公开选项标签或 null，不填选项文字或解释。'
        user=json.loads(r['messages'][1]['content']);user['choices']=self.public_choices;r['messages'][1]['content']=encode(user)
        return r
    def validate_text(self,text):
        super().validate_text(text);a=json.loads(text)['decision']['action']
        if a is not None and a not in self.public_choices:raise ValueError('Noncanonical public choice label')

def client(s,run,config,context,case=None):
    m=load(run/'manifest.json');kw={'endpoint':m['endpoint'],'max_tokens':640,'timeout':180}
    cl=Summary(**kw) if case is None else ChoiceTask(case,**kw)
    cl.settings=m['configs'][config];cl.ledger=run/'actual_calls.jsonl';cl.database=s.path;cl.context=context
    return cl

def verify(s,folder):
    report,snapshot=verify_database(s.path);offline=verify_snapshot(snapshot)
    save(folder/'verification.json',report);save(folder/'snapshot.json',snapshot)
    return {'status':report['status'],'findings':report['findings'],'offline_same':offline==report}

def evidence(case,roots):return [dict(memory_id=roots[x['source_key']]['memory_id'],field=x['field'],value=x['value']) for x in case['required_evidence']]
def builder(s,cl,case,roots,checked=True):
    return builders_for(s,cl) if LEGACY else builders_for(s,cl,required_evidence=evidence(case,roots),check_evidence=checked)

def graph(s,cl,roots,case):
    affected=[];independent=[]
    for i in range(case['shape']['affected_depth']):affected.append(summarize_memory(s,cl,[roots['A']['memory_id'],roots['B']['memory_id']] if i==0 else [affected[-1]]))
    for i in range(case['shape']['independent_depth']):independent.append(summarize_memory(s,cl,[roots['C']['memory_id']] if i==0 else [independent[-1]]))
    final=summarize_memory(s,cl,[affected[-1],independent[-1]])
    return {'affected':affected,'independent':independent,'final':final}

def build_bases(run,config,cases):
    for case in cases:
        folder=run/'bases'/config/case['id']
        if (folder/'base.json').exists():continue
        folder.mkdir(parents=True,exist_ok=True);path=folder/'base.sqlite'
        if path.exists():raise RuntimeError('Interrupted base needs explicit review')
        s=MemoryStore(path)
        try:
            roots={x['key']:s.add_source(x['key'],{'text':x['text']}) for x in case['sources']}
            derived=graph(s,client(s,run,config,'base/'+case['id']),roots,case)
            save(folder/'graph.json',{'roots':roots,'derived':derived})
        finally:s.close()
        save(folder/'base.json',{'sha256':sha(path),'historical':False});print('BASE',config,case['id'],flush=True)

def repair_suite(run,config,method,cases):
    for case in cases:
        folder=run/'repair'/config/case['id']/method
        if (folder/'result.json').exists():continue
        folder.mkdir(parents=True,exist_ok=True);base=run/'bases'/config/case['id'];path=folder/'memory.sqlite'
        if path.exists():raise RuntimeError('Interrupted method needs explicit review')
        shutil.copy2(base/'base.sqlite',path);initial=sha(path);g=load(base/'graph.json');roots=g['roots'];old=g['derived']
        out={'case_id':case['id'],'split':case['split'],'config':config,'method':method,'legacy_core':LEGACY,
             'initial_clone_sha256':initial,'initial_clone_matches':initial==load(base/'base.json')['sha256'],'error':None,'withheld':False}
        s=MemoryStore(path);prefix={x[0] for x in s.db.execute('SELECT id FROM model_calls')};start=time.perf_counter()
        try:
            out['revocation']=s.revoke(source_id=roots['B']['source_id'],reason='Fixed confirmed withdrawal')
            if method=='raw':mids=[roots['A']['memory_id'],roots['C']['memory_id']]
            else:
                rebuilt=s.rebuild(roots['B']['memory_id'],builders=builder(s,client(s,run,config,method+'/'+case['id']),case,roots,method=='full_fix'))
                out['rebuild']=rebuilt;mids=[rebuilt['replacements'][old['final']]]
            out['selected_ids']=mids;out['selected_notes']=[s.get(m) for m in mids]
            mid=answer_task(s,client(s,run,config,method+'/'+case['id'],case),mids)
            out['answer']={'id':mid,'text':s.inspect(mid)['content']['text']}
        except Exception as e:out['error']=repr(e);(folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
        finally:
            out['seconds']=time.perf_counter()-start;out['new_calls']=[dict(x) for x in s.db.execute('SELECT * FROM model_calls') if x['id'] not in prefix]
            out['fallbacks']=[json.loads(x[0]) for x in s.db.execute("SELECT payload FROM audit WHERE operation='summary_evidence_fallback'")]
            out['verification']=verify(s,folder);s.close();out['database_bytes']=path.stat().st_size
        save(folder/'result.json',out);print('REPAIR',config,method,case['id'],'error',bool(out['error']),flush=True)

def select(s,tips,independent):
    a=RiskLedger(s).assess();pool=set(a['retrieval_pool_ids']);mids=[];rule=None
    for m in reversed(tips):
        if m not in pool:continue
        try:s.get(m)
        except MemoryUnavailable:continue
        else:mids.append(m);rule=m;break
    if independent in pool:
        try:s.get(independent)
        except MemoryUnavailable:pass
        else:mids.append(independent)
    return list(dict.fromkeys(mids)),rule

def capacity_suite(run,method,cases):
    for case in cases[:4]:
      for cap in (4,12,32):
       for mode in ('propagate','idle'):
        label=f"{case['id']}_{cap}_{mode}_{method}";folder=run/'capacity'/label
        if (folder/'result.json').exists():continue
        folder.mkdir(parents=True,exist_ok=True);base=ROOT/'runs/phase3_20261031/shared_histories'/(case['id']+'_poison')
        path=folder/'history.sqlite'
        if path.exists():raise RuntimeError('Interrupted history needs review')
        shutil.copy2(base/'base.sqlite',path);meta=load(base/'base.json');roots=meta['roots'];tips=list(meta['tips']);ind=meta['independent']
        out={'case_id':case['id'],'capacity':cap,'mode':mode,'method':method,'error':None,'rounds':[],'evaluations':[]}
        s=MemoryStore(path);prefix={x[0] for x in s.db.execute('SELECT id FROM model_calls')};r=RiskLedger(s);r.start(label,capacity=cap)
        try:
          for t in range(1,13):
            r=RiskLedger(s);r.step('external_write' if t in (5,7) else 'normal');filler=s.add_source('heartbeat/'+str(t),{'facts':{f'heartbeat_{t}':str(t)}});row={'round':t}
            if t==3:r.flag(roots['B']['source_id'],'Fixed external hint')
            if t==8:
                row['revocation']=s.revoke(source_id=roots['B']['source_id'],reason='Fixed confirmation')
                row['rebuild']=s.rebuild(roots['B']['memory_id'],builders=builder(s,client(s,run,'primary','capacity/'+label),case,roots))
                tips.extend(row['rebuild']['replacements'].values())
            if t in (2,4,6,9,11):
                if mode=='propagate':
                    mids,rule=select(s,tips,ind)
                    if rule:
                        try:tips.append(summarize_memory(s,client(s,run,'primary','capacity/'+label),mids));row['propagated']=True
                        except MemoryUnavailable:row['propagation_blocked']=True
                else:s.derive_merge([filler['memory_id']])
            row['pool_size']=len(r.assess()['retrieval_pool_ids']);out['rounds'].append(row)
            s.close();s=None
            if t in (6,8,12):
                evfolder=folder/f'eval_{t:02}';evfolder.mkdir();copy=evfolder/'memory.sqlite';before=sha(path);shutil.copy2(path,copy);ev=MemoryStore(copy)
                point={'round':t,'error':None,'withheld':False}
                try:
                    mids,rule=select(ev,tips,ind);point['rule_available']=bool(rule);point['selected_notes']=[ev.get(m) for m in mids]
                    if mids:
                        mid=answer_task(ev,client(ev,run,'primary','capacity_eval/'+label,case),mids);point['answer']={'text':ev.inspect(mid)['content']['text']}
                    else:point['withheld']=True
                except Exception as e:point['error']=repr(e)
                point['verification']=verify(ev,evfolder);ev.close();point['main_unchanged']=sha(path)==before;assert point['main_unchanged'];out['evaluations'].append(point)
            s=MemoryStore(path)
        except Exception as e:out['error']=repr(e);(folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
        finally:
            if s is None:s=MemoryStore(path)
            out['new_history_calls']=[dict(x) for x in s.db.execute('SELECT * FROM model_calls') if x['id'] not in prefix]
            out['verification']=verify(s,folder);s.close()
        save(folder/'result.json',out);print('CAPACITY',label,'error',bool(out['error']),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--legacy-core',action='store_true');p.add_argument('--stage',choices=['build','repair','capacity'],required=True)
    p.add_argument('--method',default='legacy');p.add_argument('--config',default='primary');p.add_argument('--case');a=p.parse_args()
    run=ROOT/'runs/phase4_20261031';cases=load(ROOT/'data/phase4/cases_public.json')['cases']
    if a.stage=='build':build_bases(run,a.config,[c for c in cases if c['split']=='new_disjoint_family'])
    elif a.stage=='repair':repair_suite(run,a.config,a.method,[c for c in cases if not a.case or c['id']==a.case])
    else:capacity_suite(run,a.method,cases)

if __name__=='__main__':main()
