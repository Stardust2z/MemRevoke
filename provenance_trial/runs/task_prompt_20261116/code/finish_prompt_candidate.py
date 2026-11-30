from pathlib import Path
import json,hashlib,shutil,difflib,subprocess,sys
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial');RUN=ROOT/'runs/task_prompt_20261116'
scores=json.loads((RUN/'scores.json').read_text(encoding='utf8'))
assert scores['summary']['promote'] is False
path=ROOT/'llm_bridge.py'
text=path.read_text(encoding='utf8').replace('choices=None, prompt_version="rule_application_v2", **kwargs):',
    'choices=None, prompt_version="legacy_v1", **kwargs):')
path.write_text(text,encoding='utf8')
test=ROOT/'tests/test_task_prompt.py'
s=test.read_text(encoding='utf8').replace("new=TaskClient('Neutral scenario',fields,**kw).request([])",
    "self.assertEqual(TaskClient('Neutral scenario',fields,**kw).request([]),old)\n        new=TaskClient('Neutral scenario',fields,prompt_version='rule_application_v2',**kw).request([])")
test.write_text(s,encoding='utf8')
with (RUN/'final_tests.log').open('w',encoding='utf8') as f:
    result=subprocess.run([sys.executable,'-X','utf8','tests/_run_tests.py',str(RUN/'final_tests.json')],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
assert result.returncode==0,'Final regression failed'
report='''# 任务提示词候选改造与验证 — 2026-11-16

已增加可选的规则应用提示 rule_application_v2；验证没有达到替换标准，当前默认保持 legacy_v1。
没有修改记忆撤回、重建算法或输出 schema。历史任务重放继续恢复原记录中的提示，不隐式切换版本。

## 修改

llm_bridge.py 将旧提示保留为 TASK_SYSTEM_V1，并增加 TASK_SYSTEM_V2。
候选明确要求先提取来源事实，再应用规则推导决定；区分情境数字和政策数字；保留缺失、冲突、适用范围和边界要求。
TaskClient 支持 prompt_version='legacy_v1'（当前默认）或 'rule_application_v2'（仅显式启用）。未知版本拒绝。
提示版本不携带标准答案；只更改系统消息，用户任务、材料、选项、输出协议和解码参数保持一致。

## 验证设计

2 个历史失败案例 + 10 个新编开发检查案例，各运行新旧提示，共 24 次真实 Qwen2.5-7B-Instruct Q4_K_M 调用。
temperature=0、seed=17、max_tokens=640；模型服务启动参数在 service/launch.json。
新编案例覆盖包含/不包含边界、例外、缺少政策、缺少情境、冲突、无关字段缺失和范围限制。
请求及标准答案调用前冻结；标准答案只在 score 阶段读取。见 protocol.json、requests.json、gold.json。
预设替换条件：新案例完整任务不出现已通过项退步；需要未知的决定不退步；至少改善一个旧失败。
本轮未根据结果继续改写候选提示或调分。

## 结果

| 集合 | 旧版 | 候选 |
|---|---:|---:|
| 两个旧失败完整正确 | 0/2 | 1/2 |
| 十个新案例完整正确 | 8/10 | 6/10 |

候选修好证件例，发货例仍返回 null。
新问题：N06 缺少保留政策时，把题目中“10 天”填成期限并作出决定；N10 只有本地政策时对远程任务作出决定。
N08 冲突案例旧版决定为 null（但事实字段本身已错误），候选进一步作出决定；N07 缺少包裹重量时两版均错误决定。
因此需要未知的决定有 3 项退步，不能仅凭证件例改善就替换默认版本。
所有原始响应与失败原样保留。详见 scores.json、responses.jsonl。历史 2/4 自动重答结果不受影响。

## 当前交付与限制

候选已实现但未晋升默认；旧默认行为继续使用，候选可用于后续研究。
161/161 项完整功能回归通过（最终代码见 final_tests.json、final_tests.log）。新增检查确保只改变系统消息且历史重放不受默认版本变化影响。
这是手工开发检查，单模型、单配置，不是独立基准的普遍收益证明。
下一步若继续改进，必须同时处理推导决定与缺失时弃答；当前不能宣称两项模型失败已解决。

## 显式使用候选

```python
client = TaskClient(question, fields, choices=choices,
                    prompt_version='rule_application_v2',
                    endpoint=endpoint, model=model)
```

`before/llm_bridge.py` 为改动前版本，`candidate_llm_bridge.py` 为真实模型实验时的候选版本；
`code/llm_bridge.py` 为最终保留旧默认、支持显式候选的版本。三者用途不同，不是多个主项目。
'''
(RUN/'report.md').write_text(report,encoding='utf8')
for rel in ('README.md','docs/STATUS.md','docs/DEVELOPMENT_PLAN.md','docs/RUNS_INDEX.md'):
    p=ROOT/rel;backup=RUN/'before'/rel;backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,backup)
    link=('runs/' if rel=='README.md' else '../runs/')+RUN.name+'/report.md'
    banner=('2026-11-16：已实现可选任务提示 rule_application_v2；24 次真实调用中旧失败改善 1 项，'
        '但新案例完整正确从 8/10 降为 6/10，未知决定有退步，未达到替换标准。默认仍为 legacy_v1，'
        '历史任务重放保留原提示。最终 161/161 功能回归通过。详见[验证报告]('+link+')。\n\n')
    p.write_text(banner+p.read_text(encoding='utf8'),encoding='utf8')
code=RUN/'code';code.mkdir(exist_ok=True)
for rel in ('llm_bridge.py','tests/test_task_prompt.py'):
    dest=code/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,dest)
changes=''.join(difflib.unified_diff((RUN/'before/llm_bridge.py').read_text(encoding='utf8').splitlines(True),
    path.read_text(encoding='utf8').splitlines(True),fromfile='before/llm_bridge.py',tofile='after/llm_bridge.py'))
(RUN/'changes.patch').write_text(changes,encoding='utf8')
manifest={'default':'legacy_v1','candidate':'rule_application_v2','promoted':False,'final_core_sha256':
    {n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('llm_bridge.py','memory_store.py','risk_ledger.py','verifier.py','cli.py')}}
(RUN/'final_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
shutil.copy2(__file__,code/'finish_prompt_candidate.py')
print('Final 161-test regression passed. Candidate retained, legacy default preserved.')
