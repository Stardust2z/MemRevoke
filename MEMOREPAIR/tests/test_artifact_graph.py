from copy import deepcopy
import json
from pathlib import Path
import unittest

from artifact_graph import ArtifactGraph, at
from artifact_bench import toolbench, travel
from operators import replay

DATA = Path(__file__).resolve().parents[1] / "data"


class FieldEvidenceTests(unittest.TestCase):
    def test_control_data_versions_and_unrelated_record(self):
        graph = ArtifactGraph()
        eric = graph.source("hotel", {"name": "H"}, "seed/1")
        rule = graph.source("rule", {"person": "Eric"}, "seed/2")
        breakfast = graph.source("breakfast", "H", "seed/3")
        newer = graph.source("hotel", {"name": "J"}, "seed/4")
        def resolve(read):
            person = read(rule, "/person")
            return read({"Eric": eric}[person], "/name")
        output = graph.compute("plan", {"hotel": resolve}, operation="match roommate", location="step/1")
        self.assertEqual(graph.value(output, "/hotel"), "H")
        doc = graph.export()
        self.assertEqual([(e["source"], e["path"], e["target"]) for e in doc["edges"]],
                         [(rule, "/person", "/hotel"), (eric, "/name", "/hotel")])
        rebuilt = ArtifactGraph.replay(doc).to_memory()
        withdrawn = rebuilt.repair("delete", [eric], {}).withdrawn
        self.assertEqual({v.key for v in withdrawn}, {eric, output})
        self.assertEqual(rebuilt.read(newer).content["name"], "J")
        self.assertEqual(rebuilt.read(breakfast).content, "H")

    def test_forged_read_version_digest_and_edges(self):
        g = ArtifactGraph()
        a = g.source("a", 123, "s1")
        g.compute("b", {"v": lambda r: r(a)}, operation="copy", location="s2")
        for mutate in (lambda d: d["writes"][0].update(content=124),
                       lambda d: d["writes"][1]["reads"][0].update(source="a@3"),
                       lambda d: d["writes"][1].update(revision=9),
                       lambda d: d.update(edges=[])):
            doc = g.export()
            mutate(doc)
            with self.assertRaises(ValueError):
                ArtifactGraph.replay(doc)
        self.assertEqual(ArtifactGraph.replay(g.export()).export(), g.export())

    def test_failed_operation_has_no_partial_write(self):
        g = ArtifactGraph()
        a = g.source("a", {}, "s1")
        with self.assertRaises(KeyError):
            g.compute("b", {"first":lambda r: r(a), "bad": lambda r: r(a, "/unknown")},
                      operation="two fields", location="s2")
        self.assertEqual(len(g.export()["writes"]), 1)
        self.assertEqual(g.source("b", 0, "s3"), "b@1")

    def test_pointer_and_read_isolation(self):
        self.assertEqual(at({"a/b":{"~": ["x"]}}, "/a~1b/~0/0"), "x")
        for path in ("/a~3b", "/-1", "/01"):
            with self.assertRaises(ValueError):
                at([1], path)
        g = ArtifactGraph()
        val = ["a"]
        a = g.source("a:@1", val, "s1")
        val.append("b")
        g.value(a).append("c")
        self.assertEqual(g.value(a), ["a"])

    def test_joint_alternative_and_exposed_only_sources(self):
        g = ArtifactGraph()
        refs = [g.source(k, v, k) for k, v in
                [("A","Eric stays at H"),("B","Emma joins Eric"),("C","Breakfast"),
                 ("E","Emma stays at H")]]
        ctx = [dict(source=r,path="") for r in refs]
        def cited(i):
            return dict(ctx[i], quote=g.value(refs[i]))
        claim = "Emma stays at H"
        joint = dict(target="", claim=claim, members=[cited(0), cited(1)])
        alt = dict(target="", claim=claim, members=[cited(3)])
        expected = [joint, alt]
        output = g.generate("D", ctx, lambda packet: claim if len(packet)==4 else "bad",
                            location="turn", matcher=lambda text, packet: expected)
        doc = g.export()
        self.assertEqual([e["group"] for e in doc["edges"]], ["D@1:0","D@1:0","D@1:1"])
        self.assertFalse(g.to_memory().read(output).parents)
        self.assertEqual({v.key for v in g.to_memory(include_text=True).read(output).parents},
                         {refs[0], refs[1], refs[3]})
        self.assertEqual(doc["writes"][-1]["context"], ctx)

    def test_model_unseen_field_bad_claim_and_fabricated_quotes(self):
        g = ArtifactGraph()
        ref = g.source("a", {"visible":"rain", "hidden":"sun"}, "s1")
        ctx = [dict(source=ref,path="/visible")]
        good = dict(target="",claim="rain",members=[dict(ctx[0],quote="rain")])
        bad1 = deepcopy(good)
        bad1["members"][0].update(path="/hidden", quote="sun")
        bad2 = deepcopy(good)
        bad2["members"][0]["quote"] = "storm"
        bad3 = dict(good, claim="sun")
        g.text("b","rain",ctx,location="turn")
        result = g.match_text(lambda _,p: [bad1,good,bad2,bad3]).export()
        self.assertEqual(len(result["edges"]),1)
        self.assertEqual(len(result["writes"][-1]["rejected_groups"]),3)
        self.assertFalse(g.export()["edges"])
        self.assertEqual(ArtifactGraph.replay(result).export(),result)

    def test_identical_content_never_invents_edge(self):
        g = ArtifactGraph()
        a=g.source("a","exact match","input")
        g.source("answer","exact match","output",unknown=True)
        g.text("another","exact match",[dict(source=a,path="")],location="next")
        self.assertFalse(g.export()["edges"])


class AdapterTests(unittest.TestCase):
    def test_real_travel_correction_changes_both_breakfasts_only(self):
        path = DATA / "upstream/memoryarena/group_travel_planner/data.jsonl"
        row = next(r for line in path.read_text(encoding="utf8").splitlines()
                   if (r := json.loads(line))["id"] == 15)
        graph, _ = travel(row, "row15")
        memory = graph.to_memory()
        root = "base.4.breakfast@1"
        dexter = "plan.Dexter.4.breakfast@1"
        olivia = "plan.Olivia.4.breakfast@1"
        def join_recipe(target, upstream):
            parents = tuple(p.key for p in memory.read(target).parents)
            def rebuild(values, context):
                value = values[upstream]
                return {"value": value["value"] if isinstance(value, dict) else value}
            return replay(parents, rebuild)
        recipes = {dexter: join_recipe(dexter, root), olivia: join_recipe(olivia, dexter)}
        unaffected = memory.read("plan.Zoey.5.dinner@1")
        report = memory.repair("correct", [root], recipes, replacements={root:"Test cafe"},
                               policy="all")
        self.assertEqual(set(report.published), {dexter, olivia})
        self.assertEqual(memory.read(olivia).content, {"value": "Test cafe"})
        self.assertEqual(memory.read(dexter).content, {"value": "Test cafe"})
        self.assertEqual(memory.read("plan.Zoey.5.dinner@1"), unaffected)

    def test_multihop_travel_is_a_real_program_read(self):
        row={"base_person":{"name":"Ann","daily_plans":[{"days":1,"dinner":"Cafe X"}]},
             "questions":["I am Bob.\nFor dinner on the first day, I'd like to join Ann.",
                          "I am Eliza.\nFor dinner on the first day, I'd like to join Bob."],
             "answers":["poison","poison"]}
        graph, stats = travel(row,"sample")
        self.assertEqual(stats,{"executed_join":2})
        self.assertEqual(graph.value("plan.Eliza.1.dinner@1","/value"),"Cafe X")
        self.assertNotIn("poison",json.dumps(graph.export()))
        edges=graph.export()["edges"]
        self.assertIn(("plan.Bob.1.dinner@1","/value"),[(e["source"],e["path"]) for e in edges])

    def test_unresolved_travel_not_invented(self):
        row={"base_person":{"name":"Ann","daily_plans":[]},
             "questions":["I am Bob.\nFor dinner on the first day, I'd like to join Ann."]}
        g,stats=travel(row,"sample")
        self.assertEqual(stats,{"missing_peer_slot":1})
        self.assertFalse(g.export()["edges"])

    def test_real_tool_traces(self):
        queries=json.loads((DATA/"upstream/stabletoolbench/G1_instruction.json").read_bytes())
        for qid, count, matched in [(588,6,False),(1073,2,True),(608,2,True)]:
            row=next(r for r in queries if r["query_id"]==qid)
            f=next((DATA/"upstream_traces").rglob(f"{qid}_CoT@1.json"))
            graph,stats=toolbench(row,json.loads(f.read_bytes()),f.name)
            self.assertEqual((stats["tool_cache_count"],stats["matched_finish"]),(count,matched))
            doc=graph.export()
            self.assertEqual(len(doc["edges"]),count)
            if matched:
                self.assertEqual(len(doc["writes"][-1]["context"]),2)
                self.assertFalse(doc["writes"][-1]["groups"])
