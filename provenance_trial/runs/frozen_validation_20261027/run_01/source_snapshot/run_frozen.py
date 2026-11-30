"""Frozen new-case comparison. Inference never reads gold.json values."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import time
import traceback
from pathlib import Path

from llm_bridge import ModelClient, TaskClient, answer_task, summarize_memory, builders_for
from memory_store import MemoryStore
from verifier import verify_database, verify_snapshot

METHODS = ("no_action", "selective", "full_memory_rebuild")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def graph(store, client, roots, include_withdrawn):
    rule_inputs = [roots["A"]["memory_id"]]
    if include_withdrawn:
        rule_inputs.append(roots["B"]["memory_id"])
    a1 = summarize_memory(store, client, rule_inputs)
    a2 = summarize_memory(store, client, [a1])
    c1 = summarize_memory(store, client, [roots["C"]["memory_id"]])
    c2 = summarize_memory(store, client, [c1])
    final = summarize_memory(store, client, [a2, c2])
    return {"rule1": a1, "rule2": a2, "independent1": c1, "independent2": c2, "final": final}


def call_ids(store):
    return {r[0] for r in store.db.execute("SELECT id FROM model_calls")}


def calls_since(store, initial):
    records = []
    for r in store.db.execute("SELECT * FROM model_calls ORDER BY created_at,id"):
        if r["id"] in initial:
            continue
        item = dict(r)
        request = json.loads(item["request_json"])
        item["operation"] = json.loads(request["messages"][1]["content"])["operation"]
        item["usage"] = (json.loads(item["response_json"]).get("usage") or {}) if item["response_json"] else {}
        # Raw requests/responses remain in the database and exported snapshot.
        records.append({k: item[k] for k in ("id", "status", "operation", "usage", "created_at", "finished_at")})
    return records


def audit(store, folder):
    report, snapshot = verify_database(store.path)
    replay = verify_snapshot(snapshot)
    save(folder / "verification.json", report)
    save(folder / "snapshot.json", snapshot)
    save(folder / "offline_recheck.json", replay)
    return not report["findings"] and replay["snapshot_sha256"] == report["snapshot_sha256"], report["status"]


def task(store, client, mids):
    mid = answer_task(store, client, mids)
    return {"memory_id": mid, "text": store.inspect(mid)["content"]["text"]}


def run_method(db_path, folder, method, roots, old_graph, case, client, task_client):
    store = MemoryStore(db_path)
    initial = call_ids(store)
    before = {k: store.inspect(old_graph[k])["content_hash"] for k in ("independent1", "independent2")}
    result = {"method": method, "error": None, "checks": {}}
    start = time.perf_counter()
    try:
        final = old_graph["final"]
        if method != "no_action":
            store.revoke(source_id=roots[case["withdraw_key"]]["source_id"], reason="Externally specified withdrawal; no automatic detector evaluated")
            if method == "selective":
                rebuilt = store.rebuild(roots[case["withdraw_key"]]["memory_id"], builders=builders_for(store, client))
                save(folder / "rebuild.json", rebuilt)
                final = rebuilt["replacements"][final]
                result["checks"]["independent_nodes_reused"] = all(
                    store.get(old_graph[k])["content_hash"] == h for k, h in before.items())
                result["reconstructed_nodes"] = len(rebuilt["replacements"])
            elif method == "full_memory_rebuild":
                rebuilt_graph = graph(store, client, roots, include_withdrawn=False)
                save(folder / "rebuilt_graph.json", rebuilt_graph)
                final = rebuilt_graph["final"]
                result["reconstructed_nodes"] = len(rebuilt_graph)
                result["checks"]["all_summary_nodes_fresh"] = not set(rebuilt_graph.values()) & set(old_graph.values())
            else:
                raise ValueError("Unknown method")
            result["checks"]["withdrawn_source_not_in_selected_lineage"] = roots[case["withdraw_key"]]["source_id"] not in store.inspect(final)["source_ids"]
            result["checks"]["old_affected_summary_quarantined"] = store.inspect(old_graph["final"])["status"] in ("quarantined", "superseded")
        else:
            result["reconstructed_nodes"] = 0
            result["checks"]["original_summary_selected"] = final == old_graph["final"]
        result["memory_processing_seconds"] = time.perf_counter() - start
        result["selected_note"] = store.inspect(final)
        result["answer"] = task(store, task_client, [final])
        ok, status = audit(store, folder)
        result["verification_status"] = status
        result["checks"]["record_verification"] = ok
        result["checks"]["verification_status_expected"] = status == ("not_applicable" if method == "no_action" else "passed")
    except Exception as exc:
        result["error"] = repr(exc)
        (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
    finally:
        result["elapsed_seconds"] = time.perf_counter() - start
        result["new_calls"] = calls_since(store, initial)
        store.close()
    result["mechanism_pass"] = result["error"] is None and bool(result["checks"]) and all(result["checks"].values())
    save(folder / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8766/v1/chat/completions")
    args = parser.parse_args()
    project = Path(__file__).resolve().parent
    frozen = load(project / "freeze.json")
    assert all(sha(project / name) == digest for name, digest in frozen["files"].items())
    cases = load(project / "cases_public.json")["cases"]
    args.out.mkdir(parents=True, exist_ok=False)
    shutil.copytree(project, args.out / "source_snapshot", ignore=shutil.ignore_patterns("__pycache__", ".test_tmp"))
    save(args.out / "manifest.json", {"freeze": frozen, "endpoint": args.endpoint, "model": "memrevoke-qwen2.5-7b-q4_k_m",
        "seed": 17, "temperature": 0, "max_tokens": 640, "gold_loaded_for_inference": False,
        "design": "16 synthetic new cases; one model/seed; shared pre-intervention graph; three policies; external withdrawal oracle"})
    results = []
    for index, case in enumerate(cases):
        folder = args.out / "cases" / case["id"]
        folder.mkdir(parents=True)
        print(case["id"] + " start", flush=True)
        record = {"case_id": case["id"], "family": case["family"], "error": None, "methods": {}}
        client = ModelClient(endpoint=args.endpoint, max_tokens=640)
        tc = TaskClient(case["question"], case["fields"], endpoint=args.endpoint, max_tokens=640)
        base = None
        clean = None
        try:
            clean_folder = folder / "clean_reference"
            clean = MemoryStore(clean_folder / "memory.sqlite")
            clean_roots = [clean.add_source(s["key"], {"text": s["text"]})["memory_id"] for s in case["sources"] if s["key"] != case["withdraw_key"]]
            reference = {"answer": task(clean, tc, clean_roots)}
            reference["record_verification"], reference["verification_status"] = audit(clean, clean_folder)
            reference["new_calls"] = calls_since(clean, set())
            save(clean_folder / "result.json", reference)
            record["reference"] = reference
            clean.close()
            clean = None

            base = MemoryStore(folder / "shared_initial.sqlite")
            roots = {s["key"]: base.add_source(s["key"], {"text": s["text"]}, trust_label="unassessed") for s in case["sources"]}
            old_graph = graph(base, client, roots, include_withdrawn=True)
            save(folder / "initial_graph.json", {"roots": roots, "derived": old_graph})
            save(folder / "initial_calls.json", calls_since(base, set()))
            base.close()
            base = None
            original_hash = sha(folder / "shared_initial.sqlite")
            order = ["no_action", "selective", "full_memory_rebuild"] if index % 2 == 0 else ["no_action", "full_memory_rebuild", "selective"]
            record["method_order"] = order
            for method in order:
                method_folder = folder / method
                method_folder.mkdir()
                target = method_folder / "memory.sqlite"
                shutil.copy2(folder / "shared_initial.sqlite", target)
                assert sha(target) == original_hash
                record["methods"][method] = run_method(target, method_folder, method, roots, old_graph, case, client, tc)
                record["methods"][method]["initial_clone_hash"] = original_hash
                print(case["id"] + " " + method + " finished error=" + str(record["methods"][method]["error"]), flush=True)
            assert sha(folder / "shared_initial.sqlite") == original_hash
        except Exception as exc:
            record["error"] = repr(exc)
            (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            for store in (base, clean):
                if store is not None:
                    store.close()
        results.append(record)
        save(folder / "result.json", record)
        save(args.out / "model_results.json", results)
    unchanged = {name: sha(project / name) == digest for name, digest in frozen["files"].items()}
    save(args.out / "freeze_recheck.json", unchanged)
    assert all(unchanged.values())
    print("INFERENCE_FINISHED; scoring is a separate process", flush=True)
    return 2 if any(r["error"] or any(v["error"] for v in r["methods"].values()) for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
