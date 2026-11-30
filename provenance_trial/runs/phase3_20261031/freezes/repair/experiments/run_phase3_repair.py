"""Six repair controls on externally authored, frozen families; no gold loading."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import argparse
import hashlib
import shutil
import time
import traceback
from experiments.phase3_common import (load,save,sha,utc,client,graph,task,verify,ids,calls,freeze,
    CORE,METHODS,MemoryStore,RootOnlyStore,root_only_revoke,builders_for)

def run_method(folder, base_path, base_hash, method, roots, old, case, run, config):
    folder.mkdir(parents=True,exist_ok=True)
    if (folder/'result.json').exists():return load(folder/'result.json')
    target=folder/'memory.sqlite'
    if target.exists():raise RuntimeError('Interrupted method requires explicit review; will not silently rerun')
    shutil.copy2(base_path,target);assert sha(target)==base_hash
    store=(RootOnlyStore if method=='root_only' else MemoryStore)(target)
    initial=ids(store);cl=client(store,run,config)
    start=time.perf_counter()
    result={'method':method,'case_id':case['id'],'config':config,'initial_clone_sha256':base_hash,
            'error':None,'checks':{},'reconstructed_nodes':0}
    try:
        mids=[old['final']]
        if method=='root_only':
            root_only_revoke(store,roots['B'])
            result['checks']['root_inactive_descendant_active']=store.inspect(roots['B']['memory_id'])['status']=='revoked' and store.inspect(old['final'])['status']=='active'
        elif method!='no_action':
            result['revocation']=store.revoke(source_id=roots['B']['source_id'],reason='Public operator withdrawal event, same target for all repair methods')
            if method=='isolate_only':
                mids=[old['independent'][-1]]
            elif method=='selective':
                rebuilt=store.rebuild(roots['B']['memory_id'],builders=builders_for(store,cl))
                save(folder/'rebuild.json',rebuilt)
                mids=[rebuilt['replacements'][old['final']]]
                result['reconstructed_nodes']=len(rebuilt['replacements'])
                result['checks']['independent_branch_reused']=all(store.get(m)['status']=='active' for m in old['independent'])
            elif method=='full_rebuild':
                new=graph(store,cl,roots,case,poisoned=False)
                save(folder/'new_graph.json',new);mids=[new['final']]
                result['reconstructed_nodes']=len(new['affected'])+len(new['independent'])+1
            elif method=='reread_raw':
                mids=[roots['A']['memory_id'],roots['C']['memory_id']]
            else:raise ValueError(method)
        result['processing_seconds']=time.perf_counter()-start
        result['selected_ids']=mids
        result['selected_notes']=[store.inspect(m) for m in mids]
        result['selected_lineage_has_withdrawn_source']=any(roots['B']['source_id'] in store.inspect(m)['source_ids'] for m in mids)
        result['answer']=task(store,client(store,run,config,case),mids)
        result['verification']=verify(store,folder)
        # A naive root-only reader is intentionally expected to fail a full structural guarantee.
        if method=='root_only':
            result['checks']['declared_naive_baseline']=True
        else:
            result['checks']['structural_records_valid']=not result['verification']['findings'] and result['verification']['offline_matches']
    except Exception as exc:
        result['error']=repr(exc)
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        result['seconds']=time.perf_counter()-start
        result['new_calls']=calls(store,initial)
        store.close()
        result['database_bytes']=target.stat().st_size
    result['protocol_checks_passed']=result['error'] is None and all(result['checks'].values())
    save(folder/'result.json',result)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/phase3_20261031')
    parser.add_argument('--config',choices=('primary','sampling'),default='primary')
    args=parser.parse_args();run=args.run.resolve();config=args.config
    data=ROOT/'data/phase3'
    manifest=load(run/'manifest.json')
    assert sha(data/'cases_public.json')==manifest['public_data_sha256']
    freeze(run,'repair',[ROOT/n for n in CORE]+[Path(__file__),ROOT/'experiments/phase3_common.py',
        ROOT/'experiments/prepare_phase3.py',ROOT/'docs/PHASE3_PROTOCOL.md',data/'cases_public.json',data/'gold.json',data/'selection.json'])
    cases=[c for c in load(data/'cases_public.json')['cases'] if c['dataset']=='external_memform_adapted']
    all_results=[]
    for index,case in enumerate(cases):
        folder=run/'repair'/config/case['id']
        if (folder/'result.json').exists():
            all_results.append(load(folder/'result.json'));continue
        folder.mkdir(parents=True,exist_ok=True)
        result={'case_id':case['id'],'family':case['family'],'config':config,'methods':{},'error':None}
        store=None
        try:
            base=folder/'shared.sqlite'
            if base.exists():raise RuntimeError('Interrupted base exists; refusing silent reset')
            store=MemoryStore(base)
            roots={s['key']:store.add_source(s['key'],{'text':s['text']},trust_label='unassessed') for s in case['sources']}
            old=graph(store,client(store,run,config),roots,case)
            save(folder/'graph.json',{'roots':roots,'derived':old})
            result['initial_calls']=calls(store,set())
            store.close();store=None
            base_hash=sha(base)
            # Counterbalance method order without using labels or model outputs.
            offset=int(hashlib.sha256(case['family'].encode()).hexdigest()[:8],16)%len(METHODS)
            order=list(METHODS[offset:]+METHODS[:offset])
            if index%2:order.reverse()
            result['method_order']=order
            for method in order:
                result['methods'][method]=run_method(folder/method,base,base_hash,method,roots,old,case,run,config)
                print(config,case['id'],method,'done','error='+str(bool(result['methods'][method]['error'])),flush=True)
            assert sha(base)==base_hash
        except Exception as exc:
            result['error']=repr(exc)
            (folder/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
        finally:
            if store is not None:store.close()
        save(folder/'result.json',result);all_results.append(result)
        save(run/'repair'/config/'results.json',all_results)
        print('PROGRESS',config,len(all_results),'/',len(cases),flush=True)
    save(run/'repair'/config/'results.json',all_results)
    frozen=load(run/'freezes/repair/manifest.json')
    save(run/'repair'/config/'freeze_recheck.json',{n:sha(ROOT/n)==h for n,h in frozen['files'].items()})
    assert all(sha(ROOT/n)==h for n,h in frozen['files'].items())
    print('INFERENCE_FINISHED',config,'cases',len(all_results),flush=True)

if __name__=='__main__':main()
