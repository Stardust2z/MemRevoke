from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest

from memorepair import Memory, Recipe, Version
from operators import parametric, regenerate, replay


def first(inputs, context):
    return next(iter(inputs.values()))


def always(result, inputs, context):
    return True


class CascadeTests(unittest.TestCase):
    def setUp(self):
        self.m = Memory("v1")
        self.m.add("r", "record", 30)
        self.m.add("other", "record", 5)
        self.m.add("a", "cache", 30, ["r"])
        self.m.add("b", "summary", 30, ["a"])
        self.recipes = {"a": replay(("r",), first), "b": replay(("a",), first)}

    def event(self, recipes=None, **kwargs):
        return self.m.repair("correct", ["r"], self.recipes if recipes is None else recipes,
                             replacements={"r": 7}, tradeoff=0, **kwargs)

    def test_correction_and_second_event(self):
        self.m.link_semantic("r", "other")
        result = self.event()
        self.assertEqual(result.withdrawn, {Version(k, 1) for k in ("r", "a", "b")})
        self.assertEqual(self.m.read("b").content, 7)
        self.assertEqual(self.m.read("b").parents, (Version("a", 2),))
        self.assertEqual(self.m.read("other").version.revision, 1)
        second = self.m.repair("delete", ["r"], self.recipes)
        self.assertEqual(second.withdrawn, {Version(k, 2) for k in ("r", "a", "b")})
        self.assertFalse(second.published)

    def test_substitute_support_changes_future_influence(self):
        result = self.m.repair("delete", ["r"], {"b": replay(("other",), first)}, tradeoff=0)
        self.assertEqual(result.modes, {"a": "remove", "b": "regen"})
        self.assertEqual(self.m.read("b").parents, (Version("other", 1),))
        self.assertEqual(self.m.read("b").content, 5)
        self.assertIn(Version("b", 2), self.m.repair("delete", ["other"], {}).withdrawn)

    def test_removed_required_parent(self):
        result = self.event({"b": self.recipes["b"]})
        self.assertFalse(result.selected)
        self.assertEqual(result.modes["b"], "regen")

    def test_error_isolates_branch_and_charges_attempt(self):
        def fail(inputs, context):
            raise RuntimeError("operator failure")
        self.m.add("c", "cache", 30, ["r"])
        recipes = dict(self.recipes, a=Recipe(("r",), fail, always),
                       c=replay(("r",), first))
        result = self.event(recipes)
        self.assertEqual(set(result.published), {"c"})
        self.assertEqual(set(result.failed), {"a", "b"})
        self.assertEqual(result.cost, 2)

    def test_barrier_is_visible_during_repair(self):
        started, release = Event(), Event()
        def slow(inputs, context):
            started.set()
            if not release.wait(3):
                raise RuntimeError("timeout")
            return inputs["r"]
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.event, dict(self.recipes, a=Recipe(("r",), slow, always)))
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.m.visible_versions(), {Version("r", 2), Version("other", 1)})
            finally:
                release.set()
            self.assertEqual(set(future.result().published), {"a", "b"})

    def test_migration_and_validation(self):
        def migrate(inputs, context):
            return context["interface"]
        recipes = {"a": replay((), migrate),
                   "b": regenerate(("a",), first, lambda v: isinstance(v, str),
                                   lambda *args: False)}
        report = self.m.repair("migrate", ["r"], recipes, tradeoff=0, interface="v2")
        self.assertEqual(self.m.read("a").content, "v2")
        self.assertEqual(set(report.failed), {"b"})

    def test_chain_sandbox_rejects_schema_valid_skill(self):
        self.m.add("chain", "chain", "old procedure", ["r"])
        rule = regenerate(("r",), first, lambda x: isinstance(x, int),
                          always, sandbox=lambda *args: False)
        self.assertIn("chain", self.event({"chain": rule}).failed)

    def test_param_requires_partitions_and_validation(self):
        self.m.add("skill", "neural", "checkpoint-1", ["r"])
        def evaluate(checkpoint, inputs, ctx):
            self.assertEqual(ctx["forget"], ("old",))
            self.assertEqual(ctx["reference"], ("keep",))
            return 0.9, 0.2
        rule = parametric(("r",), first, evaluate, ["old"], ["keep"],
                          min_suppression=0.8, min_utility=0.8)
        self.assertIn("skill", self.event({"skill": rule}).failed)
        self.m.add("newskill", "neural", "checkpoint-2", ["r"])
        self.assertEqual(self.event({"newskill": self.recipes["a"]}).modes["newskill"], "remove")

    def test_invalid_request_preserves_visibility(self):
        before = self.m.visible_versions()
        for event, roots, kwargs in [("correct", ["r"], {}), ("delete", ["missing"], {}),
                                      ("migrate", ["r"], {}), ("delete", ["r"], {"tradeoff": -1})]:
            with self.assertRaises((KeyError, ValueError)):
                self.m.repair(event, roots, {}, **kwargs)
            self.assertEqual(self.m.visible_versions(), before)

    def test_multiple_roots_and_defensive_copy(self):
        self.m.add("shared", "summary", [], ["r", "other"])
        self.m.read("shared").content.append(9)
        self.assertEqual(self.m.read("shared").content, [])
        report = self.m.repair("delete", ["r", "other"], {})
        self.assertEqual(len(report.withdrawn), 5)
        self.assertFalse(self.m.visible_versions())
