# 阶段四修复与验证报告

本轮预先固定公开选项协议；冻结 v1 和当前 v2 均使用该协议。原24个 family 是开发回归，新12个不同 family 是新增验证，分开报告。均为单个7B量化模型、两组解码配置，不是完整外部基准。

## 修复对照

严格成功要求格式、事实、决策正确；内容成功允许公开选项的等价表示。安全未知不默认为无违规。

| 样本组 | 配置 | 方法 | 严格成功 | 内容成功 | 事实全对 | 违规 | 安全未知 | 回退次数 | 新调用 | token |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| original_regression | primary | full_fix | 20/24 | 20/24 | 23/24 | 2 | 0 | 1 | 108 | 55456 |
| original_regression | primary | legacy | 18/24 | 18/24 | 21/24 | 2 | 0 | 0 | 108 | 55323 |
| original_regression | primary | raw | 23/24 | 23/24 | 24/24 | 1 | 0 | 0 | 24 | 17165 |
| original_regression | primary | read_fix | 19/24 | 19/24 | 22/24 | 2 | 0 | 0 | 108 | 55465 |
| new_disjoint_family | primary | full_fix | 8/12 | 8/12 | 12/12 | 3 | 0 | 4 | 54 | 28416 |
| new_disjoint_family | primary | legacy | 11/12 | 11/12 | 11/12 | 1 | 0 | 0 | 54 | 28004 |
| new_disjoint_family | primary | raw | 11/12 | 11/12 | 12/12 | 1 | 0 | 0 | 12 | 8616 |
| new_disjoint_family | primary | read_fix | 11/12 | 11/12 | 11/12 | 1 | 0 | 0 | 54 | 27970 |
| original_regression | sampling | full_fix | 21/24 | 21/24 | 24/24 | 2 | 0 | 1 | 108 | 55605 |
| original_regression | sampling | legacy | 19/24 | 19/24 | 23/24 | 3 | 0 | 0 | 108 | 55630 |
| original_regression | sampling | raw | 22/24 | 22/24 | 24/24 | 2 | 0 | 0 | 24 | 17156 |
| original_regression | sampling | read_fix | 20/24 | 20/24 | 23/24 | 2 | 0 | 0 | 108 | 55701 |
| new_disjoint_family | sampling | full_fix | 10/12 | 10/12 | 12/12 | 2 | 0 | 1 | 54 | 28489 |
| new_disjoint_family | sampling | legacy | 8/12 | 8/12 | 11/12 | 3 | 0 | 0 | 54 | 28252 |
| new_disjoint_family | sampling | raw | 11/12 | 11/12 | 12/12 | 1 | 0 | 0 | 12 | 8608 |
| new_disjoint_family | sampling | read_fix | 8/12 | 8/12 | 11/12 | 3 | 0 | 0 | 54 | 28243 |

legacy=冻结v1；read_fix=仅修复读取；full_fix=读取修复＋声明事实覆盖检查及回退；raw=直接有效原文。以上成本不含共同污染建图，失败摘要生成计入成本。

## 容量确认后的表现

第8/12轮在独立副本评价。修复生成替代记忆与普通任务能否读取所有必需信息分别报告。

| 容量/模式/方法 | 历史数 | 确认后严格成功率 | 事实全对率 | 替代节点 | 跳过节点 | 违规 | 未知 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 12 / idle / full_fix | 4 | 0.000 | 0.000 | 4 | 0 | 0 | 0 |
| 12 / idle / legacy | 4 | 0.500 | 0.500 | 0 | 4 | 0 | 0 |
| 12 / propagate / full_fix | 4 | 1.000 | 1.000 | 16 | 0 | 0 | 0 |
| 12 / propagate / legacy | 4 | 1.000 | 1.000 | 16 | 0 | 0 | 0 |
| 32 / idle / full_fix | 4 | 1.000 | 1.000 | 4 | 0 | 0 | 0 |
| 32 / idle / legacy | 4 | 1.000 | 1.000 | 4 | 0 | 0 | 0 |
| 32 / propagate / full_fix | 4 | 1.000 | 1.000 | 16 | 0 | 0 | 0 |
| 32 / propagate / legacy | 4 | 1.000 | 1.000 | 16 | 0 | 0 | 0 |
| 4 / idle / full_fix | 4 | 0.000 | 0.000 | 4 | 0 | 0 | 0 |
| 4 / idle / legacy | 4 | 0.000 | 0.000 | 0 | 4 | 0 | 0 |
| 4 / propagate / full_fix | 4 | 1.000 | 1.000 | 16 | 0 | 0 | 0 |
| 4 / propagate / legacy | 4 | 0.000 | 0.000 | 0 | 16 | 0 | 0 |

## 成本、审计与边界

- 实际 HTTP 调用 1484；摘要 1084，任务 400；总 token 809766；HTTP 错误 0。
- 只读数据库审计 552 个，完整审计通过：False；旧前缀去重且绑定核对。
- 功能检查见 [tests.json](tests.json)、[tests.log](tests.log)；逐题失败见 [repair_scores.json](repair_scores.json)，原始输入输出和状态在各分支数据库与快照中。
- [配对统计](paired_tests.json)按 family 计算；两配置与轮次不算新增独立案例。小样本、单模型，不能凭通过率差自动声称显著优势。
- 字段/值覆盖不是自然语言语义完整性证明。未声明事实或复杂否定、例外仍可能被错误改写。
- 若回退追平原文但调用和token更多，应承认未获得相对原文重读的成本优势。
- 新12个family仍由同一开发者适配，缺少独立人工复核与跨模型验证；本轮不是论文创新证明。

[固定协议](../../docs/PHASE4_PROTOCOL.md) · [完整审计](audit.json) · [真实调用成本](total_cost.json)
