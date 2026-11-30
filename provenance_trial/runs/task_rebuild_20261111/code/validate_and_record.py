"""Record local task replay regression evidence; never uses a real model."""
import difflib
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(r'D:\coding\MemRevoke\provenance_trial')
RUN = ROOT / 'runs/task_rebuild_20261111'
sys.path.insert(0, str(ROOT))

def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

# Update the existing switch; no new command or automatic service launch.
cli = ROOT / 'cli.py'
cli.write_text(cli.read_text(encoding='utf-8').replace(
    'Enable recorded model builders for model summaries',
    'Enable recorded model builders for summaries and historical task answers'), encoding='utf-8')

with (RUN / 'tests.log').open('w', encoding='utf-8') as log:
    result = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'tests/_run_tests.py'),
                             str(RUN / 'tests.json')], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
report = json.loads((RUN / 'tests.json').read_text(encoding='utf-8'))
print(json.dumps({k: report[k] for k in ('tests_run', 'passed', 'failures', 'errors', 'successful')}), flush=True)
if result.returncode:
    print((RUN / 'tests.log').read_text(encoding='utf-8')[-12000:])
    raise SystemExit(result.returncode)

from memory_store import MemoryStore
from llm_bridge import answer_task, builders_for
from tests.test_task_rebuild import Transport, InitialTask
from verifier import verify_database, verify_snapshot

demo = RUN / 'demo'
demo.mkdir(exist_ok=False)
store = MemoryStore(demo / 'memory.sqlite')
transport = Transport()
source = store.add_source('game/rule2', {'facts': {'max_players': '9'}})
other = store.add_source('game/rule3', {'facts': {'rounds': '3'}})
merged = store.derive_merge([source['memory_id'], other['memory_id']])
answer = answer_task(store, InitialTask(transport), [merged])
old = store.get(answer)
save(demo / 'before.json', store.export())
correction = store.correct_source(source['memory_id'], {'facts': {'max_players': '4'}},
    reason='User supplied corrected whole source unit', builders=builders_for(store, transport))
new = store.get(correction['rebuild']['replacements'][answer])
save(demo / 'result.json', {'model_mode': 'controlled_fixture_not_real_inference',
    'old_answer': old, 'new_answer': new, 'correction': correction})
save(demo / 'after.json', store.export())
store.close()
before_hash = hashlib.sha256((demo / 'memory.sqlite').read_bytes()).hexdigest()
verification, snapshot = verify_database(demo / 'memory.sqlite')
offline = verify_snapshot(snapshot)
save(demo / 'verification.json', verification)
save(demo / 'verification_snapshot.json', snapshot)
checks = {
    'correction_complete': correction['status'] == 'complete',
    'answer_changed_from_allow_to_deny': json.loads(old['content']['text'])['decision']['action'] == 'A'
        and json.loads(new['content']['text'])['decision']['action'] == 'B',
    'new_answer_replaces_old': new['replaces'] == answer,
    'structural_verifier_passed': verification['status'] == 'passed',
    'verification_did_not_modify_db': before_hash == hashlib.sha256((demo / 'memory.sqlite').read_bytes()).hexdigest(),
    'offline_verification_agrees': {k:v for k,v in verification.items() if k != 'verified_at'} ==
        {k:v for k,v in offline.items() if k != 'verified_at'},
    'semantic_verification_not_claimed': verification['semantic_repair_verified'] is False,
}
save(RUN / 'completion_checks.json', checks)
if not all(checks.values()):
    raise RuntimeError(checks)

count = report['passed']
banner = (f'2026-11-11：已补上旧任务答案自动重建器。启用 `--llm` 或传入 `builders_for` 后，'
    '恢复已记录的问题、字段、选项、提示词和生成参数，使用当前有效材料重新回答并建立新旧版本关系。'
    f'新增 16 项针对性测试，完整 {count}/{report["tests_run"]} 项回归通过；'
    '本轮使用受控模型响应验证机制，未新增真实 7B 效果实验。历史记录缺失、损坏、服务失败或输出不合格时仍保持隔离。'
    '旧模型回答错误、摘要回退和候选池限制不属于本轮已解决项。')
for rel in ('README.md', 'docs/STATUS.md', 'docs/DEVELOPMENT_PLAN.md', 'docs/SOURCE_CORRECTION.md', 'docs/RUNS_INDEX.md'):
    path = ROOT / rel
    backup = RUN / 'before' / rel
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
    body = path.read_text(encoding='utf-8')
    link = ('runs/' if rel == 'README.md' else '../runs/') + RUN.name + '/report.md'
    if rel == 'docs/DEVELOPMENT_PLAN.md':
        body = body.replace('- [ ] 历史任务回答重放：当前没有默认 `llm_task_v1` 重建器，保持隔离并报告 partial。',
            '- [x] 历史任务回答重放：已提供 `llm_task_v1` 重建器，恢复已记录的任务要求；受控功能测试通过，真实模型重放效果待验证。')
    if rel == 'docs/SOURCE_CORRECTION.md':
        body = body.replace('模型摘要需要 Python 传入', '模型摘要和历史任务答案重建需要 Python 传入')
        body += '''
## 2026-11-11：自动重新生成历史任务答案

现有 `correct-source --llm` 和 `rebuild --llm` 已包含任务重建，无需新命令。
Python 调用仍为 `store.correct_source(..., builders=builders_for(store, client))`。
不启用模型重建时，受影响的旧答案继续隔离，纠正结果报告 partial。

重建器从旧答案绑定的已提交调用中恢复原问题、字段、公开选项、系统提示词、输出 schema 和解码参数。
仅替换输入为重建框架批准的当前有效父节点；模型与服务地址使用本次调用者配置，保留原任务 max_tokens。
不把历史答案或旧来源作为提示材料，不重新执行工具或外部操作。
生成通过原任务格式检查和受控读写检查后，记录新调用、依赖边和 replaces；后续答案按依赖顺序重建。

缺失调用记录、哈希或绑定不一致、非支持的历史任务协议、服务错误、截断、输出格式错误、并发撤回或风险限制，
均不能发布替换答案；保留隔离并在 rebuild.skipped 中给出原因。修复服务后可再次调用 rebuild。
旧版历史库只要保留完整的标准 TaskClient 调用记录即可重放，无需重建数据库。
记录内的一致性检查不是防任意数据库管理员篡改的密码学证明。
重放成功仍不代表答案语义正确；格式合法但事实或推理错误的问题尚未解决。
'''
    path.write_text('<!-- TASK_REBUILD_CURRENT -->\n' + banner + f' 详见[修复报告]({link})。\n'
                    '<!-- /TASK_REBUILD_CURRENT -->\n\n' + body, encoding='utf-8')

(RUN / 'report.md').write_text(f'''# 旧任务答案自动重建修复 — 2026-11-11

来源纠正和延后重建现可自动重放历史 `llm_task_v1` 答案，前提是启用模型 builders 且原调用记录完整。
旧问题、输出字段、公开选项、系统提示词、输出 schema 与生成参数保留；只有模型配置和有效输入按当前运行更新。
重建继续通过已有受控读写，产生新调用、版本替换关系和依赖边。失败节点及依赖它的下游继续隔离。

## 验证

- 新增 16 项针对性测试；完整 {count}/{report['tests_run']} 项回归通过，0 失败、0 错误。见 [tests.json](tests.json)、[日志](tests.log)。
- 覆盖自动重答、原协议保留、多层任务、事实合并、连续纠正、重启恢复、CLI 接入、无模型时部分完成、服务失败重试、格式/截断拒绝、并发撤回、风险限制、缺失/篡改记录和无选项任务。
- [持久化示例](demo/result.json)：人数上限 9→4，同一个五人问题从允许→不允许，纠正接口自动生成新答案。
- [独立结构验证](demo/verification.json)通过；离线快照复核一致，数据库只读验证前后字节不变。见 [完成检查](completion_checks.json)。

## 使用

命令行在现有 `correct-source` 或 `rebuild` 命令中启用 `--llm`，并提供可用模型地址和名称。
Python 在 `correct_source` 或 `rebuild` 中传入 `builders=builders_for(store, client)`。
未开启模型重建、记录缺失或调用失败时仍报告 partial/跳过，不把旧答案重新标为有效。

## 范围与限制

本轮所有模型响应均为显式受控测试夹具，未调用真实 7B，没有模型效果或正确率提升结论。
测试夹具中的简单规则判断仅用于核验材料更新和执行流程，不加入生产答案生成逻辑。
既有实验数据未修改。本轮解决自动重答缺口，不解决模型语义错误、无依据编造、摘要质量或候选池容量限制。
结构验证仍不证明自然语言答案正确。自动重放仅生成答案，不执行旧任务涉及的外部操作。
历史任务需满足标准 TaskClient 双消息协议；无法恢复的自定义协议保持隔离并说明原因。

## 文件

- `llm_bridge.py`：任务合同恢复、记录一致性核验、重建器注册；答案接口允许记录替换关系。
- `cli.py`：更新既有 --llm 帮助说明。
- `tests/test_task_rebuild.py`：新增针对性回归。
- `before/`、`code/`、`changes.patch` 和 `manifest.json`：变更前副本、验证时源码及哈希。
''', encoding='utf-8')

files = ['llm_bridge.py', 'cli.py', 'memory_store.py', 'verifier.py', 'risk_ledger.py',
         'tests/test_task_rebuild.py', 'tests/_run_tests.py']
manifest = {}
diff = []
for rel in files:
    path = ROOT / rel
    dest = RUN / 'code' / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    manifest[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    old = RUN / 'before' / rel
    if old.exists() or rel == 'tests/test_task_rebuild.py':
        diff.extend(difflib.unified_diff(old.read_text(encoding='utf-8').splitlines(True) if old.exists() else [],
             path.read_text(encoding='utf-8').splitlines(True), fromfile='before/'+rel, tofile='after/'+rel))
save(RUN / 'manifest.json', {'date': '2026-11-11', 'model_mode': 'controlled_fixture', 'sha256': manifest})
(RUN / 'changes.patch').write_text(''.join(diff), encoding='utf-8')
shutil.copy2(__file__, RUN / 'code/validate_and_record.py')
print(json.dumps({'checks': checks, 'report': str(RUN / 'report.md')}), flush=True)
