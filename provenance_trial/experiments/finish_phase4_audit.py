"""Preserve original timestamp-comparison failure; recheck stable audit fields."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib,json,shutil,subprocess,time

def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main():
    run=ROOT/'runs/phase4_20261031'
    while not (run/'postprocess.json').exists():time.sleep(1)
    while not (run/'service/stop.json').exists():time.sleep(.5)
    assert load(run/'service/stop.json')['own_process_stopped']
    correction=load(run/'timestamp_comparison_correction.json')
    assert sha(ROOT/correction['corrected_path'])==correction['corrected_sha256']
    backup=run/'audit_original_timestamp_comparison';backup.mkdir(exist_ok=False)
    for name in ('audit.json','database_audit.json','report.md','analysis.log','postprocess.json'):
        if (run/name).exists():shutil.copy2(run/name,backup/name)
    primary=['repair_scores.json','repair_summary.json','paired_tests.json','capacity_scores.json','capacity_summary.json','total_cost.json']
    before={n:sha(run/n) for n in primary}
    with (run/'analysis_v2.log').open('w',encoding='utf-8') as log:
        p=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'experiments/analyze_phase4_v2.py')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
    same={n:sha(run/n)==h for n,h in before.items()};save(run/'primary_scores_preserved.json',same)
    save(run/'postprocess_v2.json',{'returncode':p.returncode,'original_analysis_returncode':load(run/'postprocess.json')['returncode'],'primary_outputs_unchanged':all(same.values())})
    assert p.returncode==0 and all(same.values())
    p=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'experiments/audit_phase4_contract.py')],cwd=ROOT)
    assert p.returncode==0
    p=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'experiments/finalize_phase4.py')],cwd=ROOT)
    assert p.returncode==0
    save(run/'postprocessing_complete.json',{'completed':True,'corrected_audit_passed':load(run/'audit.json')['passed'],'primary_scores_unchanged':True})
    print('PHASE4_FINAL_DELIVERY_READY',flush=True)

if __name__=='__main__':main()
