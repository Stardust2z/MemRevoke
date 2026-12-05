import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.full_travel import collect, rates, main
from experiments.full_travel_cases import FULL, build


class FullTravelTests(unittest.TestCase):
    def test_cli_dispatches_default_three_or_requested_subset(self):
        import contextlib
        import io
        for argv, expected in (([], ["qwen7b-fp16", "qwen14b", "mistral24b"]),
                               (["--profiles", "qwen14b"], ["qwen14b"]),
                               (["--profiles", "qwen32b"], ["qwen32b"])):
            with self.subTest(argv=argv), patch("sys.argv", ["full_travel", *argv]), \
                 patch("experiments.full_travel.run") as worker, contextlib.redirect_stdout(io.StringIO()):
                main()
                args, cases = worker.call_args.args
                self.assertEqual(args.profiles, expected)
                self.assertEqual(len(cases), 270)

    def test_cli_plan_and_duplicate_profiles(self):
        import contextlib
        import io
        output = io.StringIO()
        with patch("sys.argv", ["full_travel", "--plan"]), \
             patch("experiments.full_travel.run") as worker, contextlib.redirect_stdout(output):
            main()
            worker.assert_not_called()
        self.assertIn("9000 answers total", output.getvalue())
        with patch("sys.argv", ["full_travel", "--profiles", "qwen14b", "qwen14b"]), \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            main()
        self.assertEqual(error.exception.code, 2)

    def test_frozen_dataset_rebuilds_from_source(self):
        fixture = build()
        self.assertEqual(fixture, json.loads(FULL.read_bytes()))
        cases = fixture["events"]
        self.assertEqual(sum(len(c["descendants"]) for c in cases), 60)
        self.assertEqual(sum(2+len(c["descendants"]) for c in cases), 600)
        self.assertEqual(sum(c["cohort"]=="validation" for c in cases), 45)

    def test_resume_ignores_partial_and_detects_duplicate_complete_results(self):
        from collections import Counter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "attempt-0001"
            first.mkdir()
            (first/"task_1.json").write_text('{"unfinished"', encoding="utf-8")
            (first/"task_2.json").write_text('{"task_id":2}', encoding="utf-8")
            cases = {1:dict(descendants=[],cohort="additional"),2:dict(descendants=[],cohort="additional")}
            self.assertEqual(collect(root,cases)["pending"], [1,2])
            second = root / "attempt-0002"
            second.mkdir()
            body = '{"task_id":1,"reader_control":[]}'
            (second/"task_1.json").write_text(body,encoding="utf-8")
            with patch("experiments.full_travel.score_case",return_value=Counter(tasks=1)):
                self.assertEqual(collect(root,cases)["pending"], [2])
                (first/"task_1.json").write_text(body,encoding="utf-8")
                with self.assertRaisesRegex(ValueError,"Duplicate"):
                    collect(root,cases)

    def test_empty_strata_are_not_zero_percent(self):
        from collections import Counter
        metrics = rates(Counter({"mem0/after/affected/queries":2,"mem0/after/affected/stale":1}))
        self.assertEqual(metrics["mem0/after/affected/stale"]["percent"],50)
        self.assertIsNone(metrics["mem0/after/hop_2/stale"]["percent"])
