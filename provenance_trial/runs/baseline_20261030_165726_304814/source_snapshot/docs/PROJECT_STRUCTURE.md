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

## 尚待归档的根目录旧文件

以下 7 个旧文件的移动被 Windows 权限拒绝，原件仍在根目录。当前正式入口使用分类目录中的对应文件；它们已按新路径适配。可在资源管理器中将以下根目录旧文件剪切到 `archive/legacy_root_files/`，不覆盖分类后的版本：

- `demo_7b.py` → `examples/demo_7b.py`（右侧为正式入口）
- `test_verifier.py` → `tests/test_verifier.py`（右侧为正式入口）
- `setup_7b.py` → `scripts/setup_7b.py`（右侧为正式入口）
- `start_7b.ps1` → `scripts/start_7b.ps1`（右侧为正式入口）
- `stop_7b.ps1` → `scripts/stop_7b.ps1`（右侧为正式入口）
- `VERIFIER.md` → `docs/VERIFIER.md`（右侧为正式入口）
- `SETUP_7B.md` → `docs/SETUP_7B.md`（右侧为正式入口）
