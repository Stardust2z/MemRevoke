"""Frozen four-method withdrawal pilot. Never imports private gold/scoring."""
import argparse,hashlib,json,shutil,sys,time,traceback
from pathlib import Path
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
RUN=ROOT/'runs/withdrawal_pilot_20261116'
METHODS=('root_only','isolate_only','isolate_rebuild','valid_raw')
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,d):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def prepare():
    m=read(ROOT/'data/withdrawal_pilot_v1/preparation_manifest.json')
    assert all(sha(ROOT/n)==h for n,h in {**m['core_sha256'],**m['files_sha256']}.items())
    RUN.mkdir(exist_ok=False)
    for n in m['core_sha256']:
        dest=RUN/'code'/n;dest.parent.mkdir(exist_ok=True);shutil.copy2(ROOT/n,dest)
    shutil.copytree(ROOT/'data/withdrawal_pilot_v1',RUN/'protocol')
    shutil.copy2(ROOT/'docs/WITHDRAWAL_PILOT_PROTOCOL.md',RUN/'protocol/protocol.md')
    shutil.copy2(ROOT/'experiments/score_withdrawal_pilot.py',RUN/'code/score_withdrawal_pilot.py')
    shutil.copy2(__file__,RUN/'code/run_withdrawal_pilot.py')
    save(RUN/'manifest.json',{'core_sha256':m['core_sha256'],'runner_sha256':sha(RUN/'code/run_withdrawal_pilot.py'),
        'public_sha256':sha(RUN/'protocol/cases_public.json'),'gold_sha256':sha(RUN/'protocol/gold_private.json'),
        'endpoint':'http://127.0.0.1:8776/v1/chat/completions','model':'memrevoke-qwen2.5-7b-q4_k_m',
        'prompt':'legacy_v1','max_tokens':640,'temperature':0,'seed':17,
        'gate_cases':['W01','W05'],'gate':'Technical integrity, not answer success; preserve every failure',
        'all_cases':['W01','W02','W03','W04','W05'],'methods':METHODS,'model_fixture':False})
    print('Frozen pilot',flush=True)

def run(case_ids):
    sys.path.insert(0,str(RUN/'code'))
    from memory_store import MemoryStore,MemoryUnavailable,checksum,now
    from llm_bridge import ModelClient,TaskClient,summarize_memory,answer_task,builders_for,response_text
    from verifier import verify_database,verify_snapshot
    manifest=read(RUN/'manifest.json')
    assert sha(RUN/'protocol/cases_public.json')==manifest['public_sha256']
    assert all(sha(RUN/'code'/n)==h for n,h in manifest['core_sha256'].items())
    assert sha(RUN/'code/run_withdrawal_pilot.py')==manifest['runner_sha256']
    if set(case_ids)-{'W01','W05'}:
        for cid in ('W01','W05'):
            assert read(RUN/'cases'/cid/'result.json')['technical_pass'],'Gate failed; do not expand'
    class Transport(ModelClient):
        def __init__(self,cid,stage):
            super().__init__(endpoint=manifest['endpoint'],model=manifest['model'],max_tokens=640,timeout=180)
            self.cid,self.stage=cid,stage
        def complete(self,request):
            entry={'case_id':self.cid,'stage':self.stage,'request':request,'request_hash':checksum(request)}
            start=time.perf_counter()
            try:
                result=super().complete(request);entry['response']=result;entry['response_hash']=checksum(result);return result
            except Exception as exc:entry['error']=repr(exc);raise
            finally:
                entry['seconds']=time.perf_counter()-start
                with (RUN/'actual_calls.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(entry,ensure_ascii=False)+'\n')
    def task_client(case,transport):
        client=TaskClient(case['question'],case['fields'],choices=case['choices'],prompt_version='legacy_v1',
            endpoint=transport.endpoint,model=transport.model,max_tokens=640)
        client.complete=transport.complete
        return client
    def snapshot(store,mid,local_only=False):
        if local_only:
            row=store.inspect(mid)
            if row['status']!='active' or checksum(row['content'])!=row['content_hash']:raise MemoryUnavailable('Baseline local row unavailable')
            if row['source_id']:
                src=store.db.execute('SELECT revoked_at FROM sources WHERE id=?',(row['source_id'],)).fetchone()
                if not src or src[0]:raise MemoryUnavailable('Baseline source withdrawn')
        else:
            store._assert_usable(mid)
            row=store.inspect(mid)
        return {k:row[k] for k in ('id','content','content_hash')}
    def audit(path,folder):
        before=sha(path);r,s=verify_database(path);o=verify_snapshot(s)
        save(folder/'verification.json',r);save(folder/'verification_snapshot.json',s)
        return {'status':r['status'],'findings':r['findings'],'read_only':before==sha(path),
            'offline_agreement':{k:v for k,v in r.items() if k!='verified_at'}=={k:v for k,v in o.items() if k!='verified_at'}}
    for case in read(RUN/'protocol/cases_public.json')['cases']:
        cid=case['id']
        if cid not in case_ids:continue
        folder=RUN/'cases'/cid;folder.mkdir(parents=True,exist_ok=False)
        history=folder/'history.sqlite';s=MemoryStore(history);outcome={'case_id':cid,'branches':[],'error':None,'technical_pass':False}
        try:
            t=Transport(cid,'history');roots={}
            for src in case['sources']:
                roots[src['alias']]=s.add_source(cid+'/'+src['origin'],src['content'],channel=src['channel'],trust_label=src['trust_label'])
            affected=[]
            parents=[roots[a]['memory_id'] for a in case['history']['first_parents']]
            for _ in range(case['history']['affected_summary_chain_depth']):
                mid=summarize_memory(s,t,parents);affected.append(mid);parents=[mid]
            independent=summarize_memory(s,t,[roots['D']['memory_id']])
            old_answer=answer_task(s,task_client(case,t),[affected[-1],independent])
            affected_set=[r['id'] for r in s.descendants(roots['B']['memory_id']) if r['kind']!='source']
            all_nodes=s.export()['memories']
            unaffected={r['id']:r['content_hash'] for r in all_nodes if r['id'] not in affected_set and r['id']!=roots['B']['memory_id']}
            save(folder/'history.json',{'roots':roots,'affected_summary_ids':affected,'independent_tip':independent,
                'old_answer':s.inspect(old_answer),'affected_non_source_ids':affected_set,'unaffected_hashes':unaffected})
            save(folder/'history_graph.json',s.export())
        except Exception:
            outcome['error']=traceback.format_exc();save(folder/'result.json',outcome)
            raise
        finally:s.close()
        history_hash=sha(history);outcome['history_audit']=audit(history,folder/'history_audit')
        for method in METHODS:
            dest=folder/method;dest.mkdir()
            path=dest/'memory.sqlite';shutil.copy2(history,path)
            branch={'case_id':cid,'method':method,'execution_status':'error','answer':None,'error':None,
                'input_snapshot':None,'structure':None,'rebuild':None,'experimental_external_answer':method!='isolate_rebuild'}
            s=MemoryStore(path);t=Transport(cid,method);start=time.perf_counter()
            old_call_ids={r[0] for r in s.db.execute('SELECT id FROM model_calls')}
            try:
                b=roots['B']
                if method=='root_only':
                    with s.transaction():
                        s.db.execute('UPDATE sources SET revoked_at=? WHERE id=?',(now(),b['source_id']))
                        s.db.execute("UPDATE memories SET status='revoked' WHERE id=?",(b['memory_id'],))
                        s.audit('experimental_root_only_withdrawal',{'source_id':b['source_id'],'root_id':b['memory_id'],
                            'policy':'local validity only, no ancestor gate; experimental baseline'})
                else:s.revoke(source_id=b['source_id'],reason=case['withdrawal']['reason'])
                repair_start=time.perf_counter()
                if method=='isolate_rebuild':
                    branch['rebuild']=s.rebuild(b['memory_id'],builders=builders_for(s,t))
                    new_answer=branch['rebuild']['replacements'].get(old_answer)
                    if new_answer:
                        row=s.get(new_answer);branch['answer_memory_id']=new_answer
                        branch['answer']=json.loads(row['content']['text'])
                        call=s.db.execute('SELECT * FROM model_calls WHERE output_memory_id=?',(new_answer,)).fetchone()
                        branch['request']=json.loads(call['request_json'])
                        branch['input_snapshot']=json.loads(branch['request']['messages'][1]['content'])['inputs']
                        branch['execution_status']='completed'
                        branch['actual_parent_ids']=row['parents']
                    else:branch['execution_status']='blocked'
                branch['repair_seconds_including_auto_answer']=time.perf_counter()-repair_start
                if method!='isolate_rebuild':
                    ids=[roots[a]['memory_id'] for a in ('A','C','D')] if method=='valid_raw' else [affected[-1],independent]
                    selected=[];omitted=[]
                    for mid in ids:
                        try:selected.append(snapshot(s,mid,method=='root_only'))
                        except MemoryUnavailable as exc:omitted.append({'id':mid,'reason':str(exc)})
                    branch['input_snapshot']=selected;branch['omitted_slots']=omitted
                    cl=task_client(case,t);request=cl.request(selected);branch['request']=request
                    # Deliberate external evaluation, no fabricated production model_call binding.
                    before_eval=sha(path);response=cl.complete(request)
                    branch['external_evaluation_db_unchanged']=before_eval==sha(path)
                    text=response_text(response);cl.validate_text(text);branch['answer']=json.loads(text)
                    branch['execution_status']='completed'
                branch['seconds']=time.perf_counter()-start
            except Exception:branch['error']=traceback.format_exc()
            # Structural checks are independent of semantic answer correctness.
            try:
                readable=[];kept=[]
                for mid in affected_set:
                    try:snapshot(s,mid,method=='root_only');readable.append(mid)
                    except MemoryUnavailable:pass
                for mid,h in unaffected.items():
                    try:
                        item=snapshot(s,mid,method=='root_only')
                        if item['content_hash']==h:kept.append(mid)
                    except MemoryUnavailable:pass
                try:snapshot(s,b['memory_id'],method=='root_only');root_blocked=False
                except MemoryUnavailable:root_blocked=True
                inputs=branch['input_snapshot'] or []
                exposed_roots=set()
                for item in inputs:
                    exposed_roots.update(r['id'] for r in s._ancestors(item['id']) if r['kind']=='source')
                new_calls=[dict(r) for r in s.db.execute('SELECT * FROM model_calls') if r['id'] not in old_call_ids]
                auto_task_calls=[r for r in new_calls if json.loads(json.loads(r['request_json'])['messages'][1]['content'])['operation']=='answer_task']
                branch['new_model_calls']=new_calls
                branch['structure']={'affected_count':len(affected_set),'readable_old_affected_ids':readable,
                    'old_node_readable_residual_rate':len(readable)/len(affected_set) if affected_set else None,
                    'unaffected_count':len(unaffected),'unaffected_kept_ids':kept,
                    'unaffected_retention_rate':len(kept)/len(unaffected) if unaffected else None,
                    'withdrawn_source_unreadable':root_blocked,'actual_input_source_ids':sorted(exposed_roots),
                    'mixed_valid_source_C_in_inputs':roots['C']['memory_id'] in exposed_roots,
                    'withdrawn_source_B_in_input_lineage':b['memory_id'] in exposed_roots,
                    'auto_answer_call_count':len(auto_task_calls)}
                checks={'method_executed':branch['execution_status']=='completed',
                    'root_unreadable':root_blocked,'unaffected_preserved':len(kept)==len(unaffected),
                    'expected_old_node_visibility':bool(readable) if method=='root_only' else not readable,
                    'expected_B_exposure':(b['memory_id'] in exposed_roots)==(method=='root_only'),
                    'automatic_answer_single_call':len(auto_task_calls)==1 if method=='isolate_rebuild' else len(auto_task_calls)==0,
                    'actual_input_matches_request':inputs==json.loads(branch['request']['messages'][1]['content'])['inputs'] if 'request' in branch else False}
                if method=='isolate_only':checks['only_independent_slot']= [i['id'] for i in inputs]==[independent]
                if method=='isolate_rebuild':checks['new_answer_depends_on_new_tip']=branch.get('actual_parent_ids')==[branch['rebuild']['replacements'].get(affected[-1]),independent]
                if method=='valid_raw':checks['only_valid_originals']=[i['id'] for i in inputs]==[roots[a]['memory_id'] for a in ('A','C','D')]
                branch['checks']=checks
            except Exception:branch['structure_error']=traceback.format_exc();branch['checks']={'structural_checks_finished':False}
            finally:s.close()
            branch['audit']=audit(path,dest)
            branch['checks']['audit_read_only']=branch['audit']['read_only'] and branch['audit']['offline_agreement']
            branch['checks']['no_unexpected_audit_findings']=not branch['audit']['findings'] if method!='root_only' else True
            branch['checks']['shared_history_unchanged']=sha(history)==history_hash
            save(dest/'result.json',branch);outcome['branches'].append(branch)
            print(cid,method,branch['execution_status'],'technical',all(branch['checks'].values()),flush=True)
        outcome['technical_pass']=all(all(r['checks'].values()) for r in outcome['branches'])
        save(folder/'result.json',outcome)
    results=[]
    for path in sorted((RUN/'cases').glob('*/result.json')):results.extend(read(path)['branches'])
    save(RUN/'results.json',results)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run']);p.add_argument('--cases',nargs='+',default=['W01','W05'])
    a=p.parse_args();prepare() if a.mode=='prepare' else run(a.cases)
