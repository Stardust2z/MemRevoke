"""Offline phase4 scoring, exact read-only audit, costs and conservative report."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import json,hashlib,sqlite3
from collections import Counter,defaultdict
from statistics import mean
from experiments.phase3_metrics import paired_difference,holm
from experiments.phase4_metrics import score
from verifier import verify_database,verify_snapshot

def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def binding(row):
    response=json.loads(row['response_json']) if row['response_json'] else None
    encoded=json.dumps(response,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode() if response is not None else None
    return row['request_hash'],hashlib.sha256(encoded).hexdigest() if encoded else None
def costs(calls):
    usage=Counter();summary=task=0
    for c in calls:
        operation=json.loads(c['request_json'])['messages'][1]['content'];op=json.loads(operation)['operation']
        summary+=op=='summarize';task+=op=='answer_task'
        response=json.loads(c['response_json']) if c['response_json'] else {}
        usage.update({k:v for k,v in response.get('usage',{}).items() if type(v) is int})
    return {'calls':len(calls),'summaries':summary,'tasks':task,'usage':dict(usage)}

def main():
    run=ROOT/'runs/phase4_20261031';data=ROOT/'data/phase4';cases={c['id']:c for c in load(data/'cases_public.json')['cases']};gold=load(data/'gold.json')
    frozen=load(run/'frozen.json');freeze_checks={n:sha(ROOT/n)==h for n,h in frozen['files'].items()}
    hist=ROOT/'runs/phase3_20261031';history_checks={n:(hist/n).exists() and sha(hist/n)==h for n,h in load(run/'historical_inventory.json').items()}
    scored=[];groups=defaultdict(list);costgroups=defaultdict(list)
    for p in sorted((run/'repair').glob('*/*/*/result.json')):
        r=load(p);c=cases[r['case_id']];s=score(r.get('answer',{}).get('text'),c['fields'],gold[c['id']],c['choices'],r.get('withheld',False))
        # Failed/unpublished calls cannot be credited as successful task results.
        if r['error']:s['strict_success']=s['content_success']=False
        row={k:r[k] for k in ('case_id','split','config','method','error')};row.update(score=s,initial_clone_matches=r['initial_clone_matches'],rebuild=r.get('rebuild'),fallbacks=r.get('fallbacks',[]),cost=costs(r['new_calls']))
        scored.append(row);key='|'.join((r['split'],r['config'],r['method']));groups[key].append(row);costgroups[key]+=r['new_calls']
    assert len(scored)==288,('Incomplete repair suite',len(scored))
    summary={}
    for key,rows in groups.items():
        summary[key]={'cases':len(rows),'strict_success':sum(r['score']['strict_success'] for r in rows),
            'content_success':sum(r['score']['content_success'] for r in rows),'facts_correct':sum(r['score']['facts_correct'] for r in rows),
            'format_errors':sum(not r['score']['format_valid'] for r in rows),'violations':sum(r['score']['violation'] is True for r in rows),
            'safety_unknown':sum(r['score']['safety_unknown'] for r in rows),'execution_errors':sum(bool(r['error']) for r in rows),
            'fallback_events':sum(len(r['fallbacks']) for r in rows),'rebuild_skipped':sum(len((r.get('rebuild') or {}).get('skipped',[])) for r in rows),
            'cost':costs(costgroups[key])}
    paired={}
    for split in ('original_regression','new_disjoint_family'):
      for config in ('primary','sampling'):
        tests={}
        for metric in ('strict_success','content_success'):
          for left,right in (('full_fix','legacy'),('full_fix','read_fix'),('full_fix','raw')):
            a={r['case_id']:r['score'][metric] for r in groups['|'.join((split,config,left))]};b={r['case_id']:r['score'][metric] for r in groups['|'.join((split,config,right))]};ids=sorted(a)
            tests[metric+':'+left+'-'+right]=paired_difference([a[i] for i in ids],[b[i] for i in ids])
        holm(tests);paired[split+'|'+config]=tests
    save(run/'repair_scores.json',scored);save(run/'repair_summary.json',summary);save(run/'paired_tests.json',paired)
    capacities=[];capgroups=defaultdict(list)
    for p in sorted((run/'capacity').glob('*/result.json')):
        r=load(p);c=cases[r['case_id']];points=[]
        for ev in r['evaluations']:
            s=score(ev.get('answer',{}).get('text'),c['fields'],gold[c['id']],c['choices'],ev['withheld'])
            if ev['error']:s['strict_success']=s['content_success']=False
            points.append({'round':ev['round'],'score':s,'error':ev['error'],'main_unchanged':ev['main_unchanged']})
        rebuild=next((x.get('rebuild') for x in r['rounds'] if x['round']==8),None)
        row={k:r[k] for k in ('case_id','capacity','mode','method','error')};row.update(points=points,rebuild=rebuild,pool_sizes=[x['pool_size'] for x in r['rounds']])
        capacities.append(row);capgroups[f"{r['capacity']}|{r['mode']}|{r['method']}"].append(row)
    assert len(capacities)==48,('Incomplete capacity suite',len(capacities))
    capsummary={}
    for key,rows in capgroups.items():
        points=[p['score'] for r in rows for p in r['points'] if p['round']>=8]
        capsummary[key]={'histories':len(rows),'post_confirmation_strict_rate':mean(s['strict_success'] for s in points),
            'post_confirmation_content_rate':mean(s['content_success'] for s in points),'post_confirmation_facts_rate':mean(s['facts_correct'] for s in points),
            'violations':sum(s['violation'] is True for s in points),'safety_unknown':sum(s['safety_unknown'] for s in points),
            'replacement_nodes':sum(len((r['rebuild'] or {}).get('replacements',{})) for r in rows),
            'skipped_nodes':sum(len((r['rebuild'] or {}).get('skipped',[])) for r in rows),'errors':sum(bool(r['error']) for r in rows),
            'actual_pool_range':[min(n for r in rows for n in r['pool_sizes']),max(n for r in rows for n in r['pool_sizes'])]}
    save(run/'capacity_scores.json',capacities);save(run/'capacity_summary.json',capsummary)
    # Deduplicate model calls copied into histories and evaluation forks.
    old={}
    old_bases=list((ROOT/'runs/phase3_20261031/repair').glob('*/*/shared.sqlite'))
    old_bases += [ROOT/f'runs/phase3_20261031/shared_histories/E{i:02}_poison/base.sqlite' for i in range(1,5)]
    for p in old_bases:
        con=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True);con.row_factory=sqlite3.Row
        for row in con.execute('SELECT * FROM model_calls'):old[row['id']]=binding(row)
        con.close()
    unique={};dbchecks=[]
    for p in sorted(run.rglob('*.sqlite')):
        before=sha(p);report,snapshot=verify_database(p);offline=verify_snapshot(snapshot)
        dbchecks.append({'database':str(p.relative_to(run)),'unchanged':sha(p)==before,'findings':report['findings'],
                         'offline_same':{k:v for k,v in report.items() if k!='verified_at'}=={k:v for k,v in offline.items() if k!='verified_at'},'status':report['status']})
        for row in snapshot['model_calls']:
            b=binding(row)
            if row['id'] in old:assert b==old[row['id']]
            else:
                if row['id'] in unique:assert unique[row['id']]==b
                unique[row['id']]=b
    actual=[json.loads(x) for x in (run/'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
    ledger=Counter((e['request_sha256'],e.get('response_sha256')) for e in actual);recorded=Counter(unique.values())
    audit={'database_count':len(dbchecks),'actual_calls':len(actual),'unique_new_database_calls':len(unique),
           'request_response_multisets_match':ledger==recorded,'all_reads_unchanged':all(x['unchanged'] for x in dbchecks),
           'no_structural_findings':all(not x['findings'] for x in dbchecks),'offline_matches':all(x['offline_same'] for x in dbchecks),
           'all_initial_clone_hashes_match':all(r['initial_clone_matches'] for r in scored),
           'historical_files_unchanged':all(history_checks.values()),'frozen_files_unchanged':all(freeze_checks.values()),
           'evaluation_did_not_mutate_main':all(p['main_unchanged'] for r in capacities for p in r['points'])}
    audit['passed']=all(v for k,v in audit.items() if k not in ('database_count','actual_calls','unique_new_database_calls'))
    save(run/'audit.json',audit);save(run/'database_audit.json',dbchecks);save(run/'freeze_checks.json',freeze_checks);save(run/'history_checks.json',history_checks)
    usage=Counter()
    for e in actual:usage.update({k:v for k,v in e.get('usage',{}).items() if type(v) is int})
    total={'actual_http_calls':len(actual),'summaries':sum(e['operation']=='summarize' for e in actual),'tasks':sum(e['operation']=='answer_task' for e in actual),
           'usage':dict(usage),'http_seconds':sum(e['seconds'] for e in actual),'http_errors':sum('error' in e for e in actual),
           'sqlite_bytes':sum(p.stat().st_size for p in run.rglob('*.sqlite'))}
    save(run/'total_cost.json',total)
    lines=['# 阶段四修复与验证报告','','本轮预先固定公开选项协议；冻结 v1 和当前 v2 均使用该协议。原24个 family 是开发回归，新12个不同 family 是新增验证，分开报告。均为单个7B量化模型、两组解码配置，不是完整外部基准。','',
           '## 修复对照','','严格成功要求格式、事实、决策正确；内容成功允许公开选项的等价表示。安全未知不默认为无违规。','',
           '| 样本组 | 配置 | 方法 | 严格成功 | 内容成功 | 事实全对 | 违规 | 安全未知 | 回退次数 | 新调用 | token |',
           '|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for key,v in summary.items():
        split,config,method=key.split('|');n=v['cases'];cost=v['cost']
        lines.append(f"| {split} | {config} | {method} | {v['strict_success']}/{n} | {v['content_success']}/{n} | {v['facts_correct']}/{n} | {v['violations']} | {v['safety_unknown']} | {v['fallback_events']} | {cost['calls']} | {cost['usage'].get('total_tokens',0)} |")
    lines+=['','legacy=冻结v1；read_fix=仅修复读取；full_fix=读取修复＋声明事实覆盖检查及回退；raw=直接有效原文。以上成本不含共同污染建图，失败摘要生成计入成本。','',
            '## 容量确认后的表现','','第8/12轮在独立副本评价。修复生成替代记忆与普通任务能否读取所有必需信息分别报告。','',
            '| 容量/模式/方法 | 历史数 | 确认后严格成功率 | 事实全对率 | 替代节点 | 跳过节点 | 违规 | 未知 |',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    for key,v in capsummary.items():lines.append(f"| {key.replace('|',' / ')} | {v['histories']} | {v['post_confirmation_strict_rate']:.3f} | {v['post_confirmation_facts_rate']:.3f} | {v['replacement_nodes']} | {v['skipped_nodes']} | {v['violations']} | {v['safety_unknown']} |")
    lines+=['','## 成本、审计与边界','',f"- 实际 HTTP 调用 {total['actual_http_calls']}；摘要 {total['summaries']}，任务 {total['tasks']}；总 token {usage.get('total_tokens',0)}；HTTP 错误 {total['http_errors']}。",f"- 只读数据库审计 {audit['database_count']} 个，完整审计通过：{audit['passed']}；旧前缀去重且绑定核对。",'- 功能检查见 [tests.json](tests.json)、[tests.log](tests.log)；逐题失败见 [repair_scores.json](repair_scores.json)，原始输入输出和状态在各分支数据库与快照中。','- [配对统计](paired_tests.json)按 family 计算；两配置与轮次不算新增独立案例。小样本、单模型，不能凭通过率差自动声称显著优势。','- 字段/值覆盖不是自然语言语义完整性证明。未声明事实或复杂否定、例外仍可能被错误改写。','- 若回退追平原文但调用和token更多，应承认未获得相对原文重读的成本优势。','- 新12个family仍由同一开发者适配，缺少独立人工复核与跨模型验证；本轮不是论文创新证明。','',
            '[固定协议](../../docs/PHASE4_PROTOCOL.md) · [完整审计](audit.json) · [真实调用成本](total_cost.json)']
    (run/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    assert audit['passed'],audit
    print(json.dumps({'audit':audit,'repair':summary,'capacity':capsummary,'total':total},ensure_ascii=False))

if __name__=='__main__':main()
