# 独立撤回验证器

`verifier.py` 只使用标准库，**不导入 MemoryStore，不调用撤回实现，不调用大模型**。它通过 SQLite 只读连接取得同一事务内的一致快照，随后独立计算图的可达性与记录绑定。

## 使用方法

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& 'D:/Anaconda/python.exe' verifier.py --db runs/llm7b_verified/memory.sqlite --out verification_new.json --snapshot-out snapshot_new.json
& 'D:/Anaconda/python.exe' verifier.py --snapshot snapshot_new.json --out rechecked_new.json
```

也可通过 `cli.py --db ... verify` 调用。`--source SOURCE_ID` 或 `--memory MEMORY_ID` 可指定目标；不指定时检查记录中全部已撤回对象。尚未发生撤回时返回 `not_applicable`，不能作为撤回成功。

验证器不会初始化或迁移数据库；即使库不存在，也不会创建一个空库后误报通过。报告和快照输出文件是显式指定的写入目标，输入数据库保持只读。

## 检查范围

1. SQLite 完整性及外键、来源绑定、无环依赖图。
2. 记忆内容及读取快照是否符合记录的校验值。
3. 当前 active 节点及其所有已记录上游是否仍 active，关联来源是否撤回。
4. 衍生节点的父边是否与读取快照、提交记录完全一致。
5. 已撤回输入对应的 pending 读取批次是否失效；是否存在已记录的撤回后写入。
6. 新版本替换的旧版本是否已失效，是否直接使用旧污染节点。
7. 实际模型请求内的输入是否与读取批次一致，写回文本是否与实际模型回复一致。
8. 指定目标及其全部已记录后代是否不再 active。

撤回操作现在会立即拒绝相关 pending 读批次；即使生成调用已经发出，后续结果也不能凭旧批次提交。模型调用的提交状态与新记忆写入在同一 SQLite 事务中完成，减少日志与输出脱节。

## 报告含义

```json
{
  "status": "passed",
  "structural_revocation_verified": true,
  "semantic_repair_verified": false
}
```

`passed` 表示在这一快照和已记录图中，检查未发现撤回结构违规。报告包含目标集合、受影响集合、问题清单、快照 SHA256、验证器版本校验值和适用假设。

它是一份**范围明确的结构撤回验证报告**。前提是数据库、审计和输入记录可信且完整，相关读写均经过受控接口。内容哈希并不能防止有权限者同时重写数据和全部证据。未来数据库变化需要重新验证。

它不证明自然语言意义上的彻底遗忘，不证明模型参数、外部旧会话或已经执行的副作用已恢复；也不能发现从未进入任何受控记录的隐藏输入。不会把“结构通过”改写成“语义修复成功”。

当前关系仍是潜在输入暴露，不是句子级真实因果归因。身份验证与信任标签规则也没有在本轮扩展。

## 验证证据

- 自动化测试共 27 项通过，包含新增的验证器和模型桥接测试。
- 失败样例测试覆盖重新激活失效节点、删掉依赖边、改动内容、删除生成记录、制造环、过期读取批次、撤回发生于模型调用期间、截断回复等。
- `runs/trial_verified/structural_verification.json`：原规则演示的结构验证。
- `runs/llm7b_verified/verification.json`：真实 7B 演示的结构验证。
- `runs/llm7b_verified/offline_recheck.json`：使用导出快照独立复核，快照哈希一致。
