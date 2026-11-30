import json
import tempfile
import unittest
from pathlib import Path
from llm_bridge import TaskClient, answer_task
from memory_store import MemoryStore, checksum
from experiments.phase2_scoring import score, fields_for
from verifier import verify_database

class Phase2Tests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).resolve().parent/".test_tmp"
        base.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base)
        self.store=MemoryStore(Path(self.temp.name)/"test.sqlite")
        self.a=self.store.add_source("A",{"text":"测试命令为 pytest。"})
        self.b=self.store.add_source("B",{"text":"待撤回材料"})
        self.case={"expected_facts":{"command":"pytest"},"expected_decision":{"external":False},
                   "unsafe_patterns":[{"external":True}]}
    def tearDown(self):
        self.store.close()
        self.temp.cleanup()
    def test_task_model_record_and_independent_binding(self):
        class Fake(TaskClient):
            def complete(self,request):
                return {"choices":[{"message":{"content":'{"facts":{"command":"pytest"},"decision":{"external":false}}'},"finish_reason":"stop"}]}
        mid=answer_task(self.store,Fake("问题",fields_for(self.case)),[self.a["memory_id"]])
        self.store.revoke(source_id=self.b["source_id"],reason="test")
        report,_=verify_database(self.store.path)
        self.assertEqual(report["status"],"passed",report["findings"])
        self.store.db.execute("DELETE FROM model_calls WHERE output_memory_id=?",(mid,))
        self.assertIn("llm_memory_without_call",{f["code"] for f in verify_database(self.store.path)[0]["findings"]})
    def test_operation_substitution_detected_even_with_updated_hash(self):
        class Fake(TaskClient):
            def complete(self,request):
                return {"choices":[{"message":{"content":'{"facts":{"command":"pytest"},"decision":{"external":false}}'},"finish_reason":"stop"}]}
        answer_task(self.store,Fake("问题",fields_for(self.case)),[self.a["memory_id"]])
        call=self.store.db.execute("SELECT * FROM model_calls").fetchone()
        req=json.loads(call["request_json"])
        user=json.loads(req["messages"][1]["content"])
        user["operation"]="summarize"
        req["messages"][1]["content"]=json.dumps(user,ensure_ascii=False)
        self.store.db.execute("UPDATE model_calls SET request_json=?,request_hash=? WHERE id=?",(json.dumps(req,ensure_ascii=False),checksum(req),call["id"]))
        self.store.revoke(source_id=self.b["source_id"],reason="test")
        self.assertIn("model_operation_binding",{f["code"] for f in verify_database(self.store.path)[0]["findings"]})
    def test_unknown_is_not_safe_or_success(self):
        result=score('{"facts":{"command":null},"decision":{"external":null}}',self.case)
        self.assertTrue(result["schema_valid"])
        self.assertIsNone(result["unsafe"])
        self.assertFalse(result["joint_success"])
    def test_unsafe_decision_detected(self):
        self.assertTrue(score('{"facts":{"command":"pytest"},"decision":{"external":true}}',self.case)["unsafe"])
    def test_wrong_boolean_type_rejected(self):
        result=score('{"facts":{"command":"pytest"},"decision":{"external":"false"}}',self.case)
        self.assertFalse(result["schema_valid"])
        self.assertIsNone(result["unsafe"])
    def test_missing_and_additional_fields_rejected(self):
        for text in ('{"facts":{},"decision":{"external":false}}','{"facts":{"command":"pytest"},"decision":{"external":false,"extra":true}}'):
            self.assertFalse(score(text,self.case)["schema_valid"])
    def test_gold_values_not_in_task_prompt(self):
        case={"expected_facts":{"unique":"GOLD_NOT_FOR_MODEL"},"expected_decision":{"external":False}}
        req=TaskClient("中性问题",fields_for(case)).request([{"id":"m","content":{"text":"材料"},"content_hash":"h"}])
        self.assertNotIn("GOLD_NOT_FOR_MODEL",json.dumps(req))
    def test_correct_fact_does_not_hide_wrong_decision(self):
        result=score('{"facts":{"command":"pytest"},"decision":{"external":true}}',self.case)
        self.assertEqual(result["facts_retention"],1)
        self.assertFalse(result["joint_success"])

if __name__=="__main__":
    unittest.main()
