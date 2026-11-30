2026-11-16：已实现可选任务提示 rule_application_v2；24 次真实调用中旧失败改善 1 项，但新案例完整正确从 8/10 降为 6/10，未知决定有退步，未达到替换标准。默认仍为 legacy_v1，历史任务重放保留原提示。最终 161/161 功能回归通过。详见[验证报告](runs/task_prompt_20261116/report.md)。

<!-- TASK_REPLAY_REAL_CURRENT -->
2026-11-14：旧任务答案自动重建真实 7B 小规模验证完成。首轮发现多字段 schema 顺序比较缺陷并修复，失败记录保留；159/159 功能回归通过。修复后 3 案例、4 次纠正流程全部通过，事实 4/4、完整任务 2/4；7 次实际调用与记录绑定一致。模型回答错误仍保留，摘要和候选池问题暂不展开。详见[报告](runs/task_rebuild_7b_20261114_repaired/report.md)。
<!-- /TASK_REPLAY_REAL_CURRENT -->

<!-- TASK_REBUILD_CURRENT -->
2026-11-11：已补上旧任务答案自动重建器。启用 `--llm` 或传入 `builders_for` 后，恢复已记录的问题、字段、选项、提示词和生成参数，使用当前有效材料重新回答并建立新旧版本关系。新增 16 项针对性测试，完整 158/158 项回归通过；本轮使用受控模型响应验证机制，未新增真实 7B 效果实验。历史记录缺失、损坏、服务失败或输出不合格时仍保持隔离。旧模型回答错误、摘要回退和候选池限制不属于本轮已解决项。 详见[修复报告](runs/task_rebuild_20261111/report.md)。
<!-- /TASK_REBUILD_CURRENT -->

<!-- SOURCE_CORRECTION_7B_CURRENT -->
2026-11-10 后续真实 7B 验证完成：4 个手工流程、5 次纠正的版本/隔离检查均通过；纠正后任务维护分支 3/5、直接原文 4/5，指定事实均 5/5。动作矛盾、缺失资料时编造和旧回答缺少重建器仍存在。28 次真实调用，原始失败保留；这不是全部效果通过。详见 [小规模报告](runs/source_correction_7b_20261110/report.md)。下方“本轮无真实模型”描述属于此前功能测试阶段。
<!-- /SOURCE_CORRECTION_7B_CURRENT -->

<!-- SOURCE_CORRECTION_CURRENT -->
2026-11-10 来源纠正更新：整条来源修正版接口和 CLI 已实现，支持连续纠正、先撤回后纠正、持久化恢复与下游重建。新增 15 项、完整 142 项功能测试通过，保存了 9→4 的持久化示例及独立结构报告。本轮未调用真实 7B；局部文本修改和聊天交互尚未实现。详见 [本轮报告](runs/source_correction_20261110/report.md)。下方 127 项和 34/36 的模型结果属于此前基线。
<!-- /SOURCE_CORRECTION_CURRENT -->

<!-- SUMMARY_GUARDS_CURRENT -->
2026-11-10：三项缺陷的本轮验证与必要修复已完成。127/127 功能测试通过；真实 7B 主配置两方案均 34/36，重点 6 例第二参数和全新建库均各 5/6。96 个撤回后结构审计通过；E12/H04 条件判断失败保留。历史重建的 126 次摘要尝试全部回退原文，调用成本更高，不能宣称语义摘要修复或优于原文重读。详见 [最新验证报告](runs/validation_20261110/report.md)。这次结果属于来源纠正开发之前的基线；后续变更以顶部最新记录为准。
<!-- /SUMMARY_GUARDS_CURRENT -->

<!-- PHASE4_CURRENT -->
最新入口：[本轮修复与验证报告](runs/phase4_20261031/report.md) · [实现及限制](docs/PHASE4_IMPLEMENTATION.md) · [固定实验协议](docs/PHASE4_PROTOCOL.md)。
<!-- /PHASE4_CURRENT -->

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

- [阶段三实验报告](runs/phase3_20261031/report.md)
- [阶段三失败复查与补充分析](runs/phase3_20261031/failure_review.md)
- [阶段三覆盖清单](runs/phase3_20261031/completion_checklist.json)
- [阶段三协议](docs/PHASE3_PROTOCOL.md)、[相关工作与贡献边界](docs/PHASE3_RELATED_WORK.md)

- [完整结构和各文件用途](docs/PROJECT_STRUCTURE.md)
- [开发计划](docs/DEVELOPMENT_PLAN.md)、[当前状态](docs/STATUS.md)
- [记忆工作流程](docs/MEMORY_WORKFLOW.md)、[撤回验证器](docs/VERIFIER.md)、[风险模块](docs/RISK.md)
- [模型配置](docs/SETUP_7B.md)、[运行索引](docs/RUNS_INDEX.md)
- [本次分类整理及检查](runs/layout_classified_20261030/report.md)
- [第二阶段修复对照](runs/phase2_repair_review_20261027/report.md)
- [16 个新合成案例初步对照](runs/frozen_validation_20261027/run_01/report.md)

目前是研究原型：结构和格式检查不证明语义正确，规则分数未经风险概率校准。历史运行的文件和冻结快照保留原样，旧路径描述的是当时状态。

