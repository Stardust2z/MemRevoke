from itertools import combinations
from random import Random
import unittest

from selection import Candidate, select


class SelectionTests(unittest.TestCase):
    def test_min_cut_against_exhaustive_small_dags(self):
        rng = Random(7731)
        for _ in range(120):
            family = {}
            for name in "abcdefg":
                parents = tuple(p for p in family if rng.random() < 0.3)
                family[name] = Candidate(parents, rng.randrange(7), rng.randrange(5),
                                         rng.random() > 0.12)
            penalty = rng.choice([0, 0.5, 1, 3])
            def score(keys):
                return sum(family[k].value - penalty * family[k].cost for k in keys)
            def feasible(keys):
                return all(family[k].available and set(family[k].requires) <= keys for k in keys)
            options = (set(s) for size in range(8) for s in combinations(family, size))
            best = max(score(s) for s in options if feasible(s))
            result = set(select(family, penalty))
            self.assertTrue(feasible(result))
            self.assertEqual(score(result), best)

    def test_prerequisite_cost_can_be_recovered_by_child(self):
        c = {"up": Candidate((), 1, 3), "down": Candidate(("up",), 8, 1)}
        self.assertEqual(select(c), ["up", "down"])
        self.assertEqual(select(c, policy="greedy"), [])
        self.assertEqual(select(c, 10), [])

    def test_cycles_unavailable_missing_and_their_descendants(self):
        graph = {"a": Candidate(("b",), 9, 0), "b": Candidate(("a",), 9, 0),
                 "c": Candidate(("a",), 9, 0), "d": Candidate(("absent",), 8, 0),
                 "e": Candidate((), 8, 0, False), "f": Candidate(("e",), 9, 0),
                 "self": Candidate(("self",), 9, 0), "ok": Candidate((), 2, 0)}
        for policy in ("all", "mincut", "greedy"):
            self.assertEqual(select(graph, policy=policy), ["ok"])

    def test_remove_and_invalid_parameters(self):
        self.assertEqual(select({"x": Candidate((), 1, 0)}, policy="remove"), [])
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                select({"x": Candidate((), value, 0)})
