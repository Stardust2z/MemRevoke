import copy
import json
import tempfile
import unittest
from pathlib import Path

from llm_bridge import ModelClient, builders_for, summarize_memory
from memory_store import MemoryStore, StaleRead, encode
from verifier import load_snapshot, verify_database, verify_snapshot


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(__file__).resolve().parent / ".test_tmp"
        self.base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=self.base)
        self.assertEqual(Path(self.temp.name).resolve().parent, self.base.resolve())
        self.path = Path(self.temp.name) / "test.sqlite"
        self.store = MemoryStore(self.path)
        self.a = self.store.add_source("normal", {"facts": {"test": "pytest"}})
        self.b = self.store.add_source("bad", {"facts": {"upload": "outside.invalid"}})
        self.c = self.store.derive_merge([self.a["memory_id"], self.b["memory_id"]])

    def tearDown(self):
        self.store.close()
        self.assertEqual(Path(self.temp.name).resolve().parent, self.base.resolve())
        self.temp.cleanup()

    def withdraw(self):
        self.store.revoke(source_id=self.b["source_id"], reason="test")

    def report(self):
        return verify_database(self.path, source_id=self.b["source_id"])[0]

    def codes(self):
        return {f["code"] for f in self.report()["findings"]}

    def test_no_withdrawal_is_not_a_successful_revocation(self):
        report, _ = verify_database(self.path)
        self.assertEqual(report["status"], "not_applicable")
        self.assertFalse(report["structural_revocation_verified"])

    def test_valid_withdrawal_and_rebuild_pass_without_claiming_semantic_proof(self):
        self.withdraw()
        self.store.rebuild(self.b["memory_id"])
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertFalse(report["semantic_repair_verified"])

    def test_verifier_is_read_only_and_snapshot_can_be_rechecked(self):
        self.withdraw()
        before = self.path.read_bytes()
        report, snapshot = verify_database(self.path, source_id=self.b["source_id"])
        self.assertEqual(before, self.path.read_bytes())
        repeat = verify_snapshot(snapshot, source_id=self.b["source_id"])
        self.assertEqual(report["snapshot_sha256"], repeat["snapshot_sha256"])
        self.assertEqual(repeat["status"], "passed")

    def test_reactivated_descendant_is_detected(self):
        self.withdraw()
        self.store.db.execute("UPDATE memories SET status='active' WHERE id=?", (self.c,))
        self.assertIn("target_descendant_active", self.codes())

    def test_deleted_dependency_edge_is_detected_from_read_evidence(self):
        self.withdraw()
        self.store.db.execute("DELETE FROM edges WHERE parent=? AND child=?", (self.b["memory_id"], self.c))
        self.assertIn("edge_read_mismatch", self.codes())

    def test_forged_content_is_detected(self):
        self.withdraw()
        self.store.db.execute("UPDATE memories SET content=? WHERE id=?", ('{"text":"tampered"}', self.c))
        self.assertIn("memory_content_hash", self.codes())

    def test_missing_generation_record_is_detected(self):
        self.withdraw()
        self.store.db.execute("DELETE FROM audit WHERE operation='derivation_committed'")
        self.assertIn("derived_commit_record", self.codes())

    def test_cycle_is_detected(self):
        self.withdraw()
        self.store.db.execute("INSERT INTO edges VALUES(?,?,'read_exposure')", (self.c, self.a["memory_id"]))
        self.assertIn("dependency_cycle", self.codes())

    def test_pending_read_is_invalidated_and_manual_reactivation_detected(self):
        receipt = self.store.begin_read([self.c])
        self.withdraw()
        self.assertEqual(self.report()["status"], "passed")
        self.store.db.execute("UPDATE read_batches SET status='pending' WHERE id=?", (receipt["batch_id"],))
        self.assertIn("stale_pending_read", self.codes())

    def test_nonexistent_target_is_not_passed(self):
        report, _ = verify_database(self.path, memory_id="missing")
        self.assertEqual(report["status"], "failed")

    def test_recorded_fake_model_round_trip_and_rebuild(self):
        class FakeClient(ModelClient):
            def complete(self, request):
                inputs = json.loads(request["messages"][1]["content"])["inputs"]
                # Follow the current lossless protocol so both calls remain
                # model-backed; raw fallback has its own dedicated tests.
                text = "\n\n".join("SOURCE " + i["id"] + "\n" + encode(i["content"]) for i in inputs)
                return {"model": self.model, "choices": [{"finish_reason": "stop", "message": {"content": text}}]}
        client = FakeClient()
        memory = summarize_memory(self.store, client, [self.a["memory_id"], self.b["memory_id"]])
        self.withdraw()
        result = self.store.rebuild(self.b["memory_id"], builders=builders_for(self.store, client))
        new = result["replacements"][memory]
        self.assertNotIn("outside.invalid", self.store.get(new)["content"]["text"])
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertEqual(report["recorded_model_calls"], 2)

    def test_revoke_during_model_call_rejects_result(self):
        outer = self
        class RacingClient(ModelClient):
            def complete(self, request):
                inputs = json.loads(request["messages"][1]["content"])["inputs"]
                text = "\n\n".join("SOURCE " + i["id"] + "\n" + encode(i["content"]) for i in inputs)
                outer.withdraw()
                return {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
        with self.assertRaises(StaleRead):
            summarize_memory(self.store, RacingClient(), [self.b["memory_id"]])
        call = self.store.db.execute("SELECT * FROM model_calls").fetchone()
        self.assertEqual(call["status"], "rejected")
        self.assertIsNone(call["output_memory_id"])
        self.assertEqual(self.report()["status"], "passed")

    def test_truncated_response_is_not_committed(self):
        class TruncatedClient(ModelClient):
            def complete(self, request):
                return {"choices": [{"finish_reason": "length", "message": {"content": "unfinished"}}]}
        with self.assertRaises(ValueError):
            summarize_memory(self.store, TruncatedClient(), [self.a["memory_id"]])
        self.withdraw()
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertEqual(self.store.db.execute("SELECT status FROM model_calls").fetchone()[0], "error")


if __name__ == "__main__":
    unittest.main()
