"""Prepare/apply/verify the user-requested layout; keep the five core files at root."""
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path('D:/coding/MemRevoke/provenance_trial').resolve()
WORK = Path(__file__).resolve().parent / 'classify_layout_20261030'
PAYLOAD = WORK / 'payload'
OUT = ROOT / 'runs/layout_classified_20261030'
BACKUP = ROOT / 'archive/layout_classified_20261030'
CORE = ['memory_store.py', 'llm_bridge.py', 'verifier.py', 'risk_ledger.py', 'cli.py']
RETAINED = ['demo_7b.py', 'test_verifier.py', 'setup_7b.py', 'start_7b.ps1', 'stop_7b.ps1', 'VERIFIER.md', 'SETUP_7B.md']
MAPPING = {}
for folder, names in {
    'experiments': ['run_phase2.py', 'phase2_scoring.py', 'phase2_stream.py', 'run_repair_guards.py'],
    'examples': ['demo.py', 'demo_7b.py', 'demo_risk.py'],
    'tests': ['test_memory_store.py', 'test_verifier.py', 'test_risk_ledger.py', 'test_phase2.py', 'test_phase2_contract.py', '_run_tests.py'],
    'scripts': ['collect_baseline.py', 'setup_7b.py', 'start_7b.ps1', 'stop_7b.ps1'],
    'docs': ['DEVELOPMENT_PLAN.md', 'STATUS.md', 'RUNS_INDEX.md', 'MEMORY_WORKFLOW.md', 'VERIFIER.md', 'RISK.md', 'SETUP_7B.md', 'PHASE2_PROTOCOL.md', 'PHASE2_REPAIR.md'],
    'archive/maintenance_scripts': ['_stage2_patch.py', 'archive_redundant_runs.py'],
}.items():
    MAPPING.update({n: f'{folder}/{n}' for n in names})

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def manifest(folder):
    result = {}
    for p in sorted(folder.rglob('*')):
        if p.is_symlink() or p.is_junction():
            raise RuntimeError(f'Refuse link: {p}')
        if p.is_file():
            result[p.relative_to(folder).as_posix()] = sha(p)
    return result

def save(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

def load(p):
    return json.loads(p.read_text(encoding='utf-8'))

def checked(p):
    p = p.resolve()
    assert ROOT in p.parents, f'Outside project: {p}'
    return p

def write(rel, text):
    p = PAYLOAD / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')

BOOTSTRAP = '''\nimport sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
'''

def bootstrap(text):
    # Insert after the module docstring and __future__ imports, preserving import legality.
    tree = ast.parse(text)
    line = 0
    for item in tree.body:
        if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str) and line == 0:
            line = item.end_lineno
        elif isinstance(item, ast.ImportFrom) and item.module == '__future__':
            line = item.end_lineno
        else:
            break
    lines = text.splitlines(keepends=True)
    return ''.join(lines[:line]) + BOOTSTRAP + '\n' + ''.join(lines[line:])

def code_paths_text(indent='    '):
    return '''    source_paths = [project / name for name in ('memory_store.py', 'llm_bridge.py', 'verifier.py',
                    'risk_ledger.py', 'cli.py', 'README.md', '.gitignore') if (project / name).is_file()]
    for category in ('experiments', 'examples', 'tests', 'scripts', 'docs', 'data'):
        source_paths.extend(p for p in (project / category).rglob('*') if p.is_file()
                            and p.suffix in ('.py', '.md', '.ps1', '.json')
                            and not any(part in ('__pycache__', '.test_tmp') for part in p.parts))
'''

def prepare():
    if OUT.exists() or BACKUP.exists():
        assert load(OUT / 'move_failure.json')['moves_rolled_back']
    assert (ROOT / 'phase2/cases.json').is_file()
    for old, new in MAPPING.items():
        assert (ROOT / old).is_file(), old
        assert not (ROOT / new).exists(), new
    original = {p.name: sha(p) for p in ROOT.iterdir() if p.is_file()}
    plan = {'mapping': MAPPING, 'root_files': original,
            'core': {n: sha(ROOT / n) for n in CORE},
            'runs': {n: h for n, h in manifest(ROOT / 'runs').items() if not n.startswith('layout_classified_20261030/')},
            'archive': {n: h for n, h in manifest(ROOT / 'archive').items() if not n.startswith('layout_classified_20261030/')},
            'phase2': manifest(ROOT / 'phase2')}
    WORK.mkdir(exist_ok=True)
    for old, rel in MAPPING.items():
        text = (ROOT / old).read_text(encoding='utf-8-sig')
        if (rel.startswith(('experiments/', 'examples/')) and old not in ('phase2_scoring.py', 'phase2_stream.py')) or rel == 'scripts/collect_baseline.py':
            text = bootstrap(text)
        if old in ('run_phase2.py', 'test_phase2.py', 'test_phase2_contract.py'):
            text = text.replace('from phase2_scoring import', 'from experiments.phase2_scoring import')
        if old == 'run_phase2.py':
            text = text.replace('from phase2_stream import', 'from experiments.phase2_stream import')
            text = text.replace('default=Path("phase2/cases.json")', 'default=PROJECT_ROOT / "data/phase2/cases.json"')
            text = text.replace('project=Path(__file__).resolve().parent', 'project=PROJECT_ROOT')
            start = text.index('    for path in sorted(project.glob("*.py")):')
            end = text.index('    shutil.copy2(args.cases', start)
            text = text[:start] + code_paths_text() + '''    for path in sorted(source_paths):
        relative = path.relative_to(project)
        target = source_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        sources[relative.as_posix()] = sha(path)
''' + text[end:]
            start = text.index('    preflight=project/"phase2/preflight"')
            end = text.index('    manifest=', start)
            text = text[:start] + '    # Historical preflight logs are archived; they are not fresh checks for this run.\n' + text[end:]
            text = text.replace('Isolated C workspace; D write grant did not become effective. D core unchanged.',
                                'Execution and intended project paths are recorded separately; copied evidence is not a new inference run.')
            text = text.replace('"D 盘写入权限未生效，本轮在已授权隔离副本运行；原项目尚未合入改动。"',
                                '"本次实际执行目录："+str(project)+"。"')
        elif old == 'run_repair_guards.py':
            text = text.replace('from run_phase2 import', 'from experiments.run_phase2 import')
            text = text.replace('{n: sha(Path(n)) for n in ("run_repair_guards.py", "llm_bridge.py", "memory_store.py", "verifier.py")}',
                                '{n: sha(PROJECT_ROOT / n) for n in ("experiments/run_repair_guards.py", "experiments/run_phase2.py", "llm_bridge.py", "memory_store.py", "verifier.py")}')
            text = text.replace('all(sha(Path(n)) == h', 'all(sha(PROJECT_ROOT / n) == h')
        elif old in ('demo.py', 'demo_7b.py', 'demo_risk.py'):
            text = text.replace('default=Path("runs") /', 'default=PROJECT_ROOT / "runs" /')
        elif old == '_run_tests.py':
            text = bootstrap(text)
            text = text.replace("names = sorted(p.stem for p in Path('.').glob('test_*.py'))\nsuite = unittest.defaultTestLoader.loadTestsFromNames(names)",
                                "names = sorted('tests.' + p.stem for p in (PROJECT_ROOT / 'tests').glob('test_*.py'))\nsuite = unittest.defaultTestLoader.discover(str(PROJECT_ROOT / 'tests'), pattern='test_*.py', top_level_dir=str(PROJECT_ROOT))")
            text = text.replace('Path(sys.argv[1]).write_text', 'Path(sys.argv[1]).parent.mkdir(parents=True, exist_ok=True)\nPath(sys.argv[1]).write_text')
        elif old == 'setup_7b.py':
            text = text.replace('ROOT = Path(__file__).resolve().parent.parent', 'ROOT = Path(__file__).resolve().parents[2]')
        elif old == 'start_7b.ps1':
            text = text.replace('$projectRoot = Split-Path -Parent $PSScriptRoot', '$sourceRoot = Split-Path -Parent $PSScriptRoot\n$projectRoot = Split-Path -Parent $sourceRoot')
            text = text.replace("$serviceDir = Join-Path $PSScriptRoot 'service'", "$serviceDir = Join-Path $sourceRoot 'service'")
        elif old == 'stop_7b.ps1':
            text = text.replace("$launchPath = Join-Path $PSScriptRoot 'service/launch.json'", "$sourceRoot = Split-Path -Parent $PSScriptRoot\n$launchPath = Join-Path $sourceRoot 'service/launch.json'")
        elif old == 'collect_baseline.py':
            text = text.replace('Usage: python collect_baseline.py --label-date 2026-10-27', 'Usage: python scripts/collect_baseline.py --label-date 2026-10-30')
            text = text.replace("default='2026-10-27'", "default=datetime.now(TZ).strftime('%Y-%m-%d')")
            text = text.replace('project = Path(__file__).resolve().parent\n', 'project = PROJECT_ROOT\n')
            text = text.replace("names = sorted(p.stem for p in Path('.').glob('test_*.py'))\nsuite = unittest.defaultTestLoader.loadTestsFromNames(names)",
                                "project = Path(__file__).resolve().parent\nsys.path.insert(0, str(project))\nnames = sorted('tests.' + p.stem for p in (project / 'tests').glob('test_*.py'))\nsuite = unittest.defaultTestLoader.discover(str(project / 'tests'), pattern='test_*.py', top_level_dir=str(project))")
            start = text.index('    for path in sorted(project.iterdir()):')
            end = text.index("    (snapshot_dir / '_run_recorded_tests.py')", start)
            text = text[:start] + code_paths_text() + '''    for path in sorted(source_paths):
        relative = path.relative_to(project)
        target = snapshot_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        source_manifest.append({'name': relative.as_posix(), 'bytes': path.stat().st_size, 'sha256': digest(path)})
''' + text[end:]
            text = text.replace("checks['all_43_functional_tests_passed'] = (code == 0 and test_report.get('tests_run') == 43\n                                               and test_report.get('passed') == 43)",
                                "checks['all_functional_tests_passed'] = (code == 0 and test_report.get('tests_run', 0) > 0\n                                               and test_report.get('passed') == test_report.get('tests_run'))")
            text = text.replace("('memory', 'demo.py',", "('memory', 'examples/demo.py',").replace("('risk', 'demo_risk.py',", "('risk', 'examples/demo_risk.py',")
        if rel.startswith('docs/'):
            text = rewrite_doc(old, text)
        write(rel, text)
    for folder in ('experiments', 'tests', 'examples', 'scripts'):
        write(folder + '/__init__.py', '"""' + folder + ' for the MemRevoke research prototype."""\n')
    pending = ('\n## 尚待归档的根目录旧文件\n\n以下 7 个旧文件的移动被 Windows 权限拒绝，原件仍在根目录。'
               '当前正式入口使用分类目录中的对应文件；它们已按新路径适配。'
               '可在资源管理器中将以下根目录旧文件剪切到 `archive/legacy_root_files/`，不覆盖分类后的版本：\n\n'
               + '\n'.join('- `' + n + '` → `' + MAPPING[n] + '`（右侧为正式入口）' for n in RETAINED) + '\n')
    write('README.md', README + pending)
    write('docs/PROJECT_STRUCTURE.md', STRUCTURE + pending)
    for p in PAYLOAD.rglob('*.py'):
        compile(p.read_text(encoding='utf-8'), str(p), 'exec')
    # Test bodies, prompts and scoring must remain the same; imports and paths may change.
    for name in ('test_memory_store.py', 'test_verifier.py', 'test_risk_ledger.py', 'test_phase2.py', 'test_phase2_contract.py'):
        before_ast = ast.parse((ROOT / name).read_text(encoding='utf-8-sig'))
        after_ast = ast.parse((PAYLOAD / 'tests' / name).read_text(encoding='utf-8'))
        for t in (before_ast, after_ast):
            t.body = [node for node in t.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
        assert ast.dump(before_ast) == ast.dump(after_ast), name
    for name in ('phase2_scoring.py', 'phase2_stream.py'):
        before = ast.parse((ROOT / name).read_text(encoding='utf-8-sig'))
        after = ast.parse((PAYLOAD / 'experiments' / name).read_text(encoding='utf-8'))
        # These helpers do not need bootstrap: scoring and stream logic are byte-for-byte unchanged.
        assert ast.dump(before) == ast.dump(after), name
    plan['payload'] = manifest(PAYLOAD)
    save(WORK / 'plan.json', plan)
    print(json.dumps({'prepared': True, 'moves': len(MAPPING), 'core_kept_at_root': CORE, 'payload_files': len(plan['payload'])}, ensure_ascii=False))

def rewrite_doc(name, text):
    docnames = {n for n, p in MAPPING.items() if p.startswith('docs/')}
    def fix_link(match):
        label, target = match.group(1), match.group(2)
        if target.startswith(('http:', 'https:', '#', '../', '/', 'C:', 'D:')):
            return match.group(0)
        if target == 'README.md' or target.startswith(('runs/', 'archive/')):
            target = '../' + target
        elif target.startswith('phase2/'):
            target = '../data/' + target
        return f'[{label}]({target})'
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', fix_link, text)
    for old, new in MAPPING.items():
        if old.endswith('.py') and not new.startswith(('archive/', 'tests/')):
            text = re.sub(r'(?<=[ \t])' + re.escape(old) + r'(?=[ \t\r\n]|$)', new, text)
    text = text.replace('-m unittest discover -p', '-m unittest discover -s tests -t . -p')
    text = text.replace('-m unittest -v', '-m unittest discover -s tests -t . -v')
    text = text.replace('./start_7b.ps1', './scripts/start_7b.ps1').replace('./stop_7b.ps1', './scripts/stop_7b.ps1')
    text = text.replace('powershell.exe -NoProfile -ExecutionPolicy Bypass -File ', '& ')
    text = text.replace('phase2/preflight/', 'archive/phase2_preflight/')
    if name in ('STATUS.md', 'DEVELOPMENT_PLAN.md'):
        text = '> 目录更新：核心五个文件保留在根目录；实验、测试、工具及文档已分类。操作命令均从项目根目录执行，详见 [项目结构](PROJECT_STRUCTURE.md)。\n\n' + text
    return text

README = '''# MemRevoke：记忆来源追踪、撤回与重建

工作目录：`D:/coding/MemRevoke/provenance_trial`。四个系统核心文件及 CLI 保留在根目录，可以直接调用。

| 位置 | 用途 |
|---|---|
| `memory_store.py` | 记忆库、来源、依赖、撤回、隔离与重建 |
| `llm_bridge.py` | 模型调用、生成及输入输出记录 |
| `verifier.py` | 独立结构撤回验证 |
| `risk_ledger.py` | 规则风险记录、临时限制及解除 |
| `cli.py` | 管理命令入口 |
| `experiments/`、`data/` | 实验执行、评分与案例材料 |
| `tests/` | 自动化功能测试及逐项结果生成器 |
| `examples/` | 基础、7B 和风险流程演示 |
| `scripts/` | 模型配置、服务启停及基线收集工具 |
| `docs/` | 开发计划、功能说明、状态及运行索引 |
| `runs/` | 原始实验记录、数据库、报告及冻结代码快照 |
| `archive/` | 旧文件、一次性维护脚本与历史备份 |
| `service/` | 模型服务状态及日志 |

## 常用操作

以下命令从项目根目录执行；功能测试与基础演示不需要启动模型。

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& 'D:/Anaconda/python.exe' -B -X utf8 cli.py --help
& 'D:/Anaconda/python.exe' -B -X utf8 -m unittest discover -s tests -t . -v
& 'D:/Anaconda/python.exe' -B -X utf8 examples/demo.py
```

保存逐项测试结果（输出路径请使用新的目录）：

```powershell
& 'D:/Anaconda/python.exe' -B -X utf8 tests/_run_tests.py runs/my_checks/tests.json
```

模型与 llama.cpp 保留在上一级的 `models/` 和 `runtime/`，启停脚本已调整路径。

```powershell
& ./scripts/start_7b.ps1 -Port 8766
& 'D:/Anaconda/python.exe' -B -X utf8 experiments/run_phase2.py --out runs/new_phase2 --endpoint http://127.0.0.1:8766/v1/chat/completions
& ./scripts/stop_7b.ps1
```

实验输出目录必须尚不存在。终端聊天入口仍未实现。

## 资料入口

- [完整结构和各文件用途](docs/PROJECT_STRUCTURE.md)
- [开发计划](docs/DEVELOPMENT_PLAN.md)、[当前状态](docs/STATUS.md)
- [记忆工作流程](docs/MEMORY_WORKFLOW.md)、[撤回验证器](docs/VERIFIER.md)、[风险模块](docs/RISK.md)
- [模型配置](docs/SETUP_7B.md)、[运行索引](docs/RUNS_INDEX.md)
- [本次分类整理及检查](runs/layout_classified_20261030/report.md)
- [第二阶段修复对照](runs/phase2_repair_review_20261027/report.md)
- [16 个新合成案例初步对照](runs/frozen_validation_20261027/run_01/report.md)

目前是研究原型：结构和格式检查不证明语义正确，规则分数未经风险概率校准。历史运行的文件和冻结快照保留原样，旧路径描述的是当时状态。
'''

STRUCTURE = '''# 项目结构与文件用途

核心文件保留在根目录，其余按用途分类。以下路径均相对项目根目录。

| 路径 | 作用 |
|---|---|
| memory_store.py | SQLite、来源、依赖、读取、提交、撤回、隔离、重建和版本 |
| llm_bridge.py | 本地模型请求、响应、摘要和任务输出提交 |
| verifier.py | 只读数据库或快照上的独立结构验证 |
| risk_ledger.py | 轮次、规则风险、临时限制及解除 |
| cli.py | 管理命令入口，非持续对话界面 |
| experiments/run_phase2.py | 12 个开发案例的真实模型联合验证 |
| experiments/phase2_scoring.py | 第二阶段输出评分，规则未因整理修改 |
| experiments/phase2_stream.py | 生成过程中介入撤回或限制的流式客户端 |
| experiments/run_repair_guards.py | 额外 8 个开发回归案例，材料嵌入脚本 |
| data/phase2/cases.json | 第二阶段 12 个案例 |
| tests/test_memory_store.py | 记忆管理规则测试 |
| tests/test_verifier.py | 独立验证及模型调用绑定测试 |
| tests/test_risk_ledger.py | 风险记录和限制状态测试 |
| tests/test_phase2.py | 问答记录与评分功能测试 |
| tests/test_phase2_contract.py | 结构化输出协议测试 |
| tests/_run_tests.py | 执行功能测试并保存逐项 JSON 结果 |
| examples/demo.py | 确定性记忆撤回演示 |
| examples/demo_7b.py | 真实模型摘要与重建演示 |
| examples/demo_risk.py | 风险限制与解除演示 |
| scripts/collect_baseline.py | 递归冻结分类后的源码，运行测试和固定演示，核对历史证据 |
| scripts/setup_7b.py | 下载并校验模型和运行库；日常无需重跑 |
| scripts/start_7b.ps1、stop_7b.ps1 | 模型服务启停，日志仍写入 service/ |
| docs/ | 计划、状态、各功能说明、实验协议及运行索引 |
| runs/ | 实验输出、每次运行的 SQLite、响应、报告和冻结快照 |
| archive/maintenance_scripts/ | 一次性的旧补丁及归档脚本，仅供查阅 |
| archive/phase2_preflight/ | 原第二阶段历史预检查记录，不作为新运行的实时检查 |
| service/ | 模型服务启动信息和日志 |

`experiments/`、`tests/`、`examples/`、`scripts/` 的 __init__.py 用于 Python 模块发现。运行脚本会定位根目录，四个核心模块无需重复拷贝。测试断言、模型提示词、评分和核心代码不因这次分类改变。

缓存 __pycache__/ 和 .test_tmp/ 由 Python 或测试生成，不属于人工维护的系统模块。运行记录中的源码副本是不可改写的历史证据，当前开发只修改根目录核心及上述分类目录。

资料：[项目入口](../README.md)、[开发计划](DEVELOPMENT_PLAN.md)、[运行索引](RUNS_INDEX.md)。
'''

def apply():
    plan = load(WORK / 'plan.json')
    resume = OUT.exists() or BACKUP.exists()
    if resume:
        assert load(OUT / 'move_failure.json')['moves_rolled_back']
    for n, h in plan['root_files'].items():
        assert sha(ROOT / n) == h, n
    assert manifest(ROOT / 'phase2') == plan['phase2']
    assert manifest(PAYLOAD) == plan['payload']
    checked(OUT).mkdir(exist_ok=resume)
    checked(BACKUP).mkdir(exist_ok=resume)
    zpath = BACKUP / 'before_classification.zip'
    originals = {n: h for n, h in plan['root_files'].items()}
    originals.update({'phase2/' + n: h for n, h in plan['phase2'].items()})
    if not resume:
        with zipfile.ZipFile(zpath, 'x', compression=zipfile.ZIP_DEFLATED) as z:
            for n in originals:
                z.write(ROOT / n, n)
    with zipfile.ZipFile(zpath) as z:
        assert z.testzip() is None and set(z.namelist()) == set(originals)
        assert all(hashlib.sha256(z.read(n)).hexdigest() == h for n, h in originals.items())
    shutil.copy2(WORK / 'plan.json', BACKUP / 'plan.json')
    shutil.copy2(Path(__file__), BACKUP / Path(__file__).name)
    save(OUT / 'backup.json', {'zip': str(zpath), 'sha256': sha(zpath), 'verified': True})
    moves = []
    try:
        for old, new in MAPPING.items():
            src, dst = checked(ROOT / old), checked(ROOT / new)
            assert not dst.exists(), dst
            dst.parent.mkdir(parents=True, exist_ok=True)
            if old in RETAINED:
                shutil.copy2(src, dst)
                continue
            src.rename(dst)
            moves.append((old, new))
        # Validate both absolute directory paths before each recursive directory move.
        src, dst = checked(ROOT / 'phase2'), checked(ROOT / 'data/phase2')
        assert not dst.exists()
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        moves.append(('phase2', 'data/phase2'))
        src, dst = checked(ROOT / 'data/phase2/preflight'), checked(ROOT / 'archive/phase2_preflight')
        assert not dst.exists()
        src.rename(dst)
        moves.append(('data/phase2/preflight', 'archive/phase2_preflight'))
    except Exception as exc:
        for old, new in reversed(moves):
            checked(ROOT / new).rename(checked(ROOT / old))
        save(OUT / 'move_failure.json', {'error': repr(exc), 'moves_rolled_back': True})
        raise
    save(OUT / 'moves.json', moves)
    checked(ROOT / 'archive/legacy_root_files').mkdir(exist_ok=True)
    save(OUT / 'root_leftovers.json', {'reason': 'Windows denied moving these original files owned by the previous sandbox account',
                                     'files': {name: MAPPING[name] for name in RETAINED},
                                     'manual_archive_destination': str(ROOT / 'archive/legacy_root_files')})
    for rel in plan['payload']:
        destination = checked(ROOT / rel)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PAYLOAD / rel, destination)
        assert sha(destination) == plan['payload'][rel]
    for n, h in plan['core'].items():
        assert sha(ROOT / n) == h
    (OUT / 'report.md').write_text('# 2026-10-30 目录分类整理\n\n文件已分类，等待功能与入口验证。核心五个文件保留原字节；未重新执行模型实验。\n', encoding='utf-8')
    print(json.dumps({'applied': True, 'core_unchanged': True, 'moved_files': len(MAPPING), 'directory_moves': 2}))

def execute(label, argv, cwd, timeout=180):
    result = subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    (OUT / (label + '.log')).write_text(result.stdout + result.stderr, encoding='utf-8')
    return result

def verify():
    plan = load(WORK / 'plan.json')
    checks = {}
    checks['core_byte_identical'] = all(sha(ROOT / n) == h for n, h in plan['core'].items())
    checks['movable_flat_files_moved'] = all(not (ROOT / n).exists() and (ROOT / d).is_file() for n, d in MAPPING.items() if n not in RETAINED)
    checks['protected_originals_preserved'] = all(sha(ROOT / n) == plan['root_files'][n] and (ROOT / MAPPING[n]).is_file() for n in RETAINED)
    checks['case_data_unchanged'] = sha(ROOT / 'data/phase2/cases.json') == plan['phase2']['cases.json']
    checks['historical_preflight_preserved'] = all(sha(ROOT / 'archive/phase2_preflight' / n.removeprefix('preflight/')) == h for n, h in plan['phase2'].items() if n.startswith('preflight/'))
    checks['historical_runs_unchanged'] = all(sha(ROOT / 'runs' / n) == h for n, h in plan['runs'].items())
    checks['existing_archive_unchanged'] = all(sha(ROOT / 'archive' / n) == h for n, h in plan['archive'].items())
    for folder in (ROOT, ROOT/'experiments', ROOT/'examples', ROOT/'scripts', ROOT/'tests'):
        for p in folder.glob('*.py'):
            compile(p.read_text(encoding='utf-8-sig'), str(p), 'exec')
    checks['python_syntax'] = True
    proc = execute('tests', [sys.executable, '-B', '-X', 'utf8', ROOT/'tests/_run_tests.py', OUT/'tests.json'], WORK.parent)
    tests = load(OUT/'tests.json')
    checks['functional_57_of_57'] = proc.returncode == 0 and tests['tests_run'] == 57 and tests['passed'] == 57 and tests['successful']
    smoke = {}
    for rel in ('cli.py','verifier.py','experiments/run_phase2.py','experiments/run_repair_guards.py','examples/demo.py','examples/demo_7b.py','examples/demo_risk.py','scripts/setup_7b.py','scripts/collect_baseline.py'):
        result = execute('help_' + Path(rel).stem, [sys.executable, '-B', '-X', 'utf8', ROOT/rel, '--help'], WORK.parent, timeout=30)
        smoke[rel] = result.returncode == 0
    checks['direct_script_help_from_other_cwd'] = all(smoke.values())
    missing = []
    for p in [ROOT/'README.md', *sorted((ROOT/'docs').glob('*.md'))]:
        text = p.read_text(encoding='utf-8')
        for link in re.findall(r'\]\(([^)]+)\)', text):
            if not link.startswith(('http:', 'https:', '#', 'C:', 'D:')) and not (p.parent/link.split('#')[0]).exists():
                missing.append({'document': p.relative_to(ROOT).as_posix(), 'link': link})
    checks['documentation_links'] = not missing
    # Import only the setup script without invoking main; no downloads.
    setup = execute('setup_path', [sys.executable, '-B', '-X', 'utf8', '-c',
        "import runpy; from pathlib import Path; p=runpy.run_path('scripts/setup_7b.py'); assert p['ROOT']==Path('.').resolve().parent; assert (p['ROOT']/'runtime/manifest.json').is_file(); assert (p['ROOT']/'models/Qwen2.5-7B-Instruct-GGUF/manifest.json').is_file(); print(p['ROOT'])"], ROOT)
    checks['model_runtime_paths'] = setup.returncode == 0
    report = {'passed': all(checks.values()), 'checks': checks, 'tests_passed': tests['passed'], 'tests_run': tests['tests_run'],
              'entry_points': smoke, 'missing_links': missing, 'new_model_calls': 0,
              'root_cleanup_complete': False, 'permission_blocked_root_files': RETAINED,
              'core_files_kept_at_root': CORE, 'evidence': str(OUT)}
    save(OUT/'validation.json', report)
    print(json.dumps(report, ensure_ascii=False))
    assert report['passed']

if __name__ == '__main__':
    {'prepare': prepare, 'apply': apply, 'verify': verify}[sys.argv[1]]()
