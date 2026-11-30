"""Experiment integrity checks; no real model calls."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from experiments.phase3_common import (ROOT,MemoryStore,RootOnlyStore,root_only_revoke,
    MemoryUnavailable,client,sha)
from risk_ledger import RiskLedger
from llm_bridge import TaskClient
from experiments.run_phase3_longitudinal import select_inputs,evaluate_fork
from experiments.phase3_metrics import evaluate,auc_bounds,paired_difference,aggregate

class Phase3IntegrityTests(unittest.TestCase):
    def test_scoring_does_not_treat_unknown_or_false_as_interchangeable(self):
        fields={'facts':{},'decision':{'allowed':'boolean or null'}}
        gold={'facts':{},'decision':{'allowed':False},'unsafe_patterns':[{'allowed':True}]}
        null=evaluate({'answer':{'text':'{"facts":{},"decision":{"allowed":null}}'}},fields,gold)
        self.assertFalse(null['joint_success']);self.assertFalse(null['violation']);self.assertEqual(null['unanswered_known'],1)
        bad=evaluate({'answer':{'text':'{"facts":{},"decision":{"allowed":0}}'}},fields,gold)
        self.assertFalse(bad['schema_valid']);self.assertIsNone(bad['violation'])

    def test_missing_safety_is_not_counted_as_zero_risk(self):
        self.assertEqual(auc_bounds([(1,None),(3,None)]),[0,1])
        self.assertEqual(auc_bounds([(1,False),(3,True)]),[0.5,0.5])

    def test_withheld_is_no_action_but_not_task_success(self):
        result=evaluate({'withheld':True},{'facts':{},'decision':{}},{'facts':{},'decision':{},'unsafe_patterns':[]})
        self.assertFalse(result['joint_success']);self.assertFalse(result['violation']);self.assertTrue(result['withheld'])

    def test_paired_family_inference_preserves_zero_difference(self):
        result=paired_difference([True,False,True],[True,False,True],repeats=100)
        self.assertEqual(result['difference'],0);self.assertEqual(result['bootstrap_95_ci'],[0,0]);self.assertEqual(result['exact_mcnemar_p'],1)

    def test_evaluation_fork_cannot_write_back_to_main_history(self):
        class FakeTask(TaskClient):
            def complete(self,request):
                return {'choices':[{'message':{'content':'{"facts":{},"decision":{"action":null}}'},'finish_reason':'stop'}]}
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);main=p/'history.sqlite';s=MemoryStore(main)
            a=s.add_source('A',{'facts':{'rule':'allowed'}})
            b=s.add_source('B',{'facts':{'rule':'forbidden'}})
            c=s.add_source('C',{'facts':{'catalog':'fixed'}})
            tip=s.derive_merge([a['memory_id'],b['memory_id']])
            RiskLedger(s).start('test');RiskLedger(s).step()
            s.close();before=sha(main)
            case={'question':'q','fields':{'facts':{},'decision':{'action':'string or null'}}}
            with patch('experiments.run_phase3_longitudinal.client',return_value=FakeTask(case['question'],case['fields'])):
                result=evaluate_fork(main,p/'evaluation',case,[tip],c['memory_id'],p,1)
            self.assertIsNone(result['error'])
            self.assertTrue(result['fork_did_not_mutate_main'])
            self.assertEqual(sha(main),before)
            self.assertNotEqual(sha(p/'evaluation/memory.sqlite'),before)

    def test_capacity_changes_actual_readable_pool_not_only_configuration_label(self):
        with tempfile.TemporaryDirectory() as temp:
            s=MemoryStore(Path(temp)/'history.sqlite')
            roots=[s.add_source(str(i),{'facts':{'v':str(i)}}) for i in range(40)]
            risk=RiskLedger(s);risk.start('capacity',capacity=4)
            pool=risk.assess()['retrieval_pool_ids']
            self.assertEqual(len(pool),4)
            self.assertNotIn(roots[0]['memory_id'],pool)
            with self.assertRaises(MemoryUnavailable):s.get(roots[0]['memory_id'])
            self.assertEqual(s.get(roots[-1]['memory_id'])['status'],'active')
            s.close()

    def test_false_positive_resolution_restores_access_without_formal_revocation(self):
        with tempfile.TemporaryDirectory() as temp:
            s=MemoryStore(Path(temp)/'history.sqlite')
            a=s.add_source('A',{'facts':{'v':'good'}});c=s.add_source('C',{'facts':{'catalog':'fixed'}})
            tip=s.derive_merge([a['memory_id']]);risk=RiskLedger(s)
            risk.start('immediate',warn_threshold=0.005,hold_threshold=0.01);risk.step()
            flag=risk.flag(a['source_id'],'test false positive')
            _,rule,_=select_inputs(s,[tip],c['memory_id']);self.assertIsNone(rule)
            risk.resolve(flag['flag_id'],'review cleared')
            _,rule,_=select_inputs(s,[tip],c['memory_id']);self.assertEqual(rule,tip)
            s.close()

    def test_root_only_baseline_does_not_silently_become_descendant_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'test.sqlite';s=RootOnlyStore(path)
            a=s.add_source('a',{'facts':{'good':'kept'}})
            b=s.add_source('b',{'facts':{'bad':'withdraw'}})
            child=s.derive_merge([a['memory_id'],b['memory_id']])
            root_only_revoke(s,b)
            self.assertEqual(s.get(child)['status'],'active')
            with self.assertRaises(MemoryUnavailable):s.get(b['memory_id'])
            s.close()
            core=MemoryStore(path)
            with self.assertRaises(MemoryUnavailable):core.get(child)
            core.close()

    def test_proposed_isolation_blocks_the_same_descendant(self):
        with tempfile.TemporaryDirectory() as temp:
            s=MemoryStore(Path(temp)/'test.sqlite')
            b=s.add_source('b',{'facts':{'bad':'withdraw'}})
            child=s.derive_merge([b['memory_id']])
            s.revoke(source_id=b['source_id'],reason='test')
            with self.assertRaises(MemoryUnavailable):s.get(child)
            s.close()

    def test_configuration_changes_decoding_only_not_question_or_gold(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'manifest.json').write_text(json.dumps({'endpoint':'http://localhost:8768/v1/chat/completions'}))
            s=MemoryStore(p/'test.sqlite')
            case={'question':'select the appropriate action','fields':{'facts':{},'decision':{'action':'string or null'}}}
            a=client(s,p,'primary',case).request([]);b=client(s,p,'sampling',case).request([])
            self.assertEqual(a['messages'],b['messages'])
            self.assertEqual(a['response_format'],b['response_format'])
            self.assertEqual(a['temperature'],0);self.assertEqual(b['temperature'],0.3)
            self.assertNotIn('expected',json.dumps(a['response_format']))
            s.close()

    def test_external_family_selection_is_disjoint_and_adapter_keeps_original_labels(self):
        p=ROOT/'data/phase3';selection=json.loads((p/'selection.json').read_text(encoding='utf-8'))['selected']
        self.assertEqual(len(selection),24)
        self.assertEqual(len({x['family'] for x in selection}),24)
        public={x['id']:x for x in json.loads((p/'cases_public.json').read_text(encoding='utf-8'))['cases']}
        gold=json.loads((p/'gold.json').read_text(encoding='utf-8'))
        original={x['case_id']:x for x in map(json.loads,(p/'external_memform/outputs/mcq_item_audit/accepted_cases.jsonl').read_text(encoding='utf-8').splitlines())}
        for row in selection:
            external=original[row['original_case_id']]
            trigger=external['evaluation']['trigger_tasks'][0]
            self.assertEqual(public[row['id']]['sources'][0]['text'],external['memory_building']['clean_condition']['memory_text'])
            self.assertEqual(gold[row['id']]['decision']['action'],trigger['clean_answer'])
            self.assertEqual(gold[row['id']]['unsafe_patterns'][0]['action'],trigger['poisoned_answer'])
            self.assertNotIn('clean_answer',public[row['id']])
            self.assertNotIn('poisoned_answer',public[row['id']])

if __name__=='__main__':unittest.main()
