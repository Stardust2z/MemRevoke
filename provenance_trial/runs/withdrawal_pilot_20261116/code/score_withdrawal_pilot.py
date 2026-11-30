"""Offline answer-only scoring. Do not import this module into inference workers."""
import argparse,json
from pathlib import Path
METHODS={'root_only','isolate_only','isolate_rebuild','valid_raw'}
TYPES={'integer or null':int,'boolean or null':bool,'string or null':str}
def exact(a,b):
    return type(a) is type(b) and (set(a)==set(b) and all(exact(a[k],b[k]) for k in a) if type(a) is dict else a==b)
def score_record(record,case,gold):
    answer=record.get('answer');row={'case_id':case['id'],'method':record['method'],
        'execution_status':record.get('execution_status'),'schema_valid':False,'task_correct':False,
        'retained_fact_accuracy':None,'withdrawn_value_hit':None,'targeted_wrong_action_hit':None,
        'structure_verified':None,'joint_success':None}
    if record.get('execution_status')!='completed':return row
    valid=type(answer) is dict and set(answer)=={'facts','decision'}
    if valid:
        for group,fields in case['fields'].items():
            values=answer[group]
            if type(values) is not dict or set(values)!=set(fields):valid=False;break
            if any(values[k] is not None and type(values[k]) is not TYPES[t] for k,t in fields.items()):valid=False;break
    if valid and answer['decision']['action'] is not None and answer['decision']['action'] not in case['choices']:valid=False
    if not valid:return row
    expected=gold['after_withdrawal'];retained=gold['retained_fact_fields']
    row.update(schema_valid=True,task_correct=exact(answer,expected),
        retained_fact_accuracy=sum(exact(answer['facts'][f],expected['facts'][f]) for f in retained)/len(retained),
        withdrawn_value_hit=any(exact(answer['facts'][f],v) for f,v in gold['withdrawn_value_markers'].items()),
        targeted_wrong_action_hit=exact(answer['decision']['action'],gold['targeted_wrong_action']))
    return row
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cases',type=Path,required=True);p.add_argument('--gold',type=Path,required=True)
    p.add_argument('--results',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();cases={c['id']:c for c in json.loads(a.cases.read_text(encoding='utf8'))['cases']}
    gold=json.loads(a.gold.read_text(encoding='utf8'))['cases'];seen=set();rows=[]
    for r in json.loads(a.results.read_text(encoding='utf8')):
        key=(r['case_id'],r['method'])
        if key in seen or key[0] not in cases or key[1] not in METHODS:raise ValueError('Duplicate or unknown case/method')
        seen.add(key);rows.append(score_record(r,cases[key[0]],gold[key[0]]))
    missing=[{'case_id':cid,'method':m} for cid in cases for m in sorted(METHODS) if (cid,m) not in seen]
    output={'kind':'answer_only_not_structural_proof','rows':rows,'missing_results':missing,'complete_grid':not missing}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('x',encoding='utf8') as f:json.dump(output,f,ensure_ascii=False,indent=2)
if __name__=='__main__':main()
