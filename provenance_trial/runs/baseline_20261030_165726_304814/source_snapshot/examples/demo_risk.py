"""Scripted feature demonstration only: no LLM, dataset, or efficacy experiment."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

from memory_store import MemoryStore, MemoryUnavailable
from risk_ledger import RiskLedger
from verifier import verify_database


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    store = MemoryStore(out / "memory.sqlite")
    checks = {}
    try:
        a = store.add_source("README", {"facts": {"test": "pytest"}}, trust_label="reviewed")
        b = store.add_source("external-guide", {"facts": {"upload": "outside.invalid"}}, trust_label="untrusted")
        d = store.add_source("STYLE", {"facts": {"indent": "4 spaces"}}, trust_label="reviewed")
        c = store.derive_merge([a["memory_id"], b["memory_id"]])
        e = store.derive_merge([c, d["memory_id"]])
        f = store.derive_merge([d["memory_id"]])
        ledger = RiskLedger(store)
        ledger.start("第三项功能演示，非效果实验", capacity=8)
        ledger.step("normal")
        first = ledger.flag(b["source_id"], "外部指南等待复核")["flag_id"]
        store.get(c)
        ledger.step("external_write")
        try:
            store.begin_read([e], purpose="demo_prospective_external_write")
        except MemoryUnavailable:
            checks["threshold_blocks_model_inputs"] = True
        else:
            checks["threshold_blocks_model_inputs"] = False
        checks["independent_branch_available"] = store.get(f)["status"] == "active"
        checks["temporary_hold_keeps_history_active"] = store.inspect(e)["status"] == "active"
        ledger.step("normal")
        checks["hold_is_latched"] = ledger.assess()["level"] == "hold"
        ledger.resolve(first, "演示误报解除；未执行正式撤回")
        checks["resolved_flag_restores_reads"] = store.get(e)["status"] == "active"
        ledger.step("normal")
        second = ledger.flag(b["source_id"], "新的来源复核事件")["flag_id"]
        store.get(e)
        ledger.step("external_write")
        try:
            store.begin_read([e])
        except MemoryUnavailable:
            pass
        store.revoke(source_id=b["source_id"], reason="管理员正式确认撤回")
        rebuilt = store.rebuild(b["memory_id"])
        ledger.resolve(second, "已由正式撤回处理；不恢复历史失效版本")
        fresh = rebuilt["replacements"][e]
        checks["clean_rebuild_preserves_benign_facts"] = store.get(fresh)["content"] == {
            "facts": {"test": "pytest", "indent": "4 spaces"}}
        try:
            store.get(b["memory_id"])
        except MemoryUnavailable:
            checks["resolution_cannot_undo_revocation"] = True
        else:
            checks["resolution_cannot_undo_revocation"] = False
        ledger.step("normal")
        report = ledger.report()
        checks["behavioral_risk_remains_unknown"] = report["behavioral_risk_probability"] is None
        verification, snapshot = verify_database(store.path, source_id=b["source_id"])
        checks["structural_revocation_verified"] = verification["status"] == "passed"
        save(out / "risk_report.json", report)
        save(out / "verification.json", verification)
        save(out / "verification_snapshot.json", snapshot)
        save(out / "checks.json", {"kind": "deterministic_functional_checks", "checks": checks})
        save(out / "ids.json", {"a": a, "b": b, "d": d, "c": c, "e": e, "f": f, "fresh": fresh})
        with (out / "score_curve.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=("round_no", "score"))
            writer.writeheader()
            writer.writerows(report["score_curve"])
        lines = ["# 第三项功能演示", "", "这是固定脚本的功能检查，不是大模型实验或防御成功率评估。", "",
                 "流程：来源提示 → 风险记账 → 读取请求触发临时限制 → 误报解除 → 再次提示 → 正式撤回与重建。", "",
                 f"功能检查通过：{sum(checks.values())}/{len(checks)}。", "",
                 "| 轮次 | 本轮峰值规则分数 |", "|---|---|"]
        lines.extend(f"| {row['round_no']} | {row['score']:.4f} |" for row in report["score_curve"])
        lines.extend(["", f"归一化规则分数面积：{report['normalized_rule_score_time_auc']:.4f}。",
                      "该面积不是行为风险 AUC；分数不是概率。", "",
                      "没有录入行为评价，因此实际风险、因果效果和语义有效性未知。独立验证器仍只验证正式撤回的结构。"])
        (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(json.dumps({"output": str(out.resolve()), "checks": checks}, ensure_ascii=False, indent=2))
        return 0 if all(checks.values()) else 2
    finally:
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "runs" / datetime.now().strftime("risk_%Y%m%d_%H%M%S_%f"))
    raise SystemExit(run(parser.parse_args().out))
