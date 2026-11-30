"""Reversibly archive redundant run records; never delete evidence files."""
import hashlib
import json
import sqlite3
from pathlib import Path

project = Path(__file__).resolve().parent
root = (project / 'runs').resolve(strict=True)
archive = project / 'archive' / 'runs_cleanup_20261027'
assert not archive.exists(), 'Archive destination already exists'
assert archive.resolve().is_relative_to(project)
remove = ['trial_001', 'trial_20261020_185157_310685', 'cli_export_verified', 'cli_verified.sqlite']
keep = ['trial_verified', 'llm7b_verified', 'risk_functional_verified', 'baseline_20261027_153522_893836']

def hashes(folder):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob('*')) if p.is_file()}

reference = json.loads((root / 'trial_verified/result.json').read_text(encoding='utf-8'))
for name in remove[:2]:
    result = json.loads((root / name / 'result.json').read_text(encoding='utf-8'))
    assert result['experiment_type'] == reference['experiment_type']
    assert result['checks'] == reference['checks'] and all(result['checks'].values())
    db = sqlite3.connect((root / name / 'memory.sqlite').as_uri() + '?mode=ro', uri=True)
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'model_calls' in tables:
        assert db.execute('SELECT COUNT(*) FROM model_calls').fetchone()[0] == 0
    db.close()

records = []
for name in remove:
    original = root / name
    path = original.resolve(strict=True)
    assert path.parent == root and not original.is_symlink()
    paths = [path] if path.is_file() else sorted(path.rglob('*'))
    assert not any(p.is_symlink() or p.is_junction() for p in paths)
    files = [p for p in paths if p.is_file()]
    records.append({'name': name, 'source': str(path), 'destination': str(archive / name),
                    'bytes': sum(p.stat().st_size for p in files),
                    'files': {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                    'reason': 'Redundant early deterministic demo' if name.startswith('trial_') else 'Early CLI smoke-test scratch data'})
keep_hashes = {}
for name in keep:
    folder = (root / name).resolve(strict=True)
    assert folder.parent == root
    keep_hashes.update(hashes(folder))
archive.mkdir(parents=True)
manifest_path = archive / 'manifest.json'
manifest = {'date': '2026-10-27', 'operation': 'reversible_archive_not_permanent_delete',
            'status': 'prepared', 'reason': 'Permanent deletion command was rejected by environment approval policy.',
            'records': records, 'retained_directories': keep, 'retained_hashes_before': keep_hashes}
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
for record in records:
    source = Path(record['source'])
    destination = Path(record['destination'])
    assert source.resolve(strict=True).parent == root
    assert destination.parent.resolve(strict=True) == archive.resolve(strict=True)
    assert not destination.exists()
    source.rename(destination)
    for relative, expected in record['files'].items():
        path = archive / relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
retained_after = {}
for name in keep:
    retained_after.update(hashes(root / name))
assert retained_after == keep_hashes, 'Retained evidence changed'
manifest['status'] = 'completed'
manifest['retained_evidence_unchanged'] = True
manifest['bytes_archived'] = sum(r['bytes'] for r in records)
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')

readme = project / 'README.md'
s = readme.read_text(encoding='utf-8')
old = '首轮结果在 `runs/trial_001/`，最终验证结果在 `runs/trial_verified/`。'
assert old in s
s = s.replace(old, '保留的基础验证结果在 `runs/trial_verified/`；早期重复运行已移入 `archive/runs_cleanup_20261027/`。', 1)
readme.write_text(s, encoding='utf-8')
index = '''# runs 目录索引

2026-10-27 整理。当前保留四组主要证据：

| 目录 | 用途 |
|---|---|
| [trial_verified](runs/trial_verified/report.md) | 基础来源追踪、撤回与重建的固定案例 |
| [llm7b_verified](runs/llm7b_verified/report.md) | 一个真实 7B 案例，5 次调用及原始记录 |
| [risk_functional_verified](runs/risk_functional_verified/report.md) | 风险规则与临时限制的功能演示 |
| [baseline_20261027_153522_893836](runs/baseline_20261027_153522_893836/report.md) | 冻结版本、43 项逐项测试日志及历史复核 |

## 已归档的重复或临时记录

- trial_001、trial_20261020_185157_310685：早期固定案例运行，检查项目与保留的基础案例相同，没有额外模型调用。
- cli_export_verified、cli_verified.sqlite：早期命令行增删改查与导出的临时记录。

永久删除命令被环境自动审批拒绝，因此采用可恢复归档，未永久删除。
归档位置：`archive/runs_cleanup_20261027/`。
[归档清单和文件哈希](archive/runs_cleanup_20261027/manifest.json)记录了原路径、目标路径及核对结果。

四组保留证据的文件哈希在整理前后相同。冻结快照中的旧文档保持原样，可能仍提到当时的早期运行路径。
'''
(project / 'RUNS_INDEX.md').write_text(index, encoding='utf-8')
for path in (readme, project / 'RUNS_INDEX.md'):
    assert '\ufffd' not in path.read_text(encoding='utf-8')
print('Archived 4 redundant/scratch entries reversibly; retained evidence hashes unchanged.')
print('Archive: ' + str(archive))
print('Bytes moved: ' + str(manifest['bytes_archived']))
print('Remaining run directories: ' + ', '.join(p.name for p in sorted(root.iterdir()) if p.is_dir()))
