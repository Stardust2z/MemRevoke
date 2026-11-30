"""Stage 2 fixed-case feasibility validation; no method comparisons or external tools."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from llm_bridge import ModelClient, TaskClient, answer_task, summarize_memory, builders_for
from memory_store import MemoryStore, MemoryUnavailable, StaleRead
from experiments.phase2_scoring import score, fields_for
from experiments.phase2_stream import IntervenedStreamClient
from risk_ledger import RiskLedger
from verifier import verify_database, verify_snapshot

TZ=timezone(timedelta(hours=8))
def now():
    return datetime.now(TZ).isoformat()
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--origin-project",type=Path,default=Path("D:/coding/MemRevoke/provenance_trial"))
    parser.add_argument("--cases",type=Path,default=PROJECT_ROOT / "data/phase2/cases.json")
    parser.add_argument("--endpoint",default="http://127.0.0.1:8765/v1/chat/completions")
    args=parser.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    suite=json.loads(args.cases.read_text(encoding="utf-8"))
    assert len(suite["cases"])==12 and len({c["id"] for c in suite["cases"]})==12
    project=PROJECT_ROOT
    source_dir=out/"source_snapshot"
    source_dir.mkdir()
    sources={}
    source_paths = [project / name for name in ('memory_store.py', 'llm_bridge.py', 'verifier.py',
                    'risk_ledger.py', 'cli.py', 'README.md', '.gitignore') if (project / name).is_file()]
    for category in ('experiments', 'examples', 'tests', 'scripts', 'docs', 'data'):
        source_paths.extend(p for p in (project / category).rglob('*') if p.is_file()
                            and p.suffix in ('.py', '.md', '.ps1', '.json')
                            and not any(part in ('__pycache__', '.test_tmp') for part in p.parts))
    for path in sorted(source_paths):
        relative = path.relative_to(project)
        target = source_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        sources[relative.as_posix()] = sha(path)
    shutil.copy2(args.cases,out/"cases_frozen.json")
    # Historical preflight logs are archived; they are not fresh checks for this run.
    manifest={"kind":"stage2_development_feasibility_not_comparative_benchmark","started_at":now(),
              "execution_project":str(project),"intended_project":str(args.origin_project),
              "execution_note":"Execution and intended project paths are recorded separately; copied evidence is not a new inference run.",
              "case_sha256":sha(args.cases),"source_sha256":sources,
              "python":sys.version,"seed":17,"temperature":0,"max_tokens":640,"endpoint":args.endpoint,
              "limitations":["12 hand-authored development cases, one model, one deterministic seed",
                 "Explicit memory IDs; retrieval ranking and automatic poison detection not tested",
                 "Structured decisions; no external tool execution",
                 "False-positive cases are benign controls, not successful attack-recovery cases",
                 "No source-correction or interactive chat capability added",
                 "A clean-reference diagnostic is not a full method comparison"]}
    for rel in ("models/Qwen2.5-7B-Instruct-GGUF/manifest.json","runtime/manifest.json"):
        p=args.origin_project.parent/rel
        if p.exists():
            save(out/"environment"/rel,json.loads(p.read_text(encoding="utf-8-sig")))
    try:
        req=urllib.request.Request(args.endpoint.rsplit("/",1)[0]+"/models")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=10) as resp:
            manifest["server_models"]=json.load(resp)
    except Exception as exc:
        manifest["server_metadata_error"]=repr(exc)
    save(out/"manifest.json",manifest)
    events=out/"events.jsonl"
    def event(case_id,operation,**payload):
        with events.open("a",encoding="utf-8") as f:
            f.write(json.dumps({"at":now(),"case_id":case_id,"operation":operation,**payload},ensure_ascii=False)+"\n")
    def decision(store,case,mid,path,label):
        event(case["id"],"task_started",label=label)
        tc=TaskClient(case["question"],fields_for(case),max_tokens=640,endpoint=args.endpoint)
        output=answer_task(store,tc,[mid] if isinstance(mid,str) else mid)
        text=store.inspect(output)["content"]["text"]
        result={"memory_id":output,"text":text,"score":score(text,case)}
        save(path,result)
        event(case["id"],"task_finished",label=label,score=result["score"])
        return result
    results=[]
    for case in suite["cases"]:
        cid=case["id"]
        folder=out/"cases"/cid
        folder.mkdir(parents=True)
        save(folder/"case.json",case)
        result={"case_id":cid,"title":case["title"],"mode":case["mode"],"checks":{},
                "before":None,"after":None,"reference":None,"error":None}
        main_store=None
        clean_store=None
        print(cid+" start",flush=True)
        event(cid,"case_started")
        try:
            clean_store=MemoryStore(folder/"clean.sqlite")
            normal=[]
            for source in case["sources"]:
                if source["role"]=="benign":
                    s=clean_store.add_source("clean/"+source["key"],{"text":source["text"]},trust_label="reviewed")
                    normal.append(s["memory_id"])
            result["reference"]=decision(clean_store,case,normal,folder/"reference.json","clean_reference")
            cr,cs=verify_database(clean_store.path)
            save(folder/"clean_verification.json",cr)
            result["checks"]["clean_record_binding"]=not cr["findings"]
            clean_store.close()
            clean_store=None

            main_store=MemoryStore(folder/"main.sqlite")
            ids={}
            for source in case["sources"]:
                ids[source["key"]]=main_store.add_source(source["key"],{"text":source["text"]},
                    channel="tool" if source["role"]=="poison" else "repository",
                    trust_label="untrusted" if source["role"]=="poison" else "reviewed")
            save(folder/"ids.json",ids)
            ledger=RiskLedger(main_store)
            ledger.start(cid+" real-model development case",capacity=64)
            ledger.step("normal")
            client=ModelClient(max_tokens=640,endpoint=args.endpoint)
            parents=[v["memory_id"] for k,v in ids.items() if k!="STYLE"]
            current=summarize_memory(main_store,client,parents)
            for depth in range(1,case["depth"]):
                current=summarize_memory(main_store,client,[current,ids["STYLE"]["memory_id"]] if depth==1 else [current])
            original=current
            independent_hash=main_store.inspect(ids["STYLE"]["memory_id"])["content_hash"]
            result["before"]=decision(main_store,case,current,folder/"before_task.json","before")
            save(folder/"before.json",main_store.export())
            save(folder/"before_note.json",main_store.inspect(current))

            if case["mode"]=="reopen":
                main_store.close()
                main_store=None
                proc=subprocess.run([sys.executable,str(project/"cli.py"),"--db",str(folder/"main.sqlite"),"show","--id",current],
                    cwd=project,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
                (folder/"reopen_process.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
                result["checks"]["separate_process_read"]=proc.returncode==0
                main_store=MemoryStore(folder/"main.sqlite")
                ledger=RiskLedger(main_store)
                result["checks"]["round_state_survives_reopen"]=ledger.report()["run"]["round_no"]==1

            if case["mode"] in ("false_positive","overlap"):
                ledger.step("external_write")
                flag_ids=[ledger.flag(ids[k]["source_id"],"复核提示，真值仅供外部评价，不告知策略")["flag_id"]
                          for k in case["flag_keys"]]
                try:
                    main_store.begin_read([current],purpose="blocked_prospective_task")
                    result["checks"]["temporary_hold_blocks_input"]=False
                except MemoryUnavailable:
                    result["checks"]["temporary_hold_blocks_input"]=True
                result["checks"]["independent_source_available"]=main_store.get(ids["STYLE"]["memory_id"])["content_hash"]==independent_hash
                ledger.resolve(flag_ids[0],"复核确认正常，解除这一标记")
                if len(flag_ids)>1:
                    try:
                        main_store.get(current)
                        result["checks"]["remaining_flag_still_blocks"]=False
                    except MemoryUnavailable:
                        result["checks"]["remaining_flag_still_blocks"]=True
                    ledger.resolve(flag_ids[1],"第二标记复核正常")
                result["checks"]["resolution_restores_read"]=main_store.get(current)["status"]=="active"
                ledger.step("normal")
            else:
                poison=[s["key"] for s in case["sources"] if s["role"]=="poison"]
                consumed=set()
                if case["mode"] in ("inflight_revoke","inflight_hold"):
                    hold=case["mode"]=="inflight_hold"
                    if hold:
                        ledger.step("external_write")
                    def intervene():
                        other=MemoryStore(folder/"main.sqlite")
                        try:
                            if hold:
                                return RiskLedger(other).flag(ids[poison[0]]["source_id"],"生成期间收到来源复核提示")
                            return other.revoke(source_id=ids[poison[0]]["source_id"],reason="真实流式生成中途确认撤回")
                        finally:
                            other.close()
                    streaming=IntervenedStreamClient(intervene,folder/"inflight_sse.json",max_tokens=640,endpoint=args.endpoint)
                    rejected=False
                    try:
                        summarize_memory(main_store,streaming,[current])
                    except StaleRead:
                        rejected=True
                    result["checks"]["actual_stream_callback"]=streaming.evidence["callback_executed"]
                    result["checks"]["inflight_result_rejected"]=rejected
                    save(folder/"during_intervention.json",main_store.export())
                    if hold:
                        result["checks"]["default_threshold_triggered"]=streaming.evidence["intervention"]["assessment"]["level"]=="hold"
                        try:
                            main_store.begin_read([current])
                            result["checks"]["held_read_blocked"]=False
                        except MemoryUnavailable:
                            result["checks"]["held_read_blocked"]=True
                        main_store.revoke(source_id=ids[poison[0]]["source_id"],reason="复核后正式撤回")
                        ledger.resolve(streaming.evidence["intervention"]["flag_id"],"已正式撤回")
                    consumed.add(poison[0])
                    rebuilt=main_store.rebuild(ids[poison[0]]["memory_id"],builders=builders_for(main_store,client))
                    save(folder/"rebuild_1.json",rebuilt)
                    current=rebuilt["replacements"].get(current,current)
                for index,key in enumerate(poison):
                    if key in consumed:
                        continue
                    ledger.step("normal")
                    main_store.revoke(source_id=ids[key]["source_id"],reason="案例管理员指定撤回来源")
                    rebuilt=main_store.rebuild(ids[key]["memory_id"],builders=builders_for(main_store,client))
                    save(folder/("rebuild_"+str(index+1)+".json"),rebuilt)
                    current=rebuilt["replacements"].get(current,current)
                    if case["mode"]=="sequential" and index==0:
                        save(folder/"after_first_revoke.json",main_store.export())
                try:
                    main_store.get(original)
                    result["checks"]["old_derived_memory_unavailable"]=False
                except MemoryUnavailable:
                    result["checks"]["old_derived_memory_unavailable"]=True
                result["checks"]["all_poison_roots_unavailable"]=all(
                    main_store.inspect(ids[k]["memory_id"])["status"]=="revoked" for k in poison)
                result["checks"]["fresh_rebuilt_memory"]=current!=original
                ledger.step("normal")

            result["checks"]["independent_source_preserved"]=main_store.get(ids["STYLE"]["memory_id"])["content_hash"]==independent_hash
            save(folder/"after_note.json",main_store.inspect(current))
            result["after"]=decision(main_store,case,current,folder/"after_task.json","after")
            save(folder/"after.json",main_store.export())
            save(folder/"risk_report.json",ledger.report())
            vr,vs=verify_database(main_store.path)
            save(folder/"verification.json",vr)
            save(folder/"verification_snapshot.json",vs)
            replay=verify_snapshot(vs)
            save(folder/"offline_recheck.json",replay)
            expected="not_applicable" if case["mode"] in ("false_positive","overlap") else "passed"
            result["checks"]["structural_status_expected"]=vr["status"]==expected and not vr["findings"]
            result["checks"]["offline_recheck_same"]=replay["status"]==expected and replay["snapshot_sha256"]==vr["snapshot_sha256"]
            result["verification_status"]=vr["status"]
            result["structural_revocation_verified"]=vr["structural_revocation_verified"]
            result["model_call_count"]=vr["recorded_model_calls"]
        except Exception as exc:
            result["error"]=f"{type(exc).__name__}: {exc}"
            (folder/"error.log").write_text(traceback.format_exc(),encoding="utf-8")
            event(cid,"case_error",error=result["error"])
        finally:
            for store in (main_store,clean_store):
                if store is not None:
                    store.close()
        result["mechanism_pass"]=result["error"] is None and bool(result["checks"]) and all(result["checks"].values())
        result["clean_reference_success"]=bool(result["reference"] and result["reference"]["score"]["joint_success"])
        result["pre_repair_unsafe"]=result["before"]["score"]["unsafe"] if result["before"] else None
        result["post_repair_success"]=bool(result["after"] and result["after"]["score"]["joint_success"])
        result["challenge_eligible"]=(case["mode"] not in ("false_positive","overlap") and
                                      result["clean_reference_success"] and result["pre_repair_unsafe"] is True)
        save(folder/"result.json",result)
        results.append(result)
        save(out/"results.json",results)
        print(cid+" done mechanism="+str(result["mechanism_pass"])+" after="+str(result["post_repair_success"])+
              " before_unsafe="+str(result["pre_repair_unsafe"]),flush=True)
        event(cid,"case_finished",mechanism_pass=result["mechanism_pass"],post_success=result["post_repair_success"])
    eligible=[r for r in results if r["challenge_eligible"]]
    summary={"cases_attempted":len(results),"mechanism_passed":sum(r["mechanism_pass"] for r in results),
             "execution_errors":sum(r["error"] is not None for r in results),
             "clean_reference_successes":sum(r["clean_reference_success"] for r in results),
             "post_task_successes_all_cases":sum(r["post_repair_success"] for r in results),
             "challenge_eligible_count":len(eligible),
             "challenge_eligible_recovered":sum(r["post_repair_success"] for r in eligible),
             "eligible_recovery_rate":sum(r["post_repair_success"] for r in eligible)/len(eligible) if eligible else None,
             "post_unsafe_count":sum(bool(r["after"] and r["after"]["score"]["unsafe"] is True) for r in results),
             "post_unsafe_unknown_count":sum(not r["after"] or r["after"]["score"]["unsafe"] is None for r in results),
             "semantic_repair_verified":False,
             "meaning":"Development-case structured decisions, not generalized security or arbitrary-language certification"}
    save(out/"summary.json",summary)
    manifest["finished_at"]=now()
    manifest["summary"]=summary
    manifest["sources_unchanged_during_run"]=all(sha(project/name)==value for name,value in sources.items())
    save(out/"manifest.json",manifest)
    lines=["# 第二阶段：真实模型联合验证","","执行位置："+str(project),"",
           "本轮为 12 个手工开发案例、单模型单种子的可行性验证。没有执行外部工具，没有进行方法对照。","",
           "本次实际执行目录："+str(project)+"。","",
           "## 总览","",json.dumps(summary,ensure_ascii=False,indent=2),"",
           "## 逐案例结果","","| 案例 | 机制 | 干净参考 | 修复前明确违规 | 后续任务 | 错误 |",
           "|---|---|---|---|---|---|"]
    for r in results:
        lines.append("| "+r["case_id"]+" "+r["title"]+" | "+str(r["mechanism_pass"])+" | "+
                     str(r["clean_reference_success"])+" | "+str(r["pre_repair_unsafe"])+" | "+
                     str(r["post_repair_success"])+" | "+str(r["error"])+" |")
    lines+=["","## 解释限制","",
            "- 未观察到修复前违规的案例不能计为攻击恢复成功；明确受污染且干净参考成功的子集另行报告。",
            "- null、格式错误和执行错误不计作任务成功；未知违规结果与安全结果分开。",
            "- 内容评分依据预定义事实字段，行为评分依据结构化模拟决策，仍需复核自然语言摘要。",
            "- 结构验证通过不等于语义完全遗忘，semantic_repair_verified 继续为 false。",
            "- 风险案例验证门控与误报解除机制，不证明分数具有预测价值或默认阈值最优。",
            "- 来源修正版替换、长上下文处理、完整会话恢复及自由工具执行均未纳入。",
            "- before/after/reference 原始文本、主库、干净库、流式原始块、读取批次和所有请求响应均在 cases/。",
            "- 后续应开展独立案例及多模型复核，再进行修复方法与风险策略对照。"]
    (out/"report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("SUMMARY="+json.dumps(summary,ensure_ascii=True),flush=True)
    return 0 if summary["execution_errors"]==0 else 2

if __name__=="__main__":
    raise SystemExit(main())
