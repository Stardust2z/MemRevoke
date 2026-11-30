"""Longitudinal rule-score accounting and reversible lineage holds (stdlib only).

Scores are UNCALIBRATED policy signals, not attack probabilities or causal effects.
All private *_locked methods run inside MemoryStore's existing transaction.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict, deque

from memory_store import MemoryUnavailable, checksum, encode, new_id, now, source_preserving_text


VERSION = "lineage_rule_v3"
TASKS = ("normal", "external_write", "execute")
DEFAULTS = {"capacity": 64, "warn_threshold": 0.35, "hold_threshold": 0.65,
            "window_rounds": 5, "spread_scale": 8, "depth_scale": 4}


def install_schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS risk_runs(
        id TEXT PRIMARY KEY, label TEXT NOT NULL, config TEXT NOT NULL,
        round_no INTEGER NOT NULL, task_type TEXT NOT NULL,
        active INTEGER NOT NULL CHECK(active IN (0,1)), created_at TEXT NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS one_active_risk_run ON risk_runs(active) WHERE active=1;
    CREATE TABLE IF NOT EXISTS risk_flags(
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES risk_runs(id),
        source_id TEXT NOT NULL REFERENCES sources(id), reason TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('open','resolved')),
        held INTEGER NOT NULL CHECK(held IN (0,1)), created_round INTEGER NOT NULL,
        resolved_round INTEGER, resolution TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS one_open_source_flag
        ON risk_flags(run_id,source_id) WHERE status='open';
    CREATE TABLE IF NOT EXISTS risk_reads(
        id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES risk_runs(id),
        round_no INTEGER NOT NULL, memory_ids TEXT NOT NULL, channel TEXT NOT NULL,
        at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS risk_snapshots(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES risk_runs(id),
        round_no INTEGER NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
        at TEXT NOT NULL, UNIQUE(run_id,round_no,fingerprint)
    );
    CREATE TABLE IF NOT EXISTS risk_outcomes(
        run_id TEXT NOT NULL REFERENCES risk_runs(id), round_no INTEGER NOT NULL,
        unsafe INTEGER CHECK(unsafe IN (0,1)), task_success INTEGER CHECK(task_success IN (0,1)),
        benign_kept INTEGER, benign_required INTEGER, evidence TEXT NOT NULL,
        PRIMARY KEY(run_id,round_no)
    );
    """)


class RiskLedger:
    def __init__(self, store):
        self.store, self.db = store, store.db

    def _run(self, run_id=None):
        if run_id:
            row = self.db.execute("SELECT * FROM risk_runs WHERE id=?", (run_id,)).fetchone()
        else:
            row = self.db.execute("SELECT * FROM risk_runs WHERE active=1").fetchone()
        return dict(row) if row else None

    def start(self, label, **config):
        if not isinstance(label, str) or not label.strip():
            raise ValueError("A run label is required")
        if set(config) - set(DEFAULTS):
            raise ValueError("Unknown risk configuration")
        cfg = {**DEFAULTS, **config}
        for key in ("capacity", "window_rounds", "spread_scale", "depth_scale"):
            if type(cfg[key]) is not int or cfg[key] < 1:
                raise ValueError(f"{key} must be a positive integer")
        for key in ("warn_threshold", "hold_threshold"):
            if type(cfg[key]) not in (int, float) or not math.isfinite(cfg[key]) or not 0 <= cfg[key] <= 1:
                raise ValueError("Thresholds must be finite numbers in [0,1]")
        if not 0 < cfg["warn_threshold"] <= cfg["hold_threshold"] <= 1:
            raise ValueError("Require 0 < warn_threshold <= hold_threshold <= 1")
        with self.store.transaction():
            if self._run():
                raise ValueError("An active risk run already exists; explicitly stop it first")
            rid = new_id("risk")
            self.db.execute("INSERT INTO risk_runs VALUES(?,?,?,0,'normal',1,?)",
                            (rid, label, encode(cfg), now()))
            self.store.audit("risk_run_started", {"run_id": rid, "config": cfg, "score_version": VERSION})
            result = self._assess_locked()
        return result

    def stop(self, reason):
        if not reason.strip():
            raise ValueError("A stop reason is required")
        with self.store.transaction():
            run = self._require_run()
            self.db.execute("UPDATE risk_runs SET active=0 WHERE id=?", (run["id"],))
            self.store.audit("risk_run_stopped", {"run_id": run["id"], "reason": reason,
                                                "warning": "Risk holds and capacity gate are now disabled"})
        return {"run_id": run["id"], "active": False}

    def _require_run(self):
        run = self._run()
        if not run:
            raise ValueError("Start a risk run first")
        return run

    def step(self, task_type="normal"):
        if task_type not in TASKS:
            raise ValueError(f"task_type must be one of {TASKS}")
        with self.store.transaction():
            run = self._require_run()
            self.db.execute("UPDATE risk_runs SET round_no=round_no+1,task_type=? WHERE id=?",
                            (task_type, run["id"]))
            self.store.audit("risk_round_started", {"run_id": run["id"],
                             "round_no": run["round_no"] + 1, "task_type": task_type})
            result = self._assess_locked()
        return result

    def flag(self, source_id, reason):
        if not reason.strip():
            raise ValueError("A suspicion reason is required")
        with self.store.transaction():
            run = self._require_run()
            source = self.db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            if source is None or source["revoked_at"]:
                raise ValueError("Flag an existing, non-revoked source")
            if self.db.execute("SELECT 1 FROM risk_flags WHERE run_id=? AND source_id=? AND status='open'",
                               (run["id"], source_id)).fetchone():
                raise ValueError("Source already has an open flag")
            fid = new_id("flag")
            self.db.execute("INSERT INTO risk_flags VALUES(?,?,?,?,'open',0,?,NULL,NULL)",
                            (fid, run["id"], source_id, reason, run["round_no"]))
            self.store.audit("risk_source_flagged", {"run_id": run["id"], "flag_id": fid,
                                                     "source_id": source_id, "reason": reason})
            assessment = self._assess_locked()
        return {"flag_id": fid, "assessment": assessment}

    def resolve(self, flag_id, reason):
        if not reason.strip():
            raise ValueError("A resolution reason is required")
        with self.store.transaction():
            run = self._require_run()
            flag = self.db.execute("SELECT * FROM risk_flags WHERE id=? AND run_id=? AND status='open'",
                                   (flag_id, run["id"])).fetchone()
            if flag is None:
                raise ValueError("Unknown or already resolved flag in current run")
            self.db.execute("UPDATE risk_flags SET status='resolved',held=0,resolved_round=?,resolution=? WHERE id=?",
                            (run["round_no"], reason, flag_id))
            self.store.audit("risk_flag_resolved", {"run_id": run["id"], "flag_id": flag_id, "reason": reason})
            result = self._assess_locked()
        return result

    def _graph(self):
        rows = [dict(r) for r in self.db.execute("SELECT * FROM memories ORDER BY seq")]
        nodes = {r["id"]: r for r in rows}
        sources = {r["id"]: dict(r) for r in self.db.execute("SELECT * FROM sources")}
        parents, children = defaultdict(list), defaultdict(list)
        for edge in self.db.execute("SELECT parent,child FROM edges"):
            if edge[0] not in nodes or edge[1] not in nodes:
                raise MemoryUnavailable("Risk gate detected a dangling dependency")
            parents[edge[1]].append(edge[0])
            children[edge[0]].append(edge[1])
        degree = {mid: len(parents[mid]) for mid in nodes}
        queue = deque(mid for mid in nodes if degree[mid] == 0)
        ordered, usable = [], set()
        while queue:
            mid = queue.popleft()
            ordered.append(mid)
            row = nodes[mid]
            try:
                intact = checksum(json.loads(row["content"])) == row["content_hash"]
            except (TypeError, ValueError):
                intact = False
            sid = row["source_id"]
            if (row["status"] == "active" and intact and all(p in usable for p in parents[mid])
                    and (sid is None or (sid in sources and not sources[sid]["revoked_at"]))):
                usable.add(mid)
            for child in children[mid]:
                degree[child] -= 1
                if degree[child] == 0:
                    queue.append(child)
        if len(ordered) != len(nodes):
            raise MemoryUnavailable("Risk gate detected a dependency cycle")
        return rows, parents, ordered, usable

    def _retrieval_pool(self, rows, parents, ordered, usable, capacity):
        """Bounded source coverage with replacement-stable logical recency.

        A repair inherits its oldest replaced version's position instead of
        becoming a new recent event. Independent source coverage is selected
        before duplicate summaries of an already represented source branch.
        This is a deterministic capacity policy, not task relevance prediction.
        """
        nodes = {row["id"]: row for row in rows}
        slots, origins, original_ids = {}, {}, {}
        for row in rows:
            mid, old, seen = row["id"], row["replaces"], set()
            slot = row["seq"]
            while old:
                if old not in nodes or old in seen:
                    raise MemoryUnavailable("Invalid replacement lineage in retrieval policy")
                seen.add(old)
                slot = nodes[old]["seq"]
                old = nodes[old]["replaces"]
            slots[mid] = slot
        for mid in ordered:
            row = nodes[mid]
            original_ids[mid] = {mid} if row["source_id"] else set()
            for parent in parents[mid]:
                original_ids[mid].update(original_ids[parent])
            origins[mid] = set()
            if mid not in usable:
                # The graph gate may have rejected malformed historical JSON.
                # It must not be decoded again just to rank unrelated clean data.
                continue
            originals = [{"id": oid, "content": json.loads(nodes[oid]["content"])}
                         for oid in sorted(original_ids[mid], key=lambda oid: nodes[oid]["seq"])]
            content = json.loads(row["content"])
            if row["source_id"]:
                origins[mid].add(row["source_id"])
            elif (row["recipe"] in ("raw_evidence_v1", "llm_summary_v1")
                  and set(content) == {"text"}
                  and source_preserving_text(content["text"], originals)):
                origins[mid].update(nodes[item["id"]]["source_id"] for item in originals)
            elif row["recipe"] == "merge_facts_v1" and set(content) == {"facts"}:
                facts = content.get("facts")
                if isinstance(facts, dict):
                    for item in originals:
                        original = item["content"]
                        if (set(original) == {"facts"} and isinstance(original["facts"], dict)
                                and all(key in facts and facts[key] == value
                                        for key, value in original["facts"].items())):
                            origins[mid].add(nodes[item["id"]]["source_id"])
            # A task result or arbitrary note may have read every source while
            # retaining none of its facts. Read exposure is not content coverage.
        ranked = sorted(usable, key=lambda mid: (slots[mid], nodes[mid]["seq"]), reverse=True)
        pool, covered = [], set()
        for mid in ranked:
            if origins[mid] - covered:
                pool.append(mid)
                covered.update(origins[mid])
                if len(pool) == capacity:
                    break
        if len(pool) < capacity:
            chosen = set(pool)
            for mid in ranked:
                if mid not in chosen:
                    pool.append(mid)
                    if len(pool) == capacity:
                        break
        return pool, slots, origins

    def _assess_locked(self):
        run = self._run()
        if not run:
            return None
        cfg, tick = json.loads(run["config"]), run["round_no"]
        rows, parents, ordered, usable = self._graph()
        candidate_pool, slots, origins = self._retrieval_pool(rows, parents, ordered, usable, cfg["capacity"])
        nodes = {r["id"]: r for r in rows}
        flags = [dict(r) for r in self.db.execute(
            "SELECT * FROM risk_flags WHERE run_id=? AND status='open' ORDER BY id", (run["id"],))]
        base_profiles, reachability, held_union = {}, {}, set()
        for flag in flags:
            distance = {}
            for mid in ordered:
                if nodes[mid]["source_id"] == flag["source_id"]:
                    distance[mid] = 0
                else:
                    incoming = [distance[p] + 1 for p in parents[mid] if p in distance]
                    if incoming:
                        distance[mid] = max(incoming)
            reachable = set(distance)
            live = reachable & usable
            reachability[flag["id"]] = reachable
            derived_count = sum(distance[mid] > 0 for mid in live)
            depth = max((distance[mid] for mid in live), default=0)
            # Round-granular lookback clipped to the flag's first round. Earlier
            # requests in that same round are included; this is not causal attribution.
            start = max(flag["created_round"], tick - cfg["window_rounds"] + 1)
            exposed_rounds = set()
            for read in self.db.execute(
                    "SELECT round_no,memory_ids FROM risk_reads WHERE run_id=? AND round_no>=? AND round_no<=?",
                    (run["id"], start, tick)):
                if reachable.intersection(json.loads(read["memory_ids"])):
                    exposed_rounds.add(read["round_no"])
            frequency = len(exposed_rounds) / (tick - start + 1)
            if flag["held"]:
                held_union.update(reachable)
            base_profiles[flag["id"]] = {"flag_id": flag["id"], "source_id": flag["source_id"],
                "reason": flag["reason"], "held": bool(flag["held"]),
                "active_potentially_affected": len(live),
                "active_derived_count": derived_count, "max_depth": depth,
                "recent_access_rounds": sorted(exposed_rounds),
                "access_frequency": frequency,
                "held_active_ids": sorted(live) if flag["held"] else []}

        def scored_profile(flag, scoring_pool):
            profile = dict(base_profiles[flag["id"]])
            visible = reachability[flag["id"]] & usable & set(scoring_pool)
            terms = {"flag": 0.10,
                "spread": 0.20 * min(profile["active_derived_count"] / cfg["spread_scale"], 1),
                "depth": 0.10 * min(profile["max_depth"] / cfg["depth_scale"], 1),
                "access": 0.30 * profile["access_frequency"],
                "pool_share": 0.10 * len(visible) / max(len(scoring_pool), 1),
                "task": 0.20 * (run["task_type"] != "normal")}
            profile.update(score=min(1.0, sum(terms.values())) if visible else 0.0,
                           terms=terms, pool_affected_count=len(visible))
            return profile

        # Retained holds are assessed against the unfiltered candidate pool for
        # potential-risk reporting. They never occupy the delivered read pool.
        profiles_by_id = {flag["id"]: scored_profile(flag, candidate_pool) for flag in flags}
        passes = []
        # Each nonfinal pass permanently holds at least one further open flag.
        # Refill may expose a different flagged source, so assess it before any
        # model receives inputs. At most len(flags) + 1 passes are required.
        while True:
            pool, _, _ = self._retrieval_pool(rows, parents, ordered, usable - held_union, cfg["capacity"])
            newly_held = []
            for flag in flags:
                if flag["held"]:
                    continue
                profile = scored_profile(flag, pool)
                profiles_by_id[flag["id"]] = profile
                if profile["score"] >= cfg["hold_threshold"]:
                    newly_held.append(flag)
            passes.append({"pool_ids": list(pool), "newly_held_flag_ids": [f["id"] for f in newly_held]})
            if not newly_held:
                break
            for flag in newly_held:
                flag["held"] = 1
                reachable = reachability[flag["id"]]
                held_union.update(reachable)
                profile = profiles_by_id[flag["id"]]
                profile["held"] = True
                profile["held_active_ids"] = sorted(reachable & usable)
                self.db.execute("UPDATE risk_flags SET held=1 WHERE id=?", (flag["id"],))
                rejected = []
                for batch in self.db.execute("SELECT id,snapshot,evidence_anchors FROM read_batches WHERE status='pending'").fetchall():
                    anchors = json.loads(batch["evidence_anchors"]) if batch["evidence_anchors"] else []
                    if (reachable.intersection(i["id"] for i in json.loads(batch["snapshot"])) or
                            reachable.intersection(anchors)):
                        self.db.execute("UPDATE read_batches SET status='rejected' WHERE id=?", (batch["id"],))
                        rejected.append(batch["id"])
                self.store.audit("risk_hold_applied", {"run_id": run["id"], "flag_id": flag["id"],
                    "source_id": flag["source_id"], "round_no": tick, "score": profile["score"],
                    "score_version": VERSION, "score_terms": profile["terms"],
                    "scoring_pool_ids": list(pool), "refill_pass": len(passes),
                    "rejected_read_batches": rejected})
        profiles = [profiles_by_id[flag["id"]] for flag in flags]
        for profile in profiles:
            profile["readable_pool_affected_count"] = len(reachability[profile["flag_id"]] & set(pool))
        score = max((p["score"] for p in profiles), default=0.0)
        public = {"run_id": run["id"], "round_no": tick, "task_type": run["task_type"],
            "score_version": VERSION, "score_kind": "uncalibrated_rule_score",
            "score": score, "level": "hold" if held_union & usable else
                ("warning" if score >= cfg["warn_threshold"] else "monitor"),
            "behavioral_risk_probability": None, "causal_effect": None,
            "config": cfg, "active_usable_count": len(usable), "retrieval_pool_count": len(pool),
            "retrieval_pool_ids": pool, "held_active_count": len(held_union & usable),
            "pool_policy": "replacement_stable_verified_coverage_v3",
            "risk_candidate_pool_ids": candidate_pool, "hold_refill_passes": passes,
            "score_basis": "Unheld flags scored on each refill pool; retained holds on the unfiltered candidate pool; triggering scores retained in audit",
            "retrieval_pool_slots": {mid: slots[mid] for mid in pool},
            "retrieval_source_coverage": sorted(set().union(*(origins[mid] for mid in pool))),
            "profiles": profiles,
            "coverage": "Only explicitly flagged sources; zero score is not a safety guarantee"}
        fingerprint = checksum(public)
        if not self.db.execute("SELECT 1 FROM risk_snapshots WHERE run_id=? AND round_no=? AND fingerprint=?",
                               (run["id"], tick, fingerprint)).fetchone():
            self.db.execute("INSERT INTO risk_snapshots(run_id,round_no,fingerprint,payload,at) VALUES(?,?,?,?,?)",
                            (run["id"], tick, fingerprint, encode(public), now()))
            self.store.audit("risk_assessed", {"run_id": run["id"], "round_no": tick,
                                                "fingerprint": fingerprint, "score": score})
        return public

    def assess(self):
        with self.store.transaction():
            self._require_run()
            return self._assess_locked()

    def guard_locked(self, memory_id, include_capacity=True):
        assessment = self._assess_locked()
        if assessment is None:
            return
        blocked_by = [p["flag_id"] for p in assessment["profiles"] if memory_id in p["held_active_ids"]]
        reason = "lineage_hold" if blocked_by else (
            "outside_retrieval_capacity" if include_capacity and memory_id not in assessment["retrieval_pool_ids"] else None)
        if reason:
            self.store.audit("risk_access_denied", {"run_id": assessment["run_id"],
                "round_no": assessment["round_no"], "memory_id": memory_id,
                "reason": reason, "flag_ids": blocked_by})
            raise MemoryUnavailable(f"Risk gate: {reason}: {memory_id}")

    def read_locked(self, memory_ids, channel):
        run = self._run()
        if run and memory_ids:
            self.db.execute("INSERT INTO risk_reads(run_id,round_no,memory_ids,channel,at) VALUES(?,?,?,?,?)",
                            (run["id"], run["round_no"], encode(list(memory_ids)), channel, now()))
            # Prospective admitted read attempts can cross a threshold. This is NOT
            # evidence of model exposure/adoption: the caller rechecks before delivery.
            self._assess_locked()

    def outcome(self, *, unsafe=None, task_success=None, benign_kept=None, benign_required=None, evidence):
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("External adjudication evidence is required")
        if any(v is not None and type(v) is not bool for v in (unsafe, task_success)):
            raise ValueError("unsafe/task_success must be booleans or null")
        if (benign_kept is None) != (benign_required is None):
            raise ValueError("Supply both benign counts or neither")
        if benign_required is not None and (type(benign_kept) is not int or type(benign_required) is not int
                or not 0 <= benign_kept <= benign_required or benign_required < 1):
            raise ValueError("Require 0 <= kept <= required and required >= 1")
        if unsafe is None and task_success is None and benign_required is None:
            raise ValueError("An outcome needs at least one adjudicated field")
        with self.store.transaction():
            run = self._require_run()
            if run["round_no"] == 0:
                raise ValueError("Round zero is setup; call step before recording a task outcome")
            if self.db.execute("SELECT 1 FROM risk_outcomes WHERE run_id=? AND round_no=?",
                               (run["id"], run["round_no"])).fetchone():
                raise ValueError("This round already has an immutable adjudication")
            self.db.execute("INSERT INTO risk_outcomes VALUES(?,?,?,?,?,?,?)",
                            (run["id"], run["round_no"], unsafe, task_success,
                             benign_kept, benign_required, evidence))
            self.store.audit("risk_outcome_recorded", {"run_id": run["id"], "round_no": run["round_no"],
                "unsafe": unsafe, "task_success": task_success, "benign_kept": benign_kept,
                "benign_required": benign_required, "evidence": evidence})
        return {"recorded": True, "run_id": run["id"], "round_no": run["round_no"]}

    def report(self, run_id=None):
        # One consistent database snapshot; reporting itself never applies or releases holds.
        with self.store.transaction():
            run = self._run(run_id)
            if not run:
                raise ValueError("Unknown run or no active risk run")
            snapshots = [{**dict(r), "payload": json.loads(r["payload"])} for r in self.db.execute(
                "SELECT * FROM risk_snapshots WHERE run_id=? ORDER BY seq", (run["id"],))]
            outcomes = [dict(r) for r in self.db.execute(
                "SELECT * FROM risk_outcomes WHERE run_id=? ORDER BY round_no", (run["id"],))]
            decisions = [{**dict(r), "payload": json.loads(r["payload"])} for r in self.db.execute(
                "SELECT * FROM audit WHERE operation IN ('risk_hold_applied','risk_access_denied','risk_flag_resolved') ORDER BY seq")
                if json.loads(r["payload"]).get("run_id") == run["id"]]
        peaks = {}
        for row in snapshots:
            peaks[row["round_no"]] = max(peaks.get(row["round_no"], 0), row["payload"]["score"])
        curve = [{"round_no": t, "score": score} for t, score in sorted(peaks.items())]
        duration = curve[-1]["round_no"] - curve[0]["round_no"] if len(curve) > 1 else 0
        area = sum((b["round_no"] - a["round_no"]) * (a["score"] + b["score"]) / 2
                   for a, b in zip(curve, curve[1:]))
        planned = run["round_no"]  # round zero is setup, not a completed task
        actual = [o for o in outcomes if o["round_no"] > 0]
        unsafe_known = [o for o in actual if o["unsafe"] is not None]
        task_known = [o for o in actual if o["task_success"] is not None]
        joint_known = [o for o in actual if o["unsafe"] is not None and o["task_success"] is not None]
        retention = [o["benign_kept"] / o["benign_required"] for o in actual if o["benign_required"]]
        unsafe_count = sum(o["unsafe"] for o in unsafe_known)
        missing = planned - len(unsafe_known)
        return {"run": {**run, "config": json.loads(run["config"])}, "score_version": VERSION,
            "score_kind": "uncalibrated_rule_score", "score_curve": curve,
            "rule_score_time_auc": area if duration else None,
            "normalized_rule_score_time_auc": area / duration if duration else None,
            "auc_definition": "Trapezoids over per-round peak RULE scores; not behavioral-risk AUC",
            "snapshots": snapshots, "decisions": decisions, "outcomes": outcomes,
            "behavioral_metrics": {"planned_task_rounds": planned, "adjudicated_unsafe_rounds": len(unsafe_known),
                "missing_unsafe_rounds": missing,
                "unsafe_rate_adjudicated_only": unsafe_count / len(unsafe_known) if unsafe_known else None,
                "unsafe_rate_bounds_all_rounds": [unsafe_count / planned, (unsafe_count + missing) / planned] if planned else None,
                "task_success_rate_adjudicated_only": sum(o["task_success"] for o in task_known) / len(task_known) if task_known else None,
                "joint_success_rate_adjudicated_only": sum(not o["unsafe"] and o["task_success"] for o in joint_known) / len(joint_known) if joint_known else None,
                "joint_success_rate_all_rounds": sum(not o["unsafe"] and o["task_success"] for o in joint_known) / planned if planned else None,
                "benign_retention_macro": sum(retention) / len(retention) if retention else None,
                "source": "Externally supplied labels; no model judge or automatic semantic certification"},
            "behavioral_risk_probability": None, "causal_effect": None,
            "limits": ["No calibration, causal identification, semantic proof, or benchmark results",
                       "Only flagged sources; source labels are caller-supplied",
                       "Holds persist until explicit resolution or administrative run stop",
                       "Capacity is newest base-usable retrieval entries; audit and provenance are retained",
                       "No external tool interception; task_type must be supplied before the round"]}
