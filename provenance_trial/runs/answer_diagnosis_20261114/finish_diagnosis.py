from pathlib import Path
import json,hashlib,shutil
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
RUN=ROOT/'runs/answer_diagnosis_20261114'
BASE=ROOT/'runs/task_rebuild_7b_20261114_repaired'
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
manifest=read(RUN/'manifest.json')
scores=read(RUN/'scores.json')
follow=[json.loads(s) for s in (RUN/'followup_responses.jsonl').read_text(encoding='utf8').splitlines()]
protocol=read(RUN/'followup_protocol.json')
follow_scores=[]
for r in follow:
    text=r.get('text','')
    try:action=json.loads(text)['decision']['action']
    except (ValueError,KeyError,TypeError):action=text.strip()
    expected=protocol['expected_decisions'][r['case']+'/'+r['variant']]
    follow_scores.append({'case':r['case'],'variant':r['variant'],'action':action,'expected':expected,'correct':action==expected})
save(RUN/'followup_scores.json',follow_scores)
checks={'historical_databases_unchanged':all(sha(BASE/'cases'/c/'memory.sqlite')==h for c,h in manifest['historical_db_sha256'].items()),
        'production_code_unchanged':all(sha(ROOT/n)==h for n,h in read(BASE/'manifest.json')['code_sha256'].items()),
        'initial_protocol_unchanged':sha(RUN/'requests.json')==manifest['requests_sha256'],
        'gold_unchanged':sha(RUN/'gold.json')==manifest['gold_sha256'],
        'initial_16_responses':len(scores)==16,'followup_6_responses':len(follow)==6,
        'no_http_errors':all('error' not in r for r in scores+follow),
        'initial_outputs_schema_valid':all(r['schema_valid'] for r in scores),
        'baseline_repeat_answers_identical':all(
            next(r['answer'] for r in scores if r['case']==c and r['variant']=='baseline')==
            next(r['answer'] for r in scores if r['case']==c and r['variant']=='baseline_repeat') for c in ('S02','S04'))}
assert all(checks.values()),checks
save(RUN/'completion_checks.json',checks)
report='''# 两个重答失败案例的诊断 — 2026-11-14

结论：未发现这两例由撤回遗漏、旧答案混入或上下文溢出引起。主要证据指向模型对输入呈现和任务提示的敏感性。
同一 7B 在不同呈现/指令下可以正确作答，不能把它们直接归为模型必然不会推理；也不能宣称系统整体没有问题。
本轮只诊断，未修改生产提示词、评分、记忆库或核心代码。历史 2/4 成绩保持不变。

## 1. 静态核对

核对原始请求、数据库调用记录、读取快照、纠正来源和来源正文。两例材料均与正确的新来源一致，旧来源和旧答案没有作为输入混入。
输入请求分别约 540、562 tokens，回复 finish_reason 为 stop；没有截断，也没有容量溢出证据。
原始回答均符合 JSON 格式与字段类型，因此被当前格式检查器接受；它没有识别事实与决定的矛盾，这属于已知的语义检查能力边界。
见 [static_audit.json](static_audit.json)。原数据库以只读方式打开，前后哈希一致。

## 2. 第一轮：固定 16 次对比

同一模型、同一 temperature=0 / seed=17 / max_tokens=640，保留规则、场景和公共选项。
在两例上各做 8 次请求；调用前冻结请求和诊断方案。原请求在每例开头、结尾各执行一次，均重复出现相同错误。

| 改变项 | 证件案例 S02 | 发货案例 S04（17 点订单、16 点截止） |
|---|---|---|
| 原始请求 | 错：A，允许进入 | 错：null |
| 将视图展开为两个原始来源 | 对：B，拒绝 | 错：null |
| 保留视图，简化内层 JSON 文本包装 | 对：B | 错：null |
| 删除输入外层视图 ID/hash，保留正文 | 对：B | 错：null |
| 取消服务端 JSON schema 约束，保留题目与格式提示 | 错：null | 错：null |
| 减少输出任务，只要求决定、facts 留空 | 对：B | 错：null |
| 把是否允许式提问改为选择公共选项式提问 | 错：A | 错：null |
| 原请求再重复 | 错：A | 错：null |

所有响应均通过各自的格式检查。去掉 schema 并不能自动解决失败，不能单独归咎于格式约束。
证件案例在多个表示变化下能答对，支持输入表示敏感；这些变化还会影响 token 序列和长度，尚未唯一确定是 JSON 嵌套、元数据还是其他 token 效应。
仅要求决定时事实提取负担也减少，不能作为完整任务提升记分。实验性输入未写入记忆库，不代表已经部署新的来源格式。

## 3. 补充：固定 6 次诊断

第一轮结束后追加并单独记录方案：发货案例更改到达时间、简化整个任务，以及两例替换系统任务提示。属于观察失败后的探索性排查。

- 保留原材料、问题、schema、模型参数，只把系统提示改成简短英文规则应用指令：证件和发货两例均给出正确 B，事实仍正确。
- 原提示下仅改变发货到达时间：15:00→A（正确）；16:00→B（错误，应为 A）；19:00→null（错误，应为 B）。
- 发货材料以简短普通文本呈现，只问 17 点订单应选择 A/B：回答 B（正确）。该设置同时改变多个因素，只说明模型在简化任务下能解此例。

系统提示改写同时改变语言、措辞、长度和强调点，不能把改进归因于单个句子。一个可能解释是原提示强调逐字段提取及缺失填 null，模型没有稳定地将条件规则应用到决定；这仍是待验证假设。
边界时刻答错与超过截止时间不作答也表明原设置存在条件判断不稳定，不能说换一个包装就解决了所有问题。

## 4. 模块归属与后续建议

| 模块 | 本轮判断 |
|---|---|
| 来源纠正、撤回、版本依赖 | 这两例未发现材料传递或隔离错误；不推广到所有任务 |
| 材料呈现（原文视图包装） | 证件案例对呈现敏感，是需要验证的模型接口设计因素 |
| TaskClient 的系统任务提示与模型判断 | 更明确的规则应用提示可改变两例结果，但语言和措辞因素尚未分离 |
| 输出格式验证器 | 正常检查格式，但不能排除语义错误；当前能力边界未改变 |

下一步若要修复，应先把“提取来源事实”和“根据事实/规则推导决定”的任务要求写清楚，再在全新独立场景与边界/缺失材料上验证。
不能直接删除所有 null：缺少材料时仍应允许未知；也不能全局取消 schema，因为本轮没有显示取消就有效。
不建议据此换大模型或把证件/发货答案写死到系统。若保持当前冻结版本开展对照，也必须保留这些失败并说明模型接口的限制。

## 5. 证据与限制

共 22 次真实调用，无 HTTP 错误；初始 16 次均满足输出格式。仅两例、单模型、固定参数，属于定位实验，不能计算通用准确率提升。
没有独立测试集，也没有实现通用语义验证器。本轮不需要重新运行功能回归，因为没有更改生产代码。

- [初始请求与变量](requests.json)、[诊断协议](manifest.json)、[原始响应](responses.jsonl)、[逐项评分](scores.json)。
- [补充协议](followup_protocol.json)、[补充请求](followup_requests.json)、[补充响应](followup_responses.jsonl)、[补充评分](followup_scores.json)。
- [完成检查](completion_checks.json)：生产核心和历史数据库均未改变，原始失败没有覆盖。
'''
(RUN/'report.md').write_text(report,encoding='utf8')
for rel in ('docs/STATUS.md','docs/RUNS_INDEX.md'):
    path=ROOT/rel; backup=RUN/'before_docs'/rel
    backup.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(path,backup)
    banner=('2026-11-14 两个失败案例已完成诊断：22 次真实调用，证件案例对输入呈现敏感；'
        '替换规则应用任务提示后两例可答对，但发货边界错误仍保留，无法归因到单一因素。'
        '未修改生产代码或历史 2/4 结果。详见[诊断报告](../runs/answer_diagnosis_20261114/report.md)。\n\n')
    path.write_text(banner+path.read_text(encoding='utf8'),encoding='utf8')
shutil.copy2(__file__,RUN/'finish_diagnosis.py')
print(json.dumps(checks,ensure_ascii=False))
