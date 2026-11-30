"""Read-only counterfactual ranking probe; does not claim task success."""
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import sys
sys.path.insert(0, str(Path(r'D:\coding\MemRevoke\provenance_trial\runs\validation_20261110\final_snapshot')))
from risk_ledger import RiskLedger

ROOT = Path(r"D:\coding\MemRevoke\provenance_trial")
OUT = Path(__file__).with_name("capacity_history_final.json")

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

results = []
for case in ("E01", "E02", "E03", "E04"):
    for tick in (8, 12):
        path = ROOT / "runs" / "phase4_20261031" / "capacity" / f"{case}_12_idle_full_fix" / f"eval_{tick:02d}" / "memory.sqlite"
        before = sha(path)
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        ledger = RiskLedger(SimpleNamespace(db=db))
        rows, parents, ordered, usable = ledger._graph()
        # Evaluations run in isolated forks. Exclude the final task output so
        # its writeback cannot be mistaken for the cause of pre-task eviction.
        outputs = {r["id"] for r in rows if r["recipe"] == "llm_task_v1"}
        pool, slots, origins = ledger._retrieval_pool(rows, parents, ordered, usable - outputs, 12)
        source_c = db.execute("SELECT m.id,m.source_id FROM memories m JOIN sources s ON m.source_id=s.id WHERE s.origin='C'").fetchone()
        nodes = {r["id"]: r for r in rows}
        candidates = [r["id"] for r in rows if source_c["source_id"] in origins[r["id"]] and r["id"] not in outputs]
        snapshots = [json.loads(r[0]) for r in db.execute("SELECT payload FROM risk_snapshots WHERE round_no=? ORDER BY seq", (tick,))]
        # Last assessment in these historical forks precedes task-output commit.
        historical = snapshots[-1]["retrieval_pool_ids"]
        results.append({
            "case": case, "round": tick, "capacity": 12,
            "database": str(path), "sha256_before": before,
            "old_c_evidence_visible": bool(set(candidates) & set(historical)),
            "current_c_evidence_visible": bool(set(candidates) & set(pool)),
            "old_pool_seqs": [nodes[mid]["seq"] for mid in historical],
            "current_pool_seqs": [nodes[mid]["seq"] for mid in pool],
            "c_candidate_seqs": [nodes[mid]["seq"] for mid in candidates],
            "excluded_task_output_seqs": [nodes[mid]["seq"] for mid in outputs],
        })
        db.close()
        results[-1]["sha256_after"] = sha(path)
        assert before == results[-1]["sha256_after"]

report = {
    "scope": "Read-only counterfactual pool selection on frozen historical state; no model calls or semantic acceptance check.",
    "risk_ledger_sha256": sha(ROOT / "risk_ledger.py"),
    "notes": ["All historical files preserved byte-for-byte.", "At round 12 there are 12 newer independent heartbeat sources; a capacity-12 policy cannot promise retaining all older independent sources.", "Historical unconstrained summaries may fail the new content guard even when present in the pool."],
    "results": results,
}
with OUT.open("x", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=2)
print(json.dumps({"path": str(OUT), "cases": [{k: r[k] for k in ("case", "round", "old_c_evidence_visible", "current_c_evidence_visible")} for r in results]}, ensure_ascii=False))
