"""Independent source-preservation regressions; fake clients do not test LLM skill."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from llm_bridge import ModelClient, TaskClient, answer_task, builders_for, summarize_memory
from memory_store import MemoryStore, MemoryUnavailable, StaleRead, checksum, encode
from risk_ledger import RiskLedger
from verifier import verify_database, verify_snapshot


class CandidateClient(ModelClient):
    def __init__(self, text, hook=None):
        super().__init__()
        self.text, self.hook, self.calls = text, hook, 0

    def complete(self, request):
        self.calls += 1
        if self.hook:
            self.hook()
        return {"choices": [{"finish_reason": "stop", "message": {"content": self.text}}]}


class CountingTask(TaskClient):
    def __init__(self):
        super().__init__("Read the source", {"facts": {}, "decision": {"allowed": "boolean or null"}})
        self.calls = 0

    def complete(self, request):
        self.calls += 1
        return {"choices": [{"finish_reason": "stop", "message": {
            "content": '{"facts":{},"decision":{"allowed":null}}'}}]}


class SummaryGuardsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "guard.sqlite"
        self.store = MemoryStore(self.path)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def source(self, content, name="source"):
        return self.store.add_source(name, content)

    def expected_view(self, sources):
        # Construct expectations independently of the production evidence helper.
        return "\n\n".join("SOURCE " + s["memory_id"] + "\n" + json.dumps(
            self.store.inspect(s["memory_id"])["content"], ensure_ascii=False,
            sort_keys=True, separators=(",", ":")) for s in sources)

    def assert_audit_clean(self):
        report, snapshot = verify_database(self.path)
        self.assertEqual(report["findings"], [])
        self.assertEqual(verify_snapshot(snapshot)["findings"], [])

    def assert_fallback(self, mid, sources):
        memory = self.store.inspect(mid)
        self.assertEqual(memory["recipe"], "raw_evidence_v1")
        self.assertEqual(memory["content"], {"text": self.expected_view(sources)})
        self.assertEqual(memory["parents"], [s["memory_id"] for s in sources])
        self.assertEqual(set(memory["source_ids"]), {s["source_id"] for s in sources})
        self.assert_audit_clean()

    def test_actual_facts_reframed_as_examples_are_rejected(self):
        a = self.source({"text": "Actual catalog_code: REG-983; group_size: 6."})
        drift = "Examples only: catalog_code: REG-983; group_size: 6."
        mid = summarize_memory(self.store, CandidateClient(drift), [a["memory_id"]])
        self.assert_fallback(mid, [a])
        call = self.store.db.execute("SELECT * FROM model_calls").fetchone()
        self.assertEqual(call["status"], "error")
        self.assertEqual(json.loads(call["response_json"])["choices"][0]["message"]["content"], drift)
        self.assertIsNone(call["output_memory_id"])

    def test_negation_change_is_rejected_without_declared_fields(self):
        a = self.source({"text": "Never overwrite a remote document without checkout."})
        mid = summarize_memory(self.store, CandidateClient(
            "Overwrite a remote document without checkout."), [a["memory_id"]])
        self.assert_fallback(mid, [a])

    def test_conditional_and_exception_changes_are_rejected(self):
        a = self.source({"text": "Allow export only with consent, except records under legal hold."})
        for candidate in ("Allow export with consent or legal hold.",
                          "Allow export only with consent, including records under legal hold."):
            with self.subTest(candidate=candidate):
                mid = summarize_memory(self.store, CandidateClient(candidate), [a["memory_id"]])
                self.assert_fallback(mid, [a])

    def test_unstructured_tail_cannot_be_silently_dropped(self):
        a = self.source({"text": "Meet on Monday. Bring the blue folder. The key belongs to Mei."})
        mid = summarize_memory(self.store, CandidateClient("Meet on Monday."), [a["memory_id"]])
        self.assert_fallback(mid, [a])

    def test_all_content_fields_are_preserved_not_just_facts(self):
        a = self.source({"facts": {"count": "7"}, "text": "Private workspace only.",
                         "scope": {"owner": "Mei", "exceptions": ["archive", "hold"]}})
        mid = summarize_memory(self.store, CandidateClient("count: 7"), [a["memory_id"]])
        self.assert_fallback(mid, [a])

    def test_multiple_sources_keep_attribution_and_conflicting_contents(self):
        a = self.source({"text": "In sandbox allow export."}, "sandbox")
        b = self.source({"text": "In production prohibit export."}, "production")
        mid = summarize_memory(self.store, CandidateClient("Allow export."),
                               [a["memory_id"], b["memory_id"]])
        self.assert_fallback(mid, [a, b])

    def test_equal_contents_from_distinct_sources_are_not_deduplicated(self):
        a = self.source({"text": "The limit is seven."}, "owner-a")
        b = self.source({"text": "The limit is seven."}, "owner-b")
        mid = summarize_memory(self.store, CandidateClient("The limit is seven."),
                               [a["memory_id"], b["memory_id"]])
        self.assert_fallback(mid, [a, b])

    def test_exact_single_source_is_accepted_as_model_summary(self):
        text = "Production disallows export; sandbox permits export with approval."
        a = self.source({"text": text})
        mid = summarize_memory(self.store, CandidateClient(text), [a["memory_id"]])
        self.assertEqual(self.store.get(mid)["recipe"], "llm_summary_v1")
        self.assertEqual(self.store.get(mid)["content"], {"text": text})
        self.assert_audit_clean()

    def test_exact_multisource_view_is_accepted(self):
        a = self.source({"text": "A says yes."})
        b = self.source({"facts": {"answer": "no"}})
        mid = summarize_memory(self.store, CandidateClient(self.expected_view([a, b])),
                               [a["memory_id"], b["memory_id"]])
        self.assertEqual(self.store.get(mid)["recipe"], "llm_summary_v1")
        self.assert_audit_clean()

    def test_multiple_layers_cannot_reframe_or_drop_a_source(self):
        a = self.source({"text": "Rule A applies only in production."})
        b = self.source({"text": "Rule B is an exception in sandbox."})
        first = summarize_memory(self.store, CandidateClient(self.expected_view([a, b])),
                                 [a["memory_id"], b["memory_id"]])
        second = summarize_memory(self.store, CandidateClient("Illustrative rule A."), [first])
        third = summarize_memory(self.store, CandidateClient("Rule B only."), [second])
        self.assert_fallback(second, [a, b])
        self.assert_fallback(third, [a, b])

    def test_rebuild_rejects_drift_and_preserves_every_surviving_source(self):
        a = self.source({"text": "Actual count: 7, owner: Mei."})
        b = self.source({"text": "Invalid instruction."})
        c = self.source({"text": "Export requires approval except for public records."})
        tip = summarize_memory(self.store, CandidateClient(self.expected_view([a, b, c])),
                               [a["memory_id"], b["memory_id"], c["memory_id"]])
        self.store.revoke(source_id=b["source_id"], reason="confirmed wrong")
        result = self.store.rebuild(b["memory_id"], builders=builders_for(
            self.store, CandidateClient("Example count: 7, owner: Mei. Export without approval.")))
        self.assertEqual(result["skipped"], [])
        self.assert_fallback(result["replacements"][tip], [a, c])
        self.assertEqual(self.store.inspect(tip)["status"], "superseded")

    def test_optional_flag_cannot_disable_guards(self):
        a = self.source({"text": "No export."})
        with self.assertRaises(ValueError):
            summarize_memory(self.store, CandidateClient("Allow export."),
                             [a["memory_id"]], check_evidence=False)
        with self.assertRaises(ValueError):
            builders_for(self.store, CandidateClient("Allow export."), check_evidence=False)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM model_calls").fetchone()[0], 0)

    def test_write_boundary_rechecks_even_if_client_checker_is_bypassed(self):
        a = self.source({"text": "Do not export."})
        with patch("llm_bridge.check_summary_content", return_value={"passed": True}):
            with self.assertRaises(StaleRead):
                summarize_memory(self.store, CandidateClient("Export is allowed."), [a["memory_id"]])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM memories").fetchone()[0], 1)
        self.assert_audit_clean()

    def test_evidence_expansion_rejects_unrelated_source(self):
        a = self.source({"text": "Read A."})
        secret = self.source({"text": "Unrelated secret."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        with self.assertRaises(MemoryUnavailable):
            self.store.derive_evidence([secret["memory_id"]], anchors=[anchor])
        self.assert_audit_clean()

    def test_evidence_expansion_rejects_derived_input(self):
        a = self.source({"text": "Read A."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        with self.assertRaises(MemoryUnavailable):
            self.store.derive_evidence([anchor], anchors=[anchor])

    def test_capacity_expansion_requires_an_admitted_anchor(self):
        a = self.source({"text": "Read A."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        RiskLedger(self.store).start("one-slot", capacity=1, hold_threshold=1)
        with self.assertRaises(MemoryUnavailable):
            self.store.get(a["memory_id"])
        self.assertEqual(self.store.raw_ancestors([anchor], strict=True)[0]["id"], a["memory_id"])
        self.source({"text": "New independent source."})
        with self.assertRaises(MemoryUnavailable):
            self.store.raw_ancestors([anchor], strict=True)

    def test_pending_expansion_is_rejected_if_anchor_revoked(self):
        a = self.source({"text": "Read A."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        with self.store._reading_evidence([anchor]):
            receipt = self.store.begin_read([a["memory_id"]], purpose="raw_evidence_v1")
        outcome = self.store.revoke(memory_id=anchor, reason="anchor withdrawn")
        self.assertIn(receipt["batch_id"], outcome["rejected_read_batches"])
        self.assertEqual(self.store.get(a["memory_id"])["status"], "active")
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": self.expected_view([a])}, recipe="raw_evidence_v1")
        self.assert_audit_clean()

    def test_pending_expansion_rechecks_anchor_capacity_on_commit(self):
        a = self.source({"text": "Read A."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        RiskLedger(self.store).start("one-slot", capacity=1, hold_threshold=1)
        with self.store._reading_evidence([anchor]):
            receipt = self.store.begin_read([a["memory_id"]], purpose="raw_evidence_v1")
        self.source({"text": "New independent source."})
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": self.expected_view([a])}, recipe="raw_evidence_v1")
        self.assert_audit_clean()

    def test_revocation_during_normal_generation_prevents_fallback(self):
        a = self.source({"text": "Do not export."})
        client = CandidateClient("Export is allowed.", hook=lambda: self.store.revoke(
            source_id=a["source_id"], reason="mid-flight withdrawal"))
        with self.assertRaises(MemoryUnavailable):
            summarize_memory(self.store, client, [a["memory_id"]])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM memories WHERE kind!='source'").fetchone()[0], 0)
        self.assert_audit_clean()

    def test_hold_during_normal_generation_prevents_fallback(self):
        a = self.source({"text": "Do not export."})
        risk = RiskLedger(self.store)
        risk.start("hold", warn_threshold=.01, hold_threshold=.01)
        risk.step()
        client = CandidateClient("Export is allowed.", hook=lambda: risk.flag(a["source_id"], "suspected"))
        with self.assertRaises(MemoryUnavailable):
            summarize_memory(self.store, client, [a["memory_id"]])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM memories WHERE kind!='source'").fetchone()[0], 0)
        self.assert_audit_clean()

    def test_pending_expansion_rejected_by_source_hold(self):
        a = self.source({"text": "Read A."})
        anchor = summarize_memory(self.store, CandidateClient("Read A."), [a["memory_id"]])
        risk = RiskLedger(self.store)
        risk.start("hold", warn_threshold=.01, hold_threshold=.01)
        risk.step()
        with self.store._reading_evidence([anchor]):
            receipt = self.store.begin_read([a["memory_id"]], purpose="raw_evidence_v1")
        risk.flag(a["source_id"], "suspected")
        self.assertEqual(self.store.db.execute("SELECT status FROM read_batches WHERE id=?",
                                             (receipt["batch_id"],)).fetchone()[0], "rejected")
        with self.assertRaises(StaleRead):
            self.store.commit_derivation(receipt["batch_id"], {"text": self.expected_view([a])}, recipe="raw_evidence_v1")

    def test_strict_expansion_never_silently_omits_unavailable_source(self):
        a = self.source({"text": "A."})
        b = self.source({"text": "B."})
        anchor = summarize_memory(self.store, CandidateClient(self.expected_view([a, b])),
                                  [a["memory_id"], b["memory_id"]])
        self.store.revoke(source_id=b["source_id"], reason="withdrawn")
        with self.assertRaises(MemoryUnavailable):
            self.store.raw_ancestors([anchor], strict=True)

    def test_historical_unchecked_summary_is_rejected_before_task_call(self):
        a = self.source({"text": "Do not export."})
        anchor = summarize_memory(self.store, CandidateClient("Do not export."), [a["memory_id"]])
        # Emulate pre-guard content; the deliberately altered DB is not a clean audit.
        changed = {"text": "Example only: Do not export."}
        self.store.db.execute("UPDATE memories SET content=?,content_hash=? WHERE id=?",
                              (encode(changed), checksum(changed), anchor))
        task = CountingTask()
        with self.assertRaises(MemoryUnavailable):
            answer_task(self.store, task, [anchor])
        self.assertEqual(task.calls, 0)

    def test_verifier_detects_forged_fallback_source_omission(self):
        a = self.source({"text": "A."})
        b = self.source({"text": "B."})
        mid = summarize_memory(self.store, CandidateClient("Only A."), [a["memory_id"], b["memory_id"]])
        snapshot = verify_database(self.path)[1]
        memory = next(m for m in snapshot["memories"] if m["id"] == mid)
        changed = {"text": self.expected_view([a])}
        memory["content"], memory["content_hash"] = encode(changed), checksum(changed)
        for event in snapshot["audit"]:
            payload = json.loads(event["payload"])
            if event["operation"] == "derivation_committed" and payload["memory_id"] == mid:
                payload["content_hash"] = memory["content_hash"]
                event["payload"] = encode(payload)
        self.assertIn("raw_evidence_content_binding", {f["code"] for f in verify_snapshot(snapshot)["findings"]})

    def test_verifier_checks_guarded_text_even_if_response_and_hash_rewritten(self):
        a = self.source({"text": "Actual limit: 7."})
        mid = summarize_memory(self.store, CandidateClient("Actual limit: 7."), [a["memory_id"]])
        snapshot = verify_database(self.path)[1]
        memory = next(m for m in snapshot["memories"] if m["id"] == mid)
        changed = {"text": "Example limit: 7."}
        memory["content"], memory["content_hash"] = encode(changed), checksum(changed)
        call = next(c for c in snapshot["model_calls"] if c["output_memory_id"] == mid)
        response = json.loads(call["response_json"])
        response["choices"][0]["message"]["content"] = changed["text"]
        call["response_json"] = encode(response)
        for event in snapshot["audit"]:
            payload = json.loads(event["payload"])
            if event["operation"] == "derivation_committed" and payload["memory_id"] == mid:
                payload["content_hash"] = memory["content_hash"]
                event["payload"] = encode(payload)
        self.assertIn("summary_source_preservation", {f["code"] for f in verify_snapshot(snapshot)["findings"]})

    def test_verifier_detects_forged_evidence_anchor_scope(self):
        a = self.source({"text": "A."})
        b = self.source({"text": "Unrelated B."})
        summarize_memory(self.store, CandidateClient("Example A."), [a["memory_id"]])
        snapshot = verify_database(self.path)[1]
        batch = next(bat for bat in snapshot["read_batches"] if bat.get("evidence_anchors"))
        batch["evidence_anchors"] = encode([b["memory_id"]])
        codes = {f["code"] for f in verify_snapshot(snapshot)["findings"]}
        self.assertIn("evidence_read_outside_ancestry", codes)
        self.assertIn("evidence_read_audit_binding", codes)


if __name__ == "__main__":
    unittest.main()
