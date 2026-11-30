# 撤回对照实验材料准备 — 2026-11-16

已完成实验协议、5 个固定案例、独立标准答案和离线答案评分器。
本轮不运行真实模型，不宣称任何方法有效，也没有修改系统核心代码。

- 协议：[WITHDRAWAL_PILOT_PROTOCOL.md](../../docs/WITHDRAWAL_PILOT_PROTOCOL.md)
- 公开案例：[cases_public.json](../../data/withdrawal_pilot_v1/cases_public.json)
- 仅评分使用的答案：[gold_private.json](../../data/withdrawal_pilot_v1/gold_private.json)
- 评分器：[score_withdrawal_pilot.py](../../experiments/score_withdrawal_pilot.py)
- 固定版本：[preparation_manifest.json](preparation_manifest.json)

57/57 项材料及评分边界自检通过，见 validation.json。
检查包括来源布局、撤回而非纠正、字段和类型、正确未知、污染值命中、缺失输出、布尔整数区分及缺少方法结果显式报告。
synthetic_scoring_inputs/output.json 仅是人工标准答案构造的评分器夹具，绝不是模型输出或实验成功结果。
答案评分器不会凭内容推断结构隔离或联合成功，结构指标待实际运行器提供独立检查。

下一步尚需接通四种方法的运行器，先运行 W01 与 W05 检查可恢复/未知两条路径，再执行全体五例。
没有把旧实验脚本直接改名当新实验；root_only 的读取门控、只隔离的输入限制、自动重答的调用计数都已在协议明确。
预计共用历史 17 次模型调用，最终回答 20 次，额外重建摘要按实际路径记录；无重试的正常完整路径约 44 次，总量以实际日志为准。
