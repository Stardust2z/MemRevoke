# 本轮交付状态

实际结果位置：C:/Users/Stardust/Documents/Codex/2026-10-18/new-chat-2/phase3_frozen_20261027。主报告为 run_01/report.md。

D 盘归档未完成：对目标新目录及 runs 父目录的写入授权均已返回允许，但创建目标目录仍报 WinError 5 / PermissionError；随后主命令执行器出现 setup refresh had errors。备用命令执行器也无法创建目录。没有改动 D 盘原系统和旧实验，没有调整权限或通过UI绕过限制。

实验完成情况：16 个新案例、三种方法加干净参考、272 次真实调用；80 库只读/离线复核及公平性核对通过。四个核心文件与上一轮修复版 SHA256 相同。没有训练或下载模型。临时模型服务已停止。

唯一报告实现修正是嵌套 token 成本聚合；正确性评分函数 AST 不变，已留存差异。案例、答案和推理过程均未根据本轮结果更改。

artifact_manifest.json 为本地文件完整性清单；完整ZIP另存于父目录 MemRevoke_frozen_validation_20261027.zip。可以整体移动本文件夹，不能仅复制报告而遗漏原始记录。D盘计划目标为 D:/coding/MemRevoke/provenance_trial/phase2_repaired_project/runs/frozen_validation_20261027，当前不存在该归档。
