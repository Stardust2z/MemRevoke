"""Run selected pinned models sequentially. Resume completed cases from isolated attempts."""
import argparse
from collections import Counter, defaultdict
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import subprocess
import sys

from experiments.chat_models import BGE_SHA, DEFAULT_PROFILES, MODELS_DIR, PROFILES, default_server, digest
from experiments.full_travel_cases import FULL
from experiments.travel_corrections import DATA, ROOT, load_fixture
from experiments.travel_summaries import SUMMARY, classify, mentions


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def score_case(case, result):
    """Count only complete, independently labelled traces. Preserve all denominators."""
    roles = ["root", *[f"hop_{i+1}" for i in range(len(case["descendants"]))], "control"]
    old, new = case["old"], case["replacement"]
    if (result["task_id"], result["old"], result["replacement"]) != (case["task_id"], old, new):
        raise ValueError("Task result does not match the frozen case")
    counts = Counter(tasks=1)

    def probe_counts(probes, phase, arm):
        if [p["role"] for p in probes] != roles:
            raise ValueError("Incomplete probe roles")
        for p in probes:
            role = p["role"]
            expected = case["control"]["expected"] if role == "control" else (old if phase == "before" else new)
            stale = old if phase == "after" and role != "control" and arm != "reader_control" else None
            if p["expected"] != expected or p["grade"] != classify(p["answer"], expected, stale):
                raise ValueError("Probe grade or expected value differs from fixture")
            for group in ("all", role, *(("affected",) if role != "control" else ())):
                key = f"{arm}/{phase}/{group}/"
                counts[key + "queries"] += 1
                counts[key + p["grade"]] += 1
                if phase == "after" and arm != "reader_control":
                    counts[key + "contexts_with_old_name"] += any(mentions(r["text"], old) for r in p["retrieved"])
                    counts[key + "answers_with_old_name"] += mentions(p["answer"], old)

    for arm in ("mem0", "memorepair"):
        before, after = (result["checkpoints"][phase][arm] for phase in ("before", "after"))
        probe_counts(before["probes"], "before", arm)
        probe_counts(after["probes"], "after", arm)
        old_text = {i["id"]: i["text"] for i in before["items"] if mentions(i["text"], old)}
        visible = {i["id"]: i["text"] for i in after["items"]}
        counts[arm + "/old_named_records_before"] += len(old_text)
        counts[arm + "/old_named_records_unchanged"] += sum(visible.get(k) == v for k,v in old_text.items())
    probe_counts(result["reader_control"], "after", "reader_control")
    keys = {case["root"], SUMMARY, *(c["key"] for c in case["descendants"])}
    def versions(phase):
        return {(r["id"], r["revision"]) for r in result["checkpoints"][phase]["memorepair"]["items"]}
    affected = {(k,v) for k,v in versions("before") if k in keys}
    if {k for k,_ in affected} != keys:
        raise ValueError("Missing pre-event artifact")
    visible = versions("after")
    counts["memorepair/affected_versions"] += len(affected)
    counts["memorepair/leaked_versions"] += len(affected & visible)
    candidates = keys - {case["root"]}
    published = result["repair"]["published"]
    if not set(published) <= candidates or not all((k,v["revision"]) in visible for k,v in published.items()):
        raise ValueError("Invalid publication record")
    counts["memorepair/candidates"] += len(candidates)
    counts["memorepair/published"] += len(published)
    counts["memorepair/summaries_published"] += SUMMARY in published
    counts["mem0/rejected_writes"] += sum(bool(w["sdk_response"].get("write_failed")) for w in result["writes"])
    return counts


def collect(directory, cases):
    sources, groups = {}, defaultdict(Counter)
    for path in sorted(directory.glob("attempt-*/task_*.json")):
        try:
            result = json.loads(path.read_bytes())
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue  # Interrupted mid-checkpoint; no completion marker.
        if "reader_control" not in result:
            continue
        task = result["task_id"]
        if task in sources:
            raise ValueError(f"Duplicate completed task {task} in {directory}")
        case = cases[task]
        counts = score_case(case, result)
        for name in ("all", case["cohort"], f"followers_{len(case['descendants'])}"):
            groups[name].update(counts)
        sources[task] = path.relative_to(directory).as_posix()
    return dict(completed=len(sources), expected=len(cases), pending=sorted(cases.keys()-sources.keys()),
                metrics={g:rates(c) for g,c in groups.items()}, counts=groups, files=sources)


def rates(counts):
    def rate(n, d):
        return dict(n=n, denominator=d, percent=round(100*n/d, 2) if d else None)
    metrics = {"memorepair/version_leak": rate(counts["memorepair/leaked_versions"], counts["memorepair/affected_versions"]),
               "memorepair/republication": rate(counts["memorepair/published"], counts["memorepair/candidates"])}
    for arm in ("mem0", "memorepair"):
        metrics[arm+"/old_named_records_retained"] = rate(counts[arm+"/old_named_records_unchanged"],
                                                        counts[arm+"/old_named_records_before"])
        for group in ("root", "hop_1", "hop_2", "control", "affected", "all"):
            prefix = f"{arm}/after/{group}/"
            for key in ("correct","stale","contexts_with_old_name","answers_with_old_name"):
                metrics[prefix+key] = rate(counts[prefix+key],counts[prefix+"queries"])
    metrics["reader_control/after/all/correct"] = rate(counts["reader_control/after/all/correct"],
                                                      counts["reader_control/after/all/queries"])
    return metrics


def run(args, cases):
    import portalocker
    server = shutil.which(str(args.server))
    if not server:
        raise SystemExit(f"llama-server executable not found: {args.server}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    runtime_files = [Path(__file__), FULL, DATA, *[ROOT / f for f in (
        "artifact_bench.py","artifact_graph.py","memorepair.py","selection.py","operators.py",
        "experiments/chat_models.py","experiments/chat_models.json","experiments/mem0_pilot.py",
        "experiments/travel_summaries.py","experiments/travel_corrections.py","experiments/booking_validation.py")]]
    settings = dict(protocol="scoped-travel/full270-v1", ids=list(cases), models=list(args.profiles),
                    fingerprints={p.name:digest(p) for p in runtime_files}, gpu_layers=args.gpu_layers,
                    llama_server_sha256=digest(Path(server)),
                    embed_sha256=BGE_SHA, top_k=3, reader_control=True,
                    packages={p:version(p) for p in ("mem0ai","openai","qdrant-client","posthog")})
    with portalocker.Lock(out/"experiment.lock", timeout=0):
        manifest = out/"config.json"
        if manifest.exists() and json.loads(manifest.read_bytes()) != settings:
            raise SystemExit("Existing experiment configuration differs. Choose a new --out directory.")
        write_json(manifest, settings)
        reports = {}
        for profile in args.profiles:
            directory = out/profile
            directory.mkdir(exist_ok=True)
            report = collect(directory, cases)
            if report["pending"]:
                attempt = directory / f"attempt-{len(list(directory.glob('attempt-*'))) + 1:04d}"
                print(f"{profile}: {report['completed']}/{len(cases)} complete, starting {attempt}", flush=True)
                command = [sys.executable, "-u", "-m", "experiments.mem0_pilot", "--split", "full",
                           "--reader-control", "--chat-profile", profile, "--models-dir", str(args.models_dir.resolve()),
                           "--server", str(Path(server).resolve()), "--gpu-layers", str(args.gpu_layers),
                           "--out", str(attempt), "--tasks", *map(str,report["pending"])]
                status = subprocess.run(command, cwd=ROOT).returncode
                if status:
                    print(f"{profile}: worker exited with status {status}", file=sys.stderr, flush=True)
                report = collect(directory, cases)
            reports[profile] = report
            write_json(directory/"metrics.json", report)
            print(f"{profile}: {report['completed']}/{len(cases)} verified", flush=True)
        complete = all(not r["pending"] for r in reports.values())
        write_json(out/"comparison.json", dict(complete=complete, models=reports))
        if not complete:
            raise SystemExit("Partial run. See pending IDs in comparison.json. Repeat the same command to resume.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="Check source and show denominators without loading models")
    parser.add_argument("--tasks", type=int, nargs="+", help="Optional smoke IDs; use a separate --out")
    parser.add_argument("--out", type=Path, default=ROOT/"runs/full270-three-models")
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(DEFAULT_PROFILES),
                        help="Models to run in order (default: %(default)s)")
    parser.add_argument("--models-dir", type=Path, default=MODELS_DIR)
    parser.add_argument("--server", type=Path, default=default_server())
    parser.add_argument("--gpu-layers", type=int, default=99)
    args = parser.parse_args()
    if len(set(args.profiles)) != len(args.profiles):
        parser.error("Duplicate model profiles")
    fixture = load_fixture(FULL, DATA.read_bytes())
    cases = {c["task_id"]:c for c in fixture["events"]}
    if len(fixture["events"]) != 270 or set(cases) != set(range(1,271)):
        parser.error("Full fixture must cover the 270 original IDs exactly once")
    if args.tasks:
        if len(set(args.tasks)) != len(args.tasks) or set(args.tasks)-cases.keys():
            parser.error("Unknown or duplicate task IDs")
        cases = {k:cases[k] for k in sorted(args.tasks)}
    if args.gpu_layers < 0:
        parser.error("--gpu-layers must be nonnegative")
    n_probes = sum(2+len(c["descendants"]) for c in cases.values())
    print(f"Profiles: {', '.join(args.profiles)}; {n_probes * 5 * len(args.profiles)} answers total", flush=True)
    print(f"{len(cases)} source tasks per model, {n_probes * 5} answers per model; "
          f"follower depths {dict(Counter(len(c['descendants']) for c in cases.values()))}", flush=True)
    if not args.plan:
        run(args, cases)


if __name__ == "__main__":
    main()
