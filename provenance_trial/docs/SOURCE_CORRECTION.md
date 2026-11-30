<!-- TASK_REPLAY_REAL_CURRENT -->
2026-11-14：旧任务答案自动重建真实 7B 小规模验证完成。首轮发现多字段 schema 顺序比较缺陷并修复，失败记录保留；159/159 功能回归通过。修复后 3 案例、4 次纠正流程全部通过，事实 4/4、完整任务 2/4；7 次实际调用与记录绑定一致。模型回答错误仍保留，摘要和候选池问题暂不展开。详见[报告](../runs/task_rebuild_7b_20261114_repaired/report.md)。
<!-- /TASK_REPLAY_REAL_CURRENT -->

<!-- TASK_REBUILD_CURRENT -->
2026-11-11：已补上旧任务答案自动重建器。启用 `--llm` 或传入 `builders_for` 后，恢复已记录的问题、字段、选项、提示词和生成参数，使用当前有效材料重新回答并建立新旧版本关系。新增 16 项针对性测试，完整 158/158 项回归通过；本轮使用受控模型响应验证机制，未新增真实 7B 效果实验。历史记录缺失、损坏、服务失败或输出不合格时仍保持隔离。旧模型回答错误、摘要回退和候选池限制不属于本轮已解决项。 详见[修复报告](../runs/task_rebuild_20261111/report.md)。
<!-- /TASK_REBUILD_CURRENT -->

<!-- SOURCE_CORRECTION_7B_CURRENT -->
2026-11-10 后续真实 7B 验证完成：4 个手工流程、5 次纠正的版本/隔离检查均通过；纠正后任务维护分支 3/5、直接原文 4/5，指定事实均 5/5。动作矛盾、缺失资料时编造和旧回答缺少重建器仍存在。28 次真实调用，原始失败保留；这不是全部效果通过。详见 [小规模报告](../runs/source_correction_7b_20261110/report.md)。下方“本轮无真实模型”描述属于此前功能测试阶段。
<!-- /SOURCE_CORRECTION_7B_CURRENT -->

# 提交修正版并重建下游

2026-11-10：已增加 Python 接口和 `correct-source` 命令。修正版由调用者提供，系统检查格式、版本关系和受控读写，不判断材料本身的事实真伪。

## 接口

```python
from memory_store import MemoryStore

store = MemoryStore("memory.sqlite")
try:
    result = store.correct_source(
        old_memory_id="旧的原始来源记忆 ID",
        content={"facts": {"max_players": "4"}},
        reason="用户确认原人数上限有误",
    )
    print(result)
finally:
    store.close()
```

`content` 使用与 `add_source` 相同的 JSON 结构，例如 `{"text":"新的规则正文"}` 或 `{"facts":{"字段":"字符串值"}}`，也可同时包含 text/facts。传入的是该来源单元的完整新内容。若规则 2 单独入库，就只提交规则 2；如果整篇规则存成一条来源，本接口替换整条来源，尚未实现自动定位、拼接局部文本。

每个修正版获得新的 source_id 和 memory_id，正文独立保存；`memories.replaces` 与 `source_corrections` 记录新旧关系、原因和时间。版本关系不作为 `read_exposure` 边，新版不会因旧版曾被撤回而不可读。origin、channel、trust_label 和 metadata 沿用旧来源，不自动提升信任级别。

保存修正版、撤回旧来源、隔离受影响输出、拒绝旧读取批次，在一个事务中完成；失败会整体回滚。下游重建在其后逐节点进行，失败时保留已经存入的修正版，旧结论仍保持隔离。

## 命令行

先在 `revision.json` 中保存 UTF-8 JSON，例如：

```json
{"facts":{"max_players":"4"}}
```

在项目根目录执行：

```powershell
& 'D:/Anaconda/python.exe' -X utf8 cli.py --db memory.sqlite correct-source --memory mem_旧来源ID --content-file revision.json --reason "用户提供修正版"
```

也支持 `--text` 或 `--facts`，三者选一个。`--memory` 是原始来源的 memory_id，不是 source_id，也不是摘要 ID。连续纠正时传入上一轮返回的 `new_memory_id`；向已被替换的旧 ID 再次提交会拒绝。

## 重建与返回状态

默认自动重建 `merge_facts_v1` 和 `raw_evidence_v1`。模型摘要和历史任务答案重建需要 Python 传入 `builders=builders_for(store, client)`，或 CLI 加 `--llm` 及可用的 endpoint/model；模型调用继续受原文保留与并发撤回检查约束。未知 recipe 不会被伪装成已修复。

| status | 含义 | correct-source 命令退出码 |
|---|---|---:|
| complete | 修正版已保存，本次受影响节点没有遗留隔离项，且修正版仍 active | 0 |
| pending_rebuild | 使用 `rebuild=False` / `--no-rebuild`，修正版已存入，下游等待重建 | 3 |
| partial | 已尝试重建，但有失败/不支持的节点，或修正版在过程中失效 | 3 |
| 参数或写入错误 | 返回 error，原子更新阶段失败时不会留下半个修正版 | 2 |

`complete` 是结构工作流状态，不代表模型答案语义正确或所有记忆都位于当前检索池。未解决的节点列在 `remaining_quarantined_ids` 和 `rebuild.skipped`，成功映射列在 `rebuild.replacements`。

延后或部分完成后，可继续：

```powershell
& 'D:/Anaconda/python.exe' -X utf8 cli.py --db memory.sqlite rebuild --root mem_原旧来源ID
```

或者调用 `store.rebuild(old_memory_id, builders=...)`。系统从持久化版本记录解析修正版，不必重新提交或手工传映射。纠正后如果新版本被撤回/hold，不会悄悄丢掉该分支、仅用无关材料发布一个“完整”结果。

已支持“先撤回并重建、后来再提供修正版”：会隔离先前缺失该来源的重建版本，恢复与本次纠正相关的历史输入分支。修复输入权限限定为目标及其历史版本的记录祖先和明确后继版本；仍检查撤回、哈希和临时限制，不开放任意读取。

## 验证与示例

- 新增 15 项功能测试覆盖连续纠正、持久化恢复、旧读取失效、原子回滚、部分失败、来源限制、受控模型调用、CLI 和独立验证器篡改检测。
- 完整单元回归共 142 项通过。
- 本轮模型路径使用可控假响应，没有新增真实 7B 实验；不声称语义修复效果。

```powershell
& 'D:/Anaconda/python.exe' -X utf8 examples/demo_source_correction.py
```

示例把规则 2 的人数上限从 9 改为 4，保留规则 1、3 和独立记忆，并输出数据库、前后状态、版本映射、依赖图及只读验证报告。本轮结果见 [报告](../runs/source_correction_20261110/report.md)。

## 2026-11-11：自动重新生成历史任务答案

现有 `correct-source --llm` 和 `rebuild --llm` 已包含任务重建，无需新命令。
Python 调用仍为 `store.correct_source(..., builders=builders_for(store, client))`。
不启用模型重建时，受影响的旧答案继续隔离，纠正结果报告 partial。

重建器从旧答案绑定的已提交调用中恢复原问题、字段、公开选项、系统提示词、输出 schema 和解码参数。
仅替换输入为重建框架批准的当前有效父节点；模型与服务地址使用本次调用者配置，保留原任务 max_tokens。
不把历史答案或旧来源作为提示材料，不重新执行工具或外部操作。
生成通过原任务格式检查和受控读写检查后，记录新调用、依赖边和 replaces；后续答案按依赖顺序重建。

缺失调用记录、哈希或绑定不一致、非支持的历史任务协议、服务错误、截断、输出格式错误、并发撤回或风险限制，
均不能发布替换答案；保留隔离并在 rebuild.skipped 中给出原因。修复服务后可再次调用 rebuild。
旧版历史库只要保留完整的标准 TaskClient 调用记录即可重放，无需重建数据库。
记录内的一致性检查不是防任意数据库管理员篡改的密码学证明。
重放成功仍不代表答案语义正确；格式合法但事实或推理错误的问题尚未解决。
