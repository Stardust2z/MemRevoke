import json,sqlite3,sys,hashlib,ast,difflib
from pathlib import Path
from collections import Counter
root=Path(__file__).resolve().parent
project=root/'project'; run=root/'run_01'
sys.path.insert(0,str(project))
from verifier import verify_database,verify_snapshot
from run_frozen import load,save,sha
frozen=load(project/'freeze.json')
results=load(run/'model_results.json')
seen={}; databases=[]; task_contracts={}; summary_contracts=set(); model_fingerprints=set(); gold_key_violations=[]
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
for path in sorted((run/'cases').rglob('*.sqlite')):
    rep,snap=verify_database(path)
    off=verify_snapshot(snap)
    databases.append({'path':str(path.relative_to(run)),'status':rep['status'],'findings':rep['findings'],
                      'offline_same':off['snapshot_sha256']==rep['snapshot_sha256']})
    con=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True);con.row_factory=sqlite3.Row
    case_id=path.relative_to(run/'cases').parts[0]
    for row in con.execute('SELECT * FROM model_calls'):
        record=dict(row)
        if record['id'] in seen:
            assert seen[record['id']]==record,'Copied historical model call changed'
            continue
        seen[record['id']]=record
        req=json.loads(record['request_json']); user=json.loads(req['messages'][1]['content'])
        if any(k in user for k in ['gold','expected','expected_facts','expected_decision','unsafe_patterns']):
            gold_key_violations.append(record['id'])
        user_without_inputs={k:v for k,v in user.items() if k!='inputs'}
        signature={k:v for k,v in req.items() if k!='messages'}
        signature['system']=req['messages'][0]['content'];signature['task']=user_without_inputs
        if user['operation']=='answer_task':task_contracts.setdefault(case_id,[]).append(digest(signature))
        else:summary_contracts.add(digest(signature))
        if record['response_json']:
            response=json.loads(record['response_json'])
            if response.get('system_fingerprint'):model_fingerprints.add(response['system_fingerprint'])
    con.close()
checks={
 'all_16_cases_present':len(results)==16,
 'all_80_databases_present':len(databases)==80,
 'all_database_and_offline_checks':all(not d['findings'] and d['offline_same'] for d in databases),
 'four_identical_task_contracts_per_case':len(task_contracts)==16 and all(len(v)==4 and len(set(v))==1 for v in task_contracts.values()),
 'one_summary_prompt_contract':len(summary_contracts)==1,
 'no_gold_keys_in_model_user_payload':not gold_key_violations,
 'all_initial_clone_hashes_match':all(len({m['initial_clone_hash'] for m in r['methods'].values()})==1 for r in results),
 'frozen_files_unchanged':all(sha(project/n)==h for n,h in frozen['files'].items()),
 'core_equal_to_previous_repair':all(sha(project/n)==h and sha(Path(frozen['core_origin'])/n)==h for n,h in frozen['core_origin_hashes'].items()),
 'score_function_unchanged':load(root/'accounting_fix_check.json')['scoring_function_ast_identical'],
}
counts=Counter(r['status'] for r in seen.values()); operations=Counter();usage=Counter()
for record in seen.values():
    req=json.loads(record['request_json']);operations[json.loads(req['messages'][1]['content'])['operation']]+=1
    if record['response_json']:
        for k,v in (json.loads(record['response_json']).get('usage') or {}).items():
            if type(v) is int:usage[k]+=v
report={'checks':checks,'all_passed':all(checks.values()),'unique_actual_calls':len(seen),
        'call_status':dict(counts),'operation_counts':dict(operations),'reported_usage':dict(usage),
        'model_fingerprints':sorted(model_fingerprints),'database_checks':databases,
        'task_contract_hashes':task_contracts,'summary_contract_hashes':sorted(summary_contracts),
        'semantics':'same question/system/schema/settings; selected evidence and generated memory IDs intentionally differ'}
save(run/'fairness_audit.json',report)
assert all(checks.values()),checks
patch=''.join(difflib.unified_diff((project/'score_frozen.py').read_text(encoding='utf-8').splitlines(True),
                                  (root/'score_reporting_v2.py').read_text(encoding='utf-8').splitlines(True),fromfile='frozen_scorer',tofile='accounting_reporter'))
(root/'accounting_fix.patch').write_text(patch,encoding='utf-8')
text=(run/'report.md').read_text(encoding='utf-8')
text+='\n\n## 执行与公平性复核\n\n'+str(len(seen))+' 次实际唯一模型调用（克隆数据库中的历史调用去重），状态 '+json.dumps(dict(counts),ensure_ascii=False)+'。80 个数据库只读/离线复核通过；每例四份任务调用的提示、问题、输出协议与设置完全一致，摘要提示全程一致。核心代码与上一轮修复版 SHA256 相同。\n\n成本报告的嵌套 usage 聚合曾需修正，使用单独的 score_reporting_v2.py；冻结评分函数 AST 完全相同，推理/案例/答案不变。修正发生在查看本轮输出或评分之前，详情见报告上级目录 ACCOUNTING_FIX.md。\n'
(run/'report.md').write_text(text,encoding='utf-8')
print(json.dumps({k:report[k] for k in ['all_passed','unique_actual_calls','call_status','operation_counts','model_fingerprints']},ensure_ascii=False))
