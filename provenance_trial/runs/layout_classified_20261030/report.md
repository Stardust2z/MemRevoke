# 2026-10-30 项目分类整理

## 结果

- 核心文件 memory_store.py、llm_bridge.py、verifier.py、risk_ledger.py 和 cli.py 保留根目录，逐字节未改变。
- 21 个文件归入对应目录；另有 7 个权限受限旧文件保留原件，分类目录建立了可用版本。
- 案例移至 data/phase2/cases.json；历史预检查日志移至 archive/phase2_preflight/，内容不变。
- experiments、examples、tests、scripts、docs 分别保存实验、演示、测试、工具和文档。
- 原始 runs 与既有 archive 文件哈希均未改变。模型及 llama.cpp 仍位于项目上一级。
- 只调整导入、路径、源码快照收集和文档；核心、测试断言、评分与提示词保持不变。
- 旧布局的完整文件备份见 ../../archive/layout_classified_20261030/before_classification.zip，已逐文件校验。

## 验证

- 分类后功能测试：57/57，tests.json 与 tests.log 保存逐项结果。
- 九个入口从其他工作目录执行 --help 均通过。
- 模型及运行库路径检查通过；PowerShell 启停脚本语法检查通过。未实际启动或停止模型服务。
- 分类后基线收集工具完整执行通过：57/57 冻结副本测试、基础与风险演示通过、24/24 一致性检查。
- 冻结基线：[baseline_20261030_165726_304814](../baseline_20261030_165726_304814/report.md)。
- 文档链接检查通过；本次真实模型调用为 0，不构成新的防御效果实验。

## 尚未完成的根目录清理

Windows 拒绝移动以下旧文件（所有者为旧沙箱账号）；已获批的目录写入权限仍未使其可移动。
原件保留，分类后的正式入口如下：

| 根目录旧文件 | 当前正式入口 |
|---|---|
| `demo_7b.py` | `examples/demo_7b.py` |
| `test_verifier.py` | `tests/test_verifier.py` |
| `setup_7b.py` | `scripts/setup_7b.py` |
| `start_7b.ps1` | `scripts/start_7b.ps1` |
| `stop_7b.ps1` | `scripts/stop_7b.ps1` |
| `VERIFIER.md` | `docs/VERIFIER.md` |
| `SETUP_7B.md` | `docs/SETUP_7B.md` |

可由本机用户在资源管理器中将这七个根目录旧文件剪切至 archive/legacy_root_files/。不要覆盖右侧分类后的正式文件。
该遗留不影响 README 中的新入口使用，但根目录尚未完全清理。
