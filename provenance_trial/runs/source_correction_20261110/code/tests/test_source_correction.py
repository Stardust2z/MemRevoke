"""Source revision integration, safety and independent-audit regressions.

No external model calls. Recorded model paths use controlled response fixtures.
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory_store import MemoryStore, MemoryUnavailable, StaleRead, encode, checksum, evidence_text
from llm_bridge import ModelClient, builders_for, summarize_memory
from risk_ledger import RiskLedger
from verifier import verify_database, verify_snapshot

ROOT = Path(__file__).resolve().parents[1]


class ExactClient(ModelClient):
    def __init__(self, hook=None):
        super().__init__(model='controlled-test-fixture')
        self.hook = hook

    def complete(self, request):
        inputs = json.loads(request['messages'][1]['content'])['inputs']
        text = encode(inputs[0]['content']) if len(inputs) == 1 else evidence_text(inputs)
        if self.hook:
            self.hook(inputs)
        return {'choices': [{'finish_reason': 'stop', 'message': {'content': text}}]}


class SourceCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'memory.sqlite'
        self.s = MemoryStore(self.path)
        self.bad = self.s.add_source('rules/2', {'facts': {'max_players': '9'}},
                                     channel='manual', trust_label='user', metadata={'section': '2'})
        self.good = self.s.add_source('rules/1', {'facts': {'turn_order': 'clockwise'}})
        self.extra = self.s.add_source('rules/3', {'facts': {'rounds': '3'}})
        self.first = self.s.derive_merge([self.bad['memory_id'], self.good['memory_id']])
        self.last = self.s.derive_merge([self.first, self.extra['memory_id']], kind='plan')
        self.independent = self.s.derive_merge([self.extra['memory_id']])

    def tearDown(self):
        self.s.close()
        self.temp.cleanup()

    def correct(self, **kwargs):
        return self.s.correct_source(self.bad['memory_id'], {'facts': {'max_players': '4'}},
                                     reason='Confirmed rule correction', **kwargs)

    def verified(self):
        before = self.path.read_bytes()
        report, snap = verify_database(self.path)
        self.assertEqual(report['status'], 'passed', report['findings'])
        self.assertFalse(report['semantic_repair_verified'])
        self.assertEqual(before, self.path.read_bytes())
        other = verify_snapshot(snap)
        self.assertEqual({k: v for k, v in report.items() if k != 'verified_at'},
                         {k: v for k, v in other.items() if k != 'verified_at'})
        return snap

    def test_revision_updates_multilevel_outputs_and_preserves_unrelated_information(self):
        independent = self.s.inspect(self.independent)
        old = self.s.inspect(self.bad['memory_id'])
        result = self.correct()
        self.assertEqual(result['status'], 'complete')
        new = self.s.get(result['new_memory_id'])
        self.assertNotEqual(result['new_source_id'], self.bad['source_id'])
        self.assertEqual(new['replaces'], self.bad['memory_id'])
        self.assertEqual(new['parents'], [])  # Version link is not a read edge.
        self.assertEqual(new['content'], {'facts': {'max_players': '4'}})
        repaired = self.s.get(result['rebuild']['replacements'][self.last])
        self.assertEqual(repaired['content']['facts'],
                         {'max_players': '4', 'turn_order': 'clockwise', 'rounds': '3'})
        self.assertNotIn(self.bad['source_id'], repaired['source_ids'])
        self.assertEqual(self.s.inspect(self.bad['memory_id'])['content'], old['content'])
        for mid in (self.bad['memory_id'], self.first, self.last):
            with self.assertRaises(MemoryUnavailable):
                self.s.get(mid)
        self.assertEqual(self.s.inspect(self.independent), independent)
        self.verified()

    def test_pending_read_across_connections_cannot_commit_after_correction(self):
        read = self.s.begin_read([self.last])
        other = MemoryStore(self.path)
        try:
            other.correct_source(self.bad['memory_id'], {'facts': {'max_players': '4'}}, reason='corrected')
        finally:
            other.close()
        with self.assertRaises(StaleRead):
            self.s.commit_derivation(read['batch_id'], {'text': 'stale old output'})
        self.verified()

    def test_evidence_anchor_receipt_is_invalidated(self):
        with self.s._reading_evidence([self.first]):
            read = self.s.begin_read([self.good['memory_id']])
        self.correct()
        with self.assertRaises(StaleRead):
            self.s.commit_derivation(read['batch_id'], {'text': 'stale anchor'})
        self.verified()

    def test_deferred_correction_can_rebuild_after_reopen(self):
        result = self.correct(rebuild=False)
        self.assertEqual(result['status'], 'pending_rebuild')
        self.assertEqual(self.s.inspect(self.last)['status'], 'quarantined')
        self.s.close()
        self.s = MemoryStore(self.path)
        rebuild = self.s.rebuild(self.bad['memory_id'])
        self.assertEqual(rebuild['source_replacements'][self.bad['memory_id']], result['new_memory_id'])
        self.assertEqual(self.s.get(rebuild['replacements'][self.last])['content']['facts']['max_players'], '4')
        self.verified()

    def test_two_corrections_preserve_chain_and_late_old_revoke_does_not_revoke_new(self):
        first = self.correct()
        second = self.s.correct_source(first['new_memory_id'], {'facts': {'max_players': '5'}}, reason='second revision')
        final = self.s.get(second['rebuild']['replacements'][first['rebuild']['replacements'][self.last]])
        self.assertEqual(final['content']['facts']['max_players'], '5')
        self.s.revoke(source_id=self.bad['source_id'], reason='repeat historical withdrawal')
        self.assertEqual(self.s.get(second['new_memory_id'])['content']['facts']['max_players'], '5')
        self.assertEqual(self.s.get(final['id'])['status'], 'active')
        before = len(self.s.export()['source_corrections'])
        with self.assertRaises(ValueError):
            self.correct()
        self.assertEqual(len(self.s.export()['source_corrections']), before)
        self.verified()

    def test_correct_after_revoke_and_rebuild_restores_previously_omitted_branch(self):
        self.s.revoke(source_id=self.bad['source_id'], reason='withdraw first')
        withdrawn = self.s.rebuild(self.bad['memory_id'])['replacements']
        stale_current = withdrawn[self.last]
        self.assertNotIn('max_players', self.s.get(stale_current)['content']['facts'])
        receipt = self.s.begin_read([stale_current])
        result = self.correct()
        self.assertEqual(result['status'], 'complete')
        corrected = self.s.get(result['rebuild']['replacements'][stale_current])
        self.assertEqual(corrected['content']['facts']['max_players'], '4')
        self.assertEqual(corrected['content']['facts']['turn_order'], 'clockwise')
        self.assertEqual(self.s.inspect(stale_current)['status'], 'superseded')
        with self.assertRaises(StaleRead):
            self.s.commit_derivation(receipt['batch_id'], {'text': 'stale pre-correction version'})
        self.verified()

    def test_unknown_recipe_stays_isolated_and_reports_partial(self):
        read = self.s.begin_read([self.bad['memory_id']])
        unsupported = self.s.commit_derivation(read['batch_id'], {'text': 'custom decision'}, recipe='custom')
        result = self.correct()
        self.assertEqual(result['status'], 'partial')
        self.assertIn(unsupported, result['remaining_quarantined_ids'])
        self.assertIn({'id': unsupported, 'reason': 'unsupported_recipe'}, result['rebuild']['skipped'])
        self.assertEqual(self.s.get(result['new_memory_id'])['status'], 'active')
        self.verified()

    def test_failed_builder_does_not_publish_a_partial_plan_as_complete(self):
        read = self.s.begin_read([self.bad['memory_id']])
        custom = self.s.commit_derivation(read['batch_id'], {'facts': {'max_players': '9'}}, recipe='custom')
        plan = self.s.derive_merge([custom, self.good['memory_id']])
        def broken(*args):
            raise RuntimeError('controlled builder failure')
        result = self.correct(builders={'custom': broken})
        self.assertEqual(result['status'], 'partial')
        for mid in (custom, plan):
            self.assertEqual(self.s.inspect(mid)['status'], 'quarantined')
        self.assertNotIn(plan, result['rebuild']['replacements'])
        self.verified()

    def test_held_revision_cannot_be_omitted_to_publish_only_unrelated_material(self):
        result = self.correct(rebuild=False)
        risk = RiskLedger(self.s)
        risk.start('revision review', capacity=50, warn_threshold=.01, hold_threshold=.01)
        risk.flag(result['new_source_id'], 'review new version')
        rebuilt = self.s.rebuild(self.bad['memory_id'])
        self.assertEqual(rebuilt['replacements'], {})
        self.assertEqual(self.s.inspect(self.last)['status'], 'quarantined')
        self.verified()

    def test_invalid_requests_are_atomic(self):
        def counts():
            return tuple(self.s.db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                         for table in ('sources', 'memories', 'source_corrections', 'audit'))
        before = counts()
        for mid, content, reason in [
            ('missing', {'text': 'new'}, 'why'),
            (self.first, {'text': 'new'}, 'why'),
            (self.bad['memory_id'], {'facts': {'max_players': ['4']}}, 'why'),
            (self.bad['memory_id'], {'facts': {'max_players': '9'}}, 'why'),
            (self.bad['memory_id'], {'text': 'new'}, '  '),
        ]:
            with self.assertRaises(ValueError):
                self.s.correct_source(mid, content, reason=reason)
            self.assertEqual(counts(), before)
        self.assertEqual(self.s.get(self.last)['status'], 'active')

    def test_failure_during_atomic_revision_rolls_back_nested_source_and_revoke(self):
        before = self.s.export()
        audit = self.s.audit
        def failing(operation, payload):
            if operation == 'source_corrected':
                raise RuntimeError('controlled write failure')
            return audit(operation, payload)
        with patch.object(self.s, 'audit', side_effect=failing):
            with self.assertRaises(RuntimeError):
                self.correct()
        self.assertEqual(self.s.export(), before)
        self.assertEqual(self.s.get(self.last)['status'], 'active')

    def test_model_builder_uses_revision_with_recorded_input_and_output(self):
        source = self.s.add_source('rule-text', {'text': 'Maximum number of players is 9.'})
        old = summarize_memory(self.s, ExactClient(), [source['memory_id']])
        result = self.s.correct_source(source['memory_id'], {'text': 'Maximum number of players is 4.'},
            reason='correct text', builders=builders_for(self.s, ExactClient()))
        self.assertEqual(result['status'], 'complete')
        new = self.s.get(result['rebuild']['replacements'][old])
        self.assertIn('players is 4', new['content']['text'])
        call = self.s.db.execute('SELECT request_json FROM model_calls WHERE output_memory_id=?', (new['id'],)).fetchone()
        inputs = json.loads(json.loads(call[0])['messages'][1]['content'])['inputs']
        self.assertEqual([i['id'] for i in inputs], [result['new_memory_id']])
        self.verified()

    def test_revoke_revision_during_model_rebuild_rejects_output(self):
        source = self.s.add_source('rule-text', {'text': 'Maximum number of players is 9.'})
        old = summarize_memory(self.s, ExactClient(), [source['memory_id']])
        def revoke_new(inputs):
            self.s.revoke(memory_id=inputs[0]['id'], reason='withdraw revision during call')
        result = self.s.correct_source(source['memory_id'], {'text': 'Maximum number of players is 4.'},
            reason='correct text', builders=builders_for(self.s, ExactClient(revoke_new)))
        self.assertEqual(result['status'], 'partial')
        self.assertNotIn(old, result['rebuild']['replacements'])
        self.assertEqual(self.s.inspect(old)['status'], 'quarantined')
        self.verified()

    def test_independent_verifier_detects_correction_tampering(self):
        result = self.correct()
        snap = self.verified()
        bad = copy.deepcopy(snap)
        bad['source_corrections'][0]['reason'] = 'forged reason'
        self.assertIn('correction_audit_binding', {f['code'] for f in verify_snapshot(bad)['findings']})
        bad = copy.deepcopy(snap)
        bad['source_corrections'] = []
        codes = {f['code'] for f in verify_snapshot(bad)['findings']}
        self.assertIn('source_replacement_without_correction', codes)
        bad = copy.deepcopy(snap)
        for event in bad['audit']:
            if event['operation'] == 'source_corrected':
                data = json.loads(event['payload'])
                data['affected_memory_ids'] = [self.bad['memory_id']]
                event['payload'] = encode(data)
        self.assertIn('correction_affected_binding', {f['code'] for f in verify_snapshot(bad)['findings']})

    def test_cli_submits_json_file_and_returns_resumable_status(self):
        content = Path(self.temp.name) / 'revision.json'
        content.write_text(json.dumps({'facts': {'max_players': '4'}}), encoding='utf-8')
        completed = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'cli.py'), '--db', str(self.path),
            'correct-source', '--memory', self.bad['memory_id'], '--reason', 'CLI revision',
            '--content-file', str(content), '--no-rebuild'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result['status'], 'pending_rebuild')
        resumed = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'cli.py'), '--db', str(self.path),
            'rebuild', '--root', self.bad['memory_id']], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        final = json.loads(resumed.stdout)['replacements'][self.last]
        self.assertEqual(self.s.get(final)['content']['facts']['max_players'], '4')
        self.verified()


if __name__ == '__main__':
    unittest.main()
