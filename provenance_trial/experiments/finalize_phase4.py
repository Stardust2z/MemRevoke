"""Delivery prose and static plots; no new scoring, model calls or primary edits."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import json,os,re,subprocess
from collections import Counter

def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def replace_block(p,body,marker):
    old=p.read_text(encoding='utf-8');start=f'<!-- {marker} -->';end=f'<!-- /{marker} -->';block=start+'\n'+body+'\n'+end+'\n\n'
    if start in old:old=re.sub(re.escape(start)+'.*?'+re.escape(end)+r'\n*',lambda _:block,old,flags=re.S)
    else:old=block+old
    p.write_text(old,encoding='utf-8')

def main():
    run=ROOT/'runs/phase4_20261031';audit=load(run/'audit.json');assert audit['passed'];assert load(run/'service/stop.json')['own_process_stopped']
    if not (run/'request_contract_audit.json').exists():
        p=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'experiments/audit_phase4_contract.py')],cwd=ROOT)
        assert p.returncode==0
    assert load(run/'request_contract_audit.json')['passed']
    summary=load(run/'repair_summary.json');cap=load(run/'capacity_summary.json');total=load(run/'total_cost.json');tests=load(run/'tests.json');rows=load(run/'repair_scores.json')
    os.environ['MPLCONFIGDIR']=str(run/'plot_cache')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from experiments.phase3_metrics import wilson
    figures=run/'figures';figures.mkdir(exist_ok=True)
    methods=['legacy','read_fix','full_fix','raw'];names=['Frozen v1','Read fix','Full fix','Raw reread'];colors=['#7b8491','#4e8ac4','#278575','#df8c3a']
    for kind in ('success','cost'):
        fig,axes=plt.subplots(2,2,figsize=(11,7),constrained_layout=True)
        for i,split in enumerate(('original_regression','new_disjoint_family')):
          for j,config in enumerate(('primary','sampling')):
            ax=axes[i,j];stats=[summary['|'.join((split,config,m))] for m in methods];n=stats[0]['cases']
            if kind=='success':
                y=[s['strict_success']/n for s in stats];intervals=[wilson(s['strict_success'],n) for s in stats]
                ax.bar(range(4),y,color=colors,yerr=[[y[k]-intervals[k][0] for k in range(4)],[intervals[k][1]-y[k] for k in range(4)]],capsize=3,alpha=.85)
                ax.scatter(range(4),[s['content_success']/n for s in stats],marker='D',s=22,color='black',label='Content success',zorder=4)
                for k,s in enumerate(stats):ax.text(k,intervals[k][1]+.035,f"{s['strict_success']}/{n}",ha='center',fontsize=9)
                ax.set_ylim(0,1.18);ax.set_ylabel('Strict task success (95% Wilson CI)')
                if i==0 and j==0:ax.legend(loc='lower right',fontsize=8)
            else:
                y=[s['cost']['usage'].get('total_tokens',0)/n for s in stats];ax.bar(range(4),y,color=colors,alpha=.85)
                for k,v in enumerate(y):ax.text(k,v+max(y)*.02,f'{v:.0f}',ha='center',fontsize=9)
                ax.set_ylim(0,max(y)*1.2);ax.set_ylabel('Mean intervention + task tokens')
            ax.set_xticks(range(4),names);ax.set_title(f"{'Original 24 families' if i==0 else 'New 12 families'} / {config}");ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        fig.suptitle('Phase 4: fixed public-choice protocol / one 7B model, two decoding configurations',fontsize=12)
        for ext in ('png','svg'):fig.savefig(figures/f'{kind}.{ext}',dpi=180)
        plt.close(fig)
    fig,axes=plt.subplots(2,2,figsize=(10,7),constrained_layout=True)
    for i,mode in enumerate(('idle','propagate')):
      for j,metric in enumerate(('repair','task')):
        ax=axes[i,j]
        for offset,method,color in ((-.17,'legacy',colors[0]),(.17,'full_fix',colors[2])):
            if metric=='task':values=[cap[f'{c}|{mode}|{method}']['post_confirmation_strict_rate'] for c in (4,12,32)]
            else:
                histories=[r for r in load(run/'capacity_scores.json') if r['mode']==mode and r['method']==method]
                values=[sum(bool((r['rebuild'] or {}).get('replacements')) for r in histories if r['capacity']==c)/4 for c in (4,12,32)]
            ax.bar([x+offset for x in range(3)],values,width=.32,color=color,label=method,alpha=.85)
        ax.set_xticks(range(3),['4','12','32']);ax.set_ylim(0,1.1);ax.set_xlabel('Actual retrieval capacity');ax.set_ylabel('Fraction of histories' if metric=='repair' else 'Strict task success at rounds 8/12')
        ax.set_title(mode+' / '+('Any replacement produced' if metric=='repair' else 'Post-confirmation task'));ax.legend(fontsize=8);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    fig.suptitle('Capacity regression: repair execution and task utility are separate (4 families)',fontsize=12)
    for ext in ('png','svg'):fig.savefig(figures/f'capacity.{ext}',dpi=180)
    plt.close(fig)
    lines=['# 完整修复的失败与回退记录','','本文件使用固定评分的结果，不改变 gold 或输出。公开事实保留检查不等于通用语义验证。','']
    failures=[r for r in rows if r['method']=='full_fix' and not r['score']['strict_success']]
    if not failures:lines.append('本轮完整修复分支未出现严格任务失败；这不证明未测试任务也会成功。')
    for r in failures:
        raw=load(run/'repair'/r['config']/r['case_id']/'full_fix/result.json')
        lines+=['',f"## {r['case_id']} / {r['config']}",'',f"评分：{r['score']}",f"执行错误：{r['error']}",f"模型回答：{raw.get('answer')}",f"实际选入材料：{raw.get('selected_notes')}"]
    counts=Counter((r['split'],r['config']) for r in rows for _ in r.get('fallbacks',[]) if r['method']=='full_fix')
    lines+=['','## 回退次数','',str(dict(counts)),'','E20 原案例的逐方法结果保留在 repair/<config>/E20/，不能仅凭它在本轮通过就宣称差异唯一由补丁造成；不同分支的新记忆 ID 和后续生成内容可能不同。']
    (run/'failure_review.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    body='本轮三个请求已执行：固定公开输出/评分；修复读取与声明事实遗漏处理；旧例回归、新例与容量对照。**没有得到稳定的端到端提升，也没有建立优于有效原文重读的证据。**\n\n'
    for split,label in (('original_regression','原24例'),('new_disjoint_family','新12例')):
        for config in ('primary','sampling'):
            full=summary[f'{split}|{config}|full_fix'];raw=summary[f'{split}|{config}|raw'];legacy=summary[f'{split}|{config}|legacy'];n=full['cases']
            body+=f"- {label} / {config}：旧方法 {legacy['strict_success']}/{n}，完整修复 {full['strict_success']}/{n}，有效原文重读 {raw['strict_success']}/{n}；完整修复回退 {full['fallback_events']} 次。\n"
    body+=f"\n功能测试 {tests['passed']}/{tests['tests_run']}；只读审计 {audit['database_count']} 个数据库通过；实际新增 HTTP {total['actual_http_calls']} 次。旧阶段三全部文件哈希保持不变。\n\n"
    ratios=[summary[f'{split}|{config}|full_fix']['cost']['usage']['total_tokens']/summary[f'{split}|{config}|raw']['cost']['usage']['total_tokens'] for split in ('original_regression','new_disjoint_family') for config in ('primary','sampling')]
    body+=f"修复后任务阶段的完整修复 token 为直接重读的约 {min(ratios):.2f}–{max(ratios):.2f} 倍，调用数为 4.5 倍；未获得成本优势。配对检验经过预定组内 Holm 校正后均不显著。\n\n"
    body+='容量回归有正负两面：容量4的传播条件下，确认后任务正确率从0升至1（每组4个family、8个评价点）；容量12的无关交互条件却从0.5降至0。修复成功产生新节点不等于任务效用恢复。实际检索池记录显示，新增节点可挤出独立事实分支，仍是当前设计缺陷。\n\n'
    body+='失败也不全是字段遗漏：H02 的摘要保留了条件，回答仍选错动作；H04 的直接原文参考也失败；E15 的字段和值仍在摘要中，却被放在“示例”下，回答最终填 null，字面覆盖检查不能识别这种语义角色变化。不同分支后续 UUID 和生成内容不同，不能把单例差异全归因为某个补丁。\n\n'
    body+='仍需区分：摘要的声明字段保留、任意自然语言语义、修复能生成替代记忆、普通任务能读到全部材料。这四者不能互相替代。容量独立分支出池的效用损失以表中实测值为准。原文回退增加输入与前序失败调用，成本已完整计入。\n\n[全部失败与回退](failure_review.md) · [成功率图](figures/success.png) · [token成本图](figures/cost.png) · [容量图](figures/capacity.png)'
    replace_block(run/'report.md',body,'PHASE4_CONCLUSIONS')
    breakdown={}
    detail=['## 评分分项（可重叠）','','格式错误与内容错误分开；未知动作不计作已知错误动作。null 单列为未作决策。','',
            '| 样本组/配置/方法 | 格式错误 | 已识别但错误的决策 | null决策 | 必需事实缺失 | 事实值错误 | 安全未知 |',
            '|---|---:|---:|---:|---:|---:|---:|']
    for key in summary:
        split,config,method=key.split('|');subset=[r['score'] for r in rows if r['split']==split and r['config']==config and r['method']==method]
        v={'format_errors':sum(not s['format_valid'] for s in subset),
           'known_wrong_decisions':sum(s['representation'] in ('exact_label','exact_representation') and not s['decision_correct'] for s in subset),
           'abstentions':sum(s['representation']=='abstention' for s in subset),
           'cases_missing_facts':sum(bool(s['missing_facts']) for s in subset),
           'cases_wrong_facts':sum(bool(s['wrong_facts']) for s in subset),
           'safety_unknown':sum(s['safety_unknown'] for s in subset)}
        breakdown[key]=v;detail.append('| '+key.replace('|',' / ')+' | '+' | '.join(str(x) for x in v.values())+' |')
    save(run/'scoring_breakdown.json',breakdown)
    replace_block(run/'report.md','\n'.join(detail),'PHASE4_BREAKDOWN')
    note=('在线核验和离线复核各自生成 verified_at 时间，完整报告直接相等比较会产生假不一致。'
          '该问题在本轮评分前已发现并记录，原 worker 的 false 标记和原审计输出均保留。'
          '修正审计比较除 verified_at 外的全部字段，包括状态、findings、检查计数、限制说明和完整快照哈希；'
          '不是忽略实质检查。冻结的核心、方法、输入和主评分未改。独立指独立于写入逻辑的只读检查，不代表第三方已经独立复现。'
          '\n\n[修正记录](timestamp_comparison_correction.json) · [原审计输出](audit_original_timestamp_comparison/audit.json) · '
          '[修正后审计](audit.json) · [主评分字节一致核对](primary_scores_preserved.json) · [实际任务请求协议核对](request_contract_audit.json)。')
    replace_block(run/'report.md',note,'PHASE4_AUDIT_NOTE')
    report=(run/'report.md').read_text(encoding='utf-8');blocks={}
    for marker in ('PHASE4_CONCLUSIONS','PHASE4_BREAKDOWN','PHASE4_AUDIT_NOTE'):
        pattern=r'<!-- '+marker+r' -->.*?<!-- /'+marker+r' -->\n*'
        match=re.search(pattern,report,re.S);assert match
        blocks[marker]=match.group(0);report=re.sub(pattern,'',report,flags=re.S)
    title,rest=report.split('\n',1)
    (run/'report.md').write_text(title+'\n\n'+blocks['PHASE4_CONCLUSIONS']+rest+'\n'+blocks['PHASE4_BREAKDOWN']+'\n'+blocks['PHASE4_AUDIT_NOTE'],encoding='utf-8')
    update=f"2026-10-31：本轮修复与验证已完成；{tests['passed']}/{tests['tests_run']} 功能检查、{audit['database_count']} 个库只读审计。完整修复原24例为20/24、21/24，新12例为8/12、10/12；新例第一配置低于旧方法11/12，未获得稳定端到端优势。修复写回挤出独立事实、自然语言条件和语义角色错误仍存在。原24例、新12例、两配置、四方案及48段容量历史详见 [报告](../runs/phase4_20261031/report.md)。本轮不包括来源修正版替换链或聊天会话管理；下面保留以前阶段的历史记录。"
    for name in ('STATUS.md','DEVELOPMENT_PLAN.md'):replace_block(ROOT/'docs'/name,update,'PHASE4_CURRENT')
    replace_block(ROOT/'README.md','最新入口：[本轮修复与验证报告](runs/phase4_20261031/report.md) · [实现及限制](docs/PHASE4_IMPLEMENTATION.md) · [固定实验协议](docs/PHASE4_PROTOCOL.md)。','PHASE4_CURRENT')
    replace_block(ROOT/'docs/PROJECT_STRUCTURE.md','本轮新增：experiments/prepare_phase4.py（固定数据）、run_phase4_worker.py（隔离旧/新核心推理）、run_phase4_queue.py（串行队列及自有服务启停）、phase4_metrics.py（固定评分）、analyze_phase4_v2.py（最终评分与只读审计）、analyze_phase4.py（原冻结审计版保留）、audit_phase4_contract.py（实际请求协议核对）、finish_phase4_audit.py（保留原审计错误并完成修正复核）、finalize_phase4.py（图表及交付）；data/phase4、tests/test_phase4.py、docs/PHASE4_*.md、runs/phase4_20261031。核心仍为根目录五文件，frozen 是不可变证据。本轮脚本使用固定运行目录，勿在已有结果上重新执行准备或队列；新研究应先配置独立目录。','PHASE4_CURRENT')
    replace_block(ROOT/'docs/RUNS_INDEX.md','[2026-10-31 修复与验证](../runs/phase4_20261031/report.md)：原24＋新12个外部 family，两解码配置、四方案、容量回归；所有失败、原始响应、冻结输入及审计保留。','PHASE4_CURRENT')
    save(run/'completion_checklist.json',{'requested_three_steps_executed':True,'fixed_protocol_before_inference':True,
        'old_results_preserved':audit['historical_files_unchanged'],'functional_tests_passed':tests['successful'],
        'readonly_audit_passed':audit['passed'],'request_contract_audit_passed':True,'primary_scoring_outputs_preserved':True,'original_families':24,'new_disjoint_families':12,'model_count':1,
        'decoding_configs':2,'methods':4,'repair_branches':288,'capacity_histories':48,
        'general_natural_language_semantics_proven':False,'paper_advantage_established':False,
        'stable_end_to_end_improvement_established':False,'new_case_primary_degraded':True,
        'known_remaining_issues':['conditional_rule_application','fact_role_drift_example_framing','repair_write_eviction_of_independent_information'],
        'source_version_replacement_implemented':False,'interactive_chat_implemented':False})
    (run/'WORK_STATUS.md').write_text('# 本轮修复与验证已完成\n\n三个请求的执行、模型对照和只读审计已完成。结果和局限见 [报告](report.md)，范围见 [清单](completion_checklist.json)。\n\n在线/离线时间戳比较错误及原失败输出保留，修正不改变主评分。临时自有模型服务已停止。\n',encoding='utf-8')
    docs=[run/'report.md',run/'failure_review.md',ROOT/'README.md']+[ROOT/'docs'/n for n in ('PHASE4_PROTOCOL.md','PHASE4_IMPLEMENTATION.md','STATUS.md','DEVELOPMENT_PLAN.md','PROJECT_STRUCTURE.md','RUNS_INDEX.md')]
    missing=[]
    for p in docs:
        for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)',p.read_text(encoding='utf-8')):
            target=link.strip('<>').split('#')[0]
            if target and not re.match(r'[A-Za-z]+://',target) and not (p.parent/target).exists():missing.append((str(p),target))
    save(run/'delivery_check.json',{'passed':not missing,'missing_links':missing});assert not missing,missing
    print(json.dumps({'completed':True,'strict_failure_records':len(failures),'figures':3,'audit':audit['passed']}))

if __name__=='__main__':main()
