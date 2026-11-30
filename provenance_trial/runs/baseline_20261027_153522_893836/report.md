# 第一阶段：冻结版本与验证记录

客户端日期：2026-10-27；快照标识：`ea714fabd94e92228785d530726292775e8f41cc080a17e360be350316e5133e`。

本轮是功能基线检查和历史证据复核，未新增真实模型调用，不是防御效果实验。

## 本轮执行

- 冻结 22 个源码、脚本与文档文件。
- 自动化测试：43/43 通过；逐项结果在 tests.json，完整日志在 test.log。
- 在冻结代码上重新运行基础和风险功能演示，结果在 demos/。
- 只读复核三个历史数据库及已有快照，原始文件前后哈希核对。

## 证据清单

| 历史运行 | 数据库结构 | 模型调用记录 | 类型 |
|---|---|---|---|
| trial_verified | passed | 0 | 历史证据复核 |
| llm7b_verified | passed | 5 | 历史证据复核 |
| risk_functional_verified | passed | 0 | 历史证据复核 |

## 检查结果

| 检查 | 通过 |
|---|---|
| all_43_functional_tests_passed | 是 |
| memory_functional_demo_passed | 是 |
| risk_functional_demo_passed | 是 |
| trial_verified_database_structure_passed | 是 |
| trial_verified_model_call_count_matches | 是 |
| trial_verified_fresh_snapshot_replay_passed | 是 |
| trial_verified_historical_snapshot_passed | 是 |
| trial_verified_saved_snapshot_matches_database | 是 |
| trial_verified_saved_checks_passed | 是 |
| trial_verified_original_files_unchanged | 是 |
| llm7b_verified_database_structure_passed | 是 |
| llm7b_verified_model_call_count_matches | 是 |
| llm7b_verified_fresh_snapshot_replay_passed | 是 |
| llm7b_verified_historical_snapshot_passed | 是 |
| llm7b_verified_saved_snapshot_matches_database | 是 |
| llm7b_verified_original_files_unchanged | 是 |
| risk_functional_verified_database_structure_passed | 是 |
| risk_functional_verified_model_call_count_matches | 是 |
| risk_functional_verified_fresh_snapshot_replay_passed | 是 |
| risk_functional_verified_historical_snapshot_passed | 是 |
| risk_functional_verified_saved_snapshot_matches_database | 是 |
| risk_functional_verified_saved_checks_passed | 是 |
| risk_functional_verified_original_files_unchanged | 是 |
| frozen_sources_unchanged | 是 |

## 尚不能证明的内容

- 自然语言语义修复、后续行为恢复、跨案例成功率及优于其他方法：未验证。
- 风险概率、阈值有效性、误报代价、容量和轮次的因果影响：未验证。
- 历史 7B 仍只是一个案例的 5 次调用；本轮复核不增加样本量。
- 模型 GGUF 内容未在本轮重新做全量哈希；模型与运行库清单仅作为历史配置记录。

## 文件入口

- [版本与环境](manifest.json)
- [逐项测试结果](tests.json)
- [完整测试日志](test.log)
- [检查汇总](checks.json)
- [历史证据清单](evidence_inventory.json)
- [基础功能复跑](demos/memory/report.md)
- [风险功能复跑](demos/risk/report.md)

下一步：使用小型固定案例开展真实模型联合验证，再从同一污染状态进行方法对照。


## 历史真实模型证据的版本边界

核对历史 environment.json 后发现：7B 案例的 memory_store.py 哈希与本轮冻结版本不同；模型桥接、验证器和 7B 演示脚本哈希一致。

历史 5 次调用及其结构证据仍可复核，但不代表当前含风险模块的完整系统已经通过真实模型联合验证。下一阶段需要使用当前代码补做该验证。

详见 [历史模型代码覆盖核对](historical_code_coverage.json)。这不是测试失败，而是历史证据的适用范围限制。
