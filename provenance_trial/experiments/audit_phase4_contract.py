"""Read-only actual request/template audit; imports no gold or scoring module."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib,json,sqlite3
from llm_bridge import TaskClient

def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    run=ROOT/'runs/phase4_20261031';manifest=load(run/'manifest.json');cases=load(ROOT/'data/phase4/cases_public.json')['cases']
    byquestion={c['question']:c for c in cases};assert len(byquestion)==len(cases)
    seen={};checks=[];unchanged=[]
    for path in run.rglob('*.sqlite'):
        before=sha(path);db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        for row in db.execute('SELECT * FROM model_calls'):
            request=json.loads(row['request_json']);user=json.loads(request['messages'][1]['content'])
            if user['operation']!='answer_task' or row['id'] in seen:continue
            seen[row['id']]=row['request_hash'];case=byquestion.get(user.get('task'))
            if not case:
                checks.append({'call_id':row['id'],'passed':False,'reason':'Unknown public question'});continue
            config='sampling' if 'sampling' in path.parts else 'primary'
            client=TaskClient(case['question'],case['fields'],choices=case['choices'],endpoint=manifest['endpoint'],max_tokens=640)
            expected=client.request(user['inputs']);expected.update(manifest['configs'][config])
            checks.append({'call_id':row['id'],'case_id':case['id'],'config':config,
                           'passed':request==expected and row['endpoint']==manifest['endpoint'],
                           'different_fields':[k for k in set(request)|set(expected) if request.get(k)!=expected.get(k)]})
        db.close();unchanged.append(sha(path)==before)
    result={'passed':bool(checks) and all(c['passed'] for c in checks) and all(unchanged),
            'unique_task_requests':len(checks),'all_database_bytes_unchanged':all(unchanged),
            'comparison':'Every actual task request equals the same public-choice template plus fixed configuration; no gold loaded',
            'checks':checks}
    (run/'request_contract_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='checks'}));assert result['passed']

if __name__=='__main__':main()
