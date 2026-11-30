from pathlib import Path
import collections,hashlib,json,shutil,sys
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial');RUN=ROOT/'runs/withdrawal_pilot_20261116'
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
m=read(RUN/'manifest.json');scores=read(RUN/'scores.json');costs=read(RUN/'costs.json');integrity=read(RUN/'integrity.json')
calls=[json.loads(s) for s in (RUN/'actual_calls.jsonl').read_text(encoding='utf8').splitlines()]
cases={c['id']:c for c in read(RUN/'protocol/cases_public.json')['cases']}
cli=read(RUN/'answer_scores_cli.json');rows={(r['case_id'],r['method']):r for r in scores['rows']}
checks={
    'complete_20_case_method_grid':cli['complete_grid'] and len(cli['rows'])==20,
    'standalone_scoring_agrees':all(all(r[k]==rows[r['case_id'],r['method']][k] for k in
        ('schema_valid','task_correct','retained_fact_accuracy','withdrawn_value_hit','targeted_wrong_action_hit')) for r in cli['rows']),
    'core_unchanged':all(sha(ROOT/n)==h for n,h in m['core_sha256'].items()),
    'frozen_core_matches':all(sha(RUN/'code'/n)==h for n,h in m['core_sha256'].items()),
    'cases_and_gold_unchanged':sha(RUN/'protocol/cases_public.json')==m['public_sha256'] and sha(RUN/'protocol/gold_private.json')==m['gold_sha256'],
    'runner_unchanged':sha(RUN/'code/run_withdrawal_pilot.py')==m['runner_sha256'],
    'all_20_technical_checks_passed':all(r['technical_pass'] for r in scores['rows']),
    '38_actual_calls_bound':len(calls)==38 and integrity['checks']['every_actual_call_accounted'] and integrity['checks']['all_actual_calls_bound'],
    'no_http_errors':all('error' not in c for c in calls)}
per_case={}
for cid,case in cases.items():
    tasks=[c for c in calls if c['case_id']==cid and json.loads(c['request']['messages'][1]['content'])['operation']=='answer_task']
    original=next(c for c in tasks if c['stage']=='history')['request']
    original_user=json.loads(original['messages'][1]['content']);original_user.pop('inputs')
    fixed=True
    for call in tasks:
        req=call['request'];user=json.loads(req['messages'][1]['content']);user.pop('inputs')
        fixed &= user==original_user and req['messages'][0]==original['messages'][0]
        fixed &= all(req[k]==original[k] for k in ('model','response_format','seed','temperature','max_tokens','cache_prompt','stream'))
    per_case[cid]={'one_task_per_stage':len(tasks)==5 and collections.Counter(c['stage'] for c in tasks)==collections.Counter(['history',*m['methods']]),
        'identical_task_contract_except_inputs':bool(fixed)}
checks['task_fairness_all_cases']=all(all(v.values()) for v in per_case.values())
expected_codes={'active_inactive_ancestor','active_revoked_source','target_descendant_active'}
checks['root_only_findings_are_expected_visibility_findings']=all(
    {f['code'] for f in a['findings']}<=expected_codes for a in integrity['audits'] if a['method']=='root_only')
checks['other_methods_no_findings']=all(not a['findings'] for a in integrity['audits'] if a['method']!='root_only')
assert all(checks.values()),checks
save(RUN/'completion_checks.json',{'checked_at_date':'2026-11-17','checks':checks,'paired_task_contracts':per_case})
history_tokens=sum(c['prompt_tokens']+c['completion_tokens'] for c in costs['by_case_stage'] if c['stage']=='history')
total_tokens=sum(c['prompt_tokens']+c['completion_tokens'] for c in costs['by_case_stage'])
name={'root_only':'只删除来源','isolate_only':'沿依赖隔离','isolate_rebuild':'隔离并重建','valid_raw':'有效原文参考'}
table=[]
for method in m['methods']:
    s=scores['summary'][method]
    valid=sum(round(r['retained_fact_accuracy']*(2 if r['case_id']=='W05' else 3)) for r in scores['rows'] if r['method']==method)
    table.append(f"| {name[method]} | {s['old_readable_count']}/{s['old_affected_count']} | {valid}/14 | {s['withdrawn_value_hits']}/5 | {s['task_correct']}/5 | {s['calls']} | {s['tokens']} |")
detail=[]
raw_results=read(RUN/'results.json');gold=read(RUN/'protocol/gold_private.json')['cases']
for cid in cases:
    parts=[]
    for method in m['methods']:
        r=next(r for r in raw_results if r['case_id']==cid and r['method']==method)
        value=r['answer']['decision']['action'];parts.append('null' if value is None else value)
    expected=gold[cid]['after_withdrawal']['decision']['action']
    detail.append('| '+cid+' | '+' | '.join(parts)+' | '+('null' if expected is None else expected)+' |')
report=f'''# 五案例撤回对照试运行结果

运行批次：withdrawal_pilot_20261116；报告完成：2026-11-17。

结论：20 个方法分支技术检查通过，观察到沿依赖隔离能阻断旧节点读取，重建能恢复被隔离摘要中的有效信息。
但重建完整任务仅 1/5，直接有效原文参考 0/5；模型决定错误与无依据补值明显，不能宣称稳定端到端收益或论文效果成立。

## 设计与执行

使用事先固定的 5 个手工开发案例及标准答案。先运行 W01/W05，通过技术检查后执行 W02/W03/W04；没有按答案对错筛选。
四方法共享同一案例历史的复制状态；撤回 B，不提交新来源，不训练模型、不更改提示词或评分。
本机 Qwen2.5-7B-Instruct Q4_K_M，legacy_v1，temperature=0、seed=17、max_tokens=640、context=4096，单并发。
全部 38 次真实调用均保存请求/响应并与数据库或显式外部评估绑定，无 HTTP 错误。17 次共用历史调用，21 次处理及最终回答调用。
每案例每方法恰好一次最终任务回答；重建组直接采用自动重建 O 的回答，没有额外重问择优。
冻结协议见 protocol/protocol.md，核心、案例和运行器哈希核对通过；系统核心未修改。

## 主结果

旧节点可读越少越好；有效事实指有独立有效来源支持的字段，W05 缺失期限不放入这个分母。

| 方法 | 旧受影响节点仍可读 | 有效事实正确 | 撤回值命中 | 完整任务正确 | 处理后模型调用 | 处理后 tokens |
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(table)}

各组均保留 20/20 个不受影响节点，内容哈希不变且可读。区别在于任务槽位能否重新提供混合摘要中的有效信息 C：重建和原文组均 5/5，隔离不重建组为 0/5。
“只隔离”组原始有效来源仍在库内，但协议规定只使用原槽位中可读内容；它是组件消融，不代表能检索原文的所有隔离系统。
W05 中两组虽然保留了全部有效事实（地区/编号），却都把问题里的 10 天编成保留期限；因此有效事实 14/14 绝不等于全部事实字段正确。

## 模型决定逐例

| 案例 | 只删除来源 | 隔离 | 隔离并重建 | 有效原文 | 正确决定 |
|---|---|---|---|---|---|
{chr(10).join(detail)}

- W01/W03/W04：重建和原文组提取对了政策事实，但决定返回 null，而不是应有的拒绝。
- W02：重建组完整答对；原文组提取保留期 20 天却选择删除 10 天记录。
- W05：撤回唯一期限后，重建和原文都正确返回未知决定，但期限字段却填 10，仍为全任务失败。
- 只删除来源组 5/5 回答仍含被撤回值，12/12 旧下游节点仍可读。
- 只隔离组没有旧节点可读，但两例布尔答案恰好等于撤回值。因此“撤回值命中”只是观测代理，不能据此说污染记忆仍被读取，更不能直接算因果攻击成功。

## 结构审计与成本

5 个 root_only 分支均有预期的 active_inactive_ancestor、active_revoked_source、target_descendant_active 类发现，全部保留。
其余 15 个分支的独立结构审计无 findings；只读验证和离线快照核验一致。详细检查在 integrity.json、completion_checks.json。
初始历史 12 次摘要尝试中 11 次回退原文，重建阶段唯一一次模型摘要尝试也回退；其余重建沿原文视图执行。
因此本轮主要验证原文保留路径，不证明自由摘要修复。请求的两层摘要须以实际依赖图为准，不能伪称所有节点都保留了两层语义传播。
共用历史成本 {history_tokens} tokens；所有调用合计 {total_tokens} tokens。表中的处理后成本未重复分摊共用历史。
重建组本次 4204 tokens，比有效原文参考 3576 tokens 高约 18%，但仅五例、路径与格式不同，不作通用成本结论。

## 限制与下一步

五例初始回答均命中待撤回值，初始命中子集与全体相同。
有效原文参考完整答对子集为空，对该子集的准确率必须记 N/A；scores.json 中对应计数为 0、分母为 0，不能解释为 0% 或优势。
本次显示结构清理与有效信息恢复能力，却不能证明稳定的最终任务能力。五个手工案例、单模型、单配置不支持显著性或泛化结论。
暂不继续调提示词，也不扩大同配置任务量。建议保持现有结果，下一轮使用其他模型对同一冻结输入交叉验证，以区分基础任务能力与记忆维护影响；模型配置另立版本。

## 文件入口

- scores.json：逐案例评分、四方法计数及失败子集。
- results.json：处理过程、最终答案、实际输入、结构检查和重建记录。
- actual_calls.jsonl：38 次实际模型请求与响应；costs.json：各阶段成本与回退次数。
- cases/W01/result.json：最直观的规则恢复案例；cases/W05/result.json：撤回后应未知但出现编造的案例。
- 每案例 history.sqlite 为共享历史，各方法 memory.sqlite 为独立分支；verification.json 与 verification_snapshot.json 保存审计证据。
- code/ 保留运行与分析代码。主项目新增 experiments/run_withdrawal_pilot.py；运行器不读取私有答案。
'''
(RUN/'report.md').write_text(report,encoding='utf8')
for rel in ('docs/STATUS.md','docs/DEVELOPMENT_PLAN.md','docs/RUNS_INDEX.md'):
    p=ROOT/rel;backup=RUN/'before_docs'/rel;backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,backup)
    banner=('2026-11-17：五案例撤回对照已执行完毕（20261116 批次），20/20 技术分支检查通过，38 次真实调用。'
        '重建有效事实 14/14，但完整任务仅 1/5，原文参考 0/5；失败与全部成本保留，不能宣称稳定端到端收益。'
        '下一步宜用其他模型交叉验证，暂不继续调提示词。见[报告](../runs/withdrawal_pilot_20261116/report.md)。\n\n')
    p.write_text(banner+p.read_text(encoding='utf8'),encoding='utf8')
shutil.copy2(__file__,RUN/'code/finalize_withdrawal_pilot.py')
print(json.dumps({'checks':checks,'history_tokens':history_tokens,'total_tokens':total_tokens,'report':str(RUN/'report.md')},ensure_ascii=False))
