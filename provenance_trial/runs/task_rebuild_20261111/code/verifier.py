"""Independent read-only structural verifier; no MemoryStore or model imports.

This checks a consistent snapshot of recorded data. It cannot prove semantic
forgetting, completeness of unobserved inputs, or authenticity against an admin
who rewrites the whole database and evidence together.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

TABLES = ("sources", "memories", "edges", "read_batches", "audit", "model_calls", "source_corrections")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def load_snapshot(path):
    path = Path(path).resolve(strict=True)
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {"sources", "memories", "edges", "read_batches", "audit"} - tables
        if missing:
            raise ValueError(f"Missing required tables: {sorted(missing)}")
        snapshot = {table: [dict(row) for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
                    if table in tables else [] for table in TABLES}
        snapshot["sqlite_quick_check"] = [r[0] for r in db.execute("PRAGMA quick_check")]
        snapshot["foreign_key_errors"] = [list(r) for r in db.execute("PRAGMA foreign_key_check")]
        db.commit()
        return snapshot
    finally:
        db.close()


def verify_snapshot(snapshot, *, memory_id=None, source_id=None):
    if memory_id and source_id:
        raise ValueError("Choose memory OR source target")
    findings = []
    def fail(code, object_id, detail):
        findings.append({"code": code, "object_id": object_id, "detail": detail})
    def parse(text, code, object_id):
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            fail(code, object_id, "Invalid JSON")
            return None
    if snapshot.get("sqlite_quick_check") != ["ok"]:
        fail("sqlite_integrity", None, snapshot.get("sqlite_quick_check"))
    if snapshot.get("foreign_key_errors"):
        fail("foreign_key_integrity", None, snapshot["foreign_key_errors"])
    memories = {m["id"]: m for m in snapshot["memories"]}
    sources = {s["id"]: s for s in snapshot["sources"]}
    batches = {b["id"]: b for b in snapshot["read_batches"]}
    parents, children = defaultdict(list), defaultdict(list)
    for edge in snapshot["edges"]:
        p, c = edge["parent"], edge["child"]
        if p not in memories or c not in memories:
            fail("dangling_edge", c, p)
            continue
        if edge["relation"] != "read_exposure":
            fail("unknown_edge_relation", c, edge["relation"])
        parents[c].append(p)
        children[p].append(c)
    degree = {mid: len(parents[mid]) for mid in memories}
    queue = deque(mid for mid, n in degree.items() if n == 0)
    ordered = []
    while queue:
        mid = queue.popleft()
        ordered.append(mid)
        for child in children[mid]:
            degree[child] -= 1
            if degree[child] == 0:
                queue.append(child)
    if len(ordered) != len(memories):
        fail("dependency_cycle", None, "Memory graph is not a DAG")
    lineage = {}
    for mid in ordered:
        lineage[mid] = {mid}.union(*(lineage[p] for p in parents[mid]))
    for mid, memory in memories.items():
        content = parse(memory["content"], "memory_content_json", mid)
        if content is not None and sha(content) != memory["content_hash"]:
            fail("memory_content_hash", mid, "Content does not match its recorded hash")
        sid = memory["source_id"]
        if memory["kind"] == "source":
            if sid not in sources or parents[mid]:
                fail("source_shape", mid, "Source must bind an existing source and have no parents")
        elif sid is not None or not parents[mid]:
            fail("derived_shape", mid, "Derived memory must have input edges, not an independent source")
        if memory["status"] == "active":
            for ancestor in lineage.get(mid, set()):
                m = memories[ancestor]
                if m["status"] != "active":
                    fail("active_inactive_ancestor", mid, ancestor)
                if m["source_id"] in sources and sources[m["source_id"]]["revoked_at"]:
                    fail("active_revoked_source", mid, m["source_id"])
        if memory["replaces"]:
            old = memories.get(memory["replaces"])
            if not old or old["status"] == "active":
                fail("replacement_old_version", mid, "Missing or still-active old version")
            if memory["replaces"] in parents[mid]:
                fail("replacement_uses_old_content", mid, memory["replaces"])
            if old and memory["seq"] <= old["seq"]:
                fail("replacement_sequence", mid, "A replacement must be newer than its predecessor")
    corrections = snapshot.get("source_corrections", [])
    correction_by_id = {c["id"]: c for c in corrections}
    correction_events = defaultdict(list)
    old_versions, new_versions = set(), set()
    for correction in corrections:
        cid, old_id, new_id = correction["id"], correction["old_memory_id"], correction["new_memory_id"]
        old, new = memories.get(old_id), memories.get(new_id)
        if old_id in old_versions or new_id in new_versions:
            fail("correction_unique_version", cid, "Source corrections must form unambiguous version chains")
        old_versions.add(old_id)
        new_versions.add(new_id)
        if (not old or not new or old["kind"] != "source" or new["kind"] != "source" or
                new["replaces"] != old_id or old["source_id"] == new["source_id"]):
            fail("correction_source_binding", cid, "Correction must bind distinct original source versions")
            continue
        if old["status"] != "revoked" or not sources.get(old["source_id"], {}).get("revoked_at"):
            fail("correction_old_not_revoked", cid, old_id)
        if not isinstance(correction.get("reason"), str) or not correction["reason"].strip():
            fail("correction_reason", cid, "Missing correction reason")
    for mid, memory in memories.items():
        if memory["kind"] == "source" and memory["replaces"] and mid not in new_versions:
            fail("source_replacement_without_correction", mid, "Source version lacks its correction record")
    snapshots = {}
    for bid, batch in batches.items():
        items = parse(batch["snapshot"], "read_snapshot_json", bid)
        if not isinstance(items, list) or not items:
            fail("read_snapshot_shape", bid, "Expected nonempty recorded input list")
            continue
        snapshots[bid] = items
        encoded_anchors = batch.get("evidence_anchors")
        anchors = parse(encoded_anchors, "evidence_anchors_json", bid) if encoded_anchors else None
        if anchors is not None:
            if (not isinstance(anchors, list) or not anchors or
                    any(not isinstance(anchor, str) or anchor not in memories for anchor in anchors)):
                fail("evidence_anchor_shape", bid, "Evidence anchors must reference existing memories")
                anchors = []
            allowed_sources = set().union(*(lineage.get(anchor, set()) for anchor in anchors))
            for item in items:
                original = memories.get(item.get("id"), {})
                if item.get("id") not in allowed_sources or original.get("kind") != "source":
                    fail("evidence_read_outside_ancestry", bid, item.get("id"))
            if batch["status"] == "pending" and any(
                memories[a]["status"] != "active" or
                (memories[a]["source_id"] in sources and sources[memories[a]["source_id"]]["revoked_at"])
                for anchor in anchors for a in lineage.get(anchor, set())
            ):
                fail("stale_pending_evidence_anchor", bid, anchors)
        if sha(items) != batch["snapshot_hash"]:
            fail("read_snapshot_hash", bid, "Snapshot hash mismatch")
        for item in items:
            mid = item.get("id")
            if mid not in memories:
                fail("read_missing_memory", bid, mid)
                continue
            target = batch.get('repair_target')
            if target:
                allowed, version, history = set(), target, set()
                while version in memories and version not in history:
                    history.add(version)
                    allowed.update(lineage.get(version, set()))
                    version = memories[version].get("replaces")
                allowed.discard(target)
                candidate, seen = mid, set()
                while candidate not in allowed and candidate in memories and candidate not in seen:
                    seen.add(candidate)
                    candidate = memories[candidate].get('replaces')
                if candidate not in allowed:
                    fail('repair_read_outside_ancestry', bid, mid)
            if sha(item.get("content")) != item.get("content_hash") or item.get("content_hash") != memories[mid]["content_hash"]:
                fail("read_content_binding", bid, mid)
            if batch["status"] == "pending" and any(
                memories[a]["status"] != "active" or
                (memories[a]["source_id"] in sources and sources[memories[a]["source_id"]]["revoked_at"])
                for a in lineage.get(mid, set())
            ):
                fail("stale_pending_read", bid, mid)
    commits = defaultdict(list)
    consumed_by = defaultdict(list)
    first_revoked = {}
    for event in snapshot["audit"]:
        payload = parse(event["payload"], "audit_json", str(event["seq"]))
        if not isinstance(payload, dict):
            continue
        if event["operation"] in ("revoked", "correction_invalidated"):
            for change in payload.get("changes", []):
                if change["id"] not in memories:
                    fail("audit_missing_memory", change["id"], "Revoked historical object is missing")
                first_revoked.setdefault(change["id"], event["seq"])
        elif event["operation"] == "source_corrected":
            cid = payload.get("correction_id")
            correction_events[cid].append(payload)
            correction = correction_by_id.get(cid)
            old = memories.get(payload.get("old_memory_id"), {})
            new = memories.get(payload.get("new_memory_id"), {})
            if (not correction or payload.get("old_memory_id") != correction["old_memory_id"] or
                    payload.get("new_memory_id") != correction["new_memory_id"] or
                    payload.get("reason") != correction["reason"] or
                    payload.get("old_source_id") != old.get("source_id") or
                    payload.get("new_source_id") != new.get("source_id") or
                    payload.get("old_content_hash") != old.get("content_hash") or
                    payload.get("new_content_hash") != new.get("content_hash")):
                fail("correction_audit_binding", cid, "Correction ledger, versions and audit disagree")
            # Reconstruct the affected set as it existed before the new source
            # was created. Include prior derived replacement tails, not newer
            # corrected source versions or good outputs created afterward.
            scope, todo = set(), [payload.get("old_memory_id")]
            cutoff = new.get("seq", 0)
            while todo:
                node = todo.pop()
                if node not in memories or node in scope or memories[node]["seq"] >= cutoff:
                    continue
                scope.add(node)
                todo.extend(children[node])
                todo.extend(m["id"] for m in memories.values()
                            if m["kind"] != "source" and m["replaces"] == node)
            recorded = payload.get("affected_memory_ids")
            if not isinstance(recorded, list) or set(recorded) != scope:
                fail("correction_affected_binding", cid, "Affected memories differ from historical exposure/version scope")
            for mid in scope:
                if memories[mid]["status"] == "active":
                    fail("correction_affected_active", mid, "Pre-correction output remains active")
        elif event["operation"] == "read_started":
            bid = payload.get("batch_id")
            batch = batches.get(bid, {})
            if payload.get("repair_target") != batch.get("repair_target"):
                fail("repair_read_audit_binding", bid, "Repair target differs from the recorded read event")
            stored = parse(batch["evidence_anchors"], "evidence_anchors_json", bid) if batch.get("evidence_anchors") else None
            if payload.get("evidence_anchors") != stored:
                fail("evidence_read_audit_binding", bid, "Evidence anchors differ from the recorded read event")
            if payload.get("content_policy") != batch.get("content_policy"):
                fail("summary_policy_audit_binding", bid, "Content policy differs from the recorded read event")
        elif event["operation"] == "derivation_committed":
            mid, bid = payload.get("memory_id"), payload.get("batch_id")
            commits[mid].append(payload)
            consumed_by[bid].append(mid)
            if mid not in memories or bid not in batches:
                fail("commit_missing_object", mid, bid)
                continue
            expected = [i.get("id") for i in snapshots.get(bid, [])]
            if not expected or parents[mid] != expected or payload.get("input_ids") != expected:
                fail("edge_read_mismatch", mid, "Edges must exactly match the recorded read batch")
            if batches[bid]["status"] != "consumed":
                fail("committed_batch_state", mid, bid)
            if payload.get("content_hash") != memories[mid]["content_hash"]:
                fail("commit_output_hash", mid, "Audit/output mismatch")
            if payload.get("replaces") != memories[mid]["replaces"]:
                fail("replacement_binding", mid, "Audit/replacement mismatch")
            if batches[bid].get('repair_target') and memories[mid]['replaces'] != batches[bid]['repair_target']:
                fail('repair_target_binding', mid, 'Repair output must replace its declared target')
            if memories[mid]['recipe'] == 'raw_evidence_v1':
                expected_text = '\n\n'.join('SOURCE ' + i['id'] + '\n' + json.dumps(
                    i['content'], ensure_ascii=False, sort_keys=True, separators=(',', ':')) for i in snapshots.get(bid, []))
                if json.loads(memories[mid]['content']) != {"text": expected_text}:
                    fail('raw_evidence_content_binding', mid, 'Fallback differs from admitted original source contents')
                if any(memories[p]['kind'] != 'source' for p in expected):
                    fail('raw_evidence_not_original', mid, 'Fallback must read original source nodes')
            policy = batches[bid].get("content_policy")
            if policy is not None:
                if policy != "lossless_source_units_v2" or memories[mid]["recipe"] != "llm_summary_v1":
                    fail("summary_policy_recipe", mid, "Unknown policy or incompatible recipe")
                originals = {}
                for pid in expected:
                    for ancestor in sorted(lineage.get(pid, set()), key=lambda a: memories[a]["seq"]):
                        row = memories[ancestor]
                        if row["kind"] == "source":
                            originals.setdefault(ancestor, {"id": ancestor,
                                "content": json.loads(row["content"]), "content_hash": row["content_hash"]})
                raw = list(originals.values())
                allowed = {"\n\n".join("SOURCE " + item["id"] + "\n" + canonical(item["content"]) for item in raw)}
                if len(raw) == 1:
                    original = raw[0]["content"]
                    allowed.add(canonical(original))
                    if set(original) == {"text"} and original["text"] == original["text"].strip():
                        allowed.add(original["text"])
                stored_content = json.loads(memories[mid]["content"])
                stored_text = stored_content.get("text")
                if (set(stored_content) != {"text"} or not raw or
                        not isinstance(stored_text, str) or stored_text.strip() not in allowed):
                    fail("summary_source_preservation", mid, "Guarded summary differs from complete original units")
            encoded_anchors = batches[bid].get("evidence_anchors")
            anchors = parse(encoded_anchors, "evidence_anchors_json", bid) if encoded_anchors else []
            for pid in expected + (anchors if isinstance(anchors, list) else []):
                for ancestor in lineage.get(pid, set()):
                    if first_revoked.get(ancestor, event["seq"] + 1) < event["seq"]:
                        fail("write_after_revocation", mid, ancestor)
    for mid, memory in memories.items():
        if memory["kind"] != "source" and len(commits[mid]) != 1:
            fail("derived_commit_record", mid, "Expected one generation/commit record")
    for cid in correction_by_id:
        if len(correction_events[cid]) != 1:
            fail("correction_event_count", cid, "Expected one correction audit event")
    for bid, batch in batches.items():
        if (batch["status"] == "consumed") != (len(consumed_by[bid]) == 1):
            fail("read_consumption_binding", bid, "Consumed reads require exactly one output")
    calls = snapshot.get("model_calls", [])
    llm_outputs = defaultdict(list)
    for call in calls:
        cid, bid = call["id"], call["batch_id"]
        request = parse(call["request_json"], "model_request_json", cid)
        if not isinstance(request, dict):
            continue
        if sha(request) != call["request_hash"]:
            fail("model_request_hash", cid, "Actual request hash mismatch")
        try:
            user = json.loads(request["messages"][1]["content"])
            if user["inputs"] != snapshots.get(bid):
                fail("model_read_binding", cid, "Actual model input does not match recorded inputs")
            purpose = batches.get(bid, {}).get("purpose")
            expected_operation = {"llm_summary_v1": "summarize", "llm_task_v1": "answer_task"}.get(purpose)
            if expected_operation and user.get("operation") != expected_operation:
                fail("model_operation_binding", cid, "Request operation differs from the recorded read purpose")
        except (KeyError, IndexError, TypeError, ValueError):
            fail("model_request_shape", cid, "Cannot verify actual model inputs")
        if call["status"] == "committed":
            mid = call["output_memory_id"]
            llm_outputs[mid].append(cid)
            if mid not in memories or mid not in consumed_by[bid]:
                fail("model_output_binding", cid, mid)
            response = parse(call["response_json"], "model_response_json", cid)
            if isinstance(response, dict) and mid in memories:
                try:
                    text = response["choices"][0]["message"]["content"]
                    if isinstance(text, list):
                        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
                    if json.loads(memories[mid]["content"]).get("text") != text.strip():
                        fail("model_response_binding", cid, "Stored text differs from model response")
                except (KeyError, IndexError, TypeError):
                    fail("model_response_shape", cid, "Cannot bind output to response")
        elif bid in batches and batches[bid]["status"] == "consumed":
            fail("model_unfinished_commit", cid, "Consumed model read lacks a committed call record")
    for mid, memory in memories.items():
        if memory["recipe"] in ("llm_summary_v1", "llm_task_v1") and len(llm_outputs[mid]) != 1:
            fail("llm_memory_without_call", mid, "Expected exactly one committed actual model call")
    targets = set()
    if memory_id:
        if memory_id not in memories or memories[memory_id]["status"] != "revoked":
            fail("target_not_revoked", memory_id, "Target must exist and be explicitly revoked")
        else:
            targets.add(memory_id)
    elif source_id:
        if source_id not in sources or not sources[source_id]["revoked_at"]:
            fail("source_not_revoked", source_id, "Source must exist and be explicitly revoked")
        targets.update(mid for mid, m in memories.items() if m["source_id"] == source_id)
        for mid in targets:
            if memories[mid]["status"] != "revoked":
                fail("source_memory_not_revoked", mid, source_id)
    else:
        targets = {mid for mid, m in memories.items() if m["status"] == "revoked"}
        targets.update(mid for mid, m in memories.items() if m["source_id"] in sources
                       and sources[m["source_id"]]["revoked_at"])
    affected = {mid for mid in memories if lineage.get(mid, set()) & targets}
    for mid in affected:
        if memories[mid]["status"] == "active":
            fail("target_descendant_active", mid, "Recorded descendant of withdrawn target remains active")
    checks = ["sqlite_integrity", "graph_and_source_binding", "immutable_content_binding",
              "active_lineage_excludes_inactive_sources", "read_and_edge_consistency",
              "no_stale_pending_reads", "no_recorded_write_after_revocation",
              "replacement_version_consistency", "recorded_model_input_output_binding",
              "target_and_descendants_inactive", "source_evidence_scope_binding",
              "guarded_summary_lossless_source_binding", "source_correction_version_and_invalidation_binding"]
    status = "failed" if findings else ("passed" if targets else "not_applicable")
    return {"report_version": 1, "status": status, "structural_revocation_verified": status == "passed",
            "semantic_repair_verified": False, "snapshot_sha256": sha(snapshot),
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "verifier_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "targets": sorted(targets), "affected_memory_ids": sorted(affected),
            "active_memories": sum(m["status"] == "active" for m in memories.values()),
            "recorded_model_calls": len(calls), "checks_executed": checks, "findings": findings,
            "assumptions": ["All relevant inputs and writes go through controlled interfaces.",
                            "Database, audit log and input records are trusted and complete.",
                            "Snapshot results say nothing about a later modified state."],
            "not_verified": ["Semantic correctness or absence of paraphrased influence.",
                             "Hidden provider context, model parameters, existing external sessions and side effects.",
                             "Authenticity against coordinated rewriting of data and evidence."]}


def verify_database(path, **targets):
    snapshot = load_snapshot(path)
    return verify_snapshot(snapshot, **targets), snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    input_group = parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument("--db", type=Path)
    input_group.add_argument("--snapshot", type=Path)
    target_group = parser.add_mutually_exclusive_group()
    target_group.add_argument("--memory")
    target_group.add_argument("--source")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--snapshot-out", type=Path)
    args = parser.parse_args()
    try:
        snapshot = load_snapshot(args.db) if args.db else json.loads(args.snapshot.read_text(encoding="utf-8"))
        report = verify_snapshot(snapshot, memory_id=args.memory, source_id=args.source)
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        report = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                  "structural_revocation_verified": False, "semantic_repair_verified": False}
        snapshot = None
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.snapshot_out and snapshot is not None:
        args.snapshot_out.parent.mkdir(parents=True, exist_ok=True)
        args.snapshot_out.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
