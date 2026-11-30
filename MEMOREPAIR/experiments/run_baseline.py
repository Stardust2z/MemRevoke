"""Controlled events derived from public task text. Run from the project root with -m."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from memorepair import Memory, Version
from operators import regenerate, replay

DATA = Path(__file__).resolve().parents[1] / "data" / "upstream"
POLICIES = ("no_action", "remove", "greedy", "mincut", "all")


def examples(limit):
    for folder in sorted(DATA.iterdir()):
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.json*")):
            raw = path.read_text(encoding="utf-8")
            records = ([json.loads(line) for line in raw.splitlines()] if path.suffix == ".jsonl"
                       else json.loads(raw))
            for row in records[:limit]:
                if folder.name == "stabletoolbench":
                    items = [name for _, name in row["relevant APIs"]]
                    title = row["query"]
                else:
                    items = row["questions"]
                    title = f"{path.parent.name} task {row['id']}"
                if items and all(isinstance(item, str) for item in items):
                    yield folder.name, title, items


def run(title, items, event, policy, tradeoff):
    store = Memory("v1")
    store.add("title", "record", title)
    store.add("steps", "record", items)
    old_count = len(items)
    store.add("count", "cache", old_count, ["steps"])
    store.add("brief", "summary", f"{title} ({old_count})", ["title", "count"])
    store.add("label", "summary", title, ["title", "steps"])
    cascade = {Version(key, 1) for key in ("steps", "count", "brief", "label")}
    replacement = {"steps": items[:-1]} if event == "correct" else {}
    api = "v2" if event == "migrate" else None
    # v2 explicitly documents a zero-step default after withdrawal.
    count_inputs = () if event == "migrate" else ("steps",)

    def count(inputs, context):
        if context["interface"] == "v2":
            return 0
        return len(inputs["steps"])

    def brief(inputs, context):
        return f"{inputs['title']} ({inputs['count']})"

    def title_only(inputs, context):
        return inputs["title"]

    def text_recipe(inputs, generate, value, cost):
        return regenerate(inputs, generate, lambda x: isinstance(x, str),
                          lambda x, evidence, ctx: x == generate(evidence, ctx),
                          value=value, cost=cost)

    recipes = {"count": replay(count_inputs, count, value=1, cost=2),
               "brief": text_recipe(("title", "count"), brief, 6, 1),
               "label": text_recipe(("title",), title_only, 1, 4)}
    published = set()
    cost = 0
    if policy != "no_action":
        report = store.repair(event, ["steps"], recipes, replacements=replacement,
                              interface=api, policy=policy, tradeoff=tradeoff)
        published = set(report.published)
        cost = report.cost
    visible = store.visible_versions()
    stale = visible & cascade
    # Two scripted post-event reads; track the versions actually served.
    tasks = (("count", "brief"), ("label",))
    stale_tasks = 0
    task_loss = 0
    for keys in tasks:
        served = []
        for key in keys:
            try:
                served.append(store.read(key).version)
            except KeyError:
                pass
        stale_reads = set(served) & stale
        stale_tasks += bool(stale_reads)
        task_loss += (len(set(keys) - published) + 0.5 * len(stale_reads)) / len(keys)
    return dict(stale=len(stale), affected=len(cascade), published=len(published),
                candidates=len(recipes), cost=cost, stale_tasks=stale_tasks,
                tasks=len(tasks), loss=task_loss, events=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-file", type=int, default=1)
    parser.add_argument("--tradeoff", type=float, default=1)
    args = parser.parse_args()
    if args.per_file <= 0:
        parser.error("--per-file must be positive")
    totals = defaultdict(lambda: defaultdict(float))
    for dataset, title, items in examples(args.per_file):
        for event in ("delete", "correct", "migrate"):
            for policy in POLICIES:
                bucket = totals[dataset, event, policy]
                for metric, v in run(title, items, event, policy, args.tradeoff).items():
                    bucket[metric] += v
    if not totals:
        raise SystemExit("No usable upstream inputs found; see data/README.md")
    print("dataset event policy events leak% stale-use% rep% norm_cost delta_task")
    for (dataset, event, policy), r in totals.items():
        ceiling = totals[dataset, event, "all"]["cost"]
        print(dataset, event, policy, int(r["events"]),
              f"{100*r['stale']/r['affected']:.2f}", f"{100*r['stale_tasks']/r['tasks']:.2f}",
              f"{100*r['published']/r['candidates']:.2f}", f"{r['cost']/ceiling if ceiling else 0:.3f}",
              f"{-100*r['loss']/r['tasks']:.2f}")


if __name__ == "__main__":
    main()
