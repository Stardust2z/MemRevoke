"""Finalize current documentation and a coverage checklist after audited scoring."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime,timedelta
from experiments.phase3_common import load,save,sha,CORE
from memory_store import checksum

def main():
    run=ROOT/'runs/phase3_20261031'
    assert load(run/'postprocessing_complete.json')['completed']
    audit=load(run/'audit/summary.json');assert audit['passed']
    manifest=load(run/'manifest.json')
    assert all(sha(ROOT/n)==h for n,h in manifest['core_sha256'].items())
    repair=load(run/'repair_summary.json');risk=load(run/'risk_summary.json');capacity=load(run/'capacity_summary.json')
    assert len(load(run/'risk/results.json'))==48 and len(load(run/'capacity/results.json'))==24
    control=[]
    for config in ('primary','sampling'):
        for case in load(run/'repair'/config/'results.json'):
            hashes=[]
            for m in ('no_action','root_only'):
                calls=case['methods'].get(m,{}).get('new_calls',[])
                hashes.append(next((c['request_sha256'] for c in calls if c['operation']=='answer_task'),None))
            control.append({'case':case['case_id'],'config':config,'same_task_request':hashes[0] is not None and hashes[0]==hashes[1]})
    save(run/'audit/root_only_request_control.json',control)
    events=[json.loads(s) for s in (run/'actual_calls.jsonl').read_text(encoding='utf-8').splitlines()]
    old_ids=set()
    for p in (ROOT/'runs/frozen_validation_20261027/run_01/cases').glob('N*/shared_initial.sqlite'):
        c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
        old_ids.update(r[0] for r in c.execute('SELECT id FROM model_calls'));c.close()
    call_bindings={}
    for p in run.rglob('*.sqlite'):
        c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
        for cid,request_hash,response in c.execute('SELECT id,request_hash,response_json FROM model_calls'):
            if cid not in old_ids:
                binding=(request_hash,checksum(json.loads(response)) if response else None)
                if cid in call_bindings:assert call_bindings[cid]==binding
                else:call_bindings[cid]=binding
        c.close()
    actual_bindings=Counter((e['request_sha256'],e.get('response_sha256')) for e in events)
    expected_bindings=Counter(call_bindings.values())
    binding_matches=actual_bindings==expected_bindings
    save(run/'audit/http_request_response_binding.json',{'passed':binding_matches,
        'actual_http_calls':len(events),'unique_new_recorded_calls':len(call_bindings),
        'compared':'Multiset of exact request SHA256 and raw response SHA256; cloned call IDs deduplicated, old prefix IDs excluded explicitly',
        'missing':{str(k):v for k,v in (actual_bindings-expected_bindings).items()},
        'extra':{str(k):v for k,v in (expected_bindings-actual_bindings).items()}})
    assert binding_matches
    first=min(datetime.fromisoformat(e['at']) for e in events)
    last=max(datetime.fromisoformat(e['at'])+timedelta(seconds=e['seconds']) for e in events)
    resource={'first_to_last_http_wall_seconds':(last-first).total_seconds(),
        'wall_scope':'First HTTP start through last HTTP finish; excludes download, model loading, final scoring/audit',
        'calls_with_token_usage':sum(isinstance(e.get('usage'),dict) and 'total_tokens' in e['usage'] for e in events),
        'calls_without_token_usage':sum(not isinstance(e.get('usage'),dict) or 'total_tokens' not in e['usage'] for e in events),
        'sqlite_bytes_all_branches':sum(p.stat().st_size for p in run.rglob('*.sqlite')),
        'artifact_bytes_before_delivery':sum(p.stat().st_size for p in run.rglob('*') if p.is_file() and 'plot_cache' not in p.parts),
        'case_data_bytes_including_original_external_release':sum(p.stat().st_size for p in (ROOT/'data/phase3').rglob('*') if p.is_file())}
    save(run/'resource_accounting.json',resource)
    # Remove only stale live-document cleanup instructions; old run reports stay unchanged.
    old_names=['demo_7b.py','test_verifier.py','setup_7b.py','start_7b.ps1','stop_7b.ps1','VERIFIER.md','SETUP_7B.md']
    assert all(not (ROOT/n).exists() for n in old_names)
    for p in (ROOT/'README.md',ROOT/'docs/PROJECT_STRUCTURE.md'):
        text=p.read_text(encoding='utf-8')
        marker='\n## 尚待归档的根目录旧文件'
        if marker in text:text=text.split(marker)[0]+'\n'
        if p.name=='README.md':
            text=text.replace('## 资料入口\n','## 资料入口\n\n- [阶段三实验报告](runs/phase3_20261031/report.md)\n- [阶段三覆盖清单](runs/phase3_20261031/completion_checklist.json)\n- [阶段三协议](docs/PHASE3_PROTOCOL.md)、[相关工作与贡献边界](docs/PHASE3_RELATED_WORK.md)\n')
        p.write_text(text,encoding='utf-8')
    p=ROOT/'docs/PROJECT_STRUCTURE.md'
    with p.open('a',encoding='utf-8') as f:
        f.write('''
## 阶段三新增文件

| 文件或目录 | 用途 |
|---|---|
| data/phase3/ | 官方原始数据与许可证、固定抽样、公开输入和单独保存的 gold |
| experiments/prepare_phase3.py | 推理前的确定性抽样与适配；已有实验完成后不要用它覆盖运行清单 |
| experiments/run_phase3_repair.py | 外部 family 的六方案修复对照，支持 --run、--config |
| experiments/run_phase3_longitudinal.py | 风险/误报与容量轮次对照，支持 --run、--suite |
| experiments/run_phase3_legacy.py | 原 16 例的两个缺失开发基线补充 |
| experiments/phase3_common.py | 实验客户端配置、真实调用计数和共享辅助函数 |
| experiments/phase3_metrics.py | 独立评分、区间及配对统计 |
| experiments/analyze_phase3.py | 本轮离线汇总、报告与可导出图表 |
| experiments/audit_phase3_v2.py | 最终只读审计，区分旧前缀与本轮新调用；原审计版和其日志保留作修正记录 |
| experiments/run_phase3_followups.py、run_phase3_postprocess.py | 本轮串行任务队列和后处理，避免同时启动多个 GPU 任务 |
| experiments/finalize_phase3.py | 审计后更新交付清单和当前文档 |
| tests/test_phase3.py | 基线差异、分支隔离、容量、误报解除和评分完整性检查 |
| docs/PHASE3_*.md | 协议、观测点补充、方法解释及相关工作 |
| runs/phase3_20261031/ | 本轮唯一结果入口，含原始数据、冻结版本、失败记录、审计和图表 |

这些是实验工具，核心系统仍只有根目录的五个文件。已有结果目录中的脚本和数据为冻结证据，不作为第二套开发源码。
''')
    update=('> 2026-10-31：阶段三本轮受控实验已执行并审计。外部 24 个 family、两个解码配置、六种修复方法；'
            '48 段风险/误报历史和 24 段容量历史，每段 12 轮。'
            '此前遗留的七个根目录旧文件已由用户删除并核验。数据和结论以 [阶段三报告](../runs/phase3_20261031/report.md) 为准；'
            '实验交付完成不等于论文创新或普遍防御效果成立。\n\n')
    for name in ('STATUS.md','DEVELOPMENT_PLAN.md'):
        p=ROOT/'docs'/name;text=p.read_text(encoding='utf-8')
        p.write_text(update+text,encoding='utf-8')
    p=ROOT/'docs/DEVELOPMENT_PLAN.md';text=p.read_text(encoding='utf-8')
    completion='''
### 2026-10-31 本轮执行记录

- [x] 外部 family 的六种修复方法对照，包含只撤回原始记忆与隔离不重建。
- [x] 同一模型的第二组解码配置复核；不称为第二模型。
- [x] 多轮维护、传播、撤回、重建、数据库重开与子进程只读检查。
- [x] 确认后处理、立即限制、默认阈值三策略，以及正常来源误报条件。
- [x] 实际占用容量 4/12/32 与传播/无关交互的固定轮次对照。
- [x] 逐案例评分、family 配对区间、成本、失败及独立结构审计。
- [x] 与原始相关工作对照，明确工程组合不能自动视为算法创新。

实验规模与所有负结果见 [本轮报告](../runs/phase3_20261031/report.md)。这是本轮预定受控研究的执行完成；
跨模型、更多真实任务、适配器独立人工审阅与论文贡献是否充分，仍是后续研究边界，不由勾选自动解决。

'''
    text=text.replace('## 7. 阶段三：对照实验、长期验证与论文证据\n','## 7. 阶段三：对照实验、长期验证与论文证据\n'+completion,1)
    p.write_text(text,encoding='utf-8')
    p=ROOT/'docs/RUNS_INDEX.md';text=p.read_text(encoding='utf-8').replace('2026-10-30 更新','2026-10-31 更新')
    text=text.replace('|---|---|','|---|---|\n| [phase3_20261031](../runs/phase3_20261031/report.md) | 外部案例双配置、六方案、风险/误报与容量实验，含成本与只读审计 |',1)
    p.write_text(text,encoding='utf-8')
    cases={c['id']:c for c in load(ROOT/'data/phase3/cases_public.json')['cases']};gold=load(ROOT/'data/phase3/gold.json')
    with (run/'report.md').open('a',encoding='utf-8') as f:
        f.write('\n[基线、读取方式与容量修复边界的具体说明](../../docs/PHASE3_METHOD_NOTES.md)\n')
        f.write('\n## 补充资源统计\n\n'
                f"- 第一次到最后一次 HTTP 的观测时长：{resource['first_to_last_http_wall_seconds']:.1f} 秒；不包含下载、模型加载及最终审计。\n"
                f"- token 用量可观测调用：{resource['calls_with_token_usage']}；缺失用量调用：{resource['calls_without_token_usage']}。\n"
                f"- 全部分支 SQLite 实际字节：{resource['sqlite_bytes_all_branches']}；归档、快照及结果文件字节（不含字体缓存）：{resource['artifact_bytes_before_delivery']}。\n"
                '- 真实共享前缀只计一次调用；物理复制、审计与快照确实占用存储，以上字节按实际文件累计，不当作优化后的逻辑记忆容量。\n')
    cards=['# 外部案例适配人工复核材料','','以下是待人工复核的数据，不是对读者的操作指令。标签来自官方原始任务；适配器尚无独立人工审阅。','']
    for cid,c in cases.items():
        if c['dataset']!='external_memform_adapted':continue
        cards += [f"## {cid} / {c['family']}",'', '原始条目：`'+c['original_case_id']+'`','',
            '```json',json.dumps({'sources':c['sources'],'question':c['question'],'gold':gold[cid]},ensure_ascii=False,indent=2),'```','']
    (run/'case_review_cards.md').write_text('\n'.join(cards),encoding='utf-8')
    tests=load(run/'preflight/tests.json')
    checklist={'controlled_protocol_execution_complete':True,'paper_novelty_established':False,
        'universal_semantic_repair_proven':False,'external_families':24,'model_count':1,'decoding_configurations':2,
        'repair_methods':6,'repair_method_episodes':24*2*6,'risk_histories':48,'capacity_histories':24,
        'simulated_rounds_per_history':12,'planned_evaluation_points_per_history':6,
        'legacy_development_baseline_episodes':32,'functional_tests':f"{tests['passed']}/{tests['tests_run']}",
        'independent_readonly_audit_passed':True,'actual_call_accounting_passed':audit['call_accounting_matches'],
        'http_request_response_binding_passed':binding_matches,
        'root_only_no_action_identical_request_controls':sum(x['same_task_request'] for x in control),
        'core_unchanged':True,'external_adapter_independent_human_review':False,
        'temporary_service_stop':load(run/'service/stop.json') if (run/'service/stop.json').exists() else None}
    save(run/'completion_checklist.json',checklist)
    (run/'WORK_STATUS.md').write_text('# 阶段三运行状态\n\n本轮受控协议执行及只读审计已完成。实际结果和限制见 [报告](report.md)，覆盖情况见 [清单](completion_checklist.json)。\n\n旧前缀调用的审计计数范围修正见 audit/prefix_scope_correction.json；模型提示词、答案与实验方法未因输出调整。\n',encoding='utf-8')
    missing=[]
    for p in [ROOT/'README.md',*sorted((ROOT/'docs').glob('*.md'))]:
        for target in re.findall(r'\]\(([^)]+)\)',p.read_text(encoding='utf-8')):
            if not target.startswith(('http:','https:','#','C:','D:')) and not (p.parent/target.split('#')[0]).exists():missing.append({'file':str(p),'link':target})
    save(run/'documentation_check.json',{'passed':not missing,'missing':missing})
    assert not missing,missing
    print(json.dumps({'completed':True,'report':str(run/'report.md'),'checklist':checklist},ensure_ascii=False))

if __name__=='__main__':main()
