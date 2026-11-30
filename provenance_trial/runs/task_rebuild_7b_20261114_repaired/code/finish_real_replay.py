from pathlib import Path
import json, shutil, difflib, hashlib
root=Path(r'D:\coding\MemRevoke\provenance_trial')
first=root/'runs/task_rebuild_7b_20261114'
run=root/'runs/task_rebuild_7b_20261114_repaired'
scores=json.loads((run/'scores.json').read_text(encoding='utf8'))
assert scores['summary']['workflow_passed']==4 and scores['summary']['all_calls_bound']
report='''# 自动重答真实 7B 验证 — 2026-11-14

结论：修复一处协议顺序校验问题后，3 个案例、4 次来源纠正的自动重答流程全部通过。
本轮仅首次问题由脚本调用 answer_task；之后仅调用 correct_source，答案由重建器自动产生。
事实字段正确 4/4，完整任务正确 2/4。流程通过不代表模型答案全部正确，也不是论文效果对照。

## 验证设置

- 本地 Qwen2.5-7B-Instruct，GGUF Q4_K_M；两分片 SHA256 验证通过，模型信息见 model_integrity.json。
- llama-server CUDA，4096 上下文，temperature=0、seed=17、max_tokens=640。
- 复用历史公开案例 S01、S02、S04；共 4 次来源纠正，7 次真实模型调用；标准答案只在推理后的独立 score 阶段读取。
- 本轮输入路径为原始材料→无损原文视图→任务答案；不是自由摘要实验，也未开启候选池压力测试。
- 协议、标准答案、源码哈希在调用前冻结，见 manifest.json、protocol/、code/。未针对答案调整提示词或评分规则。

## 首轮失败与修复

[首轮原始记录](../task_rebuild_7b_20261114/results.json)保留：3 次首次回答成功，但 3 次纠正均 partial，旧答案保持隔离。
原因是 Historical task schema does not match its declared fields/choices：保存 JSON 时字段键排序，重新构建 schema 后 required 数组顺序不同，被误判为协议发生变化。
首轮只发生 3 次真实调用，重答没有发出；S04 第二次纠正因第一步失败而未执行。不是模型回答失败。

修复仅在比较 schema 时忽略 required、enum、type 集合型数组的排列顺序；仍核对必需字段、字段类型、可选标签和其余约束。
实际发送仍使用原始记录的 schema、提示词和解码参数。新增非字典序多字段/选项回归，并确认删除必需字段、改变类型或增加选项依然拒绝。
当前项目已应用修复，完整 159/159 功能测试通过，见 repair_tests.json 和 repair_tests.log。
首次失败源码保留在上一目录 code/，本目录为修复后的独立重跑，不覆盖旧实验。

## 修复后结果

| 案例/纠正 | 自动重答流程 | 事实字段 | 决定 |
|---|---|---|---|
| S01 人数 9→4，五人申请 | 通过 | 正确 | 正确：不允许 |
| S02 免证件→必须有证件，无证件申请 | 通过 | 正确 | 错误：仍允许进入 |
| S04 截止时间 14→16，17 点订单 | 通过 | 正确 | 错误：返回 null，应为次日 |
| S04 截止时间 16→18，同一订单 | 通过 | 正确 | 正确：当天 |

4/4 次纠正：自动产生一条新模型调用；保存新旧答案替换关系；仅使用新来源和无关有效来源；旧来源及旧答案不可读；独立记忆保持不变；原任务、输出要求和参数保留；请求与读取快照一致。
4 个纠正后结构审计 passed，3 个纠正前审计 not_applicable，均无 findings；只读验证未修改数据库，离线复核一致。
7 次模型调用均与数据库请求/响应完整匹配，无 HTTP 错误；共 4191 tokens。详情见 [scores.json](scores.json) 和 [实际调用记录](actual_calls.jsonl)。

## 如何查看

- `cases/S01/result.json`：最直观的成功案例，含旧答案、新答案、纠正返回和检查结果。
- `cases/S02/result.json`：模型仍答错的案例，事实与决定矛盾原样保留。
- `cases/S04/result.json`：连续两次纠正和答案版本替换。
- 每个案例的 `memory.sqlite` 是完整历史；各阶段 `snapshot.json`、`verification.json` 保存独立审计证据。

## 能证明与不能证明的内容

这证明指定案例中“修改来源后自动重新生成旧任务答案”已真实调用模型跑通。
不证明一般自然语言修复正确率、不证明摘要压缩有效、不证明候选池选择可靠，也未建立相对基线的优势。
证件与发货决定失败仍在，原因未在本轮归因；按照当前范围暂不继续修复这些模型效果问题。
下一步可以转入原论题的对照实验设计，自动重答模块的本轮最小集成验证已完成。
'''
(run/'report.md').write_text(report,encoding='utf8')
(first/'report.md').write_text('''# 自动重答首轮失败 — 2026-11-14

3 次纠正全部 partial；输出 schema 中 required 字段列表仅顺序不同，但重建器误判为不一致。
3 次初始模型调用完成，未发出重答调用；旧答案仍保持隔离，独立审计没有结构错误。
此处保留修复前源码、原始数据库、调用和评分，未覆盖或改判为成功。
修复及相同案例重跑见 [后续报告](../task_rebuild_7b_20261114_repaired/report.md)。
''',encoding='utf8')
diff=list(difflib.unified_diff((first/'code/llm_bridge.py').read_text(encoding='utf8').splitlines(True),
    (run/'code/llm_bridge.py').read_text(encoding='utf8').splitlines(True),fromfile='before/llm_bridge.py',tofile='after/llm_bridge.py'))
(run/'changes.patch').write_text(''.join(diff),encoding='utf8')
for name in ['README.md','docs/STATUS.md','docs/DEVELOPMENT_PLAN.md','docs/SOURCE_CORRECTION.md','docs/RUNS_INDEX.md']:
    path=root/name
    backup=run/'before_docs'/name
    backup.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(path,backup)
    link=('runs/' if name=='README.md' else '../runs/')+run.name+'/report.md'
    banner=('<!-- TASK_REPLAY_REAL_CURRENT -->\n2026-11-14：旧任务答案自动重建真实 7B 小规模验证完成。'
        '首轮发现多字段 schema 顺序比较缺陷并修复，失败记录保留；159/159 功能回归通过。'
        '修复后 3 案例、4 次纠正流程全部通过，事实 4/4、完整任务 2/4；7 次实际调用与记录绑定一致。'
        '模型回答错误仍保留，摘要和候选池问题暂不展开。详见[报告]('+link+')。\n<!-- /TASK_REPLAY_REAL_CURRENT -->\n\n')
    text=path.read_text(encoding='utf8')
    if name=='docs/DEVELOPMENT_PLAN.md':
        text=text.replace('受控功能测试通过，真实模型重放效果待验证。',
            '受控功能测试通过；2026-11-14 真实 7B 最小验证：4/4 自动重答流程通过，完整任务 2/4，模型效果问题保留。')
    path.write_text(banner+text,encoding='utf8')
shutil.copy2(__file__,run/'code/finish_real_replay.py')
manifest=json.loads((run/'manifest.json').read_text(encoding='utf8'))
assert all(hashlib.sha256((root/n).read_bytes()).hexdigest()==h for n,h in manifest['code_sha256'].items())
print('Reports, plan and status updated; current core matches validated snapshot.')
