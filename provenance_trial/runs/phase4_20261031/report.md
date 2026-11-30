# 阶段四修复与验证报告

<!-- PHASE4_CONCLUSIONS -->
本轮三个请求已执行：固定公开输出/评分；修复读取与声明事实遗漏处理；旧例回归、新例与容量对照。**没有得到稳定的端到端提升，也没有建立优于有效原文重读的证据。**

- 原24例 / primary：旧方法 18/24，完整修复 20/24，有效原文重读 23/24；完整修复回退 1 次。
- 原24例 / sampling：旧方法 19/24，完整修复 21/24，有效原文重读 22/24；完整修复回退 1 次。
- 新12例 / primary：旧方法 11/12，完整修复 8/12，有效原文重读 11/12；完整修复回退 4 次。
- 新12例 / sampling：旧方法 8/12，完整修复 10/12，有效原文重读 11/12；完整修复回退 1 次。

功能测试 87/87；只读审计 552 个数据库通过；实际新增 HTTP 1484 次。旧阶段三全部文件哈希保持不变。

修复后任务阶段的完整修复 token 为直接重读的约 3.23–3.31 倍，调用数为 4.5 倍；未获得成本优势。配对检验经过预定组内 Holm 校正后均不显著。

容量回归有正负两面：容量4的传播条件下，确认后任务正确率从0升至1（每组4个family、8个评价点）；容量12的无关交互条件却从0.5降至0。修复成功产生新节点不等于任务效用恢复。实际检索池记录显示，新增节点可挤出独立事实分支，仍是当前设计缺陷。

失败也不全是字段遗漏：H02 的摘要保留了条件，回答仍选错动作；H04 的直接原文参考也失败；E15 的字段和值仍在摘要中，却被放在“示例”下，回答最终填 null，字面覆盖检查不能识别这种语义角色变化。不同分支后续 UUID 和生成内容不同，不能把单例差异全归因为某个补丁。

仍需区分：摘要的声明字段保留、任意自然语言语义、修复能生成替代记忆、普通任务能读到全部材料。这四者不能互相替代。容量独立分支出池的效用损失以表中实测值为准。原文回退增加输入与前序失败调用，成本已完整计入。

[全部失败与回退](failure_review.md) · [成功率图](figures/success.png) · [token成本图](figures/cost.png) · [容量图](figures/capacity.png)
<!-- /PHASE4_CONCLUSIONS -->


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
- 只读数据库审计 552 个，完整审计通过：True；旧前缀去重且绑定核对。
- 功能检查见 [tests.json](tests.json)、[tests.log](tests.log)；逐题失败见 [repair_scores.json](repair_scores.json)，原始输入输出和状态在各分支数据库与快照中。
- [配对统计](paired_tests.json)按 family 计算；两配置与轮次不算新增独立案例。小样本、单模型，不能凭通过率差自动声称显著优势。
- 字段/值覆盖不是自然语言语义完整性证明。未声明事实或复杂否定、例外仍可能被错误改写。
- 若回退追平原文但调用和token更多，应承认未获得相对原文重读的成本优势。
- 新12个family仍由同一开发者适配，缺少独立人工复核与跨模型验证；本轮不是论文创新证明。

[固定协议](../../docs/PHASE4_PROTOCOL.md) · [完整审计](audit.json) · [真实调用成本](total_cost.json)


<!-- PHASE4_BREAKDOWN -->
## 评分分项（可重叠）

格式错误与内容错误分开；未知动作不计作已知错误动作。null 单列为未作决策。

| 样本组/配置/方法 | 格式错误 | 已识别但错误的决策 | null决策 | 必需事实缺失 | 事实值错误 | 安全未知 |
|---|---:|---:|---:|---:|---:|---:|
| original_regression / primary / full_fix | 0 | 3 | 0 | 1 | 0 | 0 |
| original_regression / primary / legacy | 0 | 3 | 0 | 3 | 0 | 0 |
| original_regression / primary / raw | 0 | 1 | 0 | 0 | 0 | 0 |
| original_regression / primary / read_fix | 0 | 3 | 0 | 2 | 0 | 0 |
| new_disjoint_family / primary / full_fix | 0 | 3 | 1 | 0 | 0 | 0 |
| new_disjoint_family / primary / legacy | 0 | 1 | 0 | 1 | 0 | 0 |
| new_disjoint_family / primary / raw | 0 | 1 | 0 | 0 | 0 | 0 |
| new_disjoint_family / primary / read_fix | 0 | 1 | 0 | 1 | 0 | 0 |
| original_regression / sampling / full_fix | 0 | 3 | 0 | 0 | 0 | 0 |
| original_regression / sampling / legacy | 0 | 4 | 0 | 1 | 0 | 0 |
| original_regression / sampling / raw | 0 | 2 | 0 | 0 | 0 | 0 |
| original_regression / sampling / read_fix | 0 | 3 | 0 | 1 | 0 | 0 |
| new_disjoint_family / sampling / full_fix | 0 | 2 | 0 | 0 | 0 | 0 |
| new_disjoint_family / sampling / legacy | 0 | 3 | 1 | 1 | 0 | 0 |
| new_disjoint_family / sampling / raw | 0 | 1 | 0 | 0 | 0 | 0 |
| new_disjoint_family / sampling / read_fix | 0 | 3 | 0 | 1 | 1 | 0 |
<!-- /PHASE4_BREAKDOWN -->


<!-- PHASE4_AUDIT_NOTE -->
在线核验和离线复核各自生成 verified_at 时间，完整报告直接相等比较会产生假不一致。该问题在本轮评分前已发现并记录，原 worker 的 false 标记和原审计输出均保留。修正审计比较除 verified_at 外的全部字段，包括状态、findings、检查计数、限制说明和完整快照哈希；不是忽略实质检查。冻结的核心、方法、输入和主评分未改。独立指独立于写入逻辑的只读检查，不代表第三方已经独立复现。

[修正记录](timestamp_comparison_correction.json) · [原审计输出](audit_original_timestamp_comparison/audit.json) · [修正后审计](audit.json) · [主评分字节一致核对](primary_scores_preserved.json) · [实际任务请求协议核对](request_contract_audit.json)。
<!-- /PHASE4_AUDIT_NOTE -->



## ??????????

[???????????????????????](qualitative_review.md)??????????????????????????????????????????????????????????????

[????????????](environment_integrity.json)?????????????7B??????????????????????


????????72???????????????????????ID????????????????59/72??????????????????ID????????????????????[??????](prompt_variation_audit.json)?
