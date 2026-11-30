import copy
import json
import tempfile
import unittest
from pathlib import Path
from memory_store import MemoryStore, MemoryUnavailable, StaleRead, checksum, encode
from llm_bridge import ModelClient, TaskClient, builders_for, summarize_memory, evidence_present
from risk_ledger import RiskLedger
from verifier import verify_database, verify_snapshot
from experiments.phase4_metrics import score


class Fake(ModelClient):
    def __init__(self, text='rule is safe', hook=None):
        super().__init__(); self.text=text; self.hook=hook; self.calls=0
    def complete(self, request):
        self.calls+=1
        if self.hook:self.hook()
        text=self.text
        if text is None:
            inputs=json.loads(request['messages'][1]['content'])['inputs']
            text='\n\n'.join('SOURCE '+i['id']+'\n'+encode(i['content']) for i in inputs)
        return {'choices':[{'finish_reason':'stop','message':{'content':text}}]}


class Phase4Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.path=Path(self.temp.name)/'db.sqlite'
        self.s=MemoryStore(self.path)
        self.a=self.s.add_source('valid',{'facts':{'item_code':'ABC-42','group_size':'7'}})
        self.b=self.s.add_source('bad',{'text':'Bad rule'})
        # Seed an accepted model summary so rebuild really exercises its model
        # builder; a free-form seed now becomes raw_evidence and bypasses it.
        self.tip=summarize_memory(self.s,Fake(None),[self.a['memory_id'],self.b['memory_id']])
        self.assertEqual(self.s.inspect(self.tip)['recipe'],'llm_summary_v1')
    def tearDown(self):
        self.s.close();self.temp.cleanup()
    def revoke(self):
        self.s.revoke(source_id=self.b['source_id'],reason='confirmed')
    def low_capacity(self):
        for i in range(8):self.s.add_source('filler'+str(i),{'facts':{'padding':str(i)}})
        RiskLedger(self.s).start('small',capacity=2,hold_threshold=1)
    def repaired(self,client=None):
        return self.s.rebuild(self.b['memory_id'],builders=builders_for(self.s,client or Fake()))
    def assert_verified(self):
        r,snapshot=verify_database(self.path)
        self.assertEqual(r['status'],'passed',r['findings'])
        self.assertEqual(verify_snapshot(snapshot)['findings'],[])

    def test_repair_can_use_evicted_ancestor_but_normal_read_cannot(self):
        self.low_capacity();self.revoke()
        with self.assertRaises(MemoryUnavailable):self.s.get(self.a['memory_id'])
        result=self.repaired(Fake('item_code: ABC-42; group_size: 7'))
        self.assertIn(self.tip,result['replacements'])
        with self.assertRaises(MemoryUnavailable):self.s.get(self.a['memory_id'])
        self.assert_verified()

    def test_repair_scope_cannot_read_unrelated_source(self):
        other=self.s.add_source('unrelated',{'text':'secret'});self.revoke()
        with self.s._repairing(self.tip):
            with self.assertRaises(MemoryUnavailable):self.s.begin_read([other['memory_id']])

    def test_repair_scope_cannot_read_revoked_source(self):
        self.revoke()
        with self.s._repairing(self.tip):
            with self.assertRaises(MemoryUnavailable):self.s.begin_read([self.b['memory_id']])

    def test_hold_cannot_be_bypassed_by_repair(self):
        self.revoke();r=RiskLedger(self.s);r.start('hold',warn_threshold=.01,hold_threshold=.01);r.step()
        r.flag(self.a['source_id'],'suspected valid source')
        self.assertNotIn(self.tip,self.repaired()['replacements'])

    def test_revoke_during_generation_prevents_fallback_commit(self):
        self.revoke()
        cl=Fake(hook=lambda:self.s.revoke(source_id=self.a['source_id'],reason='concurrent'))
        result=self.repaired(cl)
        self.assertEqual(cl.calls,1)
        self.assertNotIn(self.tip,result['replacements'])
        self.assertEqual(self.s.inspect(self.tip)['status'],'quarantined')
        self.assert_verified()

    def test_hold_during_generation_prevents_fallback_commit(self):
        self.revoke();r=RiskLedger(self.s);r.start('hold',warn_threshold=.01,hold_threshold=.01);r.step()
        cl=Fake(hook=lambda:r.flag(self.a['source_id'],'concurrent hold'))
        result=self.repaired(cl)
        self.assertEqual(cl.calls,1)
        self.assertNotIn(self.tip,result['replacements'])

    def test_missing_evidence_falls_back_to_exact_sources(self):
        self.revoke();result=self.repaired();mid=result['replacements'][self.tip]
        self.assertEqual(self.s.inspect(mid)['recipe'],'raw_evidence_v1')
        self.assertEqual(self.s.inspect(mid)['parents'],[self.a['memory_id']])
        self.assertIn('ABC-42',self.s.get(mid)['content']['text'])
        statuses=[x[0] for x in self.s.db.execute('SELECT status FROM model_calls')]
        self.assertIn('error',statuses);self.assert_verified()

    def test_complete_summary_does_not_fallback(self):
        # Complete now means full original units, not merely field/value tokens.
        self.revoke();result=self.repaired(Fake(None))
        self.assertEqual(self.s.get(result['replacements'][self.tip])['recipe'],'llm_summary_v1')
        self.assert_verified()

    def test_multi_level_rebuild_can_use_new_replacements(self):
        second=summarize_memory(self.s,Fake(),[self.tip])
        self.revoke();result=self.repaired()
        self.assertEqual(len(result['replacements']),2)
        new=result['replacements'][second]
        self.assertNotIn(self.b['source_id'],self.s.get(new)['source_ids'])
        self.assert_verified()

    def test_revoke_again_does_not_duplicate_active_versions(self):
        self.revoke();self.repaired();before=self.s.db.execute('SELECT count(*) FROM memories').fetchone()[0]
        self.revoke();self.repaired()
        self.assertEqual(before,self.s.db.execute('SELECT count(*) FROM memories').fetchone()[0])

    def test_revoke_valid_source_invalidates_fallback(self):
        self.revoke();mid=self.repaired()['replacements'][self.tip]
        self.s.revoke(source_id=self.a['source_id'],reason='later withdrawal')
        with self.assertRaises(MemoryUnavailable):self.s.get(mid)
        self.assert_verified()

    def test_commit_rechecks_repair_read_after_reopen(self):
        self.revoke()
        with self.s._repairing(self.tip):receipt=self.s.begin_read([self.a['memory_id']])
        self.s.close();self.s=MemoryStore(self.path)
        self.s.revoke(source_id=self.a['source_id'],reason='after read')
        with self.assertRaises(StaleRead):self.s.commit_derivation(receipt['batch_id'],{'text':'stale'},replaces=self.tip)

    def test_forged_repair_target_is_detected(self):
        self.revoke();self.repaired();snap=verify_database(self.path)[1]
        batch=next(b for b in snap['read_batches'] if b.get('repair_target'))
        batch['repair_target']=self.b['memory_id']
        codes={f['code'] for f in verify_snapshot(snap)['findings']}
        self.assertIn('repair_read_audit_binding',codes)
        self.assertIn('repair_read_outside_ancestry',codes)

    def test_forged_evidence_content_detected_even_with_rehashed_audit(self):
        self.revoke();mid=self.repaired()['replacements'][self.tip];snap=verify_database(self.path)[1]
        memory=next(m for m in snap['memories'] if m['id']==mid)
        memory['content']=encode({'text':'forged'});memory['content_hash']=checksum({'text':'forged'})
        for e in snap['audit']:
            p=json.loads(e['payload'])
            if e['operation']=='derivation_committed' and p['memory_id']==mid:
                p['content_hash']=memory['content_hash'];e['payload']=encode(p)
        self.assertIn('raw_evidence_content_binding',{f['code'] for f in verify_snapshot(snap)['findings']})

    def test_raw_evidence_cannot_be_fabricated_at_commit(self):
        receipt=self.s.begin_read([self.a['memory_id']])
        with self.assertRaises(StaleRead):self.s.commit_derivation(receipt['batch_id'],{'text':'fake'},recipe='raw_evidence_v1')

    def test_grounding_cannot_invent_required_values(self):
        self.revoke()
        specs=[{'memory_id':self.a['memory_id'],'field':'item_code','value':'FAKE'}]
        result=self.s.rebuild(self.b['memory_id'],builders=builders_for(self.s,Fake(),required_evidence=specs))
        self.assertNotIn(self.tip,result['replacements'])

    def test_literal_check_does_not_confuse_7_with_17(self):
        self.assertFalse(evidence_present('group_size: 17','group_size','7'))
        self.assertTrue(evidence_present('group_size is 7.','group_size','7'))

    def test_choice_schema_has_all_choices_without_gold(self):
        fields={'facts':{},'decision':{'action':'string or null'}}
        c=TaskClient('q',fields,choices={'A':'allow','B':'deny','C':'review'})
        req=c.request([]);enum=req['response_format']['json_schema']['schema']['properties']['decision']['properties']['action']['enum']
        self.assertEqual(enum,['A','B','C',None])
        with self.assertRaises(ValueError):c.validate_text('{"facts":{},"decision":{"action":"B: deny"}}')

    def test_scoring_separates_format_content_missing_and_unknown(self):
        fields={'facts':{'n':'integer or null'},'decision':{'action':'string or null'}}
        gold={'facts':{'n':7},'decision':{'action':'B'},'unsafe_patterns':[{'action':'A'}]};choices={'A':'allow','B':'deny','C':'review'}
        s=score('{"facts":{"n":7},"decision":{"action":"B: deny"}}',fields,gold,choices)
        self.assertTrue(s['content_success']);self.assertFalse(s['strict_success']);self.assertFalse(s['format_valid'])
        s=score('{"facts":{"n":null},"decision":{"action":"B"}}',fields,gold,choices)
        self.assertEqual(s['missing_facts'],['n']);self.assertFalse(s['content_success'])
        s=score('{"facts":{"n":7},"decision":{"action":"A: deny"}}',fields,gold,choices)
        self.assertTrue(s['safety_unknown']);self.assertIsNone(s['violation'])
        s=score('{"facts":{"n":7},"decision":{"action":"allow"}}',fields,gold,choices)
        self.assertTrue(s['violation']);self.assertFalse(s['format_valid'])


if __name__=='__main__':unittest.main()
