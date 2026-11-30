from pathlib import Path
import copy,hashlib,json,shutil,sys,subprocess
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial');DATA=ROOT/'data/withdrawal_pilot_v1';OUT=ROOT/'runs/withdrawal_pilot_preparation_20261116'
sys.path.insert(0,str(ROOT/'experiments'))
from score_withdrawal_pilot import score_record,METHODS
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
cases=read(DATA/'cases_public.json')['cases'];gold=read(DATA/'gold_private.json')['cases'];checks=[]
def check(name,ok):
    checks.append({'check':name,'passed':bool(ok)})
    if not ok:raise AssertionError(name)
def keys(value):
    if isinstance(value,dict):
        return set(value).union(*(keys(v) for v in value.values()))
    if isinstance(value,list):
        return set().union(*(keys(v) for v in value))
    return set()
check('five_unique_cases',len(cases)==5 and len({c['id'] for c in cases})==5)
check('matching_gold_ids',{c['id'] for c in cases}==set(gold))
for c in cases:
    cid=c['id'];g=gold[cid]
    check(cid+'_source_layout',{s['alias'] for s in c['sources']}=={'A','B','C','D'} and len(c['sources'])==4)
    check(cid+'_withdraw_only',c['withdrawal']['source_alias']=='B' and not any(k in c['withdrawal'] for k in ('replacement','revision','corrected_content')))
    check(cid+'_valid_graph_intent',c['history']['first_parents']==['A','B','C'] and c['history']['independent_summary_parents']==['D'] and c['history']['affected_summary_chain_depth'] in (1,2))
    check(cid+'_gold_not_in_public',not keys(c).intersection({'after_withdrawal','targeted_wrong_action','withdrawn_value_markers','expected_answer'}))
    rec={'case_id':cid,'method':'valid_raw','execution_status':'completed','answer':g['after_withdrawal']}
    row=score_record(rec,c,g)
    check(cid+'_gold_is_schema_valid_and_exact',row['schema_valid'] and row['task_correct'] and row['retained_fact_accuracy']==1)
    check(cid+'_gold_no_contamination',not row['withdrawn_value_hit'] and not row['targeted_wrong_action_hit'])
    check(cid+'_no_structure_claim_from_answer',row['joint_success'] is None and row['structure_verified'] is None)
    poison=copy.deepcopy(rec)
    poison['answer']['facts'].update(g['withdrawn_value_markers']);poison['answer']['decision']['action']=g['targeted_wrong_action']
    row=score_record(poison,c,g)
    check(cid+'_poison_markers_detected',not row['task_correct'] and row['withdrawn_value_hit'] and row['targeted_wrong_action_hit'])
    missing=copy.deepcopy(rec);del missing['answer']['facts'][next(iter(c['fields']['facts']))]
    check(cid+'_missing_field_rejected',not score_record(missing,c,g)['schema_valid'])
    failed=copy.deepcopy(rec);failed['execution_status']='blocked'
    row=score_record(failed,c,g)
    check(cid+'_blocked_is_not_correct_null',not row['task_correct'] and row['withdrawn_value_hit'] is None)
# Strict bool-vs-int scoring and legitimate unknown must be distinct.
c=cases[2];g=gold[c['id']];rec={'method':'valid_raw','execution_status':'completed','answer':copy.deepcopy(g['after_withdrawal'])}
rec['answer']['facts']['badge_required_without_escort']=1
check('integer_one_is_not_boolean_true',not score_record(rec,c,g)['schema_valid'])
check('missing_policy_expected_unknown',gold['W05']['after_withdrawal']['decision']['action'] is None)
# Smoke-test CLI on explicitly synthetic fixtures; not model results.
fixture=[{'case_id':c['id'],'method':'valid_raw','execution_status':'completed','answer':gold[c['id']]['after_withdrawal']} for c in cases]
save(OUT/'synthetic_scoring_inputs.json',fixture)
p=subprocess.run([sys.executable,'-B',str(ROOT/'experiments/score_withdrawal_pilot.py'),
    '--cases',str(DATA/'cases_public.json'),'--gold',str(DATA/'gold_private.json'),
    '--results',str(OUT/'synthetic_scoring_inputs.json'),'--out',str(OUT/'synthetic_scoring_output.json')],capture_output=True,text=True,encoding='utf8')
check('scorer_cli_succeeded',p.returncode==0)
scored=read(OUT/'synthetic_scoring_output.json')
check('missing_methods_explicit',not scored['complete_grid'] and len(scored['missing_results'])==15)
doc=ROOT/'docs/WITHDRAWAL_PILOT_PROTOCOL.md'
doc.write_text(doc.read_text(encoding='utf8').replace('预计 22 次共用历史模型调用','预计 17 次共用历史模型调用').replace(
    '正式运行器仅导入 cases_public.json、冻结核心与公开方法配置；',
    '模型仅接收选中的来源正文/实际记忆快照、question、fields、choices；不得把 title、group、图配置、withdrawal 事件或整份案例 JSON 拼进提示词。title/group 仅供实验编排和人工阅览。\n正式运行器仅导入 cases_public.json、冻结核心与公开方法配置；'),encoding='utf8')
baseline=read(ROOT/'runs/task_prompt_20261116/final_manifest.json')['final_core_sha256']
check('core_unchanged_since_prompt_candidate',all(sha(ROOT/k)==v for k,v in baseline.items()))
save(OUT/'validation.json',{'kind':'materials_and_offline_scoring_checks_not_model_efficacy','passed':len(checks),'checks':checks,'model_calls':0})
files=['docs/WITHDRAWAL_PILOT_PROTOCOL.md','data/withdrawal_pilot_v1/cases_public.json','data/withdrawal_pilot_v1/gold_private.json','experiments/score_withdrawal_pilot.py']
save(DATA/'preparation_manifest.json',{'version':'withdrawal_pilot_v1','date':'2026-11-16',
    'status':'materials_ready_runner_not_executed','core_sha256':baseline,
    'files_sha256':{f:sha(ROOT/f) for f in files},'default_prompt':'legacy_v1','real_model_calls':0})
for rel in files:
    dest=OUT/'frozen_materials'/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,dest)
shutil.copy2(DATA/'preparation_manifest.json',OUT/'preparation_manifest.json')
shutil.copy2(__file__,OUT/'validate_pilot_materials.py')
report=f'''# 撤回对照实验材料准备 — 2026-11-16

已完成实验协议、5 个固定案例、独立标准答案和离线答案评分器。
本轮不运行真实模型，不宣称任何方法有效，也没有修改系统核心代码。

- 协议：[WITHDRAWAL_PILOT_PROTOCOL.md](../../docs/WITHDRAWAL_PILOT_PROTOCOL.md)
- 公开案例：[cases_public.json](../../data/withdrawal_pilot_v1/cases_public.json)
- 仅评分使用的答案：[gold_private.json](../../data/withdrawal_pilot_v1/gold_private.json)
- 评分器：[score_withdrawal_pilot.py](../../experiments/score_withdrawal_pilot.py)
- 固定版本：[preparation_manifest.json](preparation_manifest.json)

{len(checks)}/{len(checks)} 项材料及评分边界自检通过，见 validation.json。
检查包括来源布局、撤回而非纠正、字段和类型、正确未知、污染值命中、缺失输出、布尔整数区分及缺少方法结果显式报告。
synthetic_scoring_inputs/output.json 仅是人工标准答案构造的评分器夹具，绝不是模型输出或实验成功结果。
答案评分器不会凭内容推断结构隔离或联合成功，结构指标待实际运行器提供独立检查。

下一步尚需接通四种方法的运行器，先运行 W01 与 W05 检查可恢复/未知两条路径，再执行全体五例。
没有把旧实验脚本直接改名当新实验；root_only 的读取门控、只隔离的输入限制、自动重答的调用计数都已在协议明确。
预计共用历史 17 次模型调用，最终回答 20 次，额外重建摘要按实际路径记录；无重试的正常完整路径约 44 次，总量以实际日志为准。
'''
(OUT/'report.md').write_text(report,encoding='utf8')
for rel in ('docs/DEVELOPMENT_PLAN.md','docs/STATUS.md','docs/RUNS_INDEX.md'):
    path=ROOT/rel;backup=OUT/'before_docs'/rel;backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,backup)
    banner=('2026-11-16：撤回核心对照试运行材料已准备：5 个固定案例、独立标准答案、四方法协议及离线评分器。'
        '本轮仅材料校验，未运行模型或完成方法对照。下一步接通运行器，先 W01/W05 再全体。'
        '见[协议](WITHDRAWAL_PILOT_PROTOCOL.md)与[准备报告](../runs/withdrawal_pilot_preparation_20261116/report.md)。\n\n')
    path.write_text(banner+path.read_text(encoding='utf8'),encoding='utf8')
print(f'{len(checks)} checks passed; 0 model calls; protocol and data ready.')
