2026-11-17：五案例撤回对照已执行完毕（20261116 批次），20/20 技术分支检查通过，38 次真实调用。重建有效事实 14/14，但完整任务仅 1/5，原文参考 0/5；失败与全部成本保留，不能宣称稳定端到端收益。下一步宜用其他模型交叉验证，暂不继续调提示词。见[报告](../runs/withdrawal_pilot_20261116/report.md)。

2026-11-16：撤回核心对照试运行材料已准备：5 个固定案例、独立标准答案、四方法协议及离线评分器。本轮仅材料校验，未运行模型或完成方法对照。下一步接通运行器，先 W01/W05 再全体。见[协议](WITHDRAWAL_PILOT_PROTOCOL.md)与[准备报告](../runs/withdrawal_pilot_preparation_20261116/report.md)。

2026-11-16 清理：两处无有效实验结果的旧运行已压缩校验归档并从 runs 移除；有效实验、模型失败证据和历史源码快照保留。见[清理报告](../archive/runs_cleanup_20261116/report.md)。

2026-11-16：已实现可选任务提示 rule_application_v2；24 次真实调用中旧失败改善 1 项，但新案例完整正确从 8/10 降为 6/10，未知决定有退步，未达到替换标准。默认仍为 legacy_v1，历史任务重放保留原提示。最终 161/161 功能回归通过。详见[验证报告](../runs/task_prompt_20261116/report.md)。

2026-11-14 两个失败案例已完成诊断：22 次真实调用，证件案例对输入呈现敏感；替换规则应用任务提示后两例可答对，但发货边界错误仍保留，无法归因到单一因素。未修改生产代码或历史 2/4 结果。详见[诊断报告](../runs/answer_diagnosis_20261114/report.md)。

<!-- TASK_REPLAY_REAL_CURRENT -->
2026-11-14：旧任务答案自动重建真实 7B 小规模验证完成。首轮发现多字段 schema 顺序比较缺陷并修复，失败记录保留；159/159 功能回归通过。修复后 3 案例、4 次纠正流程全部通过，事实 4/4、完整任务 2/4；7 次实际调用与记录绑定一致。模型回答错误仍保留，摘要和候选池问题暂不展开。详见[报告](../runs/task_rebuild_7b_20261114_repaired/report.md)。
<!-- /TASK_REPLAY_REAL_CURRENT -->

<!-- TASK_REBUILD_CURRENT -->
2026-11-11：已补上旧任务答案自动重建器。启用 `--llm` 或传入 `builders_for` 后，恢复已记录的问题、字段、选项、提示词和生成参数，使用当前有效材料重新回答并建立新旧版本关系。新增 16 项针对性测试，完整 158/158 项回归通过；本轮使用受控模型响应验证机制，未新增真实 7B 效果实验。历史记录缺失、损坏、服务失败或输出不合格时仍保持隔离。旧模型回答错误、摘要回退和候选池限制不属于本轮已解决项。 详见[修复报告](../runs/task_rebuild_20261111/report.md)。
<!-- /TASK_REBUILD_CURRENT -->

> 最新：[`source_correction_7b_20261110`](../runs/source_correction_7b_20261110/report.md) — 4 个流程、5 次纠正、28 次真实调用；机制通过，纠正后任务 3/5（raw 4/5），原始失败保留。

> 最新：[`source_correction_20261110`](../runs/source_correction_20261110/report.md) — 整条来源纠正与下游重建；15 项新测试、142 项完整回归和持久化示例通过。本轮无真实模型调用。

> 最新：[`validation_20261110`](../runs/validation_20261110/report.md) — 三项缺陷验证与检索修复；127 项测试、96 个任务分支、278 次调用。成功、失败、成本和边界均保留。

<!-- PHASE4_CURRENT -->
[2026-10-31 修复与验证](../runs/phase4_20261031/report.md)：原24＋新12个外部 family，两解码配置、四方案、容量回归；所有失败、原始响应、冻结输入及审计保留。
<!-- /PHASE4_CURRENT -->

# 运行与验证记录索引

2026-10-31 更新。当前程序从项目根目录运行。

| 目录 | 内容 |
|---|---|
| [phase3_20261031](../runs/phase3_20261031/report.md) | 外部案例双配置、六方案、风险/误报与容量实验，含成本与只读审计 |
| [layout_classified_20261030](../runs/layout_classified_20261030/report.md) | 分类后的入口、功能测试、文档链接、路径及权限遗留记录 |
| [baseline_20261030_165726_304814](../runs/baseline_20261030_165726_304814/report.md) | 分类后的冻结副本：57/57 项测试、两项固定演示及 24/24 一致性检查 |
| [layout_20261030](../runs/layout_20261030/report.md) | 本次合并、哈希核对、根目录测试与清理 |
| [frozen_validation_20261027](../runs/frozen_validation_20261027/run_01/report.md) | 16 个新合成案例初步方法对照；原实验在 C 盘执行 |
| [phase2_repair_review_20261027](../runs/phase2_repair_review_20261027/report.md) | 第二阶段修复前后对照与残余失败 |
| [phase2_20261027_run03](../runs/phase2_20261027_run03/report.md) | 修复后原 12 例，完整任务 11/12 |
| [phase2_repair_guards_20261027](../runs/phase2_repair_guards_20261027/summary.json) | 8 个补充开发回归 |
| [phase2_20261027_run02](../runs/phase2_20261027_run02/report.md) | 修复前原 12 例，完整任务 5/12 |
| [baseline_20261027_153522_893836](../runs/baseline_20261027_153522_893836/report.md) | 阶段一冻结版本与 43 项测试 |
| [risk_functional_verified](../runs/risk_functional_verified/report.md) | 风险规则和门控的功能演示 |
| [llm7b_verified](../runs/llm7b_verified/report.md) | 早期单案例 5 次真实模型调用 |
| [trial_verified](../runs/trial_verified/report.md) | 基础固定案例 |

[phase2_20261027_run01 已归档](../archive/runs_cleanup_20261116/phase2_20261027_run01.zip)：环境失败，无有效模型输出，不计效果样本。
[layout_20261028 已归档](../archive/runs_cleanup_20261116/layout_20261028.zip)：未完成的整理尝试，仅权限错误日志，不计合并成功。

历史实验输出、评分和快照保留原样。旧交付说明中的 C 盘或嵌套目录指当时状态；本次整理不改变既有实验结论。
目录备份在 `archive/layout_20261030/`；更早的代码及测试归档继续保留。
