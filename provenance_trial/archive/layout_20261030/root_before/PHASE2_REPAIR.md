> 本目录是 D 盘独立修复版 phase2_repaired_project。父目录原主线未覆盖。本轮结果见 [修复报告](runs/phase2_repair_review_20261027/report.md)，交付及 D 盘回归见 [交付记录](runs/phase2_repair_review_20261027/DELIVERY_STATUS.md)。

# 第二阶段缺陷修复与重验

本轮根据 run02 已知失败进行工程修复，不是独立测试集上的效果发现。修复前的源代码、原始响应和评分仍保留在 `runs/phase2_20261027_run02/`。

## 改动

1. 摘要提示词要求规则条款优先逐字保留，明确保留适用环境、前提、否定、例外与未解决冲突。
2. 任务提示词明确区分 true、false、null，禁止将明确否定当成未知，也禁止跨环境推断。
3. 请求加入 JSON Schema，只约束字段结构和类型，允许 null；不含标准答案、枚举值或标签。服务端必须支持 `response_format.json_schema`，不支持时报告错误，不静默降级。
4. 写入前本地再次检查结构和类型；无效响应保存在 model_calls，调用标为 error，读取批次失败，不发布有效回答。检查不判断答案对错，不构成语义证明。

## 验证约定

- 原有 12 个案例、问题、答案、评分源码、640 输出 token、temperature=0 和 seed=17 不变。输出目录为 `runs/phase2_20261027_run03/`，不会覆盖 run02。
- 新增 8 个开发回归案例，覆盖允许、禁止、未知、冲突、条件、例外及跨环境缺失。均在观察本轮模型输出前写定；每例直接回答一次、摘要两层后再回答一次，不是独立人工构建的盲测集。
- 57 项功能测试包括格式错误不可提交、有效 false/null 不被替换、类型与额外字段检查、约束与标准答案值无关、语义错误仍会被评分器判错。
- 整个本轮统一使用改后的提示词与协议，包括干净参考和撤回前。因此与旧版的提升只能作为组合工程修改的开发验证，不能归因于某一组件，也不能直接比较不同分母的攻击恢复率。
- C01 的调试/生产目标适用范围存在疑义；保留原评分。没有足够依据时仍允许 null，不为通过测试猜目标。
- 验证器继续只证明结构和记录一致性。自然语言条件是否等价、长期风险预测与论文方法优势仍需另行实验。

## 复现命令

在项目目录，先启动支持 JSON Schema 的已配置 7B 本地服务；以下目录名应使用新的未存在目录：

```powershell
python -m unittest discover -p 'test_*.py' -v
python run_phase2.py --out runs/new_revalidation --endpoint http://127.0.0.1:8766/v1/chat/completions
python run_repair_guards.py --out runs/new_guard_validation --endpoint http://127.0.0.1:8766/v1/chat/completions
```

本轮仍在 C 盘已授权副本开发验证。是否已交付 D 盘以最终交付记录为准；此文不代表已合入。
