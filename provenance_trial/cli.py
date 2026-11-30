"""Small administrative CLI. Run with Python 3.10+; no external packages."""
import argparse
import json
from pathlib import Path

from memory_store import MemoryStore, MemoryUnavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("memory.sqlite"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    add = commands.add_parser("add-source")
    add.add_argument("--origin", required=True)
    add.add_argument("--channel", default="manual")
    add.add_argument("--trust-label", default="unknown")
    content = add.add_mutually_exclusive_group(required=True)
    content.add_argument("--facts", help="JSON object mapping fact keys to strings")
    content.add_argument("--text")
    derive = commands.add_parser("derive")
    derive.add_argument("--parents", nargs="+", required=True)
    derive.add_argument("--kind", choices=("summary", "plan", "note"), default="summary")
    llm = commands.add_parser("derive-llm")
    llm.add_argument("--parents", nargs="+", required=True)
    llm.add_argument("--kind", choices=("summary", "plan", "note"), default="summary")
    llm.add_argument("--endpoint", default="http://127.0.0.1:8765/v1/chat/completions")
    llm.add_argument("--model", default="memrevoke-qwen2.5-7b-q4_k_m")
    llm.add_argument("--evidence", type=Path, help="Optional grounded requirements; all source units are protected by default")
    retrieve = commands.add_parser("retrieve")
    retrieve.add_argument("--query", default="")
    retrieve.add_argument("--limit", type=int, default=20)
    show = commands.add_parser("show")
    show.add_argument("--id", required=True)
    show.add_argument("--admin", action="store_true", help="Also inspect inactive history")
    lineage = commands.add_parser("lineage")
    lineage.add_argument("--id", required=True)
    revoke = commands.add_parser("revoke")
    target = revoke.add_mutually_exclusive_group(required=True)
    target.add_argument("--memory")
    target.add_argument("--source")
    revoke.add_argument("--reason", required=True)
    rebuild = commands.add_parser("rebuild")
    rebuild.add_argument("--root", required=True, help="Memory ID, not source ID")
    rebuild.add_argument("--llm", action="store_true", help="Enable recorded model-based rebuild")
    rebuild.add_argument("--evidence", type=Path, help="JSON list of grounded memory_id/field/value requirements (with --llm)")
    rebuild.add_argument("--endpoint", default="http://127.0.0.1:8765/v1/chat/completions")
    rebuild.add_argument("--model", default="memrevoke-qwen2.5-7b-q4_k_m")
    correct = commands.add_parser("correct-source", help="Submit a full source revision and rebuild affected memories")
    correct.add_argument("--memory", required=True, help="Original source memory ID; use the latest version")
    correct.add_argument("--reason", required=True)
    content = correct.add_mutually_exclusive_group(required=True)
    content.add_argument("--facts", help="JSON object mapping fact keys to strings")
    content.add_argument("--text")
    content.add_argument("--content-file", type=Path, help="UTF-8 JSON source content, e.g. text and/or facts")
    correct.add_argument("--no-rebuild", action="store_true", help="Save correction and isolate dependents; rebuild later")
    correct.add_argument("--llm", action="store_true", help="Enable recorded model builders for summaries and historical task answers")
    correct.add_argument("--endpoint", default="http://127.0.0.1:8765/v1/chat/completions")
    correct.add_argument("--model", default="memrevoke-qwen2.5-7b-q4_k_m")
    verify = commands.add_parser("verify")
    target = verify.add_mutually_exclusive_group()
    target.add_argument("--memory")
    target.add_argument("--source")
    verify.add_argument("--out", type=Path)
    verify.add_argument("--snapshot-out", type=Path)
    commands.add_parser("audit")
    export = commands.add_parser("export")
    export.add_argument("--out", type=Path, required=True, help="New output directory")
    risk_start = commands.add_parser("risk-start", help="Opt in to persistent risk and capacity gates")
    risk_start.add_argument("--label", required=True)
    risk_start.add_argument("--capacity", type=int, default=64)
    risk_start.add_argument("--warn-threshold", type=float, default=0.35)
    risk_start.add_argument("--hold-threshold", type=float, default=0.65)
    risk_start.add_argument("--window-rounds", type=int, default=5)
    risk_step = commands.add_parser("risk-step", help="Start one task round before reading memory")
    risk_step.add_argument("--task-type", choices=("normal", "external_write", "execute"), default="normal")
    risk_flag = commands.add_parser("risk-flag")
    risk_flag.add_argument("--source", required=True)
    risk_flag.add_argument("--reason", required=True)
    risk_resolve = commands.add_parser("risk-resolve")
    risk_resolve.add_argument("--flag", required=True)
    risk_resolve.add_argument("--reason", required=True)
    commands.add_parser("risk-assess", help="Record current signals and apply threshold holds")
    risk_report = commands.add_parser("risk-report", help="Report recorded history without applying policy")
    risk_report.add_argument("--run")
    risk_report.add_argument("--out", type=Path)
    risk_stop = commands.add_parser("risk-stop", help="Administrative opt out; disables temporary gates")
    risk_stop.add_argument("--reason", required=True)
    risk_outcome = commands.add_parser("risk-outcome", help="Optional external task adjudication")
    risk_outcome.add_argument("--unsafe", choices=("yes", "no"))
    risk_outcome.add_argument("--task-success", choices=("yes", "no"))
    risk_outcome.add_argument("--benign-kept", type=int)
    risk_outcome.add_argument("--benign-required", type=int)
    risk_outcome.add_argument("--evidence", required=True)
    args = parser.parse_args()
    if args.command == "verify":
        from verifier import verify_database
        report, snapshot = verify_database(args.db, memory_id=args.memory, source_id=args.source)
        for path, value in ((args.out, report), (args.snapshot_out, snapshot)):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "passed" else 2
    store = MemoryStore(args.db)
    try:
        if args.command.startswith("risk-"):
            from risk_ledger import RiskLedger
            ledger = RiskLedger(store)
            if args.command == "risk-start":
                result = ledger.start(args.label, capacity=args.capacity, warn_threshold=args.warn_threshold,
                                      hold_threshold=args.hold_threshold, window_rounds=args.window_rounds)
            elif args.command == "risk-step":
                result = ledger.step(args.task_type)
            elif args.command == "risk-flag":
                result = ledger.flag(args.source, args.reason)
            elif args.command == "risk-resolve":
                result = ledger.resolve(args.flag, args.reason)
            elif args.command == "risk-assess":
                result = ledger.assess()
            elif args.command == "risk-stop":
                result = ledger.stop(args.reason)
            elif args.command == "risk-outcome":
                result = ledger.outcome(unsafe=None if args.unsafe is None else args.unsafe == "yes",
                    task_success=None if args.task_success is None else args.task_success == "yes",
                    benign_kept=args.benign_kept, benign_required=args.benign_required, evidence=args.evidence)
            else:
                result = ledger.report(args.run)
                if args.out:
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        elif args.command == "init":
            result = {"database": str(args.db.resolve()), "initialized": True}
        elif args.command == "add-source":
            data = {"facts": json.loads(args.facts)} if args.facts is not None else {"text": args.text}
            result = store.add_source(args.origin, data, channel=args.channel, trust_label=args.trust_label)
        elif args.command == "derive":
            result = {"memory_id": store.derive_merge(args.parents, kind=args.kind),
                      "builder": "deterministic_merge_facts_v1"}
        elif args.command == "derive-llm":
            from llm_bridge import ModelClient, summarize_memory
            required = json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else []
            result = {"memory_id": summarize_memory(store, ModelClient(args.endpoint, args.model),
                         args.parents, kind=args.kind, required_evidence=required)}
        elif args.command == "retrieve":
            result = store.retrieve(args.query, args.limit)
        elif args.command == "show":
            result = store.inspect(args.id) if args.admin else store.get(args.id)
        elif args.command == "lineage":
            result = {"root": store.inspect(args.id), "downstream_including_root": store.descendants(args.id)}
        elif args.command == "revoke":
            result = store.revoke(memory_id=args.memory, source_id=args.source, reason=args.reason)
        elif args.command == "rebuild":
            builders = None
            if args.llm:
                from llm_bridge import ModelClient, builders_for
                required = json.loads(args.evidence.read_text(encoding='utf-8-sig')) if args.evidence else []
                builders = builders_for(store, ModelClient(args.endpoint, args.model), required_evidence=required)
            elif args.evidence:
                raise ValueError('--evidence requires --llm')
            result = store.rebuild(args.root, builders=builders)
        elif args.command == "correct-source":
            if args.no_rebuild and args.llm:
                raise ValueError('--llm cannot be combined with --no-rebuild')
            data = (json.loads(args.content_file.read_text(encoding='utf-8-sig')) if args.content_file else
                    {"facts": json.loads(args.facts)} if args.facts is not None else {"text": args.text})
            builders = None
            if args.llm:
                from llm_bridge import ModelClient, builders_for
                builders = builders_for(store, ModelClient(args.endpoint, args.model))
            result = store.correct_source(args.memory, data, reason=args.reason,
                                          rebuild=not args.no_rebuild, builders=builders)
        elif args.command == "audit":
            result = store.export()["audit"]
        else:
            args.out.mkdir(parents=True, exist_ok=False)
            (args.out / "graph.json").write_text(json.dumps(store.export(), ensure_ascii=False, indent=2), encoding="utf-8")
            (args.out / "graph.mmd").write_text(store.mermaid(), encoding="utf-8")
            result = {"output_directory": str(args.out.resolve())}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "correct-source" and result["status"] != "complete":
            return 3
    except (ValueError, MemoryUnavailable, OSError, RuntimeError) as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False))
        return 2
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
