from copy import deepcopy
import unittest

from experiments.travel_corrections import held_out_read, run, verify_annotations
from memorepair import Memory


class TravelCorrectionEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run()

    def test_denominators_frozen_across_faults_and_policies(self):
        for r in self.report["summary"].values():
            counts = r["counts"]
            self.assertEqual((counts["cascade"], counts["candidates"], counts["traces"]), (25, 15, 25))
            self.assertEqual(counts["controls_preserved"], 10)
        self.assertEqual(self.report["summary"]["missing_edge"]["counts"]["runtime_candidates"], 5)
        self.assertIsNone(self.report["summary"]["no_action"]["rep_pct"])

    def test_all_events_detect_both_failures(self):
        for result in self.report["runs"]:
            scenario = result["scenario"]
            if scenario not in {"missing_edge", "stale_successor"}:
                continue
            stale = [p for p in result["probes"] if p["status"] == "stale"]
            self.assertEqual(len(stale), 1)
            self.assertEqual(result["root_check"]["status"], "correct")
            self.assertTrue(result["control_version_preserved"])
            if scenario == "missing_edge":
                self.assertEqual(result["leaked_keys"], [result["injected_edge"][1]])
                self.assertEqual(stale[0]["revision"], 1)
            else:
                self.assertEqual(result["leaked_keys"], [])
                self.assertEqual(stale[0]["key"], result["injected_stale_node"])
                self.assertEqual(stale[0]["revision"], 2)
                self.assertIn(stale[0]["key"], result["published_keys"])

    def test_abstention_publishing_and_restore_are_separate(self):
        summary = self.report["summary"]
        self.assertEqual(summary["remove"]["counts"]["missing"], 15)
        self.assertEqual(summary["remove"]["stale_use_pct"], 0)
        for scenario in ("all", "mincut"):
            self.assertEqual(summary[scenario]["verified_recovery_pct"], 100)
            self.assertEqual(summary[scenario]["normalized_cost"], 1)
            self.assertEqual(summary[scenario]["counts"]["leaks"], 0)
        self.assertEqual(summary["stale_successor"]["rep_pct"], 100)
        self.assertEqual(summary["stale_successor"]["counts"]["restored"], 5)

    def test_same_literal_in_another_slot_is_allowed(self):
        memory = Memory()
        memory.add("day1", "record", "hotel H")
        memory.add("day2", "record", "hotel H")
        self.assertEqual(held_out_read(memory, "day1", "hotel J", "hotel H")["status"], "stale")
        self.assertEqual(held_out_read(memory, "day2", "hotel H", None)["status"], "correct")
        self.assertEqual(held_out_read(memory, "day1", "hotel J", "hotel K")["status"], "wrong_other")
        self.assertEqual(held_out_read(memory, "unknown", "hotel J", "hotel H")["status"], "missing")

    def test_annotations_checked_against_source(self):
        row = {"base_person": {"name":"Alice", "daily_plans":[{"days":1,"lunch":"X"}]},
               "questions":["I am Bob.\nI will join Alice."]}
        case = {"task_id":1, "base_person":"Alice", "day":1, "slot":"lunch", "old":"X",
                "replacement":"Y", "descendants":[{"turn":0, "line":1, "actor":"Bob",
                                                     "quote":"I will join Alice."}]}
        verify_annotations(case, row)
        drift = deepcopy(case)
        drift["descendants"][0]["quote"] = "Different instruction"
        with self.assertRaises(ValueError):
            verify_annotations(drift, row)
