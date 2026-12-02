import json
import unittest

from artifact_bench import parse_join
from experiments.booking_validation import booking_errors
from experiments.summary_validation import challenges
from experiments.travel_corrections import CASES, DATA, SPLITS, load_fixture, run, verify_annotations
from experiments.travel_summaries import prepare


class ValidationSplitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = DATA.read_bytes()
        cls.rows = {r["id"]: r for line in cls.source.splitlines() if (r := json.loads(line))}
        cls.cases = load_fixture(SPLITS["validation"], cls.source)["events"]

    def test_disjoint_unique_tasks_and_pinned_source(self):
        ids = {c["task_id"] for c in self.cases}
        self.assertEqual((len(self.cases), len(ids)), (45, 45))
        self.assertTrue(ids.isdisjoint(c["task_id"] for c in json.loads(CASES.read_bytes())["events"]))
        with self.assertRaises(ValueError):
            load_fixture(SPLITS["validation"], self.source + b" ")

    def test_labels_match_raw_source_and_scoped_control(self):
        for case in self.cases:
            with self.subTest(task=case["task_id"]):
                row = self.rows[case["task_id"]]
                verify_annotations(case, row)
                child, = case["descendants"]
                self.assertEqual(parse_join(child["quote"]), (case["base_person"], case["day"], case["slot"]))
                slots, control = prepare(case, row)
                self.assertEqual((slots[-1][0], control), (case["control"]["key"], case["control"]["expected"]))
                self.assertEqual(len({control, case["old"], case["replacement"]}), 3)
                examples = list(challenges(case))
                self.assertEqual(len({text for _, _, text, _ in examples}), 8)
                self.assertEqual(sum(expected for _, expected, _, _ in examples), 2)
                for label, expected, text, evidence in examples:
                    with self.subTest(label=label):
                        self.assertEqual(not booking_errors(text, evidence), expected)

    def test_structured_denominators_and_fault_controls(self):
        report = run(SPLITS["validation"])
        self.assertEqual(len(report["runs"]), 270)
        for r in report["summary"].values():
            c = r["counts"]
            self.assertEqual((c["cascade"], c["candidates"], c["traces"]), (90, 45, 90))
            self.assertEqual(c["controls_preserved"], 45)
        summary = report["summary"]
        self.assertEqual(summary["missing_edge"]["counts"]["leaks"], 45)
        self.assertEqual(summary["stale_successor"]["counts"]["stale"], 45)
