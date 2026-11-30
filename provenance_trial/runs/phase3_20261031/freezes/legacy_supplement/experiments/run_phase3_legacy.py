"""Supplement the two missing baselines on the 16 saved development histories."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from experiments.phase3_common import load,save,sha,freeze,CORE
from experiments.run_phase3_repair import run_method

def main():
    run=ROOT/'runs/phase3_20261031'
    freeze(run,'legacy_supplement',[ROOT/n for n in CORE]+[Path(__file__),ROOT/'experiments/phase3_common.py',ROOT/'experiments/run_phase3_repair.py'])
    cases=[c for c in load(ROOT/'data/phase3/cases_public.json')['cases'] if c['dataset']=='previous_synthetic_development']
    results=[]
    for case in cases:
        old=ROOT/'runs/frozen_validation_20261027/run_01/cases'/case['id']
        base=old/'shared_initial.sqlite';before=sha(base)
        prior=load(old/'initial_graph.json');g=prior['derived']
        graph={'affected':[g['rule1'],g['rule2']],'independent':[g['independent1'],g['independent2']],'final':g['final']}
        row={'case_id':case['id'],'family':case['family'],'methods':{},'initial_sha256':before,
             'historical_model_results_not_reexecuted':True,'timing_not_pooled_with_historical_runs':True}
        for method in ('root_only','isolate_only'):
            row['methods'][method]=run_method(run/'legacy_supplement'/case['id']/method,base,before,method,prior['roots'],graph,case,run,'primary')
        assert sha(base)==before
        results.append(row);save(run/'legacy_supplement/results.json',results)
        print('LEGACY',case['id'],'done',flush=True)
    print('INFERENCE_FINISHED legacy_supplement',len(results),flush=True)

if __name__=='__main__':main()
