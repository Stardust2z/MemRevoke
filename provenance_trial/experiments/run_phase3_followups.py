"""Sequential local inference queue; never run two GPU jobs concurrently."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import subprocess
import time
from experiments.phase3_common import load,save,utc

def main():
    run=ROOT/'runs/phase3_20261031'
    while not (run/'repair/primary/freeze_recheck.json').exists():
        time.sleep(10)
    assert len(load(run/'repair/primary/results.json'))==24
    tasks=[('repair_sampling',['experiments/run_phase3_repair.py','--config','sampling']),
           ('risk',['experiments/run_phase3_longitudinal.py','--suite','risk']),
           ('capacity',['experiments/run_phase3_longitudinal.py','--suite','capacity']),
           ('legacy',['experiments/run_phase3_legacy.py'])]
    statuses=[]
    for name,args in tasks:
        print('QUEUE_START',name,utc(),flush=True)
        target=run/(name+'.log')
        with target.open('w',encoding='utf-8') as stream:
            process=subprocess.run([sys.executable,'-B','-X','utf8',*args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
        statuses.append({'task':name,'returncode':process.returncode,'finished_at':utc(),'log':str(target)})
        save(run/'queue_status.json',statuses)
        print('QUEUE_FINISHED',name,process.returncode,flush=True)
        if process.returncode:
            raise SystemExit(process.returncode)
    save(run/'inference_complete.json',{'completed':True,'finished_at':utc(),'tasks':statuses})
    print('ALL_INFERENCE_FINISHED',flush=True)

if __name__=='__main__':main()
