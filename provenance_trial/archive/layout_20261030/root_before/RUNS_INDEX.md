> 本目录是 D 盘独立修复版 phase2_repaired_project。父目录原主线未覆盖。本轮结果见 [修复报告](runs/phase2_repair_review_20261027/report.md)，交付及 D 盘回归见 [交付记录](runs/phase2_repair_review_20261027/DELIVERY_STATUS.md)。

# runs 目录索引

2026-10-27 整理。当前保留四组主要证据：

| 目录 | 用途 |
|---|---|
| [trial_verified](runs/trial_verified/report.md) | 基础来源追踪、撤回与重建的固定案例 |
| [llm7b_verified](runs/llm7b_verified/report.md) | 一个真实 7B 案例，5 次调用及原始记录 |
| [risk_functional_verified](runs/risk_functional_verified/report.md) | 风险规则与临时限制的功能演示 |
| [baseline_20261027_153522_893836](runs/baseline_20261027_153522_893836/report.md) | 冻结版本、43 项逐项测试日志及历史复核 |

## 已归档的重复或临时记录

- trial_001、trial_20261020_185157_310685：早期固定案例运行，检查项目与保留的基础案例相同，没有额外模型调用。
- cli_export_verified、cli_verified.sqlite：早期命令行增删改查与导出的临时记录。

永久删除命令被环境自动审批拒绝，因此采用可恢复归档，未永久删除。
归档位置：`archive/runs_cleanup_20261027/`。
[归档清单和文件哈希](archive/runs_cleanup_20261027/manifest.json)记录了原路径、目标路径及核对结果。

四组保留证据的文件哈希在整理前后相同。冻结快照中的旧文档保持原样，可能仍提到当时的早期运行路径。


## 2026-10-27 阶段二及修复重验

- `phase2_20261027_run01/`：旧服务 CUDA 环境失败记录，不计效果样本。
- `phase2_20261027_run02/`：修复前真实模型开发验证，处理后任务 5/12。
- `phase2_20261027_run03/`：修复后同一 12 例，处理后任务 11/12。
- `phase2_repair_guards_20261027/`：8 个补充开发回归，摘要后 7/8。
- `phase2_repair_review_20261027/`：新旧对照、118 次调用审计、残余问题与交付记录。

上述运行在 C 盘副本执行并归档到 D；阶段一基线仍是 `baseline_20261027_153522_893836/`。不要用本轮分数替换旧结果。
