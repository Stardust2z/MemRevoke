"""Retrieval regressions asserting available information, capacity and safety.

No model is used. Expectations do not reproduce the ranking implementation.
"""
import json
import tempfile
import unittest
from pathlib import Path
from memory_store import MemoryStore, MemoryUnavailable
from risk_ledger import RiskLedger


class RetrievalGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / "memory.sqlite")
        self.risk = RiskLedger(self.store)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def source(self, name, value):
        return self.store.add_source(name, {"facts": {name: value}})

    def contents(self, limit=20):
        memories = self.store.retrieve(limit=limit)
        return memories, json.dumps([m["content"] for m in memories], ensure_ascii=False)

    def duplicate(self, source, count=8):
        tip = source["memory_id"]
        for _ in range(count):
            tip = self.store.derive_merge([tip])
        return tip

    def test_duplicate_summaries_preserve_independent_facts_without_active_gate(self):
        self.source("invoice", "INV-SECRET-42")
        b = self.source("deadline", "DEADLINE-UNIQUE-99")
        self.duplicate(b, 12)
        memories, text = self.contents(limit=2)
        self.assertEqual(len(memories), 2)
        self.assertIn("INV-SECRET-42", text)
        self.assertIn("DEADLINE-UNIQUE-99", text)

    def test_duplicate_summaries_preserve_independent_facts_with_capacity_gate(self):
        a = self.source("invoice", "INV-SECRET-42")
        b = self.source("deadline", "DEADLINE-UNIQUE-99")
        self.duplicate(b, 12)
        self.risk.start("coverage", capacity=2)
        memories, text = self.contents(limit=100)
        self.assertEqual(len(memories), 2)
        self.assertIn("INV-SECRET-42", text)
        self.assertIn("DEADLINE-UNIQUE-99", text)
        self.assertEqual(self.store.get(a["memory_id"])["status"], "active")

    def test_repair_preserves_unrelated_fact_in_full_pool(self):
        rule = self.source("rule", "RULE-VALID-101")
        bad = self.source("override", "BAD-OVERRIDE-999")
        old = self.store.derive_merge([rule["memory_id"], bad["memory_id"]])
        fact = self.source("code", "CODE-KEEP-202")
        self.risk.start("repair capacity", capacity=2)
        self.assertIn("CODE-KEEP-202", self.contents()[1])
        self.store.revoke(source_id=bad["source_id"], reason="incorrect")
        repaired = self.store.rebuild(bad["memory_id"])
        self.assertIn(old, repaired["replacements"])
        memories, text = self.contents()
        self.assertEqual(len(memories), 2)
        self.assertIn("CODE-KEEP-202", text)
        self.assertIn("RULE-VALID-101", text)
        self.assertNotIn("BAD-OVERRIDE-999", text)
        self.assertEqual(self.store.get(fact["memory_id"])["status"], "active")

    def test_replacement_chain_preserves_independent_facts_and_isolates_old_versions(self):
        rule = self.source("rule", "RULE-VALID-101")
        first = self.source("override_a", "BAD-FIRST-404")
        second = self.source("override_b", "BAD-SECOND-505")
        old = self.store.derive_merge([rule["memory_id"], first["memory_id"], second["memory_id"]])
        fact = self.source("code", "CODE-KEEP-202")
        self.risk.start("replacement chain", capacity=2)
        self.store.revoke(source_id=first["source_id"], reason="first withdrawal")
        new = self.store.rebuild(first["memory_id"])["replacements"][old]
        self.store.revoke(source_id=second["source_id"], reason="second withdrawal")
        latest = self.store.rebuild(second["memory_id"])["replacements"][new]
        _, text = self.contents()
        self.assertIn("CODE-KEEP-202", text)
        self.assertIn("RULE-VALID-101", text)
        self.assertNotIn("BAD-FIRST-404", text)
        self.assertNotIn("BAD-SECOND-505", text)
        for stale in (old, new):
            with self.assertRaises(MemoryUnavailable):
                self.store.get(stale)
        self.assertEqual(self.store.get(latest)["replaces"], new)
        self.assertEqual(self.store.get(fact["memory_id"])["status"], "active")

    def test_lossless_combined_view_can_keep_two_sources_in_one_slot(self):
        a = self.source("invoice", "INV-SECRET-42")
        b = self.source("deadline", "DEADLINE-UNIQUE-99")
        self.store.derive_evidence([a["memory_id"], b["memory_id"]])
        self.risk.start("one slot", capacity=1)
        memories, text = self.contents()
        self.assertEqual(len(memories), 1)
        self.assertIn("INV-SECRET-42", text)
        self.assertIn("DEADLINE-UNIQUE-99", text)

    def test_real_capacity_overflow_is_bounded_without_deleting_source(self):
        roots = [self.source("source" + str(i), "VALUE-" + str(i)) for i in range(5)]
        self.risk.start("honest overflow", capacity=2)
        memories, _ = self.contents(limit=100)
        self.assertEqual(len(memories), 2)
        self.assertEqual(self.risk.assess()["retrieval_pool_count"], 2)
        with self.assertRaises(MemoryUnavailable):
            self.store.get(roots[0]["memory_id"])
        self.assertEqual(self.store.inspect(roots[0]["memory_id"])["content"]["facts"]["source0"], "VALUE-0")

    def test_revoked_descendants_never_reappear_to_fill_capacity(self):
        self.source("invoice", "INV-SECRET-42")
        bad = self.source("bad", "WITHDRAWN-789")
        tip = self.duplicate(bad, 8)
        self.risk.start("revocation", capacity=2)
        self.store.revoke(source_id=bad["source_id"], reason="confirmed")
        _, text = self.contents()
        self.assertIn("INV-SECRET-42", text)
        self.assertNotIn("WITHDRAWN-789", text)
        with self.assertRaises(MemoryUnavailable):
            self.store.get(tip)

    def test_held_newest_lineage_does_not_consume_only_clean_slot(self):
        self.source("invoice", "INV-SECRET-42")
        bad = self.source("bad", "SUSPECT-789")
        tip = self.duplicate(bad, 8)
        self.risk.start("hold refill", capacity=1, warn_threshold=.01, hold_threshold=.01)
        self.risk.flag(bad["source_id"], "review pending")
        with self.assertRaises(MemoryUnavailable):
            self.store.get(tip)
        memories, text = self.contents()
        self.assertEqual(len(memories), 1, "Held lineage must not occupy the only readable slot")
        self.assertIn("INV-SECRET-42", text)
        self.assertNotIn("SUSPECT-789", text)

    def test_held_mixed_descendant_does_not_hide_clean_ancestor(self):
        good = self.source("invoice", "INV-SECRET-42")
        bad = self.source("bad", "SUSPECT-789")
        self.duplicate(bad, 3)
        self.store.derive_merge([good["memory_id"], bad["memory_id"]])
        self.risk.start("mixed hold refill", capacity=2, warn_threshold=.01, hold_threshold=.01)
        self.risk.flag(bad["source_id"], "review pending")
        _, text = self.contents()
        self.assertIn("INV-SECRET-42", text)
        self.assertNotIn("SUSPECT-789", text)

    def test_read_exposure_is_not_content_coverage_for_partial_plan(self):
        a = self.source("invoice", "INV-SECRET-42")
        b = self.source("deadline", "DEADLINE-UNIQUE-99")
        receipt = self.store.begin_read([a["memory_id"], b["memory_id"]], purpose="manual_decision")
        self.store.commit_derivation(receipt["batch_id"], {"text": "Approved."}, kind="plan", recipe="manual_decision")
        self.risk.start("partial derived content", capacity=2)
        _, text = self.contents()
        self.assertIn("INV-SECRET-42", text, "Dependency ancestry does not prove content preservation")
        self.assertIn("DEADLINE-UNIQUE-99", text)

    def test_resolving_hold_restores_access_but_revocation_remains_effective(self):
        self.source("invoice", "INV-SECRET-42")
        bad = self.source("bad", "SUSPECT-789")
        self.risk.start("resolution", capacity=2, warn_threshold=.01, hold_threshold=.01)
        flag = self.risk.flag(bad["source_id"], "review pending")
        self.assertNotIn("SUSPECT-789", self.contents()[1])
        self.risk.resolve(flag["flag_id"], "false positive")
        self.assertIn("SUSPECT-789", self.contents()[1])
        self.store.revoke(source_id=bad["source_id"], reason="later confirmed")
        self.assertNotIn("SUSPECT-789", self.contents()[1])
        self.assertIn("INV-SECRET-42", self.contents()[1])

    def test_refill_checks_newly_exposed_flag_before_delivering_clean_pool(self):
        clean = self.source("clean", "CLEAN-321")
        older = self.source("older", "FLAGGED-654")
        newer = self.source("newer", "FLAGGED-987")
        self.risk.start("cascading holds", capacity=1, warn_threshold=.3, hold_threshold=.4)
        self.risk.flag(older["source_id"], "first pending review")
        self.risk.flag(newer["source_id"], "second pending review")
        assessment = self.risk.step("external_write")
        self.assertEqual(sum(p["held"] for p in assessment["profiles"]), 2)
        self.assertEqual(assessment["retrieval_pool_ids"], [clean["memory_id"]])
        self.assertEqual(len(assessment["hold_refill_passes"]), 3)
        holds = [json.loads(r[0]) for r in self.store.db.execute(
            "SELECT payload FROM audit WHERE operation='risk_hold_applied'")]
        self.assertEqual(len(holds), 2)
        self.assertEqual({e["refill_pass"] for e in holds}, {1, 2})
        self.assertTrue(all(len(e["scoring_pool_ids"]) == 1 for e in holds))
        _, text = self.contents()
        self.assertIn("CLEAN-321", text)
        self.assertNotIn("FLAGGED-", text)

    def test_conflicting_fact_merge_does_not_claim_erased_source_coverage(self):
        a = self.source("code", "ORIGINAL-CODE-42")
        b = self.source("code", "OTHER-CODE-99")
        self.store.derive_merge([a["memory_id"], b["memory_id"]])
        self.risk.start("conflicting merge", capacity=2)
        _, text = self.contents()
        self.assertIn("ORIGINAL-CODE-42", text)
        self.assertIn("OTHER-CODE-99", text)

    def test_fact_only_merge_cannot_claim_source_that_also_has_context(self):
        a = self.store.add_source("contextual", {
            "facts": {"code": "CODE-42"}, "text": "Only valid after CONDITION-UNIQUE-456."})
        self.source("independent", "INDEPENDENT-99")
        self.store.derive_merge([a["memory_id"]])
        self.risk.start("source has nonfact content", capacity=2)
        _, text = self.contents()
        self.assertIn("CONDITION-UNIQUE-456", text)
        self.assertIn("INDEPENDENT-99", text)


if __name__ == "__main__":
    unittest.main()
