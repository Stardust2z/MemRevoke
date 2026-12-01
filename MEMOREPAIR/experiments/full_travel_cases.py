"""Build one scoped correction per source task; keep the existing 45 cases verbatim."""
from collections import Counter
from hashlib import sha256
import json

from artifact_bench import SLOTS, parse_join, travel
from experiments.travel_corrections import DATA, SPLITS, load_fixture, verify_annotations
from experiments.travel_summaries import prepare

FULL = SPLITS["validation"].with_name("travel_corrections_full270_v1.json")


def usable_case(row, day, slot, children):
    person = row["base_person"]
    plan = next((p for p in person["daily_plans"] if p["days"] == day), {})
    old = plan.get(slot)
    if not old or old == "-":
        return None
    task = row["id"]
    case = dict(task_id=task, base_person=person["name"], day=day, slot=slot,
                root=f"base.{day}.{slot}@1", old=old, descendants=children,
                replacement=f"Eval venue {task} / day {day} / {slot}")
    try:
        slots, value = prepare(case, row)
    except ValueError:
        return None
    case["control"] = dict(key=slots[-1][0], expected=value)
    return case


def choose_case(row, dev):
    if dev:
        case = usable_case(row, dev["day"], dev["slot"], dev["descendants"])
        if case:
            return case
    for turn, question in enumerate(row["questions"]):
        lines = question.splitlines()
        if not lines or not lines[0].startswith("I am ") or not lines[0].endswith("."):
            continue
        actor = lines[0][5:-1]
        for line, quote in enumerate(lines[1:], 1):
            join = parse_join(quote)
            if join and join[0] == row["base_person"]["name"] and actor != join[0]:
                _, day, slot = join
                child = dict(key=f"plan.{actor}.{day}.{slot}@1", actor=actor, turn=turn,
                             line=line, quote=quote)
                case = usable_case(row, day, slot, [child])
                if case:
                    return case
    options = [(p["days"], s) for p in row["base_person"]["daily_plans"] for s in SLOTS]
    start = (row["id"] - 1) % len(options)
    for day, slot in options[start:] + options[:start]:
        case = usable_case(row, day, slot, [])
        if case:
            return case
    raise ValueError(f"No eligible root and control for task {row['id']}")


def build():
    from experiments.mem0_pilot import scoped_trace

    source = DATA.read_bytes()
    known = {key: {c["task_id"]: c for c in load_fixture(path, source)["events"]}
             for key, path in SPLITS.items()}
    events = []
    for line in source.splitlines():
        row = json.loads(line)
        task = row["id"]
        case = known["validation"].get(task) or choose_case(row, known["dev"].get(task))
        verify_annotations(case, row)
        slots, control = prepare(case, row)
        assert case["control"] == dict(key=slots[-1][0], expected=control)
        graph, counts = travel(scoped_trace(case, row, slots), f"task {task}")
        assert counts.get("executed_join", 0) == len(case["descendants"])
        assert {key for key, _, _ in slots} <= {w["ref"] for w in graph.export()["writes"]}
        cohort = next((key for key in known if task in known[key]), "additional")
        events.append(dict(case, cohort=cohort))
    if len(events) != 270 or {c["task_id"] for c in events} != set(range(1, 271)):
        raise ValueError("Expected exactly one case for every pinned source ID 1..270")
    return dict(protocol="scoped-travel/full270-v1", source_sha256=sha256(source).hexdigest(),
                dataset="memoryarena/group_travel_planner", events=events)


if __name__ == "__main__":
    fixture = build()
    FULL.write_bytes((json.dumps(fixture, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(len(fixture["events"]), "events; distribution by follower depth:",
          dict(Counter(len(c["descendants"]) for c in fixture["events"])))
