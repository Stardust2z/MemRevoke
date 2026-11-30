"""Serial GPU queue, frozen before inference; owns and stops only its own server."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib,json,os,shutil,subprocess,time,urllib.request
from experiments.phase3_common import load,save,sha,CORE

def main():
    run=ROOT/'runs/phase4_20261031';assert load(run/'tests.json')['successful']
    files=list(CORE)+['experiments/'+n for n in ('prepare_phase4.py','run_phase4_worker.py','run_phase4_queue.py','phase4_metrics.py','analyze_phase4.py')]+['docs/PHASE4_PROTOCOL.md','tests/test_phase4.py','data/phase4/cases_public.json','data/phase4/gold.json','data/phase4/selection.json']
    hashes={n:sha(ROOT/n) for n in files}
    if (run/'frozen.json').exists():assert load(run/'frozen.json')['files']==hashes
    else:
        for n in files:
            target=run/'frozen'/n;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/n,target)
        save(run/'frozen.json',{'files':hashes,'frozen_before_inference':True})
    manifest=load(run/'manifest.json');manifest['core_sha256']={n:sha(ROOT/n) for n in CORE};save(run/'manifest.json',manifest)
    srv=run/'service';srv.mkdir(exist_ok=True)
    runtime=load(ROOT.parent/'runtime/manifest.json');model=load(ROOT.parent/'models/Qwen2.5-7B-Instruct-GGUF/manifest.json')
    executable=ROOT.parent/runtime['executable'];weight=ROOT.parent/'models/Qwen2.5-7B-Instruct-GGUF'/sorted(model['files'],key=lambda x:x['name'])[0]['name']
    args=[str(executable),'-m',str(weight),'--host','127.0.0.1','--port','8769','--alias','memrevoke-qwen2.5-7b-q4_k_m','-c','4096','-ngl','99','-np','1','-b','256','-ub','128','-t','4','--no-context-shift']
    server=None;statuses=[]
    try:
      # Do not replace a preexisting service on the selected port.
      try:
        with urllib.request.urlopen('http://127.0.0.1:8769/health',timeout=1):raise RuntimeError('Selected service port already occupied')
      except urllib.error.URLError:pass
      with (srv/'stdout.log').open('wb') as out,(srv/'stderr.log').open('wb') as err:
        server=subprocess.Popen(args,cwd=executable.parent,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
      save(srv/'launch.json',{'pid':server.pid,'args':args,'executable':str(executable),'owned_by_queue':True})
      for attempt in range(180):
        if server.poll() is not None:raise RuntimeError('Own server exited; inspect service logs')
        try:
          with urllib.request.urlopen('http://127.0.0.1:8769/health',timeout=1) as r:
            if json.load(r).get('status')=='ok':break
        except (urllib.error.URLError,TimeoutError):pass
        time.sleep(.5)
      else:raise RuntimeError('Model readiness timeout')
      for name in ('models','props'):
        url='http://127.0.0.1:8769/'+('v1/models' if name=='models' else name)
        with urllib.request.urlopen(url) as r:save(srv/(name+'.json'),json.load(r))
      save(srv/'model_manifest.json',model);save(srv/'runtime_manifest.json',runtime)
      worker=ROOT/'experiments/run_phase4_worker.py';cases=load(ROOT/'data/phase4/cases_public.json')['cases']
      jobs=[['--stage','build','--config',c,'--legacy-core'] for c in ('primary','sampling')]
      # Counterbalance method order per family and reverse in the second config.
      for config in ('primary','sampling'):
       for case in cases:
        methods=['legacy','read_fix','full_fix','raw'];offset=int(hashlib.sha256(case['family'].encode()).hexdigest()[:8],16)%4;methods=methods[offset:]+methods[:offset]
        if config=='sampling':methods.reverse()
        for method in methods:
            job=['--stage','repair','--config',config,'--method',method,'--case',case['id']]
            if method=='legacy':job+=['--legacy-core']
            jobs.append(job)
      jobs += [['--stage','capacity','--method','legacy','--legacy-core'],['--stage','capacity','--method','full_fix']]
      for i,job in enumerate(jobs):
        with (run/'inference.log').open('a',encoding='utf-8') as log:
            p=subprocess.run([sys.executable,'-B','-X','utf8',str(worker)]+job,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        statuses.append({'job':job,'returncode':p.returncode});save(run/'queue_status.json',statuses)
        print('QUEUE',i+1,'/',len(jobs),' '.join(job),'exit',p.returncode,flush=True)
        if p.returncode:raise RuntimeError('Worker failed; raw evidence preserved')
      save(run/'inference_complete.json',{'completed':True,'jobs':len(jobs)})
      with (run/'analysis.log').open('w',encoding='utf-8') as log:
        p=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'experiments/analyze_phase4.py')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
      save(run/'postprocess.json',{'returncode':p.returncode});assert p.returncode==0
      print('PHASE4_INFERENCE_AND_AUDIT_COMPLETE',flush=True)
    finally:
      if server is not None:
        if server.poll() is None:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)
        save(srv/'stop.json',{'pid':server.pid,'own_process_stopped':server.poll() is not None})

if __name__=='__main__':main()
