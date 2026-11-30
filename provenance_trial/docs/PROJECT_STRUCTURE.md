<!-- SUMMARY_GUARDS_CURRENT -->
2026-10-31 最新代码：已修改检索容量策略、完整来源保留及普通/重建摘要检查，**按用户要求尚未测试**。
实现与限制见 [三项修复说明](SUMMARY_GUARDS_20261031.md)。旧阶段四测试与模型结果不覆盖本次修改。
<!-- /SUMMARY_GUARDS_CURRENT -->

<!-- PHASE4_CURRENT -->
本轮新增：experiments/prepare_phase4.py（固定数据）、run_phase4_worker.py（隔离旧/新核心推理）、run_phase4_queue.py（串行队列及自有服务启停）、phase4_metrics.py（固定评分）、analyze_phase4_v2.py（最终评分与只读审计）、analyze_phase4.py（原冻结审计版保留）、audit_phase4_contract.py（实际请求协议核对）、finish_phase4_audit.py（保留原审计错误并完成修正复核）、finalize_phase4.py（图表及交付）；data/phase4、tests/test_phase4.py、docs/PHASE4_*.md、runs/phase4_20261031。核心仍为根目录五文件，frozen 是不可变证据。本轮脚本使用固定运行目录，勿在已有结果上重新执行准备或队列；新研究应先配置独立目录。
<!-- /PHASE4_CURRENT -->

# 项目结构与文件用途

核心文件保留在根目录，其余按用途分类。以下路径均相对项目根目录。

| 路径 | 作用 |
|---|---|
| memory_store.py | SQLite、来源、依赖、读取、提交、撤回、隔离、重建和版本 |
| llm_bridge.py | 本地模型请求、响应、摘要和任务输出提交 |
| verifier.py | 只读数据库或快照上的独立结构验证 |
| risk_ledger.py | 轮次、规则风险、临时限制及解除 |
| cli.py | 管理命令入口，非持续对话界面 |
| experiments/run_phase2.py | 12 个开发案例的真实模型联合验证 |
| experiments/phase2_scoring.py | 第二阶段输出评分，规则未因整理修改 |
| experiments/phase2_stream.py | 生成过程中介入撤回或限制的流式客户端 |
| experiments/run_repair_guards.py | 额外 8 个开发回归案例，材料嵌入脚本 |
| data/phase2/cases.json | 第二阶段 12 个案例 |
| tests/test_memory_store.py | 记忆管理规则测试 |
| tests/test_verifier.py | 独立验证及模型调用绑定测试 |
| tests/test_risk_ledger.py | 风险记录和限制状态测试 |
| tests/test_phase2.py | 问答记录与评分功能测试 |
| tests/test_phase2_contract.py | 结构化输出协议测试 |
| tests/_run_tests.py | 执行功能测试并保存逐项 JSON 结果 |
| examples/demo.py | 确定性记忆撤回演示 |
| examples/demo_7b.py | 真实模型摘要与重建演示 |
| examples/demo_risk.py | 风险限制与解除演示 |
| scripts/collect_baseline.py | 递归冻结分类后的源码，运行测试和固定演示，核对历史证据 |
| scripts/setup_7b.py | 下载并校验模型和运行库；日常无需重跑 |
| scripts/start_7b.ps1、stop_7b.ps1 | 模型服务启停，日志仍写入 service/ |
| docs/ | 计划、状态、各功能说明、实验协议及运行索引 |
| runs/ | 实验输出、每次运行的 SQLite、响应、报告和冻结快照 |
| archive/maintenance_scripts/ | 一次性的旧补丁及归档脚本，仅供查阅 |
| archive/phase2_preflight/ | 原第二阶段历史预检查记录，不作为新运行的实时检查 |
| service/ | 模型服务启动信息和日志 |

`experiments/`、`tests/`、`examples/`、`scripts/` 的 __init__.py 用于 Python 模块发现。运行脚本会定位根目录，四个核心模块无需重复拷贝。测试断言、模型提示词、评分和核心代码不因这次分类改变。

缓存 __pycache__/ 和 .test_tmp/ 由 Python 或测试生成，不属于人工维护的系统模块。运行记录中的源码副本是不可改写的历史证据，当前开发只修改根目录核心及上述分类目录。

资料：[项目入口](../README.md)、[开发计划](DEVELOPMENT_PLAN.md)、[运行索引](RUNS_INDEX.md)。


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
| experiments/review_phase3.py | 事后失败复查、公开选项表示敏感性分析及主历史/评价分支限制区分；不覆盖主评分 |
| tests/test_phase3.py | 基线差异、分支隔离、容量、误报解除和评分完整性检查 |
| docs/PHASE3_*.md | 协议、观测点补充、方法解释及相关工作 |
| runs/phase3_20261031/ | 本轮唯一结果入口，含原始数据、冻结版本、失败记录、审计和图表 |

这些是实验工具，核心系统仍只有根目录的五个文件。已有结果目录中的脚本和数据为冻结证据，不作为第二套开发源码。
