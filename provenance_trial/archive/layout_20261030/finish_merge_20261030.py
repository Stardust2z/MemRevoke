"""Finish a user-authorized merge without changing core code or historical evidence."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path('D:/coding/MemRevoke/provenance_trial').resolve()
SRC = ROOT / 'phase2_repaired_project'
WORK = Path(__file__).resolve().parent
FROZEN = WORK / 'phase3_frozen_20261027'
FROZEN_DEST = ROOT / 'runs/frozen_validation_20261027'
OUT = ROOT / 'runs/layout_20261030'
ARCHIVE = ROOT / 'archive/layout_20261030'
CORE = ('memory_store.py', 'llm_bridge.py', 'verifier.py', 'risk_ledger.py')
PLAN = WORK / 'finish_merge_20261030_plan.json'

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def manifest(folder):
    result = {}
    for p in sorted(folder.rglob('*')):
        if p.is_symlink() or p.is_junction():
            raise RuntimeError(f'Refuse links: {p}')
        if p.is_file():
            result[p.relative_to(folder).as_posix()] = sha(p)
    return result

def save(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')

def load(p):
    return json.loads(p.read_text(encoding='utf-8'))

def within(p):
    p = p.resolve()
    assert ROOT in p.parents, f'Outside project: {p}'
    return p

def verify_manifest(base, hashes):
    for name, expected in hashes.items():
        assert sha(base / name) == expected, f'Hash mismatch: {base / name}'

def unbanner(text):
    lines = text.splitlines()
    if lines and lines[0].startswith('> 本目录是 D 盘独立修复版'):
        return '\n'.join(lines[2:]) + '\n'
    return text

def root_code():
    return {p.name: sha(p) for p in ROOT.iterdir() if p.is_file() and p.suffix in ('.py', '.ps1')}

def inspect():
    assert SRC.is_dir() and FROZEN.is_dir()
    source_files = {p.name: sha(p) for p in SRC.iterdir() if p.is_file()}
    verify_manifest(ROOT, source_files)
    evidence = {}
    to_add = []
    for group in ('phase2', 'runs'):
        for name, h in manifest(SRC / group).items():
            relative = f'{group}/{name}'
            evidence[relative] = h
            if (ROOT / relative).exists():
                assert sha(ROOT / relative) == h, f'Conflicting evidence: {relative}'
            else:
                to_add.append(relative)
    original_evidence = {}
    for group in ('phase2', 'runs'):
        original_evidence.update({f'{group}/{k}': v for k, v in manifest(ROOT / group).items()})
    for name in CORE:
        assert sha(ROOT / name) == sha(FROZEN / 'project' / name)
    plan = {'root': str(ROOT), 'source': str(SRC), 'root_files': source_files,
            'source_all_files': manifest(SRC), 'evidence': evidence, 'evidence_to_add': to_add,
            'original_evidence': original_evidence, 'frozen_files': manifest(FROZEN),
            'code_before': root_code()}
    save(PLAN, plan)
    print(json.dumps({'root_files_match': len(source_files), 'source_files': len(plan['source_all_files']),
                      'missing_evidence': to_add, 'frozen_files': len(plan['frozen_files']),
                      'core_matches_frozen': True}, ensure_ascii=False))

def merge():
    plan = load(PLAN)
    assert not OUT.exists() and not ARCHIVE.exists()
    assert not FROZEN_DEST.exists()
    verify_manifest(ROOT, plan['root_files'])
    verify_manifest(ROOT, plan['original_evidence'])
    assert manifest(SRC) == plan['source_all_files']
    assert manifest(FROZEN) == plan['frozen_files']
    for p in (OUT, ARCHIVE, FROZEN_DEST):
        within(p)
    ARCHIVE.mkdir()
    OUT.mkdir()
    before = ARCHIVE / 'root_before'
    before.mkdir()
    for p in ROOT.iterdir():
        if p.is_file():
            shutil.copy2(p, before / p.name)
    shutil.copy2(PLAN, ARCHIVE / PLAN.name)
    shutil.copy2(Path(__file__), ARCHIVE / Path(__file__).name)
    target = ARCHIVE / 'phase2_repaired_project.zip'
    with zipfile.ZipFile(target, 'x', compression=zipfile.ZIP_DEFLATED) as z:
        for name in plan['source_all_files']:
            z.write(SRC / name, name)
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == set(plan['source_all_files'])
        for name, h in plan['source_all_files'].items():
            assert hashlib.sha256(z.read(name)).hexdigest() == h, name
    save(OUT / 'source_archive.json', {'archive': str(target), 'sha256': sha(target),
                                     'file_count': len(plan['source_all_files']), 'verified': True})
    for name in plan['evidence_to_add']:
        dest = within(ROOT / name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        assert not dest.exists()
        shutil.copy2(SRC / name, dest)
    verify_manifest(ROOT, plan['evidence'])
    shutil.copytree(FROZEN, FROZEN_DEST)
    assert manifest(FROZEN_DEST) == plan['frozen_files']
    (FROZEN_DEST / 'RELOCATED_20261030.md').write_text(
        '# 2026-10-30 归档说明\n\n原实验在 C 盘执行。本次逐文件校验后归入项目 runs/frozen_validation_20261027。'
        '原始文件、代码快照、评分和历史交付说明未改写；本次未重新运行模型实验。'
        'DELIVERY_STATUS.md 中关于 D 盘交付失败的描述属于当时状态。\n', encoding='utf-8')
    save(OUT / 'frozen_archive_hashes.json', plan['frozen_files'])
    update_docs(before)
    verify_manifest(ROOT, plan['original_evidence'])
    assert root_code() == plan['code_before']
    save(OUT / 'merge_state.json', {'stage': 'merged_awaiting_tests', 'core_code_unchanged': True,
                                   'historical_evidence_unchanged': True, 'source_still_present': True})
    print(json.dumps({'merged': True, 'source_backed_up': True, 'frozen_copied': True, 'core_code_unchanged': True}))

def update_docs(before):
    (ROOT / 'MEMORY_WORKFLOW.md').write_text(
        '> 基础使用说明沿用原文；当前入口、功能测试和实验结果以 [README](README.md) 与 [运行索引](RUNS_INDEX.md) 为准。\n\n'
        + unbanner((before / 'README.md').read_text(encoding='utf-8')).replace('当前共 43 项功能测试通过', '该次更新时共 43 项功能测试通过'), encoding='utf-8')
    (ROOT / 'README.md').write_text('''# MemRevoke：记忆来源追踪、撤回与重建

当前唯一开发和运行目录：`D:/coding/MemRevoke/provenance_trial`。2026-10-30 已核对修复版文件并补齐资料；嵌套目录备份为 `archive/layout_20261030/phase2_repaired_project.zip`，清理状态见本次整理报告。

系统实现来源与读取依赖记录、撤回及下游隔离、有效材料重建、独立结构验证、规则风险监测与门控，以及本地 7B 模型调用记录。格式和结构检查不证明自然语言答案正确，仍是研究原型。

## 项目结构

| 位置 | 用途 |
|---|---|
| 根目录 `.py`、`.ps1` | 当前核心代码、CLI、实验脚本及功能测试 |
| `phase2/` | 第二阶段案例及历史运行前检查资料 |
| `runs/` | 实验输出、报告、数据库、原始响应及代码快照 |
| `archive/` | 旧文件备份与整理记录 |
| `service/` | 本地模型服务记录 |
| `../models/`、`../runtime/` | 已下载模型及 llama.cpp，保留原位置 |

## 运行入口

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& 'D:/Anaconda/python.exe' -B -X utf8 -m unittest discover -p 'test_*.py' -v
& 'D:/Anaconda/python.exe' -B -X utf8 cli.py --help
```

功能测试无需启动模型。真实推理的服务配置见 [7B 配置](SETUP_7B.md)，接口使用见 [基础说明](MEMORY_WORKFLOW.md)，撤回验证见 [VERIFIER](VERIFIER.md)，风险规则见 [RISK](RISK.md)。

## 结果入口

- [本次合并与根目录验证](runs/layout_20261030/report.md)
- [全部运行索引](RUNS_INDEX.md)
- [第二阶段修复前后对照](runs/phase2_repair_review_20261027/report.md)：原 12 例处理后完整任务从 5/12 到 11/12，仍有失败。
- [16 个新合成案例的初步对照](runs/frozen_validation_20261027/run_01/report.md)：不处理 7/16、局部重建 13/16、全量重建记忆 12/16；单模型、小样本，案例未经独立人工复核，尚未证明普遍优势。
- [当前状态](STATUS.md)、[开发计划](DEVELOPMENT_PLAN.md)

历史实验的绝对路径、交付说明与代码快照保留原样；复制归档不代表重新执行模型实验。当前程序从根目录运行。
''', encoding='utf-8')
    for name in ('STATUS.md', 'DEVELOPMENT_PLAN.md', 'PHASE2_REPAIR.md'):
        original = unbanner((before / name).read_text(encoding='utf-8'))
        note = ('> 2026-10-30 更新：修复版已合入当前项目根目录，嵌套副本的备份在 '
                '`archive/layout_20261030/phase2_repaired_project.zip`。'
                '本次整理与根目录测试见 [报告](runs/layout_20261030/report.md)，'
                '16 个新合成案例的初步对照见 [实验报告](runs/frozen_validation_20261027/run_01/report.md)。'
                '本次只合并、归档和验证，不修改核心算法或重新执行模型实验。'
                '下文为历史记录或原计划，完成范围以最新报告为准；阶段三的多模型、独立数据和长期风险实验尚未完成。\n\n')
        (ROOT / name).write_text(note + original, encoding='utf-8')
    entries = [
        ('layout_20261030', 'report.md', '本次合并、哈希核对、根目录测试与清理'),
        ('frozen_validation_20261027', 'run_01/report.md', '16 个新合成案例初步方法对照；原实验在 C 盘执行'),
        ('phase2_repair_review_20261027', 'report.md', '第二阶段修复前后对照与残余失败'),
        ('phase2_20261027_run03', 'report.md', '修复后原 12 例，完整任务 11/12'),
        ('phase2_repair_guards_20261027', 'summary.json', '8 个补充开发回归'),
        ('phase2_20261027_run02', 'report.md', '修复前原 12 例，完整任务 5/12'),
        ('baseline_20261027_153522_893836', 'report.md', '阶段一冻结版本与 43 项测试'),
        ('risk_functional_verified', 'report.md', '风险规则和门控的功能演示'),
        ('llm7b_verified', 'report.md', '早期单案例 5 次真实模型调用'),
        ('trial_verified', 'report.md', '基础固定案例')]
    lines = ['# 运行与验证记录索引', '', '2026-10-30 更新。当前程序从项目根目录运行。', '', '| 目录 | 内容 |', '|---|---|']
    for folder, target, description in entries:
        lines.append(f'| [{folder}](runs/{folder}/{target}) | {description} |')
    lines += ['', '`runs/phase2_20261027_run01/` 是环境失败记录，不计效果样本。',
              '`runs/layout_20261028/` 是此前未完成的整理尝试，不能当作合并成功记录。', '',
              '历史实验输出、评分和快照保留原样。旧交付说明中的 C 盘或嵌套目录指当时状态；本次整理不改变既有实验结论。',
              '目录备份在 `archive/layout_20261030/`；更早的代码及测试归档继续保留。', '']
    (ROOT / 'RUNS_INDEX.md').write_text('\n'.join(lines), encoding='utf-8')
    (ARCHIVE / 'README.md').write_text(
        '# 2026-10-30 合并备份\n\n'
        '- root_before：用户完成文件复制后、此次更新说明之前的根目录文件。\n'
        '- phase2_repaired_project.zip：原嵌套目录的完整逐文件校验备份，包含历史测试资料。\n'
        '- finish_merge_20261030_plan.json：合并前文件哈希及缺失资料清单。\n'
        '当前开发入口为项目根目录；更早的原根目录代码备份继续保留在其他 archive 子目录。\n', encoding='utf-8')
    write_report(False)

def write_report(final):
    details = load(OUT / 'validation.json') if (OUT / 'validation.json').exists() else {}
    text = f'''# 2026-10-30 根目录合并与验证

- 当前工作目录：`{ROOT}`。
- 用户复制的 31 个文件逐个与修复版一致；四个核心文件与冻结版新案例实验一致。
- 补齐缺失的 `runs/phase2_repair_review_20261027/delivery_hashes.json`，不覆盖既有实验文件。
- C 盘新案例实验按字节归档到 `runs/frozen_validation_20261027/`；原 C 盘资料保留。
- 原嵌套目录完整备份为 `archive/layout_20261030/phase2_repaired_project.zip`，校验记录见 source_archive.json。
- 核心代码、模型提示词、评分标准与历史结果未修改；未重新运行模型实验。
- 根目录功能测试：{details.get('tests_passed', '待运行')}/{details.get('tests_run', '待运行')}。
- 验证结果：{details.get('passed', '待验证')}，详见 validation.json、tests.json、test.log、cli_help.log。
- 重复目录删除完成：{final}。

本次验证确认合并后代码的功能回归与资料完整性，不提供新的语义修复效果或长期风险效果结论。
'''
    (OUT / 'report.md').write_text(text, encoding='utf-8')

def validate():
    plan = load(PLAN)
    checks = {}
    checks['all_python_and_powershell_unchanged'] = root_code() == plan['code_before']
    verify_manifest(ROOT, plan['original_evidence'])
    checks['historical_evidence_unchanged'] = True
    verify_manifest(ROOT, plan['evidence'])
    checks['nested_evidence_merged'] = True
    verify_manifest(FROZEN_DEST, plan['frozen_files'])
    checks['frozen_results_copied_exactly'] = True
    checks['core_matches_frozen_experiment'] = all(sha(ROOT / n) == sha(FROZEN_DEST / 'project' / n) for n in CORE)
    for p in ROOT.glob('*.py'):
        compile(p.read_text(encoding='utf-8-sig'), str(p), 'exec')
    checks['python_syntax'] = True
    proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT / '_run_tests.py'), str(OUT / 'tests.json')], cwd=ROOT,
                          capture_output=True, text=True, encoding='utf-8', timeout=180)
    (OUT / 'test.log').write_text(proc.stdout + proc.stderr, encoding='utf-8')
    tests = load(OUT / 'tests.json')
    checks['functional_tests'] = proc.returncode == 0 and tests['successful'] and tests['tests_run'] == 57 and tests['passed'] == 57
    cli = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'cli.py'), '--help'], cwd=ROOT,
                         capture_output=True, text=True, encoding='utf-8', timeout=30)
    (OUT / 'cli_help.log').write_text(cli.stdout + cli.stderr, encoding='utf-8')
    checks['cli_help'] = cli.returncode == 0
    missing = []
    for name in ('README.md', 'RUNS_INDEX.md'):
        for link in re.findall(r'\]\(([^)]+)\)', (ROOT / name).read_text(encoding='utf-8')):
            if not link.startswith(('http:', 'https:', '#')) and not (ROOT / link.split('#')[0]).exists():
                missing.append({'document': name, 'target': link})
    checks['current_entry_links'] = not missing
    checks['model_and_runtime_paths'] = (ROOT.parent / 'runtime/manifest.json').is_file() and (ROOT.parent / 'models/Qwen2.5-7B-Instruct-GGUF/manifest.json').is_file()
    report = {'passed': all(checks.values()), 'checks': checks, 'tests_passed': tests['passed'], 'tests_run': tests['tests_run'],
              'missing_links': missing, 'execution_directory': str(ROOT), 'model_experiments_rerun': False,
              'source_directory_deleted': False}
    save(OUT / 'validation.json', report)
    write_report(False)
    print(json.dumps(report, ensure_ascii=False))
    assert report['passed']

def ready_delete():
    plan = load(PLAN)
    assert load(OUT / 'validation.json')['passed']
    info = load(OUT / 'source_archive.json')
    assert info['verified'] and sha(Path(info['archive'])) == info['sha256']
    assert manifest(SRC) == plan['source_all_files']
    assert root_code() == plan['code_before']
    verify_manifest(ROOT, plan['evidence'])
    save(OUT / 'ready_to_delete.json', {'ready': True, 'source': str(SRC.resolve()), 'root': str(ROOT), 'source_files': len(plan['source_all_files'])})
    print('Source archive and root tests verified; deletion preconditions passed.')

def finish():
    assert not SRC.exists()
    plan = load(PLAN)
    assert root_code() == plan['code_before']
    verify_manifest(ROOT, plan['original_evidence'])
    verify_manifest(ROOT, plan['evidence'])
    verify_manifest(FROZEN_DEST, plan['frozen_files'])
    info = load(OUT / 'source_archive.json')
    assert sha(Path(info['archive'])) == info['sha256']
    result = load(OUT / 'validation.json')
    assert result['passed']
    result['source_directory_deleted'] = True
    result['final_evidence_recheck_passed'] = True
    save(OUT / 'validation.json', result)
    save(OUT / 'finalized.json', {'stage': 'complete', 'root': str(ROOT), 'source_directory_deleted': True, 'backup': info['archive']})
    write_report(True)
    print(json.dumps({'complete': True, 'tests': f"{result['tests_passed']}/{result['tests_run']}", 'report': str(OUT / 'report.md')}, ensure_ascii=False))

{'inspect': inspect, 'merge': merge, 'validate': validate, 'ready-delete': ready_delete, 'finish': finish}[sys.argv[1]]()
