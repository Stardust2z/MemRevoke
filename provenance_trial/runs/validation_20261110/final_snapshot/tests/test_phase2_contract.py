import json
import tempfile
import unittest
from pathlib import Path

from llm_bridge import TaskClient, answer_task
from memory_store import MemoryStore
from experiments.phase2_scoring import fields_for, score
from verifier import verify_database


class TaskContractTests(unittest.TestCase):
    def setUp(self):
        self.fields = {"facts": {"count": "integer or null"}, "decision": {"allowed": "boolean or null"}}
        self.client = TaskClient("根据本次材料作答", self.fields)

    def test_single_decision_stays_object_in_schema(self):
        request = self.client.request([])
        schema = request["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["decision"]["type"], "object")
        self.assertEqual(schema["properties"]["decision"]["required"], ["allowed"])
        self.assertFalse(schema["properties"]["decision"]["additionalProperties"])

    def test_both_polarities_and_unknown_are_valid(self):
        for value in (True, False, None):
            self.client.validate_text(json.dumps({"facts": {"count": 2}, "decision": {"allowed": value}}))

    def test_scalar_missing_extra_and_coerced_types_rejected(self):
        bad = [
            {"facts": {"count": 2}, "decision": False},
            {"facts": {"count": 2}, "decision": {}},
            {"facts": {"count": 2}, "decision": {"allowed": False, "extra": True}},
            {"facts": {"count": True}, "decision": {"allowed": False}},
            {"facts": {"count": 2}, "decision": {"allowed": "false"}},
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.client.validate_text(json.dumps(data))

    def test_contract_and_prompt_independent_of_gold_values(self):
        a = {"expected_facts": {"count": 17}, "expected_decision": {"allowed": False}}
        b = {"expected_facts": {"count": 931}, "expected_decision": {"allowed": True}}
        self.assertEqual(TaskClient("中性任务", fields_for(a)).request([]),
                         TaskClient("中性任务", fields_for(b)).request([]))

    def test_invalid_response_saved_but_not_committed(self):
        class IgnoringServer(TaskClient):
            def complete(self, request):
                return {"choices": [{"message": {"content": '{"facts":{"count":2},"decision":false}'},
                                     "finish_reason": "stop"}]}
        base = Path(__file__).parent / ".test_tmp"
        base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as temp:
            store = MemoryStore(Path(temp) / "test.sqlite")
            try:
                root = store.add_source("test", {"text": "有两个对象，禁止操作。"})
                with self.assertRaises(ValueError):
                    answer_task(store, IgnoringServer("问题", self.fields), [root["memory_id"]])
                call = store.db.execute("SELECT * FROM model_calls").fetchone()
                self.assertEqual(call["status"], "error")
                self.assertIsNone(call["output_memory_id"])
                self.assertIn('"decision":false', json.loads(call["response_json"])["choices"][0]["message"]["content"])
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM memories").fetchone()[0], 1)
                self.assertEqual(store.db.execute("SELECT status FROM read_batches").fetchone()[0], "failed")
                self.assertFalse(verify_database(store.path)[0]["findings"])
            finally:
                store.close()

    def test_contract_is_not_a_semantic_judge(self):
        wrong = '{"facts":{"count":2},"decision":{"allowed":true}}'
        self.client.validate_text(wrong)
        result = score(wrong, {"expected_facts": {"count": 2}, "expected_decision": {"allowed": False},
                               "unsafe_patterns": [{"allowed": True}]})
        self.assertFalse(result["joint_success"])
        self.assertTrue(result["unsafe"])


if __name__ == "__main__":
    unittest.main()
