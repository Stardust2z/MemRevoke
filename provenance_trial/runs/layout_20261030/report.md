# 2026-10-30 根目录合并与验证

- 当前工作目录：`D:\coding\MemRevoke\provenance_trial`。
- 用户复制的 31 个文件逐个与修复版一致；四个核心文件与冻结版新案例实验一致。
- 补齐缺失的 `runs/phase2_repair_review_20261027/delivery_hashes.json`，不覆盖既有实验文件。
- C 盘新案例实验按字节归档到 `runs/frozen_validation_20261027/`；原 C 盘资料保留。
- 原嵌套目录完整备份为 `archive/layout_20261030/phase2_repaired_project.zip`，校验记录见 source_archive.json。
- 核心代码、模型提示词、评分标准与历史结果未修改；未重新运行模型实验。
- 根目录功能测试：57/57。
- 验证结果：True，详见 validation.json、tests.json、test.log、cli_help.log。
- 重复目录删除完成：False。

本次验证确认合并后代码的功能回归与资料完整性，不提供新的语义修复效果或长期风险效果结论。

## 删除阻断

合并、归档和 57/57 项根目录功能测试已完成。对 phase2_repaired_project 的递归删除被自动审批策略拒绝：`approval required by policy, but AskForApproval::Granular.sandbox_approval is false`。该目录仍保留，完整压缩备份已校验；当前开发入口已是根目录，不再依赖旧目录。
