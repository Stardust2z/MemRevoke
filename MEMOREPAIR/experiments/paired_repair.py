"""Run the two repair policies from the same pre-event state and probe their visible memories."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
from time import perf_counter

import requests

from artifact_bench import travel
from experiments.booking_validation import VALIDATOR, booking_errors
from experiments.chat_models import BGE, BGE_SHA, add_chat_arguments, chat_settings, default_server, digest
from experiments.full_travel import write_json
from experiments.full_travel_cases import FULL
from experiments.mem0_pilot import READER, rank, scoped_trace
from experiments.travel_corrections import DATA, build_system, load_fixture, venue, verify_annotations
from experiments.travel_summaries import (MODEL, QUOTED_PROMPT, SUMMARY, LocalCalls, classify,
    evidence_rows, local_server, mentions, prepare, question)
from operators import regenerate


class Embedder:
    def __init__(self, url):
        self.url = url

    def embed(self, text):
        response = requests.post(self.url + "/v1/embeddings", json={"model": BGE, "input": [text]},
                                 timeout=60)
        response.raise_for_status()
        return response.json()["data"][0]["embedding"]


def run_case(case, row, ask, embedder, index):
    task, day = case["task_id"], case["day"]
    verify_annotations(case, row)
    slots, control = prepare(case, row)
    keys = tuple(key for key, _, _ in slots)
    assert (keys[-1], control) == (case["control"]["key"], case["control"]["expected"])
    graph, counts = travel(scoped_trace(case, row, slots), f"scoped MemoryArena task {task}")
    children = [d["key"] for d in case["descendants"]]
    assert counts.get("executed_join", 0) == len(children)
    joins = {d["key"]: d["quote"] for d in case["descendants"]}
    days = [p["days"] for p in row["base_person"]["daily_plans"]]
    def brief(values, arm, stage):
        prompt = json.dumps(evidence_rows(day, slots, values), ensure_ascii=False)
        return ask(task, arm, stage, QUOTED_PROMPT, prompt)

    source, _ = build_system(graph)
    initial = brief({k: source.read(k).content for k in keys}, "shared", "initial_summary")
    result = dict(task=task, cohort=case["cohort"], initial_summary=initial, arms={}, probes=[])
    order = ("all", "mincut") if index % 2 == 0 else ("mincut", "all")
    for arm in order:
        memory, recipes = build_system(graph)
        memory.add(SUMMARY, "summary", initial, keys)
        errors = []
        def validate(text, values, context):
            errors.extend(booking_errors(text, evidence_rows(day, slots, values), itinerary_days=days))
            return not errors
        recipes[SUMMARY] = regenerate(keys, lambda values, ctx: brief(values, arm, "regen_summary"),
                                      lambda text: isinstance(text, str), validate, value=3, cost=2)
        affected = {memory.read(k).version for k in (keys[0], *children, SUMMARY)}
        started = perf_counter()
        report = memory.repair("correct", [keys[0]], recipes, policy=arm, tradeoff=1.75,
                               replacements={keys[0]: case["replacement"]})
        elapsed = perf_counter() - started
        visible = memory.visible_versions()
        assert affected == report.withdrawn
        if any(not message.endswith("validation rejected successor") for message in report.failed.values()):
            raise RuntimeError(report.failed)
        items = []
        for key, person, activity in slots:
            node = memory.read(key)
            value = venue(node.content)
            expected = control if key == keys[-1] else case["replacement"]
            assert value == expected and node.version.revision == (1 if key == keys[-1] else 2)
            instruction = f' {person} said "{joins[key]}"' if key in joins else ""
            text = f'My group itinerary lists {person} for {activity} on day {day} at "{value}".' + instruction
            items.append(dict(id=key, revision=node.version.revision, text=text))
        if SUMMARY in report.published:
            node = memory.read(SUMMARY)
            items.append(dict(id=SUMMARY, revision=node.version.revision,
                              text="My group itinerary brief: " + node.content))
        result["arms"][arm] = dict(selected=report.selected, published=sorted(report.published),
                                  failed=report.failed, validation_errors=errors, repair_s=elapsed,
                                  operator_cost=report.cost, leaked=len(affected & visible),
                                  affected=len(affected), items=items)
    cache = {}
    for i, (_, person, activity) in enumerate(slots):
        q = question(day, person, activity)
        role = "control" if i == len(slots) - 1 else "root" if i == 0 else f"hop_{i}"
        expected = control if role == "control" else case["replacement"]
        probe = dict(role=role, question=q, expected=expected)
        seen = {}
        for arm in (order if i % 2 == 0 else reversed(order)):
            hits = rank(result["arms"][arm]["items"], q, embedder, cache, 3)
            prompt = json.dumps({"memories": [h["text"] for h in hits], "question": q}, ensure_ascii=False)
            if prompt not in seen:
                answer = ask(task, arm, "after/" + role, READER, prompt)
                seen[prompt] = (answer, ask.records[-1]["id"])
            answer, call_id = seen[prompt]
            probe[arm] = dict(retrieved=hits, call_id=call_id, answer=answer,
                              grade=classify(answer, expected, case["old"] if role != "control" else None),
                              mentions_old=mentions(answer, case["old"]))
        result["probes"].append(probe)
    return result


def totals(tasks, calls):
    result = {}
    for arm in ("all", "mincut"):
        metrics = Counter()
        for t in tasks:
            a = t["arms"][arm]
            for field in ("affected", "leaked", "operator_cost", "repair_s"):
                metrics[field] += a[field]
            metrics["published"] += len(a["published"])
            metrics["summaries_published"] += SUMMARY in a["published"]
            for p in t["probes"]:
                for role in ("all", p["role"]):
                    metrics[f"{role}/n"] += 1
                    metrics[f"{role}/{p[arm]['grade']}"] += 1
                if p["role"] != "control":
                    metrics["affected_questions"] += 1
                    metrics["old_name_answers"] += p[arm]["mentions_old"]
        for call in calls:
            if call["arm"] == arm and call["stage"] == "regen_summary":
                metrics["regen_calls"] += 1
                metrics["regen_seconds"] += call["elapsed_seconds"]
                for key in ("prompt_tokens", "completion_tokens"):
                    metrics[key] += call["usage"][key]
        result[arm] = metrics
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--depth", nargs="+", type=int, choices=(0, 1, 2), default=[2])
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--server", type=Path, default=default_server())
    cli.add_argument("--embed-weights", type=Path)
    add_chat_arguments(cli)
    args = cli.parse_args()
    model, weights, extra, info = chat_settings(cli, args, MODEL)
    embed_weights = args.embed_weights or args.models_dir / (BGE + ".gguf")
    if digest(embed_weights) != BGE_SHA:
        cli.error("Incorrect BGE weights")
    data = DATA.read_bytes()
    rows = {r["id"]: r for r in map(json.loads, data.splitlines())}
    cases = [c for c in load_fixture(FULL, data)["events"] if len(c["descendants"]) in args.depth]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    config = dict(model=model, model_profile=info, weights=weights.name, top_k=3, tradeoff=1.75,
                  validator=VALIDATOR, cases_sha256=digest(FULL), source_sha256=digest(DATA),
                  tasks=[c["task_id"] for c in cases], embed_sha256=BGE_SHA)
    write_json(out/"config.json", config)
    tasks = []
    with ExitStack() as stack:
        chat = stack.enter_context(local_server(args.server, weights, out, model=model, extra=extra,
                                                startup_timeout=600 if info else 120))
        emb = stack.enter_context(local_server(args.server, embed_weights, out, model=BGE,
                                  context_size=512, extra=("--embedding", "-ngl", "0"), log_name="embed.log"))
        stream = stack.enter_context((out/"calls.jsonl").open("x", encoding="utf8"))
        reader = LocalCalls(chat, stream, model)
        for i, case in enumerate(cases):
            result = run_case(case, rows[case["task_id"]], reader, Embedder(emb), i)
            tasks.append(result)
            write_json(out/f"task_{case['task_id']}.json", result)
            print(f"{i+1}/{len(cases)} task {case['task_id']}", flush=True)
    write_json(out/"results.json", dict(**config, n=len(tasks), metrics=totals(tasks, reader.records)))


if __name__ == "__main__":
    main()
