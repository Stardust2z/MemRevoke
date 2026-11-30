import difflib,hashlib,json,shutil,zipfile
from pathlib import Path
project=Path(__file__).resolve().parent
stage=project.parent
bundle=stage/"phase2_bundle_20261027"
bundle.mkdir(exist_ok=False)
code=bundle/"project"
code.mkdir()
# Experimental copy includes unchanged supporting modules and the minimal task extension.
exclude={"_stage2_patch.py","_run_tests.py","_probe_model.py","pack_phase2.py"}
for path in project.iterdir():
    if path.is_file() and path.suffix in (".py",".md") and path.name not in exclude:
        shutil.copy2(path,code/path.name)
shutil.copytree(project/"phase2",code/"phase2")
shutil.copytree(project/"runs",code/"runs")
# Refresh final service diagnostics after our owned process stopped.
shutil.copytree(stage/"model_service",code/"runs/phase2_20261027_run02/model_service",dirs_exist_ok=True)
origin=Path("D:/coding/MemRevoke/provenance_trial")
diff=[]
for name in ("llm_bridge.py","memory_store.py","verifier.py"):
    before=(origin/name).read_text(encoding="utf-8-sig").splitlines(keepends=True)
    after=(project/name).read_text(encoding="utf-8").splitlines(keepends=True)
    diff.extend(difflib.unified_diff(before,after,fromfile="original/"+name,tofile="experimental/"+name))
(bundle/"code_changes.patch").write_text("".join(diff),encoding="utf-8")
plan_path=code/"DEVELOPMENT_PLAN.md"
plan=plan_path.read_text(encoding="utf-8")
tasks=[
"单来源错误、混合摘要。","否定、条件、例外与来源冲突。","多来源支持同一正常事实。",
"多层衍生及连续撤回。","真实模型生成期间撤回或限制。","误报解除、多个临时限制叠加。"]
for task in tasks:
    plan=plan.replace("- [ ] "+task,"- [x] "+task,1)
plan=plan.replace("- [ ] 重启后继续读写；完整聊天会话恢复后置。",
                  "- [x] 数据库跨进程读取后重开并继续；完整聊天与整机重启未验证。",1)
marker="## 7. 阶段三：对照实验、长期验证与论文证据"
progress="""### 第二阶段执行记录（2026-10-27）

12 个开发案例运行完成，机制检查 12/12，回归检查 51/51。
处理后完整任务成功 5/12，干净参考 8/12；7 个处理后结果未知或格式失败，不算安全成功。
3 个干净参考成功且修复前明确违规的案例中，2 个完整恢复。不能据此声称普遍有效。
实验在隔离副本执行，主线核心未覆盖；本包保留扩展代码、案例、原始记录和失败分析。
见 [第二阶段报告](runs/phase2_20261027_run02/report.md)。

"""
assert marker in plan
plan=plan.replace(marker,progress+marker,1)
plan_path.write_text(plan,encoding="utf-8")
status_path=code/"STATUS.md"
s=status_path.read_text(encoding="utf-8")
heading="# 来源追踪与撤回原型状态\n"
assert s.startswith(heading)
s=heading+"""
## 2026-10-27 第二阶段实验已完成（实验副本）

- 12 个固定开发案例；有效运行 86 次真实模型调用，84 次提交、2 次按预期拒绝。
- 51 项回归测试通过，12/12 机制检查通过；正式撤回案例结构验证 10/10，另两个正常控制案例正确返回不适用。
- 处理后完整任务成功 5/12；干净参考成功 8/12；7 个处理后结果未知或格式失败，不作为安全成功。
- 真正行为受挑战且干净参考成功的 3 个案例中有 2 个完整恢复，样本过小，未作泛化结论。
- 原 8765 服务 CUDA 失败的运行单独保留；有效运行使用独立 8766 服务，已关闭本轮临时实例。
- 实验代码在隔离工作区执行，原 D 盘主线没有被覆盖；本包包含实际执行代码与完整数据。
- [详细报告](runs/phase2_20261027_run02/report.md)，[验证协议](PHASE2_PROTOCOL.md)。

"""+s[len(heading):]
status_path.write_text(s,encoding="utf-8")
entry="""# 第二阶段：代码与证据包

## 先看结论

第二阶段实验已执行完成，结果支持受控记忆管理机制可运行，但尚不支持稳定的语义和任务恢复。

| 内容 | 结果 |
|---|---|
| 固定开发案例 | 12 |
| 机制检查 | 12/12 |
| 回归测试 | 51/51 |
| 有效模型调用 | 86：84 次提交、2 次按预期拒绝 |
| 处理后完整任务成功 | 5/12 |
| 干净参考成功 | 8/12 |
| 处理后未知或格式失败 | 7 个，不能当成安全成功 |
| 干净参考成功且处理前明确违规 | 3 个，其中 2 个完整恢复 |

[详细实验报告](project/runs/phase2_20261027_run02/report.md)

[逐案例原始结果](project/runs/phase2_20261027_run02/results.json)

[51 项回归日志](project/runs/phase2_20261027_run02/preflight/test.log)

[定性失败分析](project/runs/phase2_20261027_run02/qualitative_review.json)

[固定协议](project/PHASE2_PROTOCOL.md)

[实验副本开发计划](project/DEVELOPMENT_PLAN.md)

## 目录

- project/：隔离实验代码及固定案例。
- project/runs/phase2_20261027_run01/：原服务 CUDA/连接失败，不能作为效果样本。
- project/runs/phase2_20261027_run02/：有效模型运行，保留所有成功、失败、未知和流式证据。
- code_changes.patch：相对于 D 盘原主线的三份核心文件改动；只增加任务及绑定检查，未修改撤回或风险算法。
- bundle_manifest.json：包内文件哈希。

## 版本与合入状态

D 盘授权未实际生效，因此实验先在授权 C 盘隔离副本执行。此包可归档回 D 盘项目，但不自动覆盖原主线。
实际执行路径记录在实验 manifest.json，不能把实验扩展冒充原主线已经存在的能力。

原服务能返回模型信息但推理出现 CUDA 错误；本轮启动独立 8766 服务得到有效输出，临时实例已关闭。
复跑需要自行启动本地服务，向 run_phase2.py 明确传入 --endpoint，并使用新输出目录，不能覆盖本包中的证据。

## 限制

单模型、单种子、12 个手工开发案例；固定记忆 ID；结构化模拟决策，没有实际外部工具。
原始评分未按输出调参。C06 的事后格式诊断仅帮助定位，不替换主结果。
没有方法对照、阈值校准、来源自动纠正、完整会话维护或长期因果分析。
下一步先稳定任务协议及问题定义，再冻结独立测试案例，进行第三阶段对照。
"""
(bundle/"README.md").write_text(entry,encoding="utf-8")
files={}
for p in sorted(bundle.rglob("*")):
    if p.is_file():
        files[p.relative_to(bundle).as_posix()]={"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
save={"kind":"phase2_portable_development_evidence_bundle","files":files,"file_count":len(files),
      "primary_model_run":"project/runs/phase2_20261027_run02","mainline_overwritten":False}
(bundle/"bundle_manifest.json").write_text(json.dumps(save,ensure_ascii=False,indent=2),encoding="utf-8")
zip_path=stage/"MemRevoke_phase2_20261027.zip"
with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED) as z:
    for p in sorted(bundle.rglob("*")):
        if p.is_file():
            z.write(p,Path(bundle.name)/p.relative_to(bundle))
print(json.dumps({"bundle":str(bundle),"zip":str(zip_path),"files":len(files),"zip_bytes":zip_path.stat().st_size}))
