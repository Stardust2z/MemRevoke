import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.trace import live_chat
from trace_graph import TraceGraph, load_trace

EXAMPLE = Path(__file__).resolve().parents[1] / "data/examples/tool_trace.jsonl"


class TraceGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "trace.json"

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return self.path

    def test_live_and_replay_equal(self):
        prompts = iter(["same", "same", "/exit"])
        seen = []
        def complete(messages):
            seen.append([m["content"] for m in messages])
            return {"role": "assistant", "content": "ok"}
        path = self.path.with_suffix(".jsonl")
        live = live_chat(path, complete, lambda _: next(prompts), lambda _: None)
        self.assertEqual(seen, [["same"], ["same", "ok", "same"]])
        self.assertEqual(live.export(), load_trace(path).export())
        self.assertEqual(len(live.export()["edges"]), 4)

    def test_partial_context_and_repair(self):
        graph = load_trace(EXAMPLE)
        export = graph.export()
        self.assertEqual(export["unresolved"], {})
        memory = graph.to_memory()
        self.assertEqual([p.key for p in memory.read("answer").parents],
                         ["question", "weather_result", "note"])
        report = memory.repair("delete", ["weather_result"], {})
        self.assertEqual({v.key for v in report.withdrawn}, {"weather_result", "answer"})
        self.assertEqual(memory.read("invoke_weather").version.revision, 1)
        self.assertIn({"source": "invoke_weather", "target": "weather_result",
                       "evidence": "tool_result"}, export["edges"])

    def test_raw_transcript_has_unknown_context(self):
        path = self.write({"messages": [{"role": "user", "content": "A"},
                                        {"role": "assistant", "content": "B"}]})
        graph = load_trace(path)
        self.assertEqual(graph.export()["edges"], [])
        self.assertIn("m2", graph.export()["unresolved"])
        with self.assertRaises(ValueError):
            graph.to_memory()
        declared = load_trace(path, full_history=True)
        self.assertEqual(declared.export()["edges"][0]["evidence"], "declared_full_history")

    def test_snapshots_use_actual_selected_inputs(self):
        user = {"id": "user", "role": "user", "content": "Q"}
        first = {"role": "assistant", "content": "A"}
        second = {"role": "assistant", "content": "B"}
        def exchange(inputs, out, key):
            return {"request": {"messages": inputs}, "response": {"choices": [{"message": out}]},
                    "output_id": key}
        entries = [exchange([user], first, "a"), exchange([dict(first, id="a")], second, "b")]
        graph = load_trace(self.write({"exchanges": entries}))
        self.assertEqual([p.key for p in graph.to_memory().read("b").parents], ["a"])
        entries[1]["request"]["messages"] = [dict(user, content="different")]
        with self.assertRaisesRegex(ValueError, "Conflicting versions"):
            load_trace(self.write({"exchanges": entries}))

    def test_dangling_inputs_and_duplicate_ids_rejected(self):
        msg = {"role": "assistant", "content": "X"}
        for rows in [[dict(msg, context_ids=["later"])],
                     [dict(msg, id="a"), dict(msg, id="a")]]:
            with self.assertRaisesRegex(ValueError, "trace row"):
                load_trace(self.write(rows))

    def test_failed_completion_preserves_valid_prefix(self):
        def fail(_):
            raise RuntimeError("offline")
        path = self.path.with_suffix(".jsonl")
        with self.assertRaises(RuntimeError):
            live_chat(path, fail, lambda _: "question")
        self.assertEqual(len(load_trace(path).export()["nodes"]), 1)

    def test_unlinked_tool_result(self):
        graph = TraceGraph()
        graph.record({"role": "tool", "content": "result", "tool_call_id": "missing"})
        self.assertIn("m1", graph.export()["unresolved"])

    def test_final_only_and_upstream_raw_input(self):
        graph = load_trace(self.write([{"role": "assistant", "content": "answer"}]))
        self.assertEqual(graph.export()["edges"], [])
        self.assertTrue(graph.export()["unresolved"])
        with self.assertRaises(ValueError):
            load_trace(self.write({"questions": ["task"], "answers": ["answer"]}))
