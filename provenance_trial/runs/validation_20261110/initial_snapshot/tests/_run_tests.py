
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import json
import sys
import time
import unittest
from pathlib import Path

records = []
class RecordedResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.started = time.perf_counter()
    def record(self, test, status, reason=None):
        records.append({'test_id': test.id(), 'status': status,
                        'seconds': time.perf_counter() - self.started, 'reason': reason})
    def addSuccess(self, test):
        super().addSuccess(test)
        self.record(test, 'passed')
    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.record(test, 'failed', self._exc_info_to_string(err, test))
    def addError(self, test, err):
        super().addError(test, err)
        self.record(test, 'error', self._exc_info_to_string(err, test))
    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.record(test, 'skipped', reason)
    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.record(test, 'expected_failure')
    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.record(test, 'unexpected_success')

names = sorted('tests.' + p.stem for p in (PROJECT_ROOT / 'tests').glob('test_*.py'))
suite = unittest.defaultTestLoader.discover(str(PROJECT_ROOT / 'tests'), pattern='test_*.py', top_level_dir=str(PROJECT_ROOT))
result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
report = {'kind': 'functional_unit_tests_not_efficacy_evaluation', 'modules': names,
          'tests_run': result.testsRun, 'passed': sum(r['status']=='passed' for r in records),
          'failures': len(result.failures), 'errors': len(result.errors),
          'skipped': len(result.skipped), 'successful': result.wasSuccessful(), 'tests': records}
Path(sys.argv[1]).parent.mkdir(parents=True, exist_ok=True)
Path(sys.argv[1]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
raise SystemExit(0 if result.wasSuccessful() else 1)
