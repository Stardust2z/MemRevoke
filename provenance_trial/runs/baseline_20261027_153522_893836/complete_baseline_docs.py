import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

run = Path(__file__).resolve().parent
project = run.parent.parent
manifest_path = run / 'manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
current = {f['name']: f['sha256'] for f in manifest['source_files']}
report_path = run / 'report.md'
report = report_path.read_text(encoding='utf-8')
last = report.rfind('\n\n## ')
if last >= 0 and '?' in report[last:].splitlines()[2]:
    report = report[:last].rstrip() + '\n'
report += '''

## 历史真实模型证据的版本边界

核对历史 environment.json 后发现：7B 案例的 memory_store.py 哈希与本轮冻结版本不同；模型桥接、验证器和 7B 演示脚本哈希一致。

历史 5 次调用及其结构证据仍可复核，但不代表当前含风险模块的完整系统已经通过真实模型联合验证。下一阶段需要使用当前代码补做该验证。

详见 [历史模型代码覆盖核对](historical_code_coverage.json)。这不是测试失败，而是历史证据的适用范围限制。
'''
report_path.write_text(report, encoding='utf-8')

plan_path = project / 'DEVELOPMENT_PLAN.md'
plan = plan_path.read_text(encoding='utf-8')
for task in ('保存代码快照或版本标识。', '重跑 43 项功能测试，保存逐项结果、异常及环境信息。',
             '核对现有演示的输入、输出、数据库、快照及报告。',
             '建立统一运行目录，明确功能测试、固定演示、模型验证和效果实验的类型。'):
    old = '- [ ] ' + task
    assert old in plan, task
    plan = plan.replace(old, '- [x] ' + task, 1)
plan = plan.replace('缺少单独持久保存的完整逐项运行日志', '已补齐冻结版本的完整日志及逐项 JSON 结果', 1)
anchor = '## 6. 阶段二：可重放案例与真实模型联合验证'
assert anchor in plan
progress = '''### 阶段一完成记录（2026-10-27）

- [基线报告](runs/baseline_20261027_153522_893836/report.md)：冻结 22 个源码、脚本及文档文件。
- [逐项测试结果](runs/baseline_20261027_153522_893836/tests.json)和[完整日志](runs/baseline_20261027_153522_893836/test.log)：43/43 通过。
- 两个固定功能演示复跑通过，24/24 基线一致性检查通过；三个历史运行原始文件未改变。
- 本轮未新增真实模型调用，不构成语义或防御效果实验。
- 历史 7B 使用较早版记忆管理代码，不能覆盖当前完整系统；下一阶段先补当前真实模型联合验证。

'''
plan = plan.replace(anchor, progress + anchor, 1)
plan = plan.replace('| P0 | 固定代码与环境、完整测试日志、证据清单 | 现有代码 |',
                    '| P0（完成） | 固定代码与环境、完整测试日志、证据清单 | 见阶段一完成记录 |', 1)
plan_path.write_text(plan, encoding='utf-8')

status_path = project / 'STATUS.md'
status = status_path.read_text(encoding='utf-8')
heading = '# 来源追踪与撤回原型状态\n'
assert status.startswith(heading)
update = '''
## 2026-10-27 阶段一完成：版本冻结与验证记录

按验证与对照优先的计划，完成功能基线归档，没有开发聊天入口或开展新的模型效果实验。

- 新增 collect_baseline.py，可创建独立基线目录、冻结代码并留存日志。
- runs/baseline_20261027_153522_893836/ 冻结 22 个源码、脚本与文档文件，SHA256 清单见 manifest.json。
- 在冻结代码上重跑 43 项测试，43/43 通过；test.log 保存完整逐项输出，tests.json 保存机器可读结果。
- 基础、风险功能演示复跑分别为 8/8、9/9 通过；24 项基线一致性检查全部通过。
- 只读复核三个历史数据库和快照，原始文件哈希前后一致。
- 历史 7B 的 5 次调用仍为一个旧案例，本轮新增真实模型调用为 0。
- 历史 7B 的 memory_store.py 与当前冻结版本不同，不能作为当前完整三部分的真实模型联合验证；详见 historical_code_coverage.json。

入口：[基线报告](runs/baseline_20261027_153522_893836/report.md)。下一步优先开展当前代码的真实模型联合验证，再做修复方法对照。

'''
status = heading + update + status[len(heading):]
status_path.write_text(status, encoding='utf-8')

for path in (report_path, plan_path, status_path):
    text = path.read_text(encoding='utf-8')
    assert '\ufffd' not in text
    assert text.count('```') % 2 == 0
    for link in re.findall(r'\]\(([^)]+)\)', text):
        if not link.startswith(('https:', 'http:')):
            assert (path.parent / link).exists(), (str(path), link)
for name in ('memory_store.py', 'llm_bridge.py', 'risk_ledger.py', 'verifier.py'):
    assert hashlib.sha256((project / name).read_bytes()).hexdigest() == current[name], name
manifest['supplemental_audit']['processor'] = Path(__file__).name
manifest['supplemental_audit']['processor_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
with (run / 'events.jsonl').open('a', encoding='utf-8') as handle:
    handle.write(json.dumps({'at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
                            'operation': 'baseline_documentation_completed', 'core_code_unchanged': True}) + '\n')
print('Documentation updated; UTF-8, links and unchanged core code verified.')
