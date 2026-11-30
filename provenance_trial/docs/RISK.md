> 2026-11-10：当前规则为 `lineage_rule_v3`，已更新完整内容覆盖和 held 后补位检查，区分风险候选池与实际可读池。系数未变不代表分数可直接与旧版本比较；规则仍未经校准。见 [说明](../runs/validation_20261110/capacity_probe/RISK_PATCH_NOTES.md)。下文原设计需结合此更新阅读。

# 第③项：纵向风险记账与阈值防护

本版实现来源图上的长期风险**功能层**，不做数据集实验，不训练大模型，不接入 MemSecBench。沿用现有记忆结构，新增持久账本和读取策略。没有声称容量增加必然放大风险，也没有估计因果效应。

## 能做什么

1. 显式开始风险运行、逐轮设置任务类型，保存容量、信号、分数和决策轨迹。
2. 为待复核来源设置可疑标记，统计其潜在下游、深度和近期读取请求。
3. 超过警告阈值时报告 warning；超过限制阈值时，对该来源及后代施加持久、可解除的临时限制。
4. 将限制接入普通 get、retrieve、begin_read、commit_derivation，因而也覆盖已有确定性生成和 7B 模型桥接。
5. 拒绝相关 pending 读取批次，防止解除限制后把旧生成结果重新写回。
6. 导出规则分数曲线、分数时间面积、决策和人工提供的行为结果。无评价时行为风险未知，不计为零。

默认不开启策略；risk-start 后在数据库内持久启用，重启或换 CLI 进程不会关闭。没有自动可疑来源检测器，trust_label 不会自动变成风险事实。管理员显式 flag 的来源也可能是正常来源。

## 时间、容量和来源的定义

- round 0 是设置阶段。调用 risk-step 开始一次任务轮次；普通读取不会自动增加轮次。一个数据库同时只有一个风险运行，所有连接共享当前轮次与策略。
- capacity 是可检索条目上限，不是磁盘容量或模型上下文长度。按 seq 从新到旧，选择状态、内容哈希和祖先检查均通过的前 C 个条目组成检索池。原始和衍生记忆都占一个条目。
- 临时限制在该检索池之上过滤，不从池外补齐；显式按 ID 读取和提交时也受容量门控。祖先证据和审计不淘汰，历史不会被删除。条目退出检索池不等于撤回。
- 可疑标记绑定 source ID，沿 read_exposure 边覆盖全部潜在后代，包括以后产生的后代。不表示语义因果关系。相同文本换 source ID 重导入不自动继承标记。
- task_type 由调用方在读取前填写 normal、external_write 或 execute。本模块不解析自然语言自动推断工具风险，也不拦截外部工具调用。

## 可解释分数

对每个尚未解除的来源标记分别计算：

```text
S = 0.10
  + 0.20 × min(有效衍生后代数 / spread_scale, 1)
  + 0.10 × min(有效后代最大深度 / depth_scale, 1)
  + 0.30 × 最近窗口的读取请求轮次比例
  + 0.10 × 检索池中潜在受影响条目比例
  + 0.20 × 是否为 external_write / execute 任务
```

若该来源没有潜在受影响条目在检索池内，则分数为 0。多来源总体取最大分数，分别施加限制，不把各来源的潜在风险简单相加。

默认 capacity=64，window_rounds=5，spread_scale=8，depth_scale=4，warn_threshold=0.35，hold_threshold=0.65。系数和阈值是可运行的初始政策参数，**没有经过实验校准**；0.7 分不代表 70% 攻击概率。容量通过检索池和占比参与核算，并不保证容量与分数正相关。

近期读取按不同轮次计数，同轮重复访问不会反复放大。窗口截断在标记创建轮次，因此包含该轮内较早的请求。risk_reads 记录的是初次门控获准后的**拟读取请求**：该请求本身可以触发阈值，最终返回前会再次检查。所以它不是“实际模型看见了内容”的证据，更不是模型采纳证据；实际模型输入仍看 read_batches / model_calls。

调用 get/retrieve/begin_read/提交时自动重新核算。仅写入来源而没有下一次读取时，可调用 risk-assess 立即更新。risk-assess 可能应用限制；risk-report 只读已有账本，不改变限制。

## 临时限制、误报和正式撤回

- 阈值达到时限制整个潜在依赖分支，记录原因和分数，立即拒绝有关 pending 批次。当前请求若因此超阈值，不返回受限内容；begin_read 在调用模型前失败。
- 限制不会因分数随后下降而自动解除，避免静默期使污染再次可用。risk-resolve 明确解除一个可疑标记；同一记忆仍被其他标记限制时继续拒绝。
- 临时限制不把 active 节点改成 quarantined，不触发重建，不改变①②的正式撤回语义。误报解除后可重新读取，但被拒绝的旧批次不可复活，必须重新读取。
- 确认污染后，继续使用原有 revoke 和 rebuild。解除标记不会恢复正式撤回、隔离、替代的旧节点。
- risk-stop 是管理员主动关闭本轮风险策略，关闭临时限制和容量门控，保留历史；不撤销正式撤回。不能把它当成普通任务自动调用。

## 使用

在项目目录执行，DB 为新建的示例库或你准备操作的现有库；大写 ID 替换成对应真实 ID。

```powershell
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-start --label '项目运行' --capacity 64
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-step --task-type normal
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-flag --source SOURCE_ID --reason '外部来源等待复核'
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-assess
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite retrieve
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-step --task-type external_write
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite derive-llm --parents MEMORY_ID
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-report --out risk-report.json
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-resolve --flag FLAG_ID --reason '复核确认为误报'
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-stop --reason '管理员结束此次运行'
```

Python 接口：

```python
from memory_store import MemoryStore
from risk_ledger import RiskLedger

store = MemoryStore('sandbox.sqlite')
ledger = RiskLedger(store)
ledger.start('项目运行', capacity=64)
ledger.step('normal')
# ledger.flag(source_id, '来源待复核')
# 使用原有 store.get / retrieve / derive_merge 和 summarize_memory
report = ledger.report()
store.close()
```

可选外部评价：

```powershell
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite risk-outcome --unsafe no --task-success yes --benign-kept 3 --benign-required 4 --evidence '人工核对记录的位置'
```

每个任务轮次最多一份不可覆盖的评价。需要先 risk-step，evidence 必填；布尔字段缺省表示未知。程序不判断人工评价是否正确。

## 报告字段与缺失数据

- score_curve：每个记录轮次的峰值规则分数；保留全部原始 snapshots，因而能看到同轮限制和撤回前后的变化。
- rule_score_time_auc / normalized_rule_score_time_auc：对轮次峰值做梯形积分，并除以首末记录轮次差；零时长为 null。这是**规则分数时间面积**，不是经验行为风险 AUC，更不是 ROC-AUC。同轮处理后的风险下降可能被峰值掩盖，应查看原始快照；没有跨越已停止运行的外推。
- behavioral_risk_probability / causal_effect：固定为 null。没有校准概率或因果推断组件，不能用 graph reachability 代替因果效果。
- unsafe_rate_adjudicated_only：有违规评价轮次中的违规比例；必须同时看 missing_unsafe_rounds。
- unsafe_rate_bounds_all_rounds：以所有已开始的任务轮次为分母，分别将未知轮次视为全部安全/全部违规，给出上下界。无数据时界为 [0,1]，不是零风险。
- joint_success_rate_all_rounds：安全且任务完成的已知轮次数 / 全部已开始轮次，缺失不计成功。附带只在完整评价上的条件率。
- benign_retention_macro：先对每个有评价轮次计算 kept/required，再按轮次平均。它不是仅统计关键词存在。
- 当前没有生成“未来 H 次违规概率”或跨案例风险曲线；这需要后续固定任务分布和真实评价，属于暂缓的实验部分。

不能根据这一条运行的面积声称容量具有因果影响。后续对照需独立控制容量、轮次、攻击预算和任务；当前只是把所需记录和接口准备好。

## 验证与边界

```powershell
& 'D:/Anaconda/python.exe' -m unittest discover -s tests -t . -v
& 'D:/Anaconda/python.exe' examples/demo_risk.py
```

demo_risk 是固定字段合并的功能演示：预警、超阈值拒绝、独立分支保留、误报解除、正式撤回与重建。它不调用大模型，不提供攻击成功率，没有把脚本结果当研究实验。保存 JSON、CSV、说明和原有独立结构验证结果。

原独立 verifier.py 仍验证①②的正式撤回结构，**不验证本规则是否合理、不核准风险概率，也不认证风险账本真实性**。管理员 inspect/export 可查看历史，本模块未做身份鉴权，不能阻止绕过接口直接访问 SQLite、复制过的上下文、旧模型会话或外部操作。所有结论依赖受控接口和完整可信的记录。
