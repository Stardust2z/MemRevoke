import unittest

from experiments.run_baseline import run


class MetricsTests(unittest.TestCase):
    def test_controlled_trace_counts(self):
        args = ("question", ["step1", "step2"], "correct")
        stale = run(*args, "no_action", 1)
        self.assertEqual((stale["stale"], stale["stale_tasks"]), (4, 2))
        exact = run(*args, "mincut", 1)
        self.assertEqual((exact["published"], exact["stale"], exact["cost"]), (2, 0, 3))
        ceiling = run(*args, "all", 1)
        self.assertEqual((ceiling["published"], ceiling["cost"]), (3, 7))
        deletion = run("question", ["step"], "delete", "all", 1)
        self.assertEqual((deletion["published"], deletion["cost"]), (1, 4))
