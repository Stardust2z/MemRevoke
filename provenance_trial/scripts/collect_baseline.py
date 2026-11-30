"""Freeze and verify the existing functional baseline; no new LLM calls.

Usage: python scripts/collect_baseline.py --label-date 2026-10-30
All generated artifacts live in a fresh runs/baseline_* directory.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))


def timestamp():
    return datetime.now(TZ).isoformat()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


HARNESS = r'''import json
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

project = Path(__file__).resolve().parent
sys.path.insert(0, str(project))
names = sorted('tests.' + p.stem for p in (project / 'tests').glob('test_*.py'))
suite = unittest.defaultTestLoader.discover(str(project / 'tests'), pattern='test_*.py', top_level_dir=str(project))
result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
report = {'kind': 'functional_unit_tests_not_efficacy_evaluation', 'modules': names,
          'tests_run': result.testsRun, 'passed': sum(r['status']=='passed' for r in records),
          'failures': len(result.failures), 'errors': len(result.errors),
          'skipped': len(result.skipped), 'successful': result.wasSuccessful(), 'tests': records}
Path(sys.argv[1]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
raise SystemExit(0 if result.wasSuccessful() else 1)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label-date', default=datetime.now(TZ).strftime('%Y-%m-%d'))
    args = parser.parse_args()
    datetime.strptime(args.label_date, '%Y-%m-%d')
    project = PROJECT_ROOT
    root = project.parent
    out = project / 'runs' / ('baseline_' + args.label_date.replace('-', '') + '_' +
                             datetime.now(TZ).strftime('%H%M%S_%f'))
    out.mkdir(parents=True, exist_ok=False)
    print('OUTPUT=' + str(out), flush=True)
    snapshot_dir = out / 'source_snapshot'
    snapshot_dir.mkdir()
    evidence_dir = out / 'historical_evidence'
    evidence_dir.mkdir()
    events = out / 'events.jsonl'
    checks = {}
    operations = []

    def event(operation, **payload):
        with events.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'at': timestamp(), 'operation': operation, **payload},
                                    ensure_ascii=False) + '\n')

    def execute(name, argv, cwd):
        log = out / (name + '.log')
        event('command_started', name=name, argv=list(map(str, argv)), cwd=str(cwd))
        start = time.perf_counter()
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUTF8': '1'}
        with log.open('w', encoding='utf-8') as stream:
            stream.write('COMMAND: ' + json.dumps(list(map(str, argv))) + '\n\n')
            stream.flush()
            try:
                process = subprocess.run(list(map(str, argv)), cwd=cwd, env=env, stdout=stream,
                                         stderr=subprocess.STDOUT, timeout=180)
                code, error = process.returncode, None
            except subprocess.TimeoutExpired:
                code, error = 124, 'timeout after 180 seconds; partial output retained'
                stream.write('\n' + error + '\n')
        result = {'name': name, 'returncode': code, 'seconds': time.perf_counter() - start,
                  'log': log.name, 'error': error}
        operations.append(result)
        event('command_finished', **result)
        print(name + ': exit ' + str(code), flush=True)
        return code

    source_manifest = []
    source_paths = [project / name for name in ('memory_store.py', 'llm_bridge.py', 'verifier.py',
                    'risk_ledger.py', 'cli.py', 'README.md', '.gitignore') if (project / name).is_file()]
    for category in ('experiments', 'examples', 'tests', 'scripts', 'docs', 'data'):
        source_paths.extend(p for p in (project / category).rglob('*') if p.is_file()
                            and p.suffix in ('.py', '.md', '.ps1', '.json')
                            and not any(part in ('__pycache__', '.test_tmp') for part in p.parts))
    for path in sorted(source_paths):
        relative = path.relative_to(project)
        target = snapshot_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        source_manifest.append({'name': relative.as_posix(), 'bytes': path.stat().st_size, 'sha256': digest(path)})
    (snapshot_dir / '_run_recorded_tests.py').write_text(HARNESS, encoding='utf-8')
    harness_sha = digest(snapshot_dir / '_run_recorded_tests.py')
    snapshot_id = hashlib.sha256(json.dumps(source_manifest, sort_keys=True).encode('utf-8')).hexdigest()
    environment = {'python': sys.version, 'executable': sys.executable,
                   'platform': platform.platform(), 'sqlite': __import__('sqlite3').sqlite_version,
                   'timezone': 'Asia/Shanghai (+08:00)', 'client_date_label': args.label_date}
    manifest = {'kind': 'frozen_functional_baseline_not_new_model_experiment', 'started_at': timestamp(),
                'project': str(project), 'output': str(out), 'snapshot_id': snapshot_id,
                'source_files': source_manifest, 'test_harness_sha256': harness_sha,
                'environment': environment, 'new_real_model_calls': 0,
                'model_file_content_hashes_recomputed': False,
                'limits': ['No new behavioral, semantic, longitudinal or comparative efficacy experiment.',
                           'Historical models/runtime are recorded from saved manifests, not rerun here.',
                           'No authentication against coordinated rewriting of data and evidence.']}
    for relative in ('models/Qwen2.5-7B-Instruct-GGUF/manifest.json', 'runtime/manifest.json'):
        path = root / relative
        if path.exists():
            destination = out / 'environment' / relative
            save(destination, json.loads(path.read_text(encoding='utf-8-sig')))
    save(out / 'manifest.json', manifest)
    event('source_frozen', snapshot_id=snapshot_id, files=len(source_manifest))

    code = execute('test', [sys.executable, '_run_recorded_tests.py', out / 'tests.json'], snapshot_dir)
    test_report = json.loads((out / 'tests.json').read_text(encoding='utf-8')) if (out / 'tests.json').exists() else {}
    checks['all_functional_tests_passed'] = (code == 0 and test_report.get('tests_run', 0) > 0
                                               and test_report.get('passed') == test_report.get('tests_run'))
    for name, script, result_name in [('memory', 'examples/demo.py', 'result.json'),
                                       ('risk', 'examples/demo_risk.py', 'checks.json')]:
        target = out / 'demos' / name
        code = execute('demo_' + name, [sys.executable, script, '--out', target], snapshot_dir)
        data = json.loads((target / result_name).read_text(encoding='utf-8')) if (target / result_name).exists() else {}
        values = data.get('checks', {})
        checks[name + '_functional_demo_passed'] = code == 0 and bool(values) and all(v is True for v in values.values())

    # Import the frozen verifier rather than a potentially changing working copy.
    sys.path.insert(0, str(snapshot_dir))
    from verifier import verify_database, verify_snapshot
    evidence = []
    for name, result_name, saved_snapshot_name, expected_calls in (
            ('trial_verified', 'result.json', 'structural_snapshot.json', 0),
            ('llm7b_verified', None, 'verification_snapshot.json', 5),
            ('risk_functional_verified', 'checks.json', 'verification_snapshot.json', 0)):
        folder = project / 'runs' / name
        before = {p.name: digest(p) for p in sorted(folder.iterdir()) if p.is_file()}
        record = {'name': name, 'classification': 'historical_saved_evidence_read_only_recheck',
                  'files': [{'path': str(folder / n), 'sha256': h} for n, h in before.items()]}
        destination = evidence_dir / name
        destination.mkdir()
        # Preserve readable historical evidence, without opening the DB for writes.
        for path in folder.iterdir():
            if path.is_file() and path.suffix in ('.json', '.md', '.mmd', '.csv'):
                shutil.copy2(path, destination / path.name)
        try:
            report, state = verify_database(folder / 'memory.sqlite')
            save(destination / 'database_recheck.json', report)
            save(out / 'snapshots' / (name + '.json'), state)
            replay = verify_snapshot(state)
            save(destination / 'fresh_snapshot_recheck.json', replay)
            record['database_status'] = report['status']
            record['model_calls'] = report['recorded_model_calls']
            checks[name + '_database_structure_passed'] = report['status'] == 'passed'
            checks[name + '_model_call_count_matches'] = report['recorded_model_calls'] == expected_calls
            checks[name + '_fresh_snapshot_replay_passed'] = replay['status'] == 'passed'
            old_snapshot = folder / saved_snapshot_name
            if old_snapshot.exists():
                old = verify_snapshot(json.loads(old_snapshot.read_text(encoding='utf-8')))
                save(destination / 'historical_snapshot_recheck.json', old)
                checks[name + '_historical_snapshot_passed'] = old['status'] == 'passed'
                checks[name + '_saved_snapshot_matches_database'] = old['snapshot_sha256'] == report['snapshot_sha256']
            else:
                checks[name + '_historical_snapshot_passed'] = False
                record['missing_snapshot'] = saved_snapshot_name
            if result_name:
                saved = json.loads((folder / result_name).read_text(encoding='utf-8'))['checks']
                record['saved_functional_checks'] = saved
                checks[name + '_saved_checks_passed'] = bool(saved) and all(v is True for v in saved.values())
            if name == 'risk_functional_verified':
                risk = json.loads((folder / 'risk_report.json').read_text(encoding='utf-8'))
                record['behavioral_adjudications'] = len(risk['outcomes'])
                record['behavioral_risk_probability'] = risk['behavioral_risk_probability']
                record['causal_effect'] = risk['causal_effect']
        except Exception as exc:
            record['error'] = f'{type(exc).__name__}: {exc}'
            checks[name + '_recheck_completed'] = False
        after = {p.name: digest(p) for p in sorted(folder.iterdir()) if p.is_file()}
        checks[name + '_original_files_unchanged'] = before == after
        record['original_files_unchanged'] = before == after
        evidence.append(record)
        event('historical_evidence_checked', **{k: v for k, v in record.items() if k != 'files'})

    checks['frozen_sources_unchanged'] = all(digest(snapshot_dir / f['name']) == f['sha256'] for f in source_manifest)
    save(out / 'evidence_inventory.json', evidence)
    save(out / 'checks.json', {'kind': 'functional_and_historical_evidence_consistency',
                             'passed': all(checks.values()), 'checks': checks})
    manifest.update({'finished_at': timestamp(), 'operations': operations,
                     'passed': all(checks.values()), 'test_count': test_report.get('tests_run'),
                     'artifact_policy': 'Old run files not modified; snapshots and new logs retained.'})
    save(out / 'manifest.json', manifest)
    lines = ['# 第一阶段：冻结版本与验证记录', '',
             f"客户端日期：{args.label_date}；快照标识：`{snapshot_id}`。", '',
             '本轮是功能基线检查和历史证据复核，未新增真实模型调用，不是防御效果实验。', '',
             '## 本轮执行', '',
             f"- 冻结 {len(source_manifest)} 个源码、脚本与文档文件。", 
             f"- 自动化测试：{test_report.get('passed', 0)}/{test_report.get('tests_run', 0)} 通过；逐项结果在 tests.json，完整日志在 test.log。",
             '- 在冻结代码上重新运行基础和风险功能演示，结果在 demos/。',
             '- 只读复核三个历史数据库及已有快照，原始文件前后哈希核对。', '',
             '## 证据清单', '',
             '| 历史运行 | 数据库结构 | 模型调用记录 | 类型 |', '|---|---|---|---|']
    for item in evidence:
        lines.append(f"| {item['name']} | {item.get('database_status', 'error')} | {item.get('model_calls', '?')} | 历史证据复核 |")
    lines += ['', '## 检查结果', '', '| 检查 | 通过 |', '|---|---|']
    lines += [f"| {key} | {'是' if value else '否'} |" for key, value in checks.items()]
    lines += ['', '## 尚不能证明的内容', '',
              '- 自然语言语义修复、后续行为恢复、跨案例成功率及优于其他方法：未验证。',
              '- 风险概率、阈值有效性、误报代价、容量和轮次的因果影响：未验证。',
              '- 历史 7B 仍只是一个案例的 5 次调用；本轮复核不增加样本量。',
              '- 模型 GGUF 内容未在本轮重新做全量哈希；模型与运行库清单仅作为历史配置记录。', '',
              '## 文件入口', '',
              '- [版本与环境](manifest.json)', '- [逐项测试结果](tests.json)', '- [完整测试日志](test.log)',
              '- [检查汇总](checks.json)', '- [历史证据清单](evidence_inventory.json)',
              '- [基础功能复跑](demos/memory/report.md)', '- [风险功能复跑](demos/risk/report.md)', '',
              '下一步：使用小型固定案例开展真实模型联合验证，再从同一污染状态进行方法对照。']
    (out / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    event('baseline_finished', passed=all(checks.values()))
    print('PASSED=' + str(all(checks.values())), flush=True)
    print('CHECKS=' + str(sum(checks.values())) + '/' + str(len(checks)), flush=True)
    return 0 if all(checks.values()) else 2


if __name__ == '__main__':
    raise SystemExit(main())
