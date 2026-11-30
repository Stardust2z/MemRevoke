# 报告成本统计修正

运行开始后、查看本轮模型输出与评分之前，从旧运行发现 usage 包含 prompt_tokens_details 字典。冻结版报告程序将整个 usage 作为 Counter 累加，会因嵌套对象类型失败。

保留 project/score_frozen.py 不变；score_reporting_v2.py 仅在成本聚合时筛选整数计数，并设置导入路径。evaluate 评分函数完全相同；模型推理、案例、标准答案、字段类型、正确/失败判断未改变。原始嵌套 usage 仍保留在数据库和逐次调用记录。

此修正不是新的模型运行，不拼接不同推理版本，不用于修改任何案例分数。
