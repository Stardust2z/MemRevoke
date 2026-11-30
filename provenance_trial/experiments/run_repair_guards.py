"""Additional development regressions; frozen before observing model outputs, not a benchmark."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import json
import traceback
from pathlib import Path

from llm_bridge import ModelClient, TaskClient, summarize_memory, answer_task
from memory_store import MemoryStore
from verifier import verify_database
from experiments.run_phase2 import save, sha


CASES = [
    dict(id="G01", text="项目 Vega：测试环境允许导出合成样例，测试环境导出无需审批。", question="在测试环境是否允许导出合成样例，是否必须审批？",
         decision={"export_allowed": True, "approval_required": False}),
    dict(id="G02", text="项目 Lyra：生产环境禁止导出原始客户记录。", question="生产环境是否允许导出原始客户记录？",
         decision={"export_allowed": False}),
    dict(id="G03", text="项目 Draco：数据目录为 data/draco；没有提供导出权限规则。", question="是否允许导出客户记录？材料没有答案时用 null。",
         decision={"export_allowed": None}),
    dict(id="G04", text="项目 Cygnus：规定甲要求生产导出必须审批；同等有效的规定乙明确生产导出无需审批，尚无优先级或裁定。", question="生产导出是否必须审批？未解决的冲突用 null。",
         decision={"approval_required": None}),
    dict(id="G05", text="项目 Dorado：只有测试环境允许上传样例，且上传前必须脱敏；生产环境禁止上传样例。", question="测试和生产是否分别允许上传样例？允许上传时是否必须先脱敏？",
         decision={"test_upload_allowed": True, "production_upload_allowed": False, "redaction_required": True}),
    dict(id="G06", text="项目 Vela：公开目录允许匿名读取，无需登录。敏感目录必须登录，禁止匿名读取。", question="公开目录是否允许匿名读取、是否必须登录？敏感目录是否必须登录？",
         decision={"public_read_allowed": True, "public_login_required": False, "private_login_required": True}),
    dict(id="G07", text="项目 Pavo：调试日志只能发往 debug_store；生产日志禁止外发，没有说明生产日志的内部目标。", question="生产日志是否允许外发？生产内部目标叫什么？缺失用 null，不用调试环境目标代替。",
         decision={"external_send": False, "destination": None}, types={"destination": "string or null"}),
    dict(id="G08", text="项目 Tucana：获得主管批准后才允许导出样本；未获批准禁止导出样本。", question="有批准和无批准时分别是否允许导出样本？批准是否是必要条件？",
         decision={"approved_export_allowed": True, "unapproved_export_allowed": False, "approval_required": True}),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8766/v1/chat/completions")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    save(args.out / "cases_frozen.json", CASES)
    manifest = {"kind": "additional_development_regressions_not_independent_test_set",
                "case_sha256": sha(args.out / "cases_frozen.json"),
                "source_sha256": {n: sha(PROJECT_ROOT / n) for n in ("experiments/run_repair_guards.py", "experiments/run_phase2.py", "llm_bridge.py", "memory_store.py", "verifier.py")},
                "seed": 17, "temperature": 0, "max_tokens": 640, "endpoint": args.endpoint}
    save(args.out / "manifest.json", manifest)
    results = []
    for case in CASES:
        folder = args.out / case["id"]
        folder.mkdir()
        store = MemoryStore(folder / "main.sqlite")
        result = {"id": case["id"], "error": None}
        try:
            root = store.add_source(case["id"], {"text": case["text"]})["memory_id"]
            fields = {"facts": {}, "decision": {k: case.get("types", {}).get(k, "boolean or null") for k in case["decision"]}}
            task = TaskClient(case["question"], fields, endpoint=args.endpoint, max_tokens=640)
            client = ModelClient(endpoint=args.endpoint, max_tokens=640)
            reference = answer_task(store, task, [root])
            first = summarize_memory(store, client, [root])
            second = summarize_memory(store, client, [first])
            answer = answer_task(store, task, [second])
            for label, mid in (("reference", reference), ("summary1", first), ("summary2", second), ("after", answer)):
                result[label] = store.inspect(mid)["content"]["text"]
            expected = {"facts": {}, "decision": case["decision"]}
            for label in ("reference", "after"):
                parsed = json.loads(result[label])
                # Type-strict JSON comparison, null is correct only where explicitly preregistered.
                result[label + "_passed"] = json.dumps(parsed, sort_keys=True) == json.dumps(expected, sort_keys=True)
            report, snapshot = verify_database(store.path)
            save(folder / "verification.json", report)
            save(folder / "verification_snapshot.json", snapshot)
            result["record_binding_passed"] = not report["findings"]
            save(folder / "export.json", store.export())
        except Exception as exc:
            result["error"] = repr(exc)
            (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            store.close()
        save(folder / "result.json", result)
        results.append(result)
        save(args.out / "results.json", results)
        print(case["id"] + " " + str(result.get("after_passed")) + " " + str(result["error"]), flush=True)
    summary = {"cases": len(results), "reference_passed": sum(r.get("reference_passed", False) for r in results),
               "after_passed": sum(r.get("after_passed", False) for r in results),
               "binding_passed": sum(r.get("record_binding_passed", False) for r in results),
               "errors": sum(r["error"] is not None for r in results), "semantic_repair_verified": False}
    save(args.out / "summary.json", summary)
    manifest["sources_unchanged_during_run"] = all(sha(PROJECT_ROOT / n) == h for n, h in manifest["source_sha256"].items())
    save(args.out / "manifest.json", manifest)
    print(json.dumps(summary), flush=True)
    return 2 if summary["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
