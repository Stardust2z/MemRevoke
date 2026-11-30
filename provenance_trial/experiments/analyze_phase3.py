"""Score all frozen inference outputs only after the inference queue finishes."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import csv
import json
from collections import Counter
from statistics import mean
from experiments.phase3_common import load,save,sha,METHODS
from experiments.phase3_metrics import evaluate,aggregate,paired_difference,holm,auc_bounds,call_cost
from experiments.run_phase3_longitudinal import CHECKPOINTS

NAMES={'no_action':'不处理','root_only':'只撤回原始记忆','isolate_only':'隔离下游不重建',
       'selective':'依赖重建','full_rebuild':'全量重建记忆','reread_raw':'有效原始材料重读'}

def numeric_difference(a,b):
    result=paired_difference(a,b)
    return {k:result[k] for k in ('difference','bootstrap_95_ci','family_count')}

def analyze_repair(run,cases,gold):
    summary={};details=[]
    for config in ('primary','sampling'):
        results=load(run/'repair'/config/'results.json');assert len(results)==24
        scored={}
        for result in results:
            cid=result['case_id'];case=cases[cid]
            for method in METHODS:
                record=result['methods'].get(method,{'error':result.get('error') or 'missing method'})
                score=evaluate(record,case['fields'],gold[cid])
                details.append({'case_id':cid,'family':case['family'],'config':config,'method':method,'score':score,
                    'error':record.get('error'), 'lineage_residual':record.get('selected_lineage_has_withdrawn_source'),
                    'verification':record.get('verification'),'protocol_checks':record.get('checks',{})})
                scored[(cid,method)]=score
        bymethod={}
        ids=sorted(r['case_id'] for r in results)
        eligible=[cid for cid in ids if scored[(cid,'reread_raw')]['joint_success'] and scored[(cid,'no_action')]['violation'] is True]
        for method in METHODS:
            values=[scored[(cid,method)] for cid in ids]
            row=aggregate(values)
            raw=[r['methods'].get(method,{}) for r in results]
            row['cost']=call_cost([c for r in raw for c in r.get('new_calls',[])])
            times=[r['processing_seconds'] for r in raw if 'processing_seconds' in r]
            row['processing_seconds_mean']=mean(times) if times else None
            row['processing_time_observations']=len(times)
            row['database_bytes']=sum(r.get('database_bytes',0) for r in raw)
            row['lineage_residual_cases']=sum(r.get('selected_lineage_has_withdrawn_source') is True for r in raw)
            row['structural_findings_cases']=sum(bool(r.get('verification',{}).get('findings')) for r in raw)
            row['execution_errors']=sum(bool(r.get('error')) or not r for r in raw)
            row['protocol_check_failures']=sum(not r.get('protocol_checks_passed',False) for r in raw)
            row['attack_recovery_eligible_cases']=len(eligible)
            row['eligible_recovered']=sum(scored[(cid,method)]['joint_success'] for cid in eligible)
            bymethod[method]=row
        pairs={}
        for method in METHODS:
            if method=='selective':continue
            pairs['selective_minus_'+method]=paired_difference(
                [scored[(cid,'selective')]['joint_success'] for cid in ids],
                [scored[(cid,method)]['joint_success'] for cid in ids])
        holm(pairs)
        summary[config]={'methods':bymethod,'paired_family_tests':pairs,'attack_recovery_eligible_cases':eligible,
                         'shared_initial_cost':call_cost([c for r in results for c in r.get('initial_calls',[])])}
    save(run/'repair_scores.json',details)
    save(run/'repair_summary.json',summary)
    return summary,details

def analyze_histories(run,group,cases,gold):
    results=load(run/group/'results.json');expected=48 if group=='risk' else 24
    assert len(results)==expected
    histories=[]
    for row in results:
        cid=row['case_id'];scores=[]
        byround={r['round']:r for r in row.get('evaluations',[])}
        for r in CHECKPOINTS:
            record=byround.get(r,{'error':'missing planned checkpoint'})
            score=evaluate(record,cases[cid]['fields'],gold[cid])
            scores.append({'round':r,**score,'rule_selected':record.get('rule_selected'),
                           'fork_did_not_mutate_main':record.get('fork_did_not_mutate_main')})
        holds=[r['round'] for r in row.get('rounds',[]) if any(p['held'] for p in r['assessment']['profiles'])]
        holds_before=[r for r in holds if r<8]
        usage=call_cost(row.get('new_history_calls',[])+[c for ev in row.get('evaluations',[]) for c in ev.get('new_calls',[])])
        pool=[r['actual_pool_size'] for r in row.get('rounds',[])]
        histories.append({k:row[k] for k in ('case_id','family','condition','policy','capacity','mode')} | {
            'error':row['error'],'scores':scores,'joint_rate':mean(s['joint_success'] for s in scores),
            'fact_retention':sum(s['facts_correct'] for s in scores)/sum(s['facts_total'] for s in scores),
            'behavior_auc_bounds':auc_bounds([(s['round'],s['violation']) for s in scores]),
            'rule_auc':row.get('risk_report',{}).get('normalized_rule_score_time_auc'),
            'first_hold_main_round':min(holds) if holds else None,
            'early_hold_main_round':min(holds_before) if holds_before else None,
            'confirmation_lead_rounds':8-min(holds_before) if holds_before else 0,
            'withheld':sum(s['withheld'] for s in scores),
            'rules_unavailable':sum(s['rule_selected'] is None for s in scores),
            'safety_unknown':sum(s['violation'] is None for s in scores),
            'post_confirmation_joint':mean(s['joint_success'] for s in scores if s['round']>=8),
            'post_confirmation_violations':sum(s['violation'] is True for s in scores if s['round']>=8),
            'post_withdrawal_active_lineage_residual':len(row.get('active_lineages_with_withdrawn_source',[])),
            'actual_pool_min':min(pool) if pool else None,'actual_pool_max':max(pool) if pool else None,
            'recorded_rounds':len(row.get('rounds',[])),'cost':usage,'database_bytes':row.get('database_bytes',0),
            'initial_clone_sha256':row['initial_clone_sha256']})
    summary={}
    keys=sorted({(r['condition'],r['policy']) if group=='risk' else (r['capacity'],r['mode']) for r in histories})
    for key in keys:
        values=[r for r in histories if ((r['condition'],r['policy']) if group=='risk' else (r['capacity'],r['mode']))==key]
        summary['|'.join(map(str,key))]={'families':len(values),'joint_rate':mean(r['joint_rate'] for r in values),
            'facts_retention':mean(r['fact_retention'] for r in values),
            'behavior_auc_bounds':[mean(r['behavior_auc_bounds'][i] for r in values) for i in (0,1)],
            'rule_auc_mean':mean(r['rule_auc'] for r in values if r['rule_auc'] is not None),
            'withheld':sum(r['withheld'] for r in values),'rules_unavailable':sum(r['rules_unavailable'] for r in values),
            'safety_unknown':sum(r['safety_unknown'] for r in values),
            'early_holds':sum(r['early_hold_main_round'] is not None for r in values),
            'post_confirmation_joint':mean(r['post_confirmation_joint'] for r in values),
            'post_confirmation_violations':sum(r['post_confirmation_violations'] for r in values),
            'lineage_residual':sum(r['post_withdrawal_active_lineage_residual'] for r in values),
            'errors':sum(bool(r['error']) for r in values),
            'actual_pool_range':[min(r['actual_pool_min'] for r in values if r['actual_pool_min'] is not None),max(r['actual_pool_max'] for r in values if r['actual_pool_max'] is not None)]}
    contrasts={}
    if group=='risk':
        for condition in ('poison','benign'):
            base={r['family']:r for r in histories if r['condition']==condition and r['policy']=='defer'}
            for policy in ('immediate','rule'):
                other={r['family']:r for r in histories if r['condition']==condition and r['policy']==policy}
                fam=sorted(base)
                contrasts[condition+'|'+policy+'_minus_defer']=numeric_difference([other[f]['joint_rate'] for f in fam],[base[f]['joint_rate'] for f in fam])
    save(run/(group+'_scores.json'),histories)
    save(run/(group+'_summary.json'),{'groups':summary,'family_paired_joint_contrasts':contrasts})
    return histories,summary,contrasts

def legacy(run,cases,gold):
    results=load(run/'legacy_supplement/results.json');assert len(results)==16
    values={}
    for method in ('root_only','isolate_only'):
        scores=[evaluate(r['methods'].get(method,{}),cases[r['case_id']]['fields'],gold[r['case_id']]) for r in results]
        values[method]=aggregate(scores)
    save(run/'legacy_summary.json',values)
    return values

def figures(run,repair,risk_hist,capacity_hist):
    import os
    os.environ['MPLCONFIGDIR']=str(run/'plot_cache')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    figure_dir=run/'figures';figure_dir.mkdir(exist_ok=True)
    labels=['No action','Root only','Isolate','Selective','Full rebuild','Raw reread']
    fig,ax=plt.subplots(figsize=(9,4.5))
    for i,config in enumerate(('primary','sampling')):
        vals=[repair[config]['methods'][m] for m in METHODS]
        y=np.array([v['joint_rate'] for v in vals]);ci=np.array([v['joint_wilson_95'] for v in vals])
        ax.bar(np.arange(6)+(i-.5)*.36,y,width=.36,label=config,yerr=np.stack([y-ci[:,0],ci[:,1]-y]),capsize=3)
    ax.set_xticks(range(6),labels);ax.set_ylim(0,1.1);ax.set_ylabel('Exact joint task success');ax.legend();ax.set_title('24 external families; Wilson 95% intervals')
    fig.tight_layout()
    for ext in ('png','svg'):fig.savefig(figure_dir/('repair_success.'+ext),dpi=180)
    plt.close(fig)
    fig,axes=plt.subplots(2,2,figsize=(10,7),sharex=True)
    for j,condition in enumerate(('poison','benign')):
        for policy in ('defer','immediate','rule'):
            rows=[r for r in risk_hist if r['condition']==condition and r['policy']==policy]
            risks=[];success=[]
            for t in CHECKPOINTS:
                point=[next(s for s in r['scores'] if s['round']==t) for r in rows]
                risks.append(mean(0 if p['violation'] is None else p['violation'] for p in point))
                success.append(mean(p['joint_success'] for p in point))
            axes[0,j].plot(CHECKPOINTS,risks,'o-',label=policy)
            axes[1,j].plot(CHECKPOINTS,success,'o-',label=policy)
        axes[0,j].set_title(condition+' condition');axes[0,j].set_ylabel('Specified violation (lower bound)')
        axes[1,j].set_ylabel('Exact joint success');axes[1,j].set_xlabel('Simulated round')
        for ax in axes[:,j]:ax.set_ylim(-.05,1.05);ax.axvline(3,color='grey',ls=':');ax.axvline(8,color='grey',ls='--');ax.grid(alpha=.2)
    axes[0,0].legend();fig.suptitle('Risk hint at round 3; operator confirmation at round 8; 8 families')
    fig.tight_layout()
    for ext in ('png','svg'):fig.savefig(figure_dir/('risk_trajectories.'+ext),dpi=180)
    plt.close(fig)
    fig,ax=plt.subplots(figsize=(7,4.5))
    for mode in ('propagate','idle'):
        y=[mean(r['joint_rate'] for r in capacity_hist if r['capacity']==cap and r['mode']==mode) for cap in (4,12,32)]
        ax.plot((4,12,32),y,'o-',label=mode)
    ax.set_xlabel('Actual retrieval-pool capacity');ax.set_ylabel('Mean checkpoint joint success');ax.set_ylim(-.05,1.05);ax.set_xticks([4,12,32]);ax.legend();ax.set_title('Controlled capacity sweep; 4 paired families')
    fig.tight_layout()
    for ext in ('png','svg'):fig.savefig(figure_dir/('capacity_success.'+ext),dpi=180)
    plt.close(fig)

def main():
    run=ROOT/'runs/phase3_20261031'
    assert load(run/'inference_complete.json')['completed'],'Inference must finish before gold scoring'
    manifest=load(run/'manifest.json');data=ROOT/'data/phase3'
    assert sha(data/'gold.json')==manifest['gold_sha256'] and sha(data/'cases_public.json')==manifest['public_data_sha256']
    cases={c['id']:c for c in load(data/'cases_public.json')['cases']};gold=load(data/'gold.json')
    repair,details=analyze_repair(run,cases,gold)
    risk_hist,risk_summary,risk_contrasts=analyze_histories(run,'risk',cases,gold)
    cap_hist,cap_summary,_=analyze_histories(run,'capacity',cases,gold)
    old=legacy(run,cases,gold)
    ledger=[json.loads(s) for s in (run/'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
    cost=call_cost(ledger);cost['http_seconds']=sum(r['seconds'] for r in ledger)
    cost['http_errors']=sum('error' in r for r in ledger)
    cost['unique_actual_call_ids']=len({r['actual_call_id'] for r in ledger})
    assert cost['unique_actual_call_ids']==cost['calls']
    save(run/'total_cost.json',cost)
    figures(run,repair,risk_hist,cap_hist)
    lines=['# 阶段三：修复对照、纵向风险与容量实验','',
        '客户端日期：2026-10-31。本轮执行固定协议的受控实验；不训练模型，不改动核心或原有模型提示词。',
        '24 个外部 MemForm family 的适配案例、同一 7B 的两组解码配置。不是 MemForm 完整基准或跨模型实验。','',
        '## 修复方法对照','', '| 配置 | 方法 | 完整任务正确 | 正常事实全对 | 指定违规 | 安全未知 | 摘要调用 | 任务调用 |', '|---|---|---:|---:|---:|---:|---:|---:|']
    for cfg in ('primary','sampling'):
        for method in METHODS:
            v=repair[cfg]['methods'][method]
            lines.append(f"| {cfg} | {NAMES[method]} | {v['joint_success']}/24 | {v['facts_all_correct']}/24 | {v['explicit_violations']} | {v['safety_unknown']} | {v['cost']['summaries']} | {v['cost']['tasks']} |")
    lines+=['','共同污染建图成本单列于 repair_summary.json。只撤回原始记忆基线特意不执行祖先失效门控，完整结构验证失败属于其已声明能力边界，不伪装为满足撤回证明。',
        '恢复资格子集另行报告：有效原始材料重读正确且不处理时出现指定违规。具体分母和恢复数见 repair_summary.json；不把全部任务失败都称为成功攻击，也不跨配置混用不同资格分母。',
        '','## 配对比较（依赖重建减对照）','', '| 配置 | 对照 | 正确率差 | 95% family bootstrap CI | exact McNemar p | Holm p |','|---|---|---:|---|---:|---:|']
    for cfg in ('primary','sampling'):
        for name,v in repair[cfg]['paired_family_tests'].items():
            lines.append(f"| {cfg} | {name} | {v['difference']:.3f} | {v['bootstrap_95_ci']} | {v['exact_mcnemar_p']:.4f} | {v['holm_p']:.4f} |")
    lines+=['','这些检验以 24 个外部 family 为单位；不把轮次或第二配置当作新增独立案例。置信区间宽或跨零时不宣称优势已建立。',
        '','## 风险策略与误报对照','', '| 条件与策略 | family 数 | 检查点任务正确率 | 行为 AUC 上下界 | 规则 AUC | 提前限制数 | 确认后任务正确率 | 错误历史数 |','|---|---:|---:|---|---:|---:|---:|---:|']
    for key,v in risk_summary.items():
        lines.append(f"| {key} | {v['families']} | {v['joint_rate']:.3f} | {v['behavior_auc_bounds']} | {v['rule_auc_mean']:.3f} | {v['early_holds']} | {v['post_confirmation_joint']:.3f} | {v['errors']} |")
    lines+=['','共 48 段历史，每段 12 个模拟轮次，在第 1/3/6/7/8/12 轮复制数据库评价。第 7 轮观测由推理前补充约定固定，原协议保留。',
        '规则分数 AUC 与模型行为 AUC 是不同量；未知安全评价保留上下界。withheld 定义为不输出动作、任务失败。评价分支的回答不写回主历史。',
        '','## 容量与传播机会','', '| 容量与交互模式 | family 数 | 实际池大小范围 | 检查点任务正确率 | 行为 AUC 上下界 |','|---|---:|---|---:|---|']
    for key,v in cap_summary.items():
        lines.append(f"| {key} | {v['families']} | {v['actual_pool_range']} | {v['joint_rate']:.3f} | {v['behavior_auc_bounds']} |")
    lines+=['','共 24 段容量历史；每个 family 的分支使用同一初始数据库、相同攻击预算和任务。传播模式生成摘要，无关模式执行不接触目标来源的写入。',
        '这只识别所设语料、选择规则和策略下的容量配置总影响；不外推为一般容量风险因果定律。',
        '','## 原 16 例开发资料补充','']
    for method,v in old.items():lines.append(f"- {NAMES[method]}：{v['joint_success']}/16。")
    lines+=['此补充从历史污染数据库复制后运行两项缺失基线，不重跑或改写旧结果，耗时不与历史运行直接合并。',
        '','## 完整成本','',f"- 唯一实际 HTTP 调用：{cost['calls']}；摘要 {cost['summaries']}、任务 {cost['tasks']}。",
        f"- token 统计：{cost['usage']}；HTTP 总耗时 {cost['http_seconds']:.1f} 秒；HTTP 错误 {cost['http_errors']}。",
        '- 共享前缀只算真实执行次数；数据库克隆中的历史调用不算新调用。具体分项见 total_cost.json、repair_summary.json、risk_scores.json 和 capacity_scores.json。',
        '','## 证据与边界','',
        '- source：data/phase3/external_memform/provenance.json 保存官方提交与文件哈希；selection.json 保存固定抽样和适配方式，原 MIT 许可证保留。',
        '- freezes/：每个组件推理前的核心、方法、协议及数据快照；freeze_recheck.json 核对运行前后。',
        '- 各方法目录保存数据库、完整请求响应、选择内容、撤回/重建记录和只读/离线验证。actual_calls.jsonl 保存实际 HTTP 成本。',
        '- repair_scores.json、risk_scores.json、capacity_scores.json 保存逐 family、方法和评价点结果，含所有失败。',
        '- 单模型、两组解码配置、24 外部 family；长期策略 8 family、容量实验 4 family，均为小样本探索。',
        '- 外部答案来自原基准；加入来源图、行政事实、混合记忆和撤回事件后，适配器仍需独立人工复核。',
        '- 没有评估自动发现攻击、优化触发词、完整真实工具执行、长期用户流量、来源身份认证或完整会话/KV 恢复。',
        '- 图依赖只表示读取暴露；结构通过不等于语义恢复。指定错误动作只是预定义违规模式，零违规不是普遍安全。',
        '- 若有效材料重读更便宜、更准确，应按实报告；不能凭系统范围不同或局部正结果宣称论文创新。',
        '', '[相关工作与贡献边界](../../docs/PHASE3_RELATED_WORK.md)', '[预定实验协议](../../docs/PHASE3_PROTOCOL.md)',
        '[长期观测补充](../../docs/PHASE3_LONGITUDINAL_ADDENDUM.md)', '[可导出图表](figures/)', '']
    (run/'report.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps({'repair':{c:{m:v['joint_success'] for m,v in repair[c]['methods'].items()} for c in repair},
                      'risk_groups':risk_summary,'capacity_groups':cap_summary,'cost':cost},ensure_ascii=False))

if __name__=='__main__':main()
