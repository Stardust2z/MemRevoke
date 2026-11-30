# 冻结版新案例验证归档

主要入口：[结果报告](run_01/report.md)、[公平性审计](run_01/fairness_audit.json)、[逐例评分](run_01/scores.json)、[实验协议](project/PROTOCOL.md)。

- project/：冻结核心代码、实验编排、评分、16个新案例与预定答案，SHA256在 freeze.json。
- run_01/：本轮推理与各方法原始数据库、请求响应、快照、评分和源码归档。
- inference.log：只显示执行进度，不在运行期间根据评分调参。
- model_service/：模型启动配置与日志；复用现有7B，不含模型权重。
- score_reporting_v2.py、ACCOUNTING_FIX.md：仅修正嵌套token成本统计，evaluate评分函数与冻结版相同。
- harness_test.log：6项实验编排/评分测试通过，原系统核心与此前57项通过版本相同。

复跑：先按 model_service/launch.json 启动本地7B服务，在本目录执行 python project/run_frozen.py --out run_new；推理完成后执行 python score_reporting_v2.py run_new。不要覆盖 run_01。

这是新合成任务上的初步验证：同一助手编写案例，未独立人工复核；单模型、单种子、固定图结构、管理员提供撤回对象。不能据此宣布论文效果或所有语义问题已经解决。
