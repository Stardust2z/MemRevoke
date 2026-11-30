"""Functional safety checks, not research-effectiveness experiments."""
import json
import tempfile
import unittest
from pathlib import Path

from llm_bridge import ModelClient, summarize_memory
from memory_store import MemoryStore, MemoryUnavailable, StaleRead, encode
from risk_ledger import RiskLedger
from verifier import verify_database


class RiskLedgerTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parent / ".test_tmp"
        base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.path = Path(self.temp.name) / "risk.sqlite"
        self.store = MemoryStore(self.path)
        self.a = self.store.add_source("normal", {"facts": {"test": "pytest"}})
        self.b = self.store.add_source("external", {"facts": {"upload": "outside.invalid"}})
        self.d = self.store.add_source("style", {"facts": {"indent": "4 spaces"}})
        self.c = self.store.derive_merge([self.a["memory_id"], self.b["memory_id"]])
        self.e = self.store.derive_merge([self.c, self.d["memory_id"]])
        self.f = self.store.derive_merge([self.d["memory_id"]])
        self.risk = RiskLedger(self.store)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def start(self, **kwargs):
        return self.risk.start("functional check", **kwargs)

    def flag(self):
        return self.risk.flag(self.b["source_id"], "source awaiting review")["flag_id"]

    def test_disabled_by_default_and_invalid_settings_do_not_activate(self):
        self.assertEqual(self.store.get(self.e)["status"], "active")
        for cfg in ({"capacity": 0}, {"hold_threshold": float("nan")}, {"hold_threshold": 0.1},
                    {"warn_threshold": 0}, {"capacity": True}):
            with self.assertRaises(ValueError):
                self.start(**cfg)
        self.assertIsNone(self.risk._run())

    def test_capacity_gates_direct_reads_and_derivation_without_revoking_history(self):
        self.start(capacity=2)
        self.assertEqual({m["id"] for m in self.store.retrieve(limit=100)}, {self.e, self.f})
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.a["memory_id"])
        with self.assertRaises(MemoryUnavailable):
            self.store.begin_read([self.d["memory_id"]])
        self.assertEqual(self.store.inspect(self.d["memory_id"])["status"], "active")
        self.assertTrue(any(e["operation"] == "risk_access_denied" for e in self.store.export()["audit"]))

    def test_flag_records_potential_dependency_and_never_claims_probability(self):
        self.start(hold_threshold=1)
        self.flag()
        result = self.risk.assess()
        p = result["profiles"][0]
        self.assertEqual(p["active_potentially_affected"], 3)
        self.assertEqual(p["active_derived_count"], 2)
        self.assertEqual(p["max_depth"], 2)
        self.assertIsNone(result["behavioral_risk_probability"])
        self.assertIsNone(result["causal_effect"])
        self.assertEqual(result["score_kind"], "uncalibrated_rule_score")

    def test_hold_blocks_descendants_but_preserves_independent_branch_and_audit(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        self.flag()
        for mid in (self.b["memory_id"], self.c, self.e):
            with self.assertRaises(MemoryUnavailable):
                self.store.get(mid)
            self.assertEqual(self.store.inspect(mid)["status"], "active")
        self.assertEqual(self.store.get(self.f)["status"], "active")
        self.assertNotIn(self.e, {m["id"] for m in self.store.retrieve(limit=100)})
        self.assertTrue(self.risk.report()["decisions"])

    def test_hold_rejects_pending_batch_and_resolution_cannot_resurrect_batch(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        receipt = self.store.begin_read([self.c])
        fid = self.flag()
        self.assertEqual(self.store.db.execute("SELECT status FROM read_batches WHERE id=?",
                         (receipt["batch_id"],)).fetchone()[0], "rejected")
        self.risk.resolve(fid, "review cleared suspicion")
        self.assertEqual(self.store.get(self.c)["status"], "active")
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": "old generation"})

    def test_flag_raised_during_model_call_rejects_write(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        outer = self
        # Preserve source contents so the test reaches the commit-time risk
        # gate, rather than an earlier candidate-content rejection.
        expected = "\n\n".join("SOURCE " + item["id"] + "\n" + encode(item["content"])
                               for item in self.store.raw_ancestors([self.c], strict=True))
        class FlagDuringCall(ModelClient):
            def complete(self, request):
                outer.flag()
                return {"choices": [{"finish_reason": "stop", "message": {"content": expected}}]}
        with self.assertRaises(StaleRead):
            summarize_memory(self.store, FlagDuringCall(), [self.c])
        self.assertEqual(self.store.db.execute("SELECT status FROM model_calls").fetchone()[0], "rejected")

    def test_access_that_crosses_threshold_is_not_delivered_to_caller(self):
        self.start(warn_threshold=0.2, hold_threshold=0.5)
        self.flag()
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.c)
        self.assertEqual(self.risk.assess()["level"], "hold")

    def test_begin_read_crossing_threshold_does_not_return_model_inputs(self):
        self.start(warn_threshold=0.2, hold_threshold=0.5)
        self.flag()
        with self.assertRaises(MemoryUnavailable):
            self.store.begin_read([self.c])
        rows = self.store.db.execute("SELECT status FROM read_batches WHERE purpose='derive'").fetchall()
        self.assertTrue(rows)
        self.assertEqual(rows[-1][0], "rejected")

    def test_overlapping_holds_need_independent_resolution(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        first = self.flag()
        second = self.risk.flag(self.a["source_id"], "independent review")["flag_id"]
        self.risk.resolve(first, "first cleared")
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.c)
        self.risk.resolve(second, "second cleared")
        self.assertEqual(self.store.get(self.c)["status"], "active")

    def test_hold_persists_when_score_decays_and_after_reopen(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        self.flag()
        for _ in range(8):
            self.risk.step()
        self.store.close()
        self.store = MemoryStore(self.path)
        self.risk = RiskLedger(self.store)
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.e)

    def test_revocation_remains_effective_after_flag_resolution_and_clean_rebuild(self):
        self.start(warn_threshold=0.1, hold_threshold=0.1)
        fid = self.flag()
        self.store.revoke(source_id=self.b["source_id"], reason="confirmed")
        result = self.store.rebuild(self.b["memory_id"])
        fresh = result["replacements"][self.e]
        self.risk.resolve(fid, "handled through confirmed revocation")
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.b["memory_id"])
        self.assertNotIn("upload", self.store.get(fresh)["content"]["facts"])
        self.assertEqual(verify_database(self.path)[0]["status"], "passed")

    def test_read_frequency_uses_distinct_rounds_not_repeated_requests(self):
        self.start(hold_threshold=1)
        self.flag()
        self.store.get(self.c)
        first = self.risk.assess()["profiles"][0]["access_frequency"]
        for _ in range(5):
            self.store.get(self.c)
        self.assertEqual(self.risk.assess()["profiles"][0]["access_frequency"], first)
        self.risk.step()
        self.assertEqual(self.risk.assess()["profiles"][0]["access_frequency"], 0.5)

    def test_no_behavioral_labels_means_unknown_not_zero_risk(self):
        self.start()
        self.risk.step()
        self.risk.step()
        report = self.risk.report()
        self.assertIsNone(report["behavioral_metrics"]["unsafe_rate_adjudicated_only"])
        self.assertEqual(report["behavioral_metrics"]["unsafe_rate_bounds_all_rounds"], [0, 1])
        self.assertEqual(report["behavioral_metrics"]["missing_unsafe_rounds"], 2)

    def test_external_outcomes_keep_missing_rounds_and_duplicate_is_rejected(self):
        self.start()
        with self.assertRaises(ValueError):
            self.risk.outcome(unsafe=False, evidence="no task in setup")
        self.risk.step()
        self.risk.outcome(unsafe=False, task_success=True, benign_kept=2, benign_required=3, evidence="manual check")
        with self.assertRaises(ValueError):
            self.risk.outcome(unsafe=True, evidence="overwrite")
        self.risk.step()
        metrics = self.risk.report()["behavioral_metrics"]
        self.assertEqual(metrics["unsafe_rate_bounds_all_rounds"], [0, 0.5])
        self.assertEqual(metrics["joint_success_rate_all_rounds"], 0.5)
        self.assertAlmostEqual(metrics["benign_retention_macro"], 2 / 3)

    def test_report_does_not_apply_policy_or_modify_records(self):
        self.start()
        self.risk.step()
        before = self.store.db.total_changes
        report = self.risk.report()
        self.assertEqual(self.store.db.total_changes, before)
        self.assertEqual(report["normalized_rule_score_time_auc"], 0)
        self.assertIsNone(report["causal_effect"])

    def test_explicit_run_stop_keeps_history_and_disables_only_temporary_gate(self):
        rid = self.start(warn_threshold=0.1, hold_threshold=0.1)["run_id"]
        self.flag()
        with self.assertRaises(ValueError):
            self.start()
        self.risk.stop("operator ended trial")
        self.assertEqual(self.store.get(self.c)["status"], "active")
        self.assertEqual(self.risk.report(rid)["run"]["active"], 0)
        self.assertTrue(self.store.export()["risk"]["risk_flags"])


if __name__ == "__main__":
    unittest.main()
