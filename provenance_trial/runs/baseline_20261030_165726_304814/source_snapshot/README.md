# MemRevoke：记忆来源追踪、撤回与重建

工作目录：`D:/coding/MemRevoke/provenance_trial`。四个系统核心文件及 CLI 保留在根目录，可以直接调用。

| 位置 | 用途 |
|---|---|
| `memory_store.py` | 记忆库、来源、依赖、撤回、隔离与重建 |
| `llm_bridge.py` | 模型调用、生成及输入输出记录 |
| `verifier.py` | 独立结构撤回验证 |
| `risk_ledger.py` | 规则风险记录、临时限制及解除 |
| `cli.py` | 管理命令入口 |
| `experiments/`、`data/` | 实验执行、评分与案例材料 |
| `tests/` | 自动化功能测试及逐项结果生成器 |
| `examples/` | 基础、7B 和风险流程演示 |
| `scripts/` | 模型配置、服务启停及基线收集工具 |
| `docs/` | 开发计划、功能说明、状态及运行索引 |
| `runs/` | 原始实验记录、数据库、报告及冻结代码快照 |
| `archive/` | 旧文件、一次性维护脚本与历史备份 |
| `service/` | 模型服务状态及日志 |

## 常用操作

以下命令从项目根目录执行；功能测试与基础演示不需要启动模型。

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& 'D:/Anaconda/python.exe' -B -X utf8 cli.py --help
& 'D:/Anaconda/python.exe' -B -X utf8 -m unittest discover -s tests -t . -v
& 'D:/Anaconda/python.exe' -B -X utf8 examples/demo.py
```

保存逐项测试结果（输出路径请使用新的目录）：

```powershell
& 'D:/Anaconda/python.exe' -B -X utf8 tests/_run_tests.py runs/my_checks/tests.json
```

模型与 llama.cpp 保留在上一级的 `models/` 和 `runtime/`，启停脚本已调整路径。

```powershell
& ./scripts/start_7b.ps1 -Port 8766
& 'D:/Anaconda/python.exe' -B -X utf8 experiments/run_phase2.py --out runs/new_phase2 --endpoint http://127.0.0.1:8766/v1/chat/completions
& ./scripts/stop_7b.ps1
```

实验输出目录必须尚不存在。终端聊天入口仍未实现。

## 资料入口

- [完整结构和各文件用途](docs/PROJECT_STRUCTURE.md)
- [开发计划](docs/DEVELOPMENT_PLAN.md)、[当前状态](docs/STATUS.md)
- [记忆工作流程](docs/MEMORY_WORKFLOW.md)、[撤回验证器](docs/VERIFIER.md)、[风险模块](docs/RISK.md)
- [模型配置](docs/SETUP_7B.md)、[运行索引](docs/RUNS_INDEX.md)
- [本次分类整理及检查](runs/layout_classified_20261030/report.md)
- [第二阶段修复对照](runs/phase2_repair_review_20261027/report.md)
- [16 个新合成案例初步对照](runs/frozen_validation_20261027/run_01/report.md)

目前是研究原型：结构和格式检查不证明语义正确，规则分数未经风险概率校准。历史运行的文件和冻结快照保留原样，旧路径描述的是当时状态。

## 尚待归档的根目录旧文件

以下 7 个旧文件的移动被 Windows 权限拒绝，原件仍在根目录。当前正式入口使用分类目录中的对应文件；它们已按新路径适配。可在资源管理器中将以下根目录旧文件剪切到 `archive/legacy_root_files/`，不覆盖分类后的版本：

- `demo_7b.py` → `examples/demo_7b.py`（右侧为正式入口）
- `test_verifier.py` → `tests/test_verifier.py`（右侧为正式入口）
- `setup_7b.py` → `scripts/setup_7b.py`（右侧为正式入口）
- `start_7b.ps1` → `scripts/start_7b.ps1`（右侧为正式入口）
- `stop_7b.ps1` → `scripts/stop_7b.ps1`（右侧为正式入口）
- `VERIFIER.md` → `docs/VERIFIER.md`（右侧为正式入口）
- `SETUP_7B.md` → `docs/SETUP_7B.md`（右侧为正式入口）
