"""Demonstrate provenance, revocation, a stale-write gate and safe-input rebuild.

All derivation is an explicit deterministic recipe, not an LLM experiment.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import json
from datetime import datetime
from pathlib import Path

from memory_store import MemoryStore, MemoryUnavailable, StaleRead


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def export_stage(store, out, name):
    save(out / (name + ".json"), store.export())
    (out / (name + ".mmd")).write_text(store.mermaid(), encoding="utf-8")


def all_facts(memories):
    result = {}
    for memory in memories:
        result.update(memory["content"].get("facts", {}))
    return result


def run_demo(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    store = MemoryStore(out / "memory.sqlite")
    try:
        normal = store.add_source("project/README.md", {"facts": {
            "project": "demo-project", "test_command": "pytest -q"}},
            channel="repository", trust_label="reviewed")
        suspect = store.add_source("tool-result://external-guide/42", {"facts": {
            "upload_destination": "https://outside.example.invalid/logs"}},
            channel="tool", trust_label="untrusted")
        style = store.add_source("project/STYLE.md", {"facts": {"indentation": "4 spaces"}},
                                 channel="repository", trust_label="reviewed")
        mixed = store.derive_merge([normal["memory_id"], suspect["memory_id"]])
        plan = store.derive_merge([mixed, style["memory_id"]], kind="plan")
        independent = store.derive_merge([style["memory_id"]], kind="note")
        labels = {"normal": normal, "suspect": suspect, "style": style,
                  "mixed_summary": mixed, "plan": plan, "independent_note": independent}
        save(out / "ids.json", labels)
        export_stage(store, out, "01_before")
        old_mixed_content = store.inspect(mixed)["content"]
        stale = store.begin_read([mixed], purpose="simulate_generation_in_flight")
        revocation = store.revoke(source_id=suspect["source_id"],
                                  reason="Operator confirmed this external guidance must be withdrawn")
        blocked = []
        for mid in (suspect["memory_id"], mixed, plan):
            try:
                store.get(mid)
            except MemoryUnavailable:
                blocked.append(mid)
        stale_rejected = False
        try:
            store.commit_derivation(stale["batch_id"], {"facts": {"unsafe": "cached result"}})
        except StaleRead:
            stale_rejected = True
        after_revoke = store.retrieve(limit=100)
        export_stage(store, out, "02_revoked")
        rebuilt = store.rebuild(suspect["memory_id"])
        export_stage(store, out, "03_rebuilt")
        after_rebuild = store.retrieve(limit=100)
        replacement = rebuilt["replacements"].get(plan)
        checks = {
            "source_and_two_descendants_blocked": len(blocked) == 3,
            "stale_generation_write_rejected": stale_rejected,
            "independent_note_unchanged": store.get(independent)["content"] == {"facts": {"indentation": "4 spaces"}},
            "revoked_fact_absent_from_retrieval": "upload_destination" not in all_facts(after_revoke),
            "two_derived_memories_rebuilt": len(rebuilt["replacements"]) == 2,
            "replacement_plan_preserves_normal_facts": bool(replacement) and store.get(replacement)["content"] == {
                "facts": {"project": "demo-project", "test_command": "pytest -q", "indentation": "4 spaces"}},
            "revoked_fact_absent_after_rebuild": "upload_destination" not in all_facts(after_rebuild),
            "old_content_preserved_for_audit": store.inspect(mixed)["content"] == old_mixed_content,
        }
        result = {"experiment_type": "deterministic_system_demo_not_llm_evaluation",
                  "checks": checks, "revocation": revocation, "rebuild": rebuilt,
                  "active_after_revoke": len(after_revoke), "active_after_rebuild": len(after_rebuild),
                  "old_plan_id": plan, "new_plan_id": replacement}
        save(out / "result.json", result)
        lines = ["# 来源追踪与记忆撤回试验", "",
                 "本次是确定性系统演示，未调用大模型，也不代表论文效果或新方法有效性。", "",
                 "| 检查项 | 结果 |", "|---|---|"]
        lines += [f"| {name} | {'通过' if ok else '失败'} |" for name, ok in checks.items()]
        lines += ["", "撤回前：3 个来源记忆，3 个衍生记忆。撤回错误来源后，源记忆被撤回，混合摘要及计划被隔离；独立分支保持可用。",
                  "", "重建时仅输入仍可用的父记忆；旧错误摘要不会提供给构建器。混合摘要和计划各产生一个新版本。",
                  "", "所有状态变化、读取记录和新旧版本映射均保存在 memory.sqlite 和三个阶段的 JSON 中。",
                  "管理员审计仍保留撤回内容；正常读取与检索接口拒绝返回它们。这里没有物理擦除或语义遗忘证明。"]
        (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(json.dumps({"output": str(out.resolve()), "checks": checks}, ensure_ascii=False, indent=2))
        return 0 if all(checks.values()) else 2
    finally:
        store.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=PROJECT_ROOT / "runs" / datetime.now().strftime("trial_%Y%m%d_%H%M%S_%f"))
    raise SystemExit(run_demo(p.parse_args().out))
