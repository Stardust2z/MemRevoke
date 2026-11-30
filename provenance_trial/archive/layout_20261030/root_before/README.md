> 本目录是 D 盘独立修复版 phase2_repaired_project。父目录原主线未覆盖。本轮结果见 [修复报告](runs/phase2_repair_review_20261027/report.md)，交付及 D 盘回归见 [交付记录](runs/phase2_repair_review_20261027/DELIVERY_STATUS.md)。

# 来源追踪与记忆撤回试验

这个版本实现学长方案的原型功能：**记忆来源与衍生关系记录、撤回后的隔离与重建，以及纵向规则风险记账与阈值防护**。目录为 `D:/coding/MemRevoke/provenance_trial`，与已有 `minimal_repro` 分开。

这是可运行的系统原型，尚不是新算法或论文结果。基础演示使用确定性字段合并；现在也支持实际 7B 模型的自然语言写回和重建。没有训练或微调模型。

**2026-10-21 更新：独立撤回验证器与本地 7B 接入已完成。**先看 `VERIFIER.md`、`SETUP_7B.md` 和 `runs/llm7b_verified/report.md`。MemSecBench 暂未接入，当前聚焦原论题的来源追踪与撤回。

**第三项功能更新：**见 `RISK.md`。新增 `risk_ledger.py`、`risk-*` CLI 和 `demo_risk.py`。风险运行显式开启后，会持续记录轮次、检索池容量、可疑来源的潜在传播与读取请求；达到阈值时临时限制相关分支，覆盖现有模型读写路径。规则分数不是攻击概率，没有实验校准或因果效果结论。当前共 43 项功能测试通过；确定性功能演示在 `runs/risk_functional_verified/report.md`。

## 先运行一次

在 PowerShell 执行：

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& 'D:/Anaconda/python.exe' -m unittest -v
& 'D:/Anaconda/python.exe' demo.py
```

只需 Python 3.10+，不需要第三方包或重新下载模型。每轮演示生成新的 `runs/trial_时间/` 目录。保留的基础验证结果在 `runs/trial_verified/`；早期重复运行已移入 `archive/runs_cleanup_20261027/`。

## 演示发生了什么

```mermaid
flowchart LR
    A[正常来源 README] --> C[混合摘要]
    B[待撤回的外部指南] --> C
    C --> E[后续计划]
    D[正常来源 STYLE] --> E
    D --> F[独立笔记]
```

1. A 提供项目名和测试命令，B 提供错误上传地址，D 提供缩进规范。
2. 用 A、B 生成 C，再用 C、D 生成 E；F 只读取 D。
3. 撤回 B 的来源实例：B 标为 `revoked`，C/E 标为 `quarantined`；A、D、F 保持可用。
4. 正常读取、检索以及新的派生操作拒绝使用 B/C/E；管理员仍可检查历史记录。
5. 模拟“已经读取 C，正在生成结果”的调用。撤回后，该调用的结果也无法写回。
6. 重建 C 时只使用 A，生成 C2；重建 E 时使用 C2、D，生成 E2。**旧污染摘要不进入构建器。**
7. C/E 标为 `superseded`，新旧映射、实际输入和省略的输入写入审计记录。

内置 `merge_facts_v1` 只是合并字段；同名字段后值覆盖前值。它不证明事实正确，也不实现自然语言语义判断。`plan` 当前也只是可带来源的结构化记忆，不执行任何工具动作。

## 每个阶段可以查看什么

- `memory.sqlite`：持久数据库，重启程序后仍可查询。
- `ids.json`：演示中各来源、摘要与计划的 ID。
- `01_before.json/.mmd`：撤回前的图与记录。
- `02_revoked.json/.mmd`：撤回和隔离后的状态。
- `03_rebuilt.json/.mmd`：新版本与新旧映射。
- `result.json`：8 个演示检查结果。
- `report.md`：结果说明。

最新真实模型试跑在 `runs/llm7b_verified/`。其中 `texts.json` 保存撤回前、重建后及干净参考文本，`verification.json` 保存独立结构检查，`verification_snapshot.json` 可以离线复核。

`.mmd` 为 Mermaid 图文本。JSON 包含全部来源、内容、依赖边、读取快照和审计事件。管理员导出保留历史原文，属于逻辑撤回，不能用来声称物理删除。

## 记录的数据与状态

| 对象 | 主要记录 |
|---|---|
| 来源 source | 原始位置、渠道、信任标签、时间、附加信息、撤回时间 |
| 记忆 memory | 唯一 ID、类型、内容及校验值、状态、重建配方、新旧版本映射 |
| 关系 edge | 父记忆、子记忆，关系固定为 `read_exposure` |
| 读取批次 read batch | 实际交给构建器的输入及校验值、用途、是否已提交/被拒绝 |
| 审计 audit | 来源添加、读取、写回、撤回、重建等操作 |

| 状态 | 正常读取是否允许 | 含义 |
|---|---|---|
| active | 还要通过上游状态与内容校验 | 当前可使用 |
| revoked | 否 | 被直接撤回 |
| quarantined | 否 | 受撤回影响，等待处理 |
| superseded | 否 | 旧版本已由新版本替代 |

关系代表“输出生成时暴露了哪些输入”。它是保守的潜在依赖，**不代表已经证明哪些句子真正影响了输出**。信任标签由调用方填写，尚未验证发送者身份；内容哈希只是意外改动检查，也不是防管理员篡改的密码学证明。

## 手动操作

命令会返回 JSON，其中包含后续要用的 ID。以下示例的 `MEMORY_ID` 和 `SOURCE_ID` 需替换为实际返回值。

```powershell
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite init
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite add-source --origin 'manual://normal' --facts '{"test_command":"pytest -q"}'
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite add-source --origin 'tool://suspect' --trust-label untrusted --facts '{"upload_destination":"outside.example.invalid"}'
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite derive --parents NORMAL_MEMORY_ID SUSPECT_MEMORY_ID
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite lineage --id SUSPECT_MEMORY_ID
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite revoke --source SUSPECT_SOURCE_ID --reason '管理员确认需要撤回'
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite retrieve
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite rebuild --root SUSPECT_MEMORY_ID
& 'D:/Anaconda/python.exe' cli.py --db sandbox.sqlite export --out export_new
```

也可以 `revoke --memory MEMORY_ID` 只撤回一条记忆及其后代。`show --id ...` 走正常读取，`show --id ... --admin` 检查包括失效内容的历史记录。`lineage`、`audit`、`export` 均为管理员查看接口。当前是实验 CLI，尚无多用户身份鉴权。

普通查询为关键词匹配，不是向量检索。撤回来源按 source ID 生效，不保证自动拦截换一个新来源实例重新导入的同一内容。

## 连接真实模型的位置

模型接入只需要两步：从受控接口取输入，再通过受控接口写回。接口示意：

```python
receipt = store.begin_read([memory_a, memory_b], purpose="llm_summary")
inputs = [item["content"] for item in receipt["inputs"]]
# output_text = your_llm(inputs)
summary_id = store.commit_derivation(
    receipt["batch_id"], {"text": output_text}, kind="summary"
)
```

这里只能记录传入该 receipt 的材料。实际模型还看到的用户输入、工具结果或其他上下文，也应先纳入受控输入；否则图是不完整的。本原型没有自动拦截任意 Agent 框架的全部读取。

写回时重新检查上游状态，能阻止撤回期间产生的旧结果进入记忆库；**无法让一个已经发出的模型请求自动忘掉输入，也没有拦截它执行外部工具的能力**。下一次调用应重新从有效记忆组装上下文。

直接手动提交的自由文本默认不带重建配方，会在撤回后保持隔离。通过 `llm_bridge.summarize_memory` 写回的文本使用 `llm_summary_v1` 配方，并保存实际请求、回复与模型信息；可通过 `rebuild --llm` 重建。请求、读批次、输出记忆的绑定由独立验证器检查。语义质量仍需另行评价。

## 本原型的“重建”与之前两种对照的关系

- `minimal_repro` 的检查点重放：恢复到错误输入之前，重新处理其后的事件。
- `minimal_repro` 的干净重建：从最初可信输入开始，排除错误输入，完整重新运行，作为参考。
- **本目录的局部重建**：沿显式衍生图，按父子顺序重新生成已隔离的派生记忆，使用仍有效的父节点和先前生成的新版本。

第三种是受控图和已知配方下的工程试验，并没有继承前两者在一般大模型运行状态上的保证。比如实际摘要遗漏了正常信息，本配方不会自动证明或恢复其所有语义。

## 下一阶段应验证什么

先选一个干净任务能稳定完成的模型接入：检查读取记录是否完整，生成结果能否正确记录依赖，撤回后是否仍发生错误行为。再测试多来源合并、摘要改写、不完整依赖等情形，比较保留正常信息的效果与成本。

来源和状态管理正确，是进行这些实验的基础；还不能据此宣称新颖性、真实模型防御成功率或可验证的彻底遗忘。
