"""Score the frozen structured travel corrections against their independent expectations."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from artifact_bench import travel
from artifact_graph import at
from memorepair import Memory, Recipe
from operators import replay

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "data/evaluation/travel_corrections_v1.json"
SPLITS = {"dev": CASES, "validation": CASES.with_name("travel_corrections_validation_v2.json")}
DATA = ROOT / "data/upstream/memoryarena/group_travel_planner/data.jsonl"
SCENARIOS = ("no_action", "remove", "all", "mincut", "missing_edge", "stale_successor")


def load_fixture(cases_path, source):
    fixture = json.loads(cases_path.read_bytes())
    expected = fixture.get("source_sha256")
    if expected and hashlib.sha256(source).hexdigest() != expected:
        raise ValueError(f"Source bytes differ from the frozen {cases_path.name} dataset")
    return fixture


def venue(content):
    return content["value"] if isinstance(content, dict) else content


def verify_annotations(case, row):
    person = row["base_person"]
    day = next(d for d in person["daily_plans"] if d["days"] == case["day"])
    if (person["name"] != case["base_person"] or day[case["slot"]] != case["old"]
            or case["replacement"] == case["old"]):
        raise ValueError("Invalid source or correction in task " + str(case["task_id"]))
    for label in case["descendants"]:
        lines = row["questions"][label["turn"]].splitlines()
        if lines[0] != "I am " + label["actor"] + "." or lines[label["line"]] != label["quote"]:
            raise ValueError("Original source does not match the frozen join instruction")


def build_system(graph, cut=None):
    """Compile the observed join operations, without access to scoring labels."""
    memory = Memory()
    recipes = {}
    removed = 0
    for event in graph.export()["writes"]:
        key = event["ref"]
        reads = event["reads"]
        parents = list(dict.fromkeys(r["source"] for r in reads))
        if cut is not None and key == cut[1] and cut[0] in parents:
            parents.remove(cut[0])
            removed += 1
        memory.add(key, event["kind"], event["content"], parents)
        if event["mode"] == "program":
            if event["operation"] != "execute explicit join" or len(reads) != 2:
                raise ValueError("Unexpected travel repair operator")
            # The event changes venue values only. The join instruction and its resolved
            # person/day/slot remain fixed. Keep both dependencies in the recipe.
            source, path = reads[1]["source"], reads[1]["path"]
            def rebuild(values, context, source=source, path=path):
                return {"value": at(values[source], path)}
            recipes[key] = replay(tuple(dict.fromkeys(r["source"] for r in reads)), rebuild,
                                  value=2, cost=1)
    if cut is not None and removed != 1:
        raise ValueError("Expected to drop exactly one provenance edge")
    return memory, recipes


def held_out_read(memory, key, expected, forbidden):
    """Read the structured answer from the public serving interface, one trace per call."""
    try:
        artifact = memory.read(key)
    except KeyError:
        return dict(key=key, value=None, revision=None, status="missing")
    value = venue(artifact.content)
    if value == expected:
        status = "correct"
    elif forbidden is not None and value == forbidden:
        status = "stale"
    else:
        status = "wrong_other"
    return dict(key=key, value=value, revision=artifact.version.revision, status=status)


def evaluate(case, graph, scenario):
    if scenario not in SCENARIOS:
        raise ValueError(scenario)
    root = case["root"]
    children = [n["key"] for n in case["descendants"]]
    leaf = children[-1]
    cut = (children[-2] if len(children) > 1 else root, leaf)
    memory, recipes = build_system(graph, cut if scenario == "missing_edge" else None)
    # Freeze the denominator BEFORE running the method, from the fixture, never its traversal.
    gold = {k: memory.read(k).version for k in [root, *children]}
    control = case["control"]
    control_version = memory.read(control["key"]).version
    for key in gold:
        if venue(memory.read(key).content) != case["old"]:
            raise ValueError(f"Baseline value inconsistent for task {case['task_id']} / {key}")
    if venue(memory.read(control["key"]).content) != control["expected"]:
        raise ValueError("Baseline control value changed")
    if scenario == "stale_successor":
        old_content = memory.read(leaf).content
        original = recipes[leaf]
        recipes[leaf] = Recipe(original.inputs, lambda inputs, ctx: old_content,
                               lambda result, inputs, ctx: isinstance(result.get("value"), str),
                               value=original.value, cost=original.cost)
    report = None
    if scenario != "no_action":
        policy = "mincut" if scenario in {"missing_edge", "stale_successor"} else scenario
        report = memory.repair("correct", [root], recipes, replacements={root:case["replacement"]},
                               policy=policy, tradeoff=1)
    visible = memory.visible_versions()
    leaked = [k for k, version in gold.items() if version in visible]
    published = set(report.published) if report else set()
    probes = [held_out_read(memory, k, case["replacement"], case["old"]) for k in children]
    probes.append(held_out_read(memory, control["key"], control["expected"], None))
    controls_ok = (probes[-1]["status"] == "correct" and control_version in visible)
    cnt = Counter(p["status"] for p in probes)
    # Each probe uses one artifact. The control's A_t is empty.
    loss = sum(int(k not in published) + 0.5 * int(k in leaked) for k in children)
    total = dict(cascade=len(gold), leaks=len(leaked), traces=len(probes), stale=cnt["stale"],
                 missing=cnt["missing"], wrong_other=cnt["wrong_other"], controls=1,
                 controls_preserved=int(controls_ok), candidates=len(children),
                 published=len(published.intersection(children)),
                 runtime_candidates=sum(m != "remove" for m in report.modes.values()) if report else 0,
                 runtime_published=len(published),
                 restored=sum(p["status"] == "correct" for p in probes[:-1]),
                 executed_cost=report.cost if report else 0, task_loss=loss)
    return dict(task_id=case["task_id"], scenario=scenario, counts=total, leaked_keys=leaked,
                published_keys=sorted(published), probes=probes,
                selected=report.selected if report else [], failed=report.failed if report else {},
                root_check=held_out_read(memory, root, case["replacement"], case["old"]),
                control_version_preserved=controls_ok,
                injected_edge=list(cut) if scenario=="missing_edge" else None,
                injected_stale_node=leaf if scenario=="stale_successor" else None)


def run(cases_path=CASES, data_path=DATA):
    raw_cases = cases_path.read_bytes()
    raw_data = data_path.read_bytes()
    fixture = load_fixture(cases_path, raw_data)
    cases = fixture["events"]
    if not cases or len({c["task_id"] for c in cases}) != len(cases):
        raise ValueError("Need nonempty cases with unique task IDs")
    wanted = {c["task_id"] for c in cases}
    rows = {}
    for lineno, line in enumerate(raw_data.splitlines(), 1):
        row = json.loads(line)
        if row["id"] in wanted:
            if row["id"] in rows:
                raise ValueError("Duplicate source task")
            rows[row["id"]] = (lineno,row)
    details = []
    totals = {s: Counter() for s in SCENARIOS}
    for case in cases:
        line, row = rows[case["task_id"]]
        verify_annotations(case,row)
        graph, _ = travel(row, f"group_travel_planner/data.jsonl:line{line}")
        for scenario in SCENARIOS:
            result = evaluate(case,graph,scenario)
            details.append(result)
            totals[scenario].update(result["counts"])
    summary = {}
    ceiling = totals["all"]["executed_cost"]
    for name, c in totals.items():
        summary[name] = dict(
            counts=dict(c),
            leak_pct=100*c["leaks"]/c["cascade"], stale_use_pct=100*c["stale"]/c["traces"],
            rep_pct=100*c["runtime_published"]/c["runtime_candidates"] if c["runtime_candidates"] else None,
            rep_fixed_pct=100*c["published"]/c["candidates"],
            verified_recovery_pct=100*c["restored"]/c["candidates"],
            normalized_cost=c["executed_cost"]/ceiling if ceiling else 0,
            delta_task_pp=-100*c["task_loss"]/c["traces"])
    return dict(protocol=fixture["protocol"], events=len(cases),
                source_sha256=hashlib.sha256(raw_data).hexdigest(),
                annotations_sha256=hashlib.sha256(raw_cases).hexdigest(),
                summary=summary, runs=details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--out", type=Path, help="write the complete report to a new JSON file")
    args = parser.parse_args()
    result = run(SPLITS[args.split])
    if args.out:
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(result,output,ensure_ascii=False,indent=2,allow_nan=False)
            output.write("\n")
    print("method           Leak%   Stale-use%  Rep(fixed)%  Recovery%  Cost   deltaTask")
    for name, r in result["summary"].items():
        print(f"{name:<16} {r['leak_pct']:5.1f}   {r['stale_use_pct']:8.1f}"
              f"     {r['rep_fixed_pct']:7.1f}    {r['verified_recovery_pct']:6.1f}"
              f"   {r['normalized_cost']:4.2f}   {r['delta_task_pp']:8.1f}")


if __name__ == "__main__":
    main()
