"""Paired MemoryArena travel pilot using native Mem0 OSS fact extraction and search.

Run from the project root with python -m experiments.mem0_pilot --help.
The reader and the Mem0 extractor use the same local chat model. Both retrievers
use the same BGE vectors, with cosine similarity, no reranking and no gold filters.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import tempfile
import traceback

from artifact_bench import travel
from experiments.booking_validation import VALIDATOR, booking_errors
from experiments.chat_models import BGE, BGE_SHA, add_chat_arguments, chat_settings, default_server
from experiments.full_travel_cases import FULL
from experiments.travel_corrections import DATA, ROOT, SPLITS, build_system, load_fixture, venue, verify_annotations
from experiments.travel_summaries import (
    MODEL, QUOTED_PROMPT, SUMMARY, LocalCalls, classify, evidence_rows, local_server,
    prepare, question,
)
from operators import regenerate


READER = ("Answer the traveller's question using only the retrieved itinerary memories. "
          "Return just the full venue name and location as written. If the memories do not say, "
          "return UNKNOWN.")
USER = "trip-organizer-"


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_mem0(chat, embed, model, out):
    # Isolate SDK state and disable its optional network telemetry before importing it.
    os.environ["MEM0_DIR"] = str(out / "sdk")
    os.environ["MEM0_TELEMETRY"] = "false"
    os.environ.pop("OPENROUTER_API_KEY", None)
    from mem0 import Memory

    config = {
        "llm": {"provider": "openai", "config": {
            "model": model, "temperature": 0, "max_tokens": 1600,
            "api_key": "local", "openai_base_url": chat + "/v1"}},
        "embedder": {"provider": "openai", "config": {
            "model": BGE, "embedding_dims": 384, "api_key": "local",
            "openai_base_url": embed + "/v1"}},
        "vector_store": {"provider": "qdrant", "config": {
            "collection_name": "travel_pilot", "embedding_model_dims": 384,
            "path": str(out / "qdrant"), "on_disk": True}},
        "history_db_path": str(out / "history.sqlite"),
    }
    memory = Memory.from_config(config)
    if (str(memory.llm.client.base_url).rstrip("/") != chat + "/v1"
            or str(memory.embedding_model.client.base_url).rstrip("/") != embed + "/v1"):
        raise RuntimeError("The SDK selected an unexpected inference endpoint")
    return memory


def scoped_trace(case, row, slots):
    day = case["day"]
    plan = next(p for p in row["base_person"]["daily_plans"] if p["days"] == day)
    scoped_plan = {"days": day, **{s: plan[s] for _, a, s in slots if a == case["base_person"]}}
    turns = [""] * len(row["questions"])
    for child in case["descendants"]:
        i = child["turn"]
        turns[i] = row["questions"][i].splitlines()[0] + "\n" + child["quote"]
    return {"base_person": {"name": case["base_person"], "daily_plans": [scoped_plan]},
            "questions": turns}


def native_items(response):
    return [dict(id=r["id"], text=r["memory"], **({"score": r["score"]} if "score" in r else {}))
            for r in response["results"]]


def rank(items, query, embedder, cache, k):
    import numpy as np

    def unit(text):
        if text not in cache:
            vec = np.asarray(embedder.embed(text), dtype=float)
            cache[text] = vec / np.linalg.norm(vec)
        return cache[text]
    q = unit(query)
    scored = [dict(item, score=float(q @ unit(item["text"]))) for item in items]
    return sorted(scored, key=lambda r: (-r["score"], r["id"]))[:k]


def reader_control(task, day, probes, ask):
    """Ask the same questions against gold post-event bookings, outside both stores."""
    evidence = [f'{p["person"]} has {p["activity"]} on day {day} at "{p["expected"]}".'
                for p in probes]
    results = []
    for p in probes:
        user = json.dumps({"memories": evidence, "question": p["question"]}, ensure_ascii=False)
        answer = ask(task, "reader_control", p["role"], READER, user)
        results.append(dict(role=p["role"], expected=p["expected"], answer=answer,
                            grade=classify(answer, p["expected"])))
    return results


def run_case(case, row, sdk, ask, k, out, sdk_stage, *, check_reader=False, log_invalid_facts=False):
    task, day = case["task_id"], case["day"]
    user = USER + str(task)
    slots, control = prepare(case, row)
    keys = tuple(key for key, _, _ in slots)
    verify_annotations(case, row)
    trace = scoped_trace(case, row, slots)
    graph, counts = travel(trace, f"scoped MemoryArena task {task}")
    if counts.get("executed_join", 0) != len(case["descendants"]):
        raise ValueError("Join adapter did not execute every scoped instruction")
    memory, recipes = build_system(graph)
    joins = {d["key"]: d["quote"] for d in case["descendants"]}

    def write_booking(key, person, activity):
        value = venue(memory.read(key).content)
        instruction = f' {person} said "{joins[key]}"' if key in joins else ""
        return (f'My group itinerary lists {person} for {activity} on day {day} at "{value}".'
                + instruction)

    def brief(values, stage):
        return ask(task, "shared" if stage == "initial_summary" else "memorepair", stage,
                   QUOTED_PROMPT, json.dumps(evidence_rows(day, slots, values), ensure_ascii=False))

    initial = brief({key: memory.read(key).content for key in keys}, "initial_summary")
    memory.add(SUMMARY, "summary", initial, keys)
    validation = {"validator": VALIDATOR}

    def validate_brief(text, values, ctx):
        errors = booking_errors(text, evidence_rows(day, slots, values),
                                itinerary_days=[p["days"] for p in row["base_person"]["daily_plans"]])
        validation.update(errors=errors, accepted=not errors)
        return not errors

    recipes[SUMMARY] = regenerate(
        keys, lambda values, ctx: brief(values, "regen_summary"), lambda s: isinstance(s, str),
        validate_brief,
        value=3, cost=2)

    def exposed():
        visible = {v.key: v.revision for v in memory.visible_versions()}
        items = [dict(id=key, revision=visible[key], text=write_booking(key, person, activity))
                 for key, person, activity in slots if key in visible]
        if SUMMARY in visible:
            items.append(dict(id=SUMMARY, revision=visible[SUMMARY],
                              text="My group itinerary brief: " + memory.read(SUMMARY).content))
        return items

    result = dict(task_id=task, scoped_source=trace, old=case["old"], replacement=case["replacement"],
                  graph=graph.export(), writes=[], checkpoints={}, summary_validation=validation)
    result_path = out / f"task_{task}.json"
    def ingest(stage, msg):
        sdk_stage.update(task_id=task, stage=stage)
        try:
            events = sdk.add([{"role": "user", "content": msg}], user_id=user, infer=True)
        except (AttributeError, TypeError) as exc:
            if not log_invalid_facts or not any(
                f.f_code.co_name == "_add_to_vector_store" and "new_mem" in f.f_locals
                and not isinstance(f.f_locals["new_mem"], str)
                for f, _ in traceback.walk_tb(exc.__traceback__)
            ):
                raise
            logging.exception("Native Mem0 rejected a malformed fact: task %s, %s", task, stage)
            events = {"write_failed": True, "error": str(exc)}
        result["writes"].append(dict(stage=stage, content=msg, sdk_response=events))
        dump(result_path, result)

    for item in exposed():
        ingest("initial/" + item["id"], item["text"])

    cache = {}
    for phase in ("before", "after"):
        if phase == "after":
            key, person, activity = slots[0]
            new = case["replacement"]
            ingest("correction", f'I changed my group itinerary. The current venue for {person} '
                   f'for {activity} on day {day} is now "{new}".')
            report = memory.repair("correct", [key], recipes, policy="mincut", replacements={key: new})
            result["repair"] = dict(withdrawn=sorted((asdict(v) for v in report.withdrawn),
                                                      key=lambda v: v["key"]),
                                    published={k: asdict(v) for k, v in report.published.items()},
                                    failed=report.failed)
        memo = exposed()
        checkpoint = {"mem0": {"items": native_items(sdk.get_all(user_id=user)), "probes": []},
                      "memorepair": {"items": memo, "probes": []}}
        result["checkpoints"][phase] = checkpoint
        for i, (_, person, activity) in enumerate(slots):
            q = question(day, person, activity)
            is_control = i == len(slots)-1
            expected = control if is_control else case["old"] if phase == "before" else case["replacement"]
            old = case["old"] if phase == "after" and not is_control else None
            for arm in checkpoint:
                if arm == "mem0":
                    retrieved = native_items(sdk.search(q, user_id=user, limit=k, rerank=False))
                else:
                    retrieved = rank(memo, q, sdk.embedding_model, cache, k)
                prompt = json.dumps({"memories": [r["text"] for r in retrieved], "question": q},
                                    ensure_ascii=False)
                answer = ask(task, arm, f"{phase}/{person}/{activity}", READER, prompt)
                checkpoint[arm]["probes"].append(dict(
                    person=person, activity=activity, role="control" if is_control else
                    "root" if i == 0 else f"hop_{i}", question=q, retrieved=retrieved,
                    expected=expected, answer=answer, grade=classify(answer, expected, old)))
                dump(result_path, result)
        print(f"Task {task} {phase}: " + str({a: [p["grade"] for p in v["probes"]]
                                              for a,v in checkpoint.items()}), flush=True)
    if check_reader:
        probes = result["checkpoints"]["after"]["memorepair"]["probes"]
        result["reader_control"] = reader_control(task, day, probes, ask)
        dump(result_path, result)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    splits = {**SPLITS, "full": FULL}
    cli.add_argument("--split", choices=splits, default="dev",
                     help="Without --tasks, validation and full run their entire split; dev runs task 15")
    cli.add_argument("--tasks", type=int, nargs="+", help="Optional subset of IDs in the selected split")
    cli.add_argument("--out", type=Path, required=True, help="New directory for this run")
    cli.add_argument("--top-k", type=int, default=3)
    cli.add_argument("--server", type=Path, default=default_server())
    add_chat_arguments(cli)
    cli.add_argument("--chat-url", help="Existing local chat server root (without /v1), e.g. an SSH tunnel")
    cli.add_argument("--embed-weights", type=Path, help="Override path to pinned BGE embedding weights")
    cli.add_argument("--reader-control", action="store_true", help="Also probe the reader with fresh gold evidence after correction")
    args = cli.parse_args()
    cases_path = splits[args.split]
    source = DATA.read_bytes()
    fixture = load_fixture(cases_path, source)
    cases = {c["task_id"]: c for c in fixture["events"]}
    tasks = args.tasks or ([15] if args.split == "dev" else list(cases))
    if args.top_k < 1 or len(set(tasks)) != len(tasks) or set(tasks) - cases.keys():
        cli.error("Specify unique frozen task IDs and positive top-k")
    model, weights, extra, model_info = chat_settings(cli, args, MODEL)
    default_embed_dir = args.models_dir if args.chat_profile else Path(tempfile.gettempdir())
    embed_weights = args.embed_weights or default_embed_dir / (BGE + ".gguf")
    if not embed_weights.is_file() or sha256(embed_weights.read_bytes()).hexdigest() != BGE_SHA:
        cli.error("Expected the pinned BGE GGUF weights")
    rows = {r["id"]: r for line in source.splitlines() if (r := json.loads(line))}
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    logging.basicConfig(filename=out/"sdk.log", level=logging.WARNING)
    with ExitStack() as stack:
        chat = (args.chat_url.rstrip("/") if args.chat_url else stack.enter_context(
            local_server(args.server, weights, out, model=model, extra=extra,
                         startup_timeout=600 if model_info else 120)))
        embed = stack.enter_context(local_server(
            args.server, embed_weights, out, model=BGE, context_size=512,
            extra=("--embedding", "-ngl", "0"), log_name="embed_server.log"))
        sdk = make_mem0(chat, embed, model, out)
        stage = {}
        generate = sdk.llm.generate_response
        log = stack.enter_context((out/"mem0_calls.jsonl").open("x", encoding="utf-8"))
        def logged_generate(*a, **kw):
            response = generate(*a, **kw)
            log.write(json.dumps({**stage, "request": kw, "output": response}, ensure_ascii=False)+"\n")
            log.flush()
            return response
        sdk.llm.generate_response = logged_generate
        ask = LocalCalls(chat, stack.enter_context((out/"reader_and_summary.jsonl").open("x", encoding="utf-8")), model)
        grades = {}
        failed_tasks = {}
        for task in tasks:
            try:
                result = run_case(cases[task], rows[task], sdk, ask, args.top_k, out, stage,
                                  check_reader=args.reader_control, log_invalid_facts=args.split == "full")
            except ValueError as exc:
                if args.split != "full" or str(exc) != "Incomplete completion":
                    raise
                failed_tasks[task] = str(exc)
                logging.exception("Incomplete model output in task %s", task)
                continue
            for probe in result.get("reader_control", []):
                group = f"after/reader_control/{probe['role']}"
                grades.setdefault(group, Counter())[probe["grade"]] += 1
            for phase, arms in result["checkpoints"].items():
                for arm, checkpoint in arms.items():
                    for probe in checkpoint["probes"]:
                        group = f"{phase}/{arm}/{probe['role']}"
                        grades.setdefault(group, Counter())[probe["grade"]] += 1
        dump(out/"run.json", dict(tasks=tasks, failed_tasks=failed_tasks, split=args.split, grades=grades, top_k=args.top_k, chat_model=model,
             reader_control=args.reader_control, chat_profile=model_info, chat_weights=None if args.chat_url else weights.name,
             embed_model=BGE, embed_sha256=BGE_SHA, packages={p:version(p) for p in
             ("mem0ai","qdrant-client","openai","posthog")}, source_sha256=sha256(source).hexdigest(),
             cases_sha256=sha256(cases_path.read_bytes()).hexdigest(), protocol="scoped-travel-mem0/1"))
        if failed_tasks:
            raise SystemExit(f"Incomplete tasks: {sorted(failed_tasks)}")


if __name__ == "__main__":
    main()
