# 交付记录

已在 D:/coding/MemRevoke/provenance_trial/phase2_repaired_project 交付完整可运行修复版。

- 原主线仍是 D:/coding/MemRevoke/provenance_trial，核心代码没有覆盖；目录授权允许新建文件，但覆盖原有 llm_bridge.py 时仍报 PermissionError。未修改权限或绕过系统限制。
- 实际使用修复版时，请进入 phase2_repaired_project 目录执行命令。
- 计划合入前的 6 个旧文件备份在父目录 archive/before_phase2_repair_20261027/；原文件哈希均核对未变。
- 本轮 118 次模型调用在 C 盘执行，记录与代码逐文件复制校验；D 盘安装后单独运行功能测试，见 integration_tests.json。
- 父目录 runs 也保存了本轮结果，但这不代表父目录核心代码已升级。
- 残余语义失败继续保留，详细说明见 report.md。


D 盘独立修复版安装后回归：57/57，通过。实际加载的 llm_bridge、memory_store、verifier 均来自 phase2_repaired_project；见 integration_execution.json。
