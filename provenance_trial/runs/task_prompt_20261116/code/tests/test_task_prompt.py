import unittest
from llm_bridge import TaskClient, RecordedTaskClient, ModelClient
from memory_store import encode
import json

class TaskPromptTests(unittest.TestCase):
    def test_version_change_only_affects_system_message_and_replay_preserves_old_prompt(self):
        fields={'facts':{'limit':'integer or null'},'decision':{'action':'string or null'}}
        kw=dict(choices={'A':'allow','B':'deny'})
        old=TaskClient('Neutral scenario',fields,prompt_version='legacy_v1',**kw).request([])
        self.assertEqual(TaskClient('Neutral scenario',fields,**kw).request([]),old)
        new=TaskClient('Neutral scenario',fields,prompt_version='rule_application_v2',**kw).request([])
        self.assertNotEqual(old['messages'][0],new['messages'][0])
        system=old['messages'][0]
        old['messages'][0]=new['messages'][0]
        self.assertEqual(old,new)
        old['messages'][0]=system
        replay=RecordedTaskClient(json.loads(encode(old)),ModelClient()).request([])
        self.assertEqual(replay,old)

    def test_unknown_prompt_version_fails_explicitly(self):
        with self.assertRaises(ValueError):
            TaskClient('q',{'facts':{},'decision':{}},prompt_version='typo')
