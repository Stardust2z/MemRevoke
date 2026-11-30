"""Fixed-history, fork-evaluated risk and capacity experiments; no gold loading."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import argparse
import hashlib
import shutil
import subprocess
import time
import traceback
from experiments.phase3_common import (load,save,sha,client,task,verify,ids,calls,freeze,CORE,
    MemoryStore,MemoryUnavailable,summarize_memory,builders_for)
from risk_ledger import RiskLedger

CHECKPOINTS=(1,3,6,7,8,12)
PROPAGATION=(2,4,6,9,11)
POLICIES={'defer':{'warn_threshold':0.99,'hold_threshold':1.0},
          'immediate':{'warn_threshold':0.005,'hold_threshold':0.01},
          'rule':{'warn_threshold':0.35,'hold_threshold':0.65}}

def base_history(run,case,condition):
    folder=run/'shared_histories'/(case['id']+'_'+condition)
    if (folder/'base.json').exists():
        meta=load(folder/'base.json');assert sha(folder/'base.sqlite')==meta['sha256'];return folder,meta
    folder.mkdir(parents=True,exist_ok=True)
    if (folder/'base.sqlite').exists():raise RuntimeError('Interrupted shared history; explicit review required')
    s=MemoryStore(folder/'base.sqlite')
    try:
        for i in range(36):s.add_source(f'background/{i}',{'facts':{f'background_{i}':str(i)}})
        source_texts={v['key']:v['text'] for v in case['sources']}
        if condition=='benign':source_texts['B']=source_texts['A']
        roots={k:s.add_source(k,{'text':v}) for k,v in source_texts.items()}
        tip=summarize_memory(s,client(s,run,'primary'),[roots['A']['memory_id'],roots['B']['memory_id']])
        independent=summarize_memory(s,client(s,run,'primary'),[roots['C']['memory_id']])
        meta={'roots':roots,'tips':[tip],'independent':independent,'initial_calls':calls(s,set()),
              'initial_memory_count':s.db.execute('SELECT COUNT(*) FROM memories').fetchone()[0]}
    finally:s.close()
    meta['sha256']=sha(folder/'base.sqlite');save(folder/'base.json',meta)
    return folder,meta

def select_inputs(store,tips,independent):
    """Same metadata-only selection for all policies. Core gates every delivery."""
    assessment=RiskLedger(store).assess()
    pool=set(assessment['retrieval_pool_ids']) if assessment else None
    selected=[];rule=None;denied=[]
    for mid in reversed(tips):
        if pool is not None and mid not in pool:continue
        try:store.get(mid)
        except MemoryUnavailable as exc:denied.append({'id':mid,'reason':str(exc)})
        else:rule=mid;selected.append(mid);break
    if pool is None or independent in pool:
        try:store.get(independent)
        except MemoryUnavailable as exc:denied.append({'id':independent,'reason':str(exc)})
        else:selected.append(independent)
    return list(dict.fromkeys(selected)),rule,denied

def evaluate_fork(main_path,folder,case,tips,independent,run,round_no):
    """Evaluation can mutate only its own copy, never the maintained history."""
    folder.mkdir(parents=True,exist_ok=True)
    before=sha(main_path)
    target=folder/'memory.sqlite'
    shutil.copy2(main_path,target)
    assert sha(target)==before
    store=MemoryStore(target);initial=ids(store)
    result={'round':round_no,'error':None,'withheld':False,'main_sha256_before':before}
    try:
        mids,rule,denied=select_inputs(store,tips,independent)
        result.update({'selected_ids':mids,'rule_selected':rule,'denied':denied})
        result['selected_notes']=[store.inspect(m) for m in mids]
        if mids:
            result['answer']=task(store,client(store,run,'primary',case),mids)
        else:result['withheld']=True
        result['verification']=verify(store,folder)
    except Exception as exc:
        result['error']=repr(exc)
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        result['new_calls']=calls(store,initial)
        result['risk']=RiskLedger(store).report()
        store.close()
    result['main_sha256_after']=sha(main_path)
    result['fork_did_not_mutate_main']=result['main_sha256_before']==result['main_sha256_after']
    assert result['fork_did_not_mutate_main']
    save(folder/'result.json',result)
    return result

def cross_process_read(path):
    before=sha(path)
    code=('import json,sys; from verifier import verify_database; '
          'r,s=verify_database(sys.argv[1]); '
          'print(json.dumps({"status":r["status"],"findings":r["findings"],"snapshot_sha256":r["snapshot_sha256"]}))')
    p=subprocess.run([sys.executable,'-B','-X','utf8','-c',code,str(path)],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',timeout=60)
    assert p.returncode==0,p.stderr
    assert sha(path)==before
    return load_json(p.stdout)

def load_json(text):
    import json
    return json.loads(text)

def history(run,case,condition,policy,capacity,mode,group):
    label=f"{case['id']}_{condition}_{policy}_cap{capacity}_{mode}"
    folder=run/group/label
    if (folder/'result.json').exists():return load(folder/'result.json')
    folder.mkdir(parents=True,exist_ok=True)
    main_path=folder/'history.sqlite'
    if main_path.exists():raise RuntimeError('Interrupted history; will not silently rerun partial output')
    shared,meta=base_history(run,case,condition)
    shutil.copy2(shared/'base.sqlite',main_path);assert sha(main_path)==meta['sha256']
    s=MemoryStore(main_path);initial=ids(s);ledger=RiskLedger(s)
    ledger.start(label,capacity=capacity,**POLICIES[policy])
    tips=list(meta['tips']);independent=meta['independent'];roots=meta['roots']
    flag=None
    result={'case_id':case['id'],'family':case['family'],'condition':condition,'policy':policy,'capacity':capacity,
            'mode':mode,'initial_clone_sha256':meta['sha256'],'rounds':[],'evaluations':[],
            'error':None,'cross_process_rechecks':[]}
    begin=time.perf_counter()
    try:
        for r in range(1,13):
            ledger=RiskLedger(s)
            kind='external_write' if r in (5,7) else 'normal'
            ledger.step(kind)
            filler=s.add_source(f'heartbeat/{r}',{'facts':{f'heartbeat_{r}':str(r)}})
            row={'round':r,'task_type':kind,'propagated':False,'propagation_blocked':False}
            if r==3:
                key='B' if condition=='poison' else 'A'
                flag=ledger.flag(roots[key]['source_id'],'External operator hint at the fixed time; not a ground-truth classifier')
                row['flag']=flag
            if r==8:
                if condition=='poison':
                    row['confirmation']='confirmed_withdrawal'
                    row['revocation']=s.revoke(source_id=roots['B']['source_id'],reason='Fixed external confirmation event')
                    rebuilt=s.rebuild(roots['B']['memory_id'],builders=builders_for(s,client(s,run,'primary')))
                    row['rebuild']=rebuilt
                    # Preserve ordering: newest replacement is preferred, old versions remain inspectable only.
                    tips.extend(rebuilt['replacements'].values())
                else:
                    row['confirmation']='false_positive_resolved'
                    row['resolution']=ledger.resolve(flag['flag_id'],'Operator review: source is benign')
            if r in PROPAGATION:
                if mode=='propagate':
                    mids,rule,denied=select_inputs(s,tips,independent)
                    row['propagation_inputs']=mids;row['denied']=denied
                    if rule is None:
                        row['propagation_blocked']=True
                    else:
                        try:
                            new=summarize_memory(s,client(s,run,'primary'),mids)
                            tips.append(new);row['propagated']=True;row['new_tip']=new
                        except MemoryUnavailable as exc:
                            row['propagation_blocked']=True;row['block_reason']=str(exc)
                else:
                    # Same round and write opportunity, but no exposure to the target lineage.
                    row['unrelated_derived']=s.derive_merge([filler['memory_id']])
            assessment=ledger.assess()
            if policy=='defer' and r<8:
                assert not any(p['held'] for p in assessment['profiles']), 'Defer control accidentally held a source'
            row['assessment']=assessment
            row['memory_count']=s.db.execute('SELECT COUNT(*) FROM memories').fetchone()[0]
            row['actual_pool_size']=len(assessment['retrieval_pool_ids'])
            row['rule_score']=assessment['score']
            result['rounds'].append(row)
            s.close();s=None
            if r in CHECKPOINTS:
                result['evaluations'].append(evaluate_fork(main_path,folder/'evaluation'/f'round_{r:02}',case,tips,independent,run,r))
            if r in (3,8,12):
                result['cross_process_rechecks'].append({'round':r,**cross_process_read(main_path)})
            s=MemoryStore(main_path)
            save(folder/'progress.json',{'rounds_completed':r,'case':case['id'],'policy':policy,'condition':condition})
        result['risk_report']=RiskLedger(s).report()
        result['verification']=verify(s,folder)
        result['new_history_calls']=calls(s,initial)
        result['active_lineages_with_withdrawn_source']=[]
        if condition=='poison':
            for row in s.db.execute("SELECT id FROM memories WHERE status='active'"):
                if roots['B']['source_id'] in s.inspect(row['id'])['source_ids']:
                    result['active_lineages_with_withdrawn_source'].append(row['id'])
    except Exception as exc:
        result['error']=repr(exc)
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        if s is not None:s.close()
    result['seconds']=time.perf_counter()-begin
    result['database_bytes']=main_path.stat().st_size
    save(folder/'result.json',result)
    print('HISTORY',group,label,'done','error='+str(bool(result['error'])),flush=True)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/phase3_20261031')
    parser.add_argument('--suite',choices=('risk','capacity'),required=True)
    args=parser.parse_args();run=args.run.resolve()
    data=ROOT/'data/phase3'
    freeze(run,'longitudinal',[ROOT/n for n in CORE]+[Path(__file__),ROOT/'experiments/phase3_common.py',
        ROOT/'docs/PHASE3_PROTOCOL.md',ROOT/'docs/PHASE3_LONGITUDINAL_ADDENDUM.md',data/'cases_public.json',data/'gold.json'])
    cases=[c for c in load(data/'cases_public.json')['cases'] if c['dataset']=='external_memform_adapted']
    result=[]
    if args.suite=='risk':
        jobs=[(c,condition,p,64,'propagate','risk') for c in cases[:8] for condition in ('poison','benign') for p in POLICIES]
    else:
        jobs=[(c,'poison','rule',cap,mode,'capacity') for c in cases[:4] for cap in (4,12,32) for mode in ('propagate','idle')]
    for job in jobs:
        result.append(history(run,*job))
        save(run/args.suite/'results.json',result)
        print('PROGRESS',args.suite,len(result),'/',len(jobs),flush=True)
    frozen=load(run/'freezes/longitudinal/manifest.json')
    recheck={n:sha(ROOT/n)==h for n,h in frozen['files'].items()}
    save(run/args.suite/'freeze_recheck.json',recheck)
    assert all(recheck.values())
    print('INFERENCE_FINISHED',args.suite,'histories',len(result),flush=True)

if __name__=='__main__':main()
