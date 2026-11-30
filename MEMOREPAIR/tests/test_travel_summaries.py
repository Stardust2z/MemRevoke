import json
import unittest

from artifact_bench import travel
from experiments.travel_corrections import CASES, DATA
from experiments.travel_summaries import SUMMARY, classify, event, mentions, summarize


class TravelSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = next(c for c in json.loads(CASES.read_bytes())["events"] if c["task_id"] == 15)
        cls.row = next(row for line in DATA.read_bytes().splitlines() if (row:=json.loads(line))["id"] == 15)

    def simulate(self, fail_regen=False, omit_old=False):
        requests = []
        def model(task, arm, stage, system, user):
            inputs = json.loads(user)
            requests.append((arm, stage, inputs))
            if stage.endswith("summary"):
                if stage == "regen_summary" and fail_regen or stage == "initial_summary" and omit_old:
                    return "No venues mentioned."
                return "\n".join(f"{r['person']} | {r['activity']} | {r['venue']}" for r in inputs)
            self.assertEqual(set(inputs), {"brief", "question"})
            for line in inputs["brief"].splitlines():
                fields = line.split(" | ")
                if len(fields) == 3 and fields[0] in inputs["question"] and fields[1] in inputs["question"]:
                    return fields[2]
            return "UNKNOWN"
        graph, _ = travel(self.row, "test")
        result = event(self.case, self.row, graph, model)
        return result, requests

    def test_arms_share_snapshot_question_and_current_structured_state(self):
        result, requests = self.simulate()
        left, right = result["arms"]["stale_brief"], result["arms"]["memorepair"]
        self.assertEqual(len(requests), 6)
        self.assertTrue(result["old_brief_mentions_old"])
        self.assertEqual(left["structured"], right["structured"])
        self.assertEqual(left["probes"]["target"]["question"], right["probes"]["target"]["question"])
        self.assertEqual(left["served_brief"], result["old_brief"])
        self.assertEqual(left["leaked"], [{"key": SUMMARY, "revision":1}])
        self.assertFalse(right["leaked"])
        self.assertEqual(right["served_version"]["revision"], 2)
        self.assertEqual(left["probes"]["target"]["status"], "stale")
        self.assertEqual(right["probes"]["target"]["status"], "correct")
        self.assertEqual(left["probes"]["control"]["status"], "correct")
        self.assertEqual(right["probes"]["control"]["status"], "correct")
        self.assertEqual(result["true_inputs"], [{"key":k,"revision":1} for k in right["stored_old_parents"]])
        self.assertFalse(any(r[0]=="stale_brief" and r[1]=="regen_summary" for r in requests))
        initial = next(i for _,stage,i in requests if stage=="initial_summary")
        rebuilt = next(i for _,stage,i in requests if stage=="regen_summary")
        self.assertNotIn(self.case["replacement"], str(initial))
        self.assertNotIn(self.case["old"], str(rebuilt))
        self.assertEqual(initial[-1], rebuilt[-1])

    def test_rejection_quarantines_and_keeps_failed_probe_in_denominator(self):
        result, requests = self.simulate(fail_regen=True)
        right = result["arms"]["memorepair"]
        self.assertIsNone(right["served_version"])
        self.assertIn(SUMMARY, right["failed"])
        self.assertEqual(right["regen"]["candidate"], "No venues mentioned.")
        self.assertEqual(right["probes"]["target"]["status"], "unknown")
        self.assertEqual(summarize([result], [])["arms"]["memorepair"]["target"], {"unknown":1})
        self.assertTrue(all(i["brief"]=="" for arm,stage,i in requests
                            if arm=="memorepair" and stage.endswith("_qa")))

    def test_no_old_mention_is_counted(self):
        result, _ = self.simulate(omit_old=True)
        self.assertFalse(result["old_brief_mentions_old"])
        self.assertEqual(summarize([result], [])["old_brief_mentions"], 0)

    def test_scoring_anchored_to_entire_answer(self):
        self.assertEqual(classify("Cafe Nuevo.", "Cafe Nuevo, City", "Cafe Old"), "correct")
        self.assertEqual(classify("Cafe Old", "Cafe Nuevo", "Cafe Old"), "stale")
        self.assertEqual(classify("Not Cafe Old, try Cafe Nuevo", "Cafe Nuevo", "Cafe Old"), "other")
        self.assertFalse(mentions("Nottingham", "Ham"))
        self.assertFalse(mentions("Eval venue 40", "Eval venue 4"))
