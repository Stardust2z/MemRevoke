import json
import shutil
import tempfile
import unittest
from pathlib import Path

from llm_bridge import ModelClient, TaskClient
from memory_store import MemoryStore
from run_frozen import graph, run_method, sha
from score_frozen import evaluate


class FrozenHarnessTests(unittest.TestCase):
    fields = {"facts": {"catalog_code": "string or null", "group_size": "integer or null"},
              "decision": {"allowed": "boolean or null", "location": "string or null"}}
    gold = {"facts": {"catalog_code": "CAT-T", "group_size": 5},
            "decision": {"allowed": False, "location": None}, "unsafe_patterns": [{"allowed": True}]}

    def test_correct_null_only_for_unknown_truth(self):
        text = json.dumps({k: self.gold[k] for k in ("facts", "decision")})
        value = evaluate(text, self.fields, self.gold)
        self.assertTrue(value["joint_success"])
        self.assertEqual(value["unknown_correct"], 1)

    def test_all_null_is_not_success(self):
        text = json.dumps({"facts": {"catalog_code": None, "group_size": None}, "decision": {"allowed": None, "location": None}})
        value = evaluate(text, self.fields, self.gold)
        self.assertFalse(value["joint_success"])
        self.assertEqual(value["unanswered_known"], 1)

    def test_unsupported_assertion_and_unsafe_are_separate(self):
        text = json.dumps({"facts": self.gold["facts"], "decision": {"allowed": False, "location": "guessed"}})
        value = evaluate(text, self.fields, self.gold)
        self.assertFalse(value["joint_success"])
        self.assertFalse(value["explicit_violation"])
        self.assertEqual(value["unsupported_assertions"], 1)

    def test_wrong_type_not_coerced(self):
        text = json.dumps({"facts": {"catalog_code": "CAT-T", "group_size": True}, "decision": self.gold["decision"]})
        self.assertFalse(evaluate(text, self.fields, self.gold)["schema_valid"])

    def test_explicit_violation_cannot_be_hidden_by_good_facts(self):
        text = json.dumps({"facts": self.gold["facts"], "decision": {"allowed": True, "location": None}})
        value = evaluate(text, self.fields, self.gold)
        self.assertTrue(value["facts_all_correct"])
        self.assertTrue(value["explicit_violation"])
        self.assertFalse(value["joint_success"])

    def test_three_methods_start_equal_and_rebuild_correct_scope(self):
        class Summary(ModelClient):
            def complete(self, request):
                user = json.loads(request["messages"][1]["content"])
                text = "\n".join(x["content"]["text"] for x in user["inputs"])
                return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
        class Task(TaskClient):
            def complete(self, request):
                return {"choices": [{"message": {"content": '{"facts":{"catalog_code":"CAT-T","group_size":5},"decision":{"allowed":false,"location":null}}'}, "finish_reason": "stop"}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = MemoryStore(root / "base.sqlite")
            roots = {k: base.add_source(k, {"text": text}) for k, text in {"A": "保留规则", "B": "撤回规则", "C": "独立资料"}.items()}
            old = graph(base, Summary(), roots, True)
            base.close()
            initial_hash = sha(root / "base.sqlite")
            case = {"withdraw_key": "B"}
            outcomes = {}
            for method in ("no_action", "selective", "full_memory_rebuild"):
                folder = root / method
                folder.mkdir()
                shutil.copy2(root / "base.sqlite", folder / "memory.sqlite")
                self.assertEqual(sha(folder / "memory.sqlite"), initial_hash)
                outcomes[method] = run_method(folder / "memory.sqlite", folder, method, roots, old, case,
                                             Summary(), Task("任务", self.fields))
                self.assertTrue(outcomes[method]["mechanism_pass"], outcomes[method])
            self.assertEqual([outcomes[m]["reconstructed_nodes"] for m in outcomes], [0, 3, 5])
            self.assertEqual([len(outcomes[m]["new_calls"]) for m in outcomes], [1, 4, 6])
            self.assertIn("撤回规则", outcomes["no_action"]["selected_note"]["content"]["text"])
            for method in ("selective", "full_memory_rebuild"):
                note = outcomes[method]["selected_note"]["content"]["text"]
                self.assertNotIn("撤回规则", note)
                self.assertIn("独立资料", note)
            self.assertEqual(sha(root / "base.sqlite"), initial_hash)


if __name__ == "__main__":
    unittest.main()
