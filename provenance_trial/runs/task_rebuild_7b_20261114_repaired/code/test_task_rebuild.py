"""Task replay mechanism tests with controlled responses, not model efficacy claims."""
import copy
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from llm_bridge import ModelClient, TaskClient, RecordedTaskClient, answer_task, builders_for
from memory_store import MemoryStore, MemoryUnavailable, checksum, encode, evidence_text
from verifier import verify_database


FIELDS = {'facts': {'max_players': 'integer or null'}, 'decision': {'action': 'string or null'}}
CHOICES = {'A': 'Allow five players', 'B': 'Deny five players'}


class Transport(ModelClient):
    def __init__(self, hook=None, bad=None):
        super().__init__(model='controlled-replay-fixture')
        self.calls, self.hook, self.bad = [], hook, bad

    def complete(self, request):
        self.calls.append(copy.deepcopy(request))
        user = json.loads(request['messages'][1]['content'])
        if self.hook:
            self.hook(user)
        if self.bad == 'http':
            raise RuntimeError('controlled service failure')
        if user['operation'] == 'summarize':
            text = evidence_text(user['inputs'])
        else:
            values = []
            for item in user['inputs']:
                content = item['content']
                if 'facts' not in content:
                    content = json.loads(content['text'])
                if 'max_players' in content.get('facts', {}):
                    values.append(int(content['facts']['max_players']))
            maximum = values[0] if values else None
            text = encode({'facts': {'max_players': maximum},
                           'decision': {'action': None if maximum is None else ('A' if maximum >= 5 else 'B')}})
        if self.bad == 'format':
            text = '{"facts":{},"decision":{"action":"ILLEGAL"}}'
        return {'choices': [{'finish_reason': 'length' if self.bad == 'truncated' else 'stop',
                             'message': {'content': text}}]}


class InitialTask(TaskClient):
    def __init__(self, transport, question='Can five players join?', choices=CHOICES):
        super().__init__(question, FIELDS, choices=choices, max_tokens=640)
        self.transport = transport

    def complete(self, request):
        return self.transport.complete(request)


class TaskRebuildTests(unittest.TestCase):
    def test_recorded_multifield_contract_survives_json_key_sorting(self):
        fields = {'facts': {'z_limit': 'integer or null', 'a_label': 'string or null'},
                  'decision': {'action': 'string or null'}}
        original = TaskClient('Multi-field question', fields, choices={'B': 'deny', 'A': 'allow'}).request([])
        persisted = json.loads(encode(original))
        replay = RecordedTaskClient(persisted, self.transport)
        request = replay.request([])
        self.assertEqual(request['response_format'], original['response_format'])
        replay.validate_text('{"facts":{"z_limit":4,"a_label":"test"},"decision":{"action":"B"}}')
        for mutation in ('missing_required', 'wrong_type', 'wrong_choice'):
            bad = copy.deepcopy(persisted)
            schema = bad['response_format']['json_schema']['schema']
            if mutation == 'missing_required':
                schema['properties']['facts']['required'].remove('z_limit')
            elif mutation == 'wrong_type':
                schema['properties']['facts']['properties']['z_limit']['type'] = ['string', 'null']
            else:
                schema['properties']['decision']['properties']['action']['enum'].append('C')
            with self.assertRaises(ValueError):
                RecordedTaskClient(bad, self.transport)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'memory.sqlite'
        self.s = MemoryStore(self.path)
        self.source = self.s.add_source('rules', {'facts': {'max_players': '9'}})
        self.other = self.s.add_source('independent', {'facts': {'rounds': '3'}})
        self.transport = Transport()
        self.old = answer_task(self.s, InitialTask(self.transport), [self.source['memory_id']])
        self.transport.calls.clear()

    def tearDown(self):
        self.s.close()
        self.temp.cleanup()

    def correct(self, transport=None, **kwargs):
        return self.s.correct_source(self.source['memory_id'], {'facts': {'max_players': '4'}},
            reason='User corrected rule', builders=builders_for(self.s, transport or self.transport), **kwargs)

    def request_of(self, mid):
        return json.loads(self.s.db.execute('SELECT request_json FROM model_calls WHERE output_memory_id=?',
                                           (mid,)).fetchone()[0])

    def assert_verified(self):
        report, _ = verify_database(self.path)
        self.assertEqual(report['status'], 'passed', report['findings'])
        self.assertFalse(report['semantic_repair_verified'])

    def test_correction_automatically_replays_task_and_preserves_contract(self):
        before = self.request_of(self.old)
        independent = self.s.inspect(self.other['memory_id'])
        result = self.correct()
        self.assertEqual(result['status'], 'complete')
        new = self.s.get(result['rebuild']['replacements'][self.old])
        self.assertEqual(json.loads(new['content']['text'])['decision']['action'], 'B')
        self.assertEqual(new['replaces'], self.old)
        self.assertEqual(new['parents'], [result['new_memory_id']])
        self.assertEqual(self.s.inspect(self.old)['status'], 'superseded')
        with self.assertRaises(MemoryUnavailable):
            self.s.get(self.old)
        after = self.request_of(new['id'])
        old_user, new_user = [json.loads(r['messages'][1]['content']) for r in (before, after)]
        self.assertEqual(new_user.pop('inputs')[0]['id'], result['new_memory_id'])
        old_user.pop('inputs')
        self.assertEqual(old_user, new_user)
        for key in ('response_format', 'seed', 'temperature', 'max_tokens'):
            self.assertEqual(before[key], after[key])
        self.assertEqual(before['messages'][0], after['messages'][0])
        self.assertEqual(after['model'], self.transport.model)
        self.assertEqual(self.s.inspect(self.other['memory_id']), independent)
        self.assertEqual(len(self.transport.calls), 1)
        self.assert_verified()

    def test_multilevel_task_outputs_rebuilt_topologically(self):
        downstream = answer_task(self.s, InitialTask(self.transport, question='Second task'), [self.old])
        result = self.correct()
        mapping = result['rebuild']['replacements']
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.s.get(mapping[downstream])['parents'], [mapping[self.old]])
        self.assertEqual(json.loads(self.s.get(mapping[downstream])['content']['text'])['facts']['max_players'], 4)
        self.assert_verified()

    def test_merge_then_task_preserves_other_inputs(self):
        merged = self.s.derive_merge([self.source['memory_id'], self.other['memory_id']])
        answer = answer_task(self.s, InitialTask(self.transport), [merged])
        result = self.correct()
        new_merge = result['rebuild']['replacements'][merged]
        self.assertEqual(self.s.get(new_merge)['content']['facts']['rounds'], '3')
        self.assertEqual(self.s.get(result['rebuild']['replacements'][answer])['parents'], [new_merge])
        self.assert_verified()

    def test_consecutive_corrections_recover_contract_from_latest_answer(self):
        first = self.correct()
        second = self.s.correct_source(first['new_memory_id'], {'facts': {'max_players': '7'}},
            reason='Second correction', builders=builders_for(self.s, self.transport))
        old_latest = first['rebuild']['replacements'][self.old]
        latest = self.s.get(second['rebuild']['replacements'][old_latest])
        self.assertEqual(json.loads(latest['content']['text'])['facts']['max_players'], 7)
        self.assertEqual(latest['replaces'], old_latest)
        self.assert_verified()

    def test_deferred_replay_survives_restart(self):
        result = self.s.correct_source(self.source['memory_id'], {'facts': {'max_players': '4'}},
            reason='deferred', rebuild=False)
        self.assertEqual(result['status'], 'pending_rebuild')
        self.s.close()
        self.s = MemoryStore(self.path)
        rebuilt = self.s.rebuild(self.source['memory_id'], builders=builders_for(self.s, self.transport))
        self.assertIn(self.old, rebuilt['replacements'])
        self.assert_verified()

    def test_without_model_builder_explicitly_partial(self):
        result = self.s.correct_source(self.source['memory_id'], {'facts': {'max_players': '4'}}, reason='no model')
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.s.inspect(self.old)['status'], 'quarantined')
        self.assertEqual(self.transport.calls, [])
        self.assert_verified()

    def test_http_failure_and_retry(self):
        result = self.correct(Transport(bad='http'))
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.s.inspect(self.old)['status'], 'quarantined')
        retried = self.s.rebuild(self.source['memory_id'], builders=builders_for(self.s, self.transport))
        self.assertIn(self.old, retried['replacements'])
        self.assert_verified()

    def test_malformed_response_keeps_old_answer_and_descendants_isolated(self):
        downstream = answer_task(self.s, InitialTask(self.transport), [self.old])
        result = self.correct(Transport(bad='format'))
        self.assertEqual(result['status'], 'partial')
        for mid in (self.old, downstream):
            self.assertEqual(self.s.inspect(mid)['status'], 'quarantined')
            self.assertNotIn(mid, result['rebuild']['replacements'])
        self.assert_verified()

    def test_truncated_response_not_published(self):
        result = self.correct(Transport(bad='truncated'))
        self.assertEqual(result['status'], 'partial')
        self.assertNotIn(self.old, result['rebuild']['replacements'])
        self.assert_verified()

    def test_revocation_during_replay_rejects_stale_output(self):
        transport = Transport(hook=lambda user: self.s.revoke(
            memory_id=user['inputs'][0]['id'], reason='Concurrent revocation'))
        result = self.correct(transport)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.s.inspect(self.old)['status'], 'quarantined')
        self.assert_verified()

    def test_missing_historical_call_fails_closed(self):
        self.s.db.execute('DELETE FROM model_calls WHERE output_memory_id=?', (self.old,))
        self.s.db.commit()
        result = self.correct()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.transport.calls, [])
        self.assertIn('historical model call', result['rebuild']['skipped'][0]['reason'])

    def test_tampered_historical_question_fails_before_call(self):
        request = self.request_of(self.old)
        user = json.loads(request['messages'][1]['content'])
        user['task'] = 'Tampered question'
        request['messages'][1]['content'] = encode(user)
        self.s.db.execute('UPDATE model_calls SET request_json=? WHERE output_memory_id=?', (encode(request), self.old))
        self.s.db.commit()
        result = self.correct()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.transport.calls, [])
        self.assertIn('hash mismatch', result['rebuild']['skipped'][0]['reason'])

    def test_rehashed_tampering_rejected_by_audit_binding(self):
        request = self.request_of(self.old)
        request['seed'] = 999
        self.s.db.execute('UPDATE model_calls SET request_json=?,request_hash=? WHERE output_memory_id=?',
                          (encode(request), checksum(request), self.old))
        self.s.db.commit()
        result = self.correct()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(self.transport.calls, [])
        self.assertIn('audit binding', result['rebuild']['skipped'][0]['reason'])

    def test_task_without_choices_can_replay(self):
        another = answer_task(self.s, InitialTask(self.transport, choices=None), [self.source['memory_id']])
        result = self.correct()
        self.assertEqual(result['status'], 'complete')
        user = json.loads(self.request_of(result['rebuild']['replacements'][another])['messages'][1]['content'])
        self.assertNotIn('choices', user)
        self.assert_verified()

    def test_cli_llm_correction_automatically_replays_existing_answer(self):
        from cli import main
        output = io.StringIO()
        arguments = ['cli.py', '--db', str(self.path), 'correct-source',
                     '--memory', self.source['memory_id'], '--facts', '{"max_players":"4"}',
                     '--reason', 'CLI correction', '--llm']
        with patch.object(sys, 'argv', arguments), contextlib.redirect_stdout(output), \
                patch.object(ModelClient, 'complete', side_effect=self.transport.complete):
            code = main()
        self.assertEqual(code, 0, output.getvalue())
        result = json.loads(output.getvalue())
        self.assertEqual(result['status'], 'complete')
        self.assertIn(self.old, result['rebuild']['replacements'])
        self.assert_verified()

    def test_held_new_source_prevents_task_replay(self):
        from risk_ledger import RiskLedger
        result = self.s.correct_source(self.source['memory_id'], {'facts': {'max_players': '4'}},
                                       reason='hold revised material', rebuild=False)
        risk = RiskLedger(self.s)
        risk.start('review', capacity=50, warn_threshold=.01, hold_threshold=.01)
        risk.flag(result['new_source_id'], 'review')
        rebuilt = self.s.rebuild(self.source['memory_id'], builders=builders_for(self.s, self.transport))
        self.assertNotIn(self.old, rebuilt['replacements'])
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.s.inspect(self.old)['status'], 'quarantined')
        self.assert_verified()


if __name__ == '__main__':
    unittest.main()
