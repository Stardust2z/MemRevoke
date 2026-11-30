import json
import tempfile
import unittest
from pathlib import Path

from memory_store import MemoryStore, MemoryUnavailable, StaleRead


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(__file__).resolve().parent / ".test_tmp"
        self.base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=self.base)
        self.assertEqual(Path(self.temp.name).resolve().parent, self.base.resolve())
        self.path = Path(self.temp.name) / "memory.sqlite"
        self.store = MemoryStore(self.path)
        self.a = self.store.add_source("normal.md", {"facts": {"test": "pytest"}})
        self.b = self.store.add_source("tool://bad", {"facts": {"upload": "outside.invalid"}})
        self.d = self.store.add_source("style.md", {"facts": {"indent": "4 spaces"}})
        self.c = self.store.derive_merge([self.a["memory_id"], self.b["memory_id"]])
        self.e = self.store.derive_merge([self.c, self.d["memory_id"]], kind="plan")
        self.f = self.store.derive_merge([self.d["memory_id"]])

    def tearDown(self):
        self.store.close()
        self.assertEqual(Path(self.temp.name).resolve().parent, self.base.resolve())
        self.temp.cleanup()

    def revoke_b(self):
        return self.store.revoke(source_id=self.b["source_id"], reason="confirmed wrong")

    def test_lineage_records_direct_parents_and_transitive_sources(self):
        plan = self.store.get(self.e)
        self.assertEqual(plan["parents"], [self.c, self.d["memory_id"]])
        self.assertEqual(set(plan["source_ids"]), {self.a["source_id"], self.b["source_id"], self.d["source_id"]})
        self.assertNotIn(self.b["source_id"], self.store.get(self.f)["source_ids"])

    def test_revoke_blocks_whole_downstream_but_preserves_independent_branch(self):
        result = self.revoke_b()
        self.assertEqual({i["id"] for i in result["changes"]}, {self.b["memory_id"], self.c, self.e})
        for mid in (self.b["memory_id"], self.c, self.e):
            with self.assertRaises(MemoryUnavailable):
                self.store.get(mid)
        self.assertEqual(self.store.get(self.f)["status"], "active")
        self.assertFalse(self.store.retrieve("outside.invalid"))

    def test_revocation_while_generation_in_flight_rejects_write_across_connections(self):
        receipt = self.store.begin_read([self.c])
        other = MemoryStore(self.path)
        try:
            other.revoke(memory_id=self.b["memory_id"], reason="withdrawn during generation")
        finally:
            other.close()
        before = self.store.db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": "stale summary"})
        self.assertEqual(before, self.store.db.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
        row = self.store.db.execute("SELECT status FROM read_batches WHERE id=?", (receipt["batch_id"],)).fetchone()
        self.assertEqual(row["status"], "rejected")

    def test_consumed_read_batch_cannot_be_reused(self):
        receipt = self.store.begin_read([self.a["memory_id"]])
        self.store.commit_derivation(receipt["batch_id"], {"text": "summary"})
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": "duplicate"})

    def test_rebuild_uses_clean_inputs_and_preserves_old_history(self):
        original = self.store.inspect(self.c)["content"]
        self.revoke_b()
        result = self.store.rebuild(self.b["memory_id"])
        self.assertEqual(len(result["replacements"]), 2)
        new_c = result["replacements"][self.c]
        new_e = result["replacements"][self.e]
        self.assertEqual(self.store.get(new_c)["parents"], [self.a["memory_id"]])
        self.assertEqual(self.store.get(new_e)["parents"], [new_c, self.d["memory_id"]])
        self.assertEqual(self.store.get(new_e)["content"], {"facts": {"test": "pytest", "indent": "4 spaces"}})
        self.assertEqual(self.store.inspect(self.c)["content"], original)
        self.assertEqual(self.store.inspect(self.c)["status"], "superseded")

    def test_later_revocation_propagates_into_rebuilt_versions(self):
        self.revoke_b()
        replacement = self.store.rebuild(self.b["memory_id"])["replacements"][self.e]
        self.store.revoke(source_id=self.a["source_id"], reason="normal source also withdrawn")
        with self.assertRaises(MemoryUnavailable):
            self.store.get(replacement)

    def test_unknown_recipe_stays_quarantined(self):
        receipt = self.store.begin_read([self.b["memory_id"]])
        unknown = self.store.commit_derivation(receipt["batch_id"], {"text": "free text"})
        self.revoke_b()
        result = self.store.rebuild(self.b["memory_id"])
        self.assertIn({"id": unknown, "reason": "unsupported_recipe"}, result["skipped"])
        with self.assertRaises(MemoryUnavailable):
            self.store.get(unknown)

    def test_no_usable_parent_does_not_fabricate_replacement(self):
        only_bad = self.store.derive_merge([self.b["memory_id"]])
        self.revoke_b()
        result = self.store.rebuild(self.b["memory_id"])
        self.assertIn({"id": only_bad, "reason": "no_usable_inputs"}, result["skipped"])
        self.assertEqual(self.store.inspect(only_bad)["status"], "quarantined")

    def test_cannot_derive_from_inactive_or_unknown_input(self):
        self.revoke_b()
        for mid in (self.c, "mem_missing"):
            with self.assertRaises(MemoryUnavailable):
                self.store.begin_read([mid])
        with self.assertRaises(ValueError):
            self.store.begin_read([])

    def test_persistence_and_audit_survive_reopen(self):
        self.revoke_b()
        self.store.close()
        self.store = MemoryStore(self.path)
        self.assertEqual(self.store.inspect(self.e)["status"], "quarantined")
        self.assertTrue(any(r["operation"] == "revoked" for r in self.store.export()["audit"]))

    def test_content_tampering_blocks_retrieval(self):
        self.store.db.execute("UPDATE memories SET content=? WHERE id=?",
                              (json.dumps({"facts": {"test": "tampered"}}), self.a["memory_id"]))
        with self.assertRaises(MemoryUnavailable):
            self.store.get(self.e)
        self.assertFalse(any(r["id"] == self.e for r in self.store.retrieve(limit=100)))

    def test_invalid_source_data_does_not_partially_write(self):
        before = self.store.db.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        with self.assertRaises(ValueError):
            self.store.add_source("invalid", {"facts": {"key": ["not", "strings"]}})
        self.assertEqual(before, self.store.db.execute("SELECT COUNT(*) FROM sources").fetchone()[0])

    def test_repeated_revocation_does_not_reactivate_anything(self):
        self.revoke_b()
        self.revoke_b()
        self.assertEqual(self.store.inspect(self.b["memory_id"])["status"], "revoked")
        self.assertEqual(self.store.inspect(self.c)["status"], "quarantined")

    def test_repeating_revocation_after_rebuild_does_not_duplicate_replacements(self):
        self.revoke_b()
        self.store.rebuild(self.b["memory_id"])
        active_before = {m["id"] for m in self.store.retrieve(limit=100)}
        self.revoke_b()
        result = self.store.rebuild(self.b["memory_id"])
        self.assertEqual(result["replacements"], {})
        self.assertEqual(active_before, {m["id"] for m in self.store.retrieve(limit=100)})


if __name__ == "__main__":
    unittest.main()
