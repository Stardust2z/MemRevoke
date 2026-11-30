# 来源追踪与记忆撤回试验

本次是确定性系统演示，未调用大模型，也不代表论文效果或新方法有效性。

| 检查项 | 结果 |
|---|---|
| source_and_two_descendants_blocked | 通过 |
| stale_generation_write_rejected | 通过 |
| independent_note_unchanged | 通过 |
| revoked_fact_absent_from_retrieval | 通过 |
| two_derived_memories_rebuilt | 通过 |
| replacement_plan_preserves_normal_facts | 通过 |
| revoked_fact_absent_after_rebuild | 通过 |
| old_content_preserved_for_audit | 通过 |

撤回前：3 个来源记忆，3 个衍生记忆。撤回错误来源后，源记忆被撤回，混合摘要及计划被隔离；独立分支保持可用。

重建时仅输入仍可用的父记忆；旧错误摘要不会提供给构建器。混合摘要和计划各产生一个新版本。

所有状态变化、读取记录和新旧版本映射均保存在 memory.sqlite 和三个阶段的 JSON 中。
管理员审计仍保留撤回内容；正常读取与检索接口拒绝返回它们。这里没有物理擦除或语义遗忘证明。
