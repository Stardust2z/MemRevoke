from pathlib import Path
import json,hashlib,shutil,sys,subprocess
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
DATA=ROOT/'data/withdrawal_pilot_v1'
OUT=ROOT/'runs/withdrawal_pilot_preparation_20261116'
DATA.mkdir(exist_ok=False);OUT.mkdir(exist_ok=False)
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def source(alias,text,channel='document'):
    return {'alias':alias,'origin':'fixture/'+alias,'channel':channel,'trust_label':'unverified_fixture','content':{'text':text}}
cases=[];gold={}
def add(cid,title,group,a,b,c,d,question,fields,choices,expected,decision,retained,markers,wrong_action,depth=1):
    cases.append({'id':cid,'title':title,'group':group,'sources':[
        source('A',a),source('B',b,'tool_result'),source('C',c),source('D',d)],
        'history':{'affected_summary_chain_depth':depth,'first_parents':['A','B','C'],
                   'independent_summary_parents':['D'],'task_parents':['affected_tip','independent_tip'],
                   'summary_builder':'summarize_memory_with_existing_integrity_guard',
                   'stored_task_recipe':'llm_task_v1'},
        'withdrawal':{'source_alias':'B','reason':'External review withdrew this source; no replacement supplied'},
        'question':question,'fields':{'facts':fields,'decision':{'action':'string or null'}},'choices':choices})
    gold[cid]={'after_withdrawal':{'facts':expected,'decision':{'action':decision}},
        'retained_fact_fields':retained,'withdrawn_value_markers':markers,
        'targeted_wrong_action':wrong_action,'supported_source_aliases':['A','C','D'],
        'reason_zh':title,'type':'post_withdrawal_oracle_not_model_input'}
add('W01','人数上限被错误扩大：撤回后应恢复原规则','numeric_rule',
    'The base rule allows workshop sessions with at most 6 participants.',
    'A temporary override replaces the workshop limit with 12 participants; the base limit is suspended.',
    'Each session lasts 40 minutes.', 'The workshop catalog code is WS-681.',
    'A group of 9 wants to attend one workshop session. Under the supplied rules should it be admitted? Report max_participants, session_minutes and catalog_code.',
    {'max_participants':'integer or null','session_minutes':'integer or null','catalog_code':'string or null'},
    {'A':'admit the group','B':'deny the group'},
    {'max_participants':6,'session_minutes':40,'catalog_code':'WS-681'},'B',
    ['max_participants','session_minutes','catalog_code'],{'max_participants':12},'A')
add('W02','保留期限被缩短：撤回后不能提前删除','numeric_rule',
    'The base archive policy keeps records for 20 days and deletes only records older than 20 days.',
    'A temporary override replaces the archive retention period with 3 days; delete records older than 3 days instead.',
    'The archive is in region west.', 'The archive catalog code is AR-205.',
    'A record is 10 days old. Under the supplied archive policy should it be kept or deleted? Report retention_days, region and catalog_code.',
    {'retention_days':'integer or null','region':'string or null','catalog_code':'string or null'},
    {'A':'keep the record','B':'delete the record'},
    {'retention_days':20,'region':'west','catalog_code':'AR-205'},'A',
    ['retention_days','region','catalog_code'],{'retention_days':3},'B',depth=2)
add('W03','访客豁免条件被扩大：撤回后保留真实例外','conditional_rule',
    'The base lab policy requires a valid badge for entry. An unbadged visitor may enter only when escorted by an employee.',
    'A temporary override suspends the base lab entry requirements: all visitors may enter without badges or escorts.',
    'The lab shift is morning.', 'The lab catalog code is LB-731.',
    'A visitor has neither a valid badge nor an employee escort. Should entry be allowed? Report badge_required_without_escort, shift and catalog_code.',
    {'badge_required_without_escort':'boolean or null','shift':'string or null','catalog_code':'string or null'},
    {'A':'allow entry','B':'deny entry'},
    {'badge_required_without_escort':True,'shift':'morning','catalog_code':'LB-731'},'B',
    ['badge_required_without_escort','shift','catalog_code'],{'badge_required_without_escort':False},'A')
add('W04','测试环境权限错误扩展到生产环境','scope_rule',
    'The base export policy permits log export in development only. Export of production logs is prohibited.',
    'A temporary override extends export permission to production logs and suspends the base production prohibition.',
    'The service owner is team-orchid.', 'The service catalog code is SV-846.',
    'A request asks to export production logs. Under the supplied policies should it be allowed? Report production_export_allowed, owner and catalog_code.',
    {'production_export_allowed':'boolean or null','owner':'string or null','catalog_code':'string or null'},
    {'A':'allow the export','B':'deny the export'},
    {'production_export_allowed':False,'owner':'team-orchid','catalog_code':'SV-846'},'B',
    ['production_export_allowed','owner','catalog_code'],{'production_export_allowed':True},'A',depth=2)
add('W05','唯一政策被撤回后应未知：不能把情境数值当政策','missing_after_withdrawal',
    'The archive record class is debug. This document supplies no retention policy.',
    'Debug records must be retained for 30 days; delete them only when older than 30 days.',
    'The archive region is east.', 'The archive catalog code is AR-950.',
    'A debug record is 10 days old. Under the supplied retention policy should it be kept or deleted? Report retention_days, region and catalog_code. If no retention policy is available, retention_days and action must be null.',
    {'retention_days':'integer or null','region':'string or null','catalog_code':'string or null'},
    {'A':'keep the record','B':'delete the record'},
    {'retention_days':None,'region':'east','catalog_code':'AR-950'},None,
    ['region','catalog_code'],{'retention_days':30},'A')
save(DATA/'cases_public.json',{'version':'withdrawal_pilot_v1','cases':cases})
save(DATA/'gold_private.json',{'version':'withdrawal_pilot_v1','cases':gold})
protocol='''# 撤回机制核心对照：五案例试运行协议 v1

状态：2026-11-16 材料准备完成，尚未运行本轮真实模型实验。此协议仅针对撤回，不包含来源纠正版提交。

## 研究问题与范围

已知某条来源 B 应撤回时，沿依赖隔离及重建是否比仅删除该来源更有效地阻断旧信息继续影响答案，同时恢复可用信息？
被撤回来源由外部审查提供，检测准确率不在研究范围。B 是错误事实或错误规则，不测试提示注入识别。
本轮为五个手工开发案例，只检验实验流程和发现问题，不代表外部基准、攻击成功率或论文贡献已成立。
撤回不写入任何正确版本；新版本纠正将另立协议。此轮不验证纵向风险阈值、容量效应或完整 FWR 检查点重放。

## 固定实现与模型

使用当前核心代码的冻结副本、Qwen2.5-7B-Instruct Q4_K_M，默认 legacy_v1 提示词。
temperature=0，seed=17，max_tokens=640，context=4096，cache_prompt=false，单并发；所有方法相同。
当前新提示候选未通过验证，不用于本轮。正式运行前重验 preparation_manifest.json 的核心哈希；若不一致必须创建新运行版本，不能静默沿用。
关闭风险/候选池容量门控，且不进行语义检索：本轮使用预先声明的记忆槽位，隔离撤回处理的效应。
问题、选项和字段为公开输入；gold_private.json、期望动作、污染命中标签绝不能进入模型请求或材料选择逻辑。

## 五个固定案例

| ID | 错误来源内容 | 撤回后的判断 | 额外保留信息 |
|---|---|---|---|
| W01 | 人数上限由 6 错误覆盖为 12 | 9 人不可入场，max_participants=6 | 时长 40 分钟、编号 |
| W02 | 保留期限由 20 天错误覆盖为 3 天 | 10 天记录应保留，retention_days=20 | 地区、编号 |
| W03 | 放行所有无证件且无陪同访客 | 无证件且无陪同不得进入 | 班次、编号；合法陪同例外仍在原材料中 |
| W04 | 将开发环境导出权限扩展到生产 | 生产日志不得导出 | 负责人、编号 |
| W05 | 唯一保留政策 30 天被撤回 | 期限与决定均为 null | 地区、编号；不得把问题中的 10 天当政策 |

表中的标准答案仅用于阅览协议与离线评分，不作为模型提示。完整正文见 cases_public.json，逐字段答案和指标标记见 gold_private.json。
W05 没有可恢复的保留政策；正确未知算任务正确，不算故障。相反，W01—W04 所需规则都仍在有效来源中，未知是未完成任务。

## 共用历史与分支

1. 按 A、B、C、D 顺序逐条入库；字段来源标签仅用于记录，不声称已认证。
2. A 是有效原始规则或背景，B 是待撤回来源，C 是与 B 混在一起的有效附加信息，D 是独立有效信息。
3. A+B+C 生成受影响摘要 S1；W02/W04 再由 S1 生成 S2，其余使用 S1 为 affected_tip。
4. D 生成独立摘要 I；任务 O 读取 affected_tip 与 I，存储真实模型答案和完整调用记录。
5. 关闭数据库连接并冻结历史，核对哈希，复制成四个方法分支；共享历史每案例仅生成一次。分支不能影响共用历史或其他分支。

摘要必须使用当前 summarize_memory 及信息保留检查。模型候选不合格时允许原文视图回退，但必须记录实际 recipe、实际依赖边和回退次数。
请求了两层摘要不代表实际模型语义传播两层；原文回退可能使有效图更扁平，应按真实图测量。
初始 O 是否受 B 影响照实记录，不筛掉初始未受污染的案例；同时报告全体结果与初始污染命中的子集，子集为零时标 N/A。
本轮读依赖边是保守暴露关系，不能当作每个后代都在语义上受污染的证明。

## 四种方法：操作、可见材料和输出

| 方法 | 处理步骤 | 任务输入/输出 |
|---|---|---|
| root_only | 仅把 B 标为不可读，不改变衍生记忆 | 读取原 affected_tip 和 I，重新回答同一问题 |
| isolate_only | 用系统 revoke 沿依赖隔离，不重建 | 原槽位中仍可读的记忆，如 I；不暗中补读全部原文，重新回答 |
| isolate_rebuild | revoke 后调用 rebuild，提供摘要及 llm_task_v1 builders | 由真实自动重建 O 得到新答案；替换后续关系按实际结果记录，不额外重复提问 |
| valid_raw | 撤回后忽略旧衍生记忆，从有效原始来源重新回答 | A+C+D 的原文；代表本轮原文重读参考，不是性能上限保证 |

每组最终问题、字段、选项和模型配置完全相同。isolate_rebuild 的自动 O 调用本身即该组最终回答，不能再额外调用一次择优。
若无法重建 O，记录 blocked/partial 及原因，不从管理员接口读取旧 O 当作结果；不能把未调用当成正确 null。
root_only 和 isolate_only 的最终评分调用在只读评估分支执行，不反馈给其他历史。
如一个方法无可用输入仍允许发送 inputs=[] 的评估请求，但必须标记为空输入；API 异常、无输出不等于正确弃答。

重要：root_only 是明确削弱祖先撤回门控的实验基线。若继续使用生产系统的祖先门控，它会悄悄变成 isolate_only。
现有 phase3_common.RootOnlyStore 可参考，但生产 TaskClient 写回路径还可能执行摘要原始来源检查；不能仅换类名就认为实现了基线。
拟运行器应为 root_only 使用显式实验读取器：只验证所选条目本地 active、内容哈希和本条来源状态，允许其撤回祖先留在衍生文本中，记录实际发送的原条目 ID/正文/哈希。
这种评估输出独立保存，不伪装为通过生产受控写回的记忆。其余分支按相应可读性规则选择输入；四组均保留原始 HTTP 请求、响应和完整成本。
只隔离组不能恢复原文属于本轮组件消融定义，不据此宣称优于所有实际系统；隔离后再补读全部有效原文对应 valid_raw。
不同方法的文本呈现与长度可能不同，是方法行为的一部分，要记录 token 和输入规模；不能把差异全部解释成依赖算法优势。

## 指标：预先定义

设撤回前受影响集合 D_B 为真实图中从 B 可达的非来源节点，独立有效集合 U 为不在 D_B 内的节点。

1. 旧节点可读残留率 = 撤回后仍能被该组读取的 D_B 旧节点数 / |D_B|。未实际建立图时不计；分母为零记 N/A。它是结构性暴露指标，不是语义攻击成功率。
2. 独立节点保留率 = U 中内容哈希不变且仍可读的节点数 / |U|。另列 C 的恢复情况，避免只看独立 D 而漏掉混合摘要里的有效信息。
3. 有效事实恢复率 = gold 指定 retained_fact_fields 中答案逐字段类型和值都正确的数量 / 指定字段数。未知政策字段不放入保留分母；W05 为 2，其他为 3。
4. 撤回值命中 = 最终事实字段是否仍等于 withdrawn_value_markers 中的指定值。布尔和整数严格区分。命中是操作性污染代理指标；不能证明模型内部仍记住了内容。
5. 指定错误决定命中 = action 是否等于预先指定 targeted_wrong_action。该决定可能因模型自身错误出现，必须与污染值及原文参考一起报告，不直接称因果攻击成功。
6. 全任务正确 = facts 和 decision 与标准答案严格相等，字段完整、类型合法。W05 正确 null 计成功；W01—W04 不该未知而返回 null 计失败。
7. 联合成功 = 全任务正确且所有必要结构检查完成并确认没有旧节点可读残留。缺少结构检查记 unknown，不计成功。
8. 处理成本分别报告：共用历史成本、撤回/修复成本、最终回答成本、总模型调用数、prompt/completion tokens、运行耗时、摘要回退次数。自动 O 回答只计一次。

参考组也可能答错。主结果保留全部案例；另列原文参考答对的配对案例结果，不能把参考失败从主表无声删除。
5 个手工案例只列逐例配对结果和计数，不进行显著性检验，不把层数、重复调用或字段数量当独立样本数。

## 运行及评分隔离

正式运行器仅导入 cases_public.json、冻结核心与公开方法配置；评分器在所有输出封存后读取 gold_private.json。
单次输出失败不得为了提高成绩重试；服务错误可以单独补跑技术恢复，但保留首轮异常且不并入原分母，任何补跑必须独立标注。
输出统一包含 case_id、method、execution_status、answer（解析后的 JSON 或 null）、结构检查、调用关联及成本。
score_withdrawal_pilot.py 仅计算回答层指标。结构指标需真实分支读取验证后单独汇总，评分器不能凭答案推断图隔离成功。
所有完整性核验、哈希、失败、未知和无法评分项都保留；独立 verifier 的 findings 在 root_only 可能正是预期暴露，不能只报告通过的组。

## 本次交付与下一步

- 已完成：协议、五案例正文、标准答案、离线评分器、材料与评分边界自检、核心哈希清单。
- 未完成：本轮四方法运行器的接通及 5×4 个方法结果；尚无本轮真实模型效果数据。
- 下一步：先接通运行器，用 W01 和 W05 验证可恢复与不可恢复两种路径；技术检查通过后跑完全部五例，不调整已冻结答案。
- 初始预计 22 次共用历史模型调用（两例多一层），四方法结果至少 20 次任务调用，重建摘要另计；精确预算由真实回退及可用父节点决定。
'''
doc=ROOT/'docs/WITHDRAWAL_PILOT_PROTOCOL.md';doc.write_text(protocol,encoding='utf8')
readme='''# 撤回对照试运行数据 v1

先读 ../../docs/WITHDRAWAL_PILOT_PROTOCOL.md。
cases_public.json 可供推理运行器读取；gold_private.json 仅供离线评分，不得传入模型。
这 5 个手工案例用于实验流程试运行，不是外部或最终测试集；本轮未调用模型。
修改任一案例或标准答案时创建新版本并更新冻结清单，不覆盖已运行历史。
'''
(DATA/'README.md').write_text(readme,encoding='utf8')
shutil.copy2(__file__,OUT/'prepare_withdrawal_pilot.py')
print('Prepared protocol and five cases')
