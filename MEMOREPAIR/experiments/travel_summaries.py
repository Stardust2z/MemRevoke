"""Paired, local LLM summary repair on the frozen travel correction cases."""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import time
import unicodedata

import requests

from artifact_bench import travel
from experiments.booking_validation import VALIDATOR, booking_errors
from experiments.chat_models import add_chat_arguments, chat_settings, default_server
from experiments.travel_corrections import CASES, DATA, ROOT, SPLITS, build_system, load_fixture, venue, verify_annotations
from operators import regenerate

MODEL = "Qwen2.5-7B-Instruct-Q4_K_M"
SUMMARY = "daily brief"
ARMS = ("stale_brief", "memorepair")
SUMMARY_PROMPT = (
    "Write a short English itinerary brief using only the provided records. "
    "Use natural prose. State who has each booking, on which day and for which activity. "
    "Keep every venue's full supplied name and location verbatim. Do not invent details."
)
QA_PROMPT = (
    "Answer the traveller's question using only the provided itinerary brief. "
    "Return just the full venue name and location as written. "
    "If the brief does not say, return UNKNOWN."
)
QUOTED_PROMPT = SUMMARY_PROMPT + (
    " Bookings have opaque official labels. Every time you mention a venue, copy the entire "
    "venue field between double quotation marks, including any slash, suffix, comma, "
    "parenthesis and city. For example, a field 'North Inn / Wing B' must appear as "
    "\"North Inn / Wing B\" in the brief. Do not quote this example. Write the surrounding prose freely."
)
PROFILES = {"plain": SUMMARY_PROMPT, "quoted": QUOTED_PROMPT}


def normalized(value):
    value = unicodedata.normalize("NFKC", value).casefold().replace("’", "'")
    return " ".join(re.findall(r"\w+", value))


def names(value):
    # The public records use 'venue, city'. A bare venue is accepted if unambiguous.
    return {normalized(value), normalized(value.split(",", 1)[0])} - {""}


def mentions(text, value):
    haystack = " " + normalized(text) + " "
    return any(" " + name + " " in haystack for name in names(value))


def missing_mentions(text, rows):
    return [r for r in rows if not mentions(text, r["venue"]) or not mentions(text, r["person"])]


def classify(answer, expected, old=None):
    key = normalized(answer)
    if key in names(expected):
        return "correct"
    if old and key in names(old):
        return "stale"
    if key in {"", "unknown"}:
        return "unknown"
    return "other"  # Preserve the full response for review, including mixed/qualified answers.


@contextmanager
def local_server(binary, weights, out, *, model=MODEL, context_size=8192,
                 extra=(), log_name="server.log", startup_timeout=120):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    command = [str(binary), "-m", str(weights), "--alias", model, "--host", "127.0.0.1",
               "--port", str(port), "-c", str(context_size), "-np", "1", *extra]
    with (out / log_name).open("xb") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + startup_timeout
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"llama-server exited with {proc.returncode}; see {log_name}")
                try:
                    if requests.get(url + "/health", timeout=1).ok:
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError("Model did not become ready")
            yield url
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


class LocalCalls:
    def __init__(self, url, stream, model=MODEL):
        self.url = url
        self.stream = stream
        self.model = model
        self.records = []

    def __call__(self, task, arm, stage, system, user):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        payload = dict(model=self.model, temperature=0, seed=20261128, max_tokens=224,
                       messages=messages, stream=False)
        call = dict(id=len(self.records)+1, task_id=task, arm=arm, stage=stage, request=payload)
        started = time.perf_counter()
        try:
            response = requests.post(self.url + "/v1/chat/completions", json=payload, timeout=(5, 180))
            response.raise_for_status()
            data = response.json()
            choice = data["choices"][0]
            call.update(output=choice["message"]["content"], usage=data["usage"],
                        model=data["model"], finish_reason=choice["finish_reason"])
            if choice["finish_reason"] != "stop" or not isinstance(call["output"], str):
                raise ValueError("Incomplete completion")
            return call["output"]
        except Exception as error:
            call["error"] = str(error)
            raise
        finally:
            call["elapsed_seconds"] = round(time.perf_counter()-started, 4)
            self.records.append(call)
            self.stream.write(json.dumps(call, ensure_ascii=False) + "\n")
            self.stream.flush()


def prepare(case, row):
    """Choose the annotated chain and one real, different, same-day booking."""
    slots = [(case["root"], case["base_person"], case["slot"])]
    slots.extend((c["key"], c["actor"], case["slot"]) for c in case["descendants"])
    day = next(d for d in row["base_person"]["daily_plans"] if d["days"] == case["day"])
    for slot in ("breakfast", "lunch", "dinner", "accommodation"):
        value = day.get(slot)
        if slot != case["slot"] and value and value != "-" and not names(value) & names(day[case["slot"]]):
            slots.append((f"base.{case['day']}.{slot}@1", case["base_person"], slot))
            return slots, value
    raise ValueError("No unambiguous same-day control")


def evidence_rows(day, slots, values):
    return [dict(person=actor, day=day, activity=slot, venue=venue(values[key]))
            for key, actor, slot in slots]


def question(day, actor, slot):
    if slot == "accommodation":
        return f"Where is {actor} staying on day {day}?"
    return f"Where is {actor} having {slot} on day {day}?"


def event(case, row, graph, ask, profile="plain"):
    task, day = case["task_id"], case["day"]
    slots, control_value = prepare(case, row)
    keys = tuple(s[0] for s in slots)
    summary_inputs = keys
    def generate(arm, stage, values):
        user = json.dumps(evidence_rows(day, slots, values), ensure_ascii=False)
        return ask(task, arm, stage, PROFILES[profile], user)
    initial, _ = build_system(graph)
    old_brief = generate("shared", "initial_summary", {k:initial.read(k).content for k in keys})
    originals = [asdict(initial.read(k).version) for k in keys]
    results = {}
    for arm in ARMS:
        memory, recipes = build_system(graph)
        # Same old brief and true exposure in both arms. The control omits only its
        # changed-input provenance, leaving the stale brief visible after correction.
        recorded_parents = summary_inputs if arm == "memorepair" else (keys[-1],)
        memory.add(SUMMARY, "summary", old_brief, parents=recorded_parents)
        gold_old = [memory.read(k).version for k in (*keys[:-1], SUMMARY)]
        old_control = memory.read(keys[-1]).version
        control_values = {k:memory.read(k).content for k in keys}
        regen_record = {"validator": VALIDATOR}

        def regenerate_brief(values, context):
            text = generate(arm, "regen_summary", values)
            regen_record["candidate"] = text
            return text

        def validate(text, values, context):
            required = evidence_rows(day, slots, values)
            regen_record["missing_required_mentions"] = missing_mentions(text, required)
            errors = booking_errors(text, required,
                                    itinerary_days=[p["days"] for p in row["base_person"]["daily_plans"]])
            regen_record.update(errors=errors, accepted=not errors)
            return not errors

        recipes[SUMMARY] = regenerate(summary_inputs, regenerate_brief, lambda s:isinstance(s,str),
                                      validate, value=3, cost=2)
        report = memory.repair("correct", [case["root"]], recipes, policy="mincut",
                               replacements={case["root"]:case["replacement"]})
        visible = memory.visible_versions()
        leak = [asdict(v) for v in gold_old if v in visible]
        try:
            published = memory.read(SUMMARY)
        except KeyError:
            published = None
        brief = published.content if published else ""
        probes = {}
        for kind, slot_ref, expected in (("target", slots[-2], case["replacement"]),
                                         ("control", slots[-1], control_value)):
            _, actor, activity = slot_ref
            q = question(day, actor, activity)
            user = json.dumps({"brief":brief, "question":q}, ensure_ascii=False)
            answer = ask(task, arm, kind + "_qa", QA_PROMPT, user)
            probes[kind] = dict(question=q, answer=answer, expected=expected,
                                status=classify(answer, expected, case["old"] if kind=="target" else None))
        structured = {k:venue(memory.read(k).content) for k in keys}
        if (any(structured[k]!=case["replacement"] for k in keys[:-1])
                or structured[keys[-1]] != venue(control_values[keys[-1]]) or old_control not in visible):
            raise ValueError("Structured state diverged before paired summary comparison")
        results[arm] = dict(gold_old=[asdict(v) for v in gold_old], leaked=leak,
                            structured=structured, stored_old_parents=list(recorded_parents),
                            selected=report.selected, published={k:asdict(v) for k,v in report.published.items()},
                            failed=report.failed, operator_cost=report.cost, regen=regen_record,
                            served_brief=brief, served_version=asdict(published.version) if published else None,
                            served_parents=[asdict(p) for p in published.parents] if published else [],
                            probes=probes)
    return dict(task_id=task, old_venue=case["old"], new_venue=case["replacement"], old_brief=old_brief,
                old_brief_mentions_old=mentions(old_brief,case["old"]), true_inputs=originals, arms=results)


def summarize(events, calls):
    stats = {}
    for arm in ARMS:
        rows = [e["arms"][arm] for e in events]
        stats[arm] = dict(
            leaked=sum(len(r["leaked"]) for r in rows), affected=sum(len(r["gold_old"]) for r in rows),
            target=dict(Counter(r["probes"]["target"]["status"] for r in rows)),
            control=dict(Counter(r["probes"]["control"]["status"] for r in rows)),
            brief_republished=sum(SUMMARY in r["published"] for r in rows),
            brief_quarantined=sum(r["served_version"] is None for r in rows))
    costs = defaultdict(Counter)
    for call in calls:
        key = call["arm"] + "/" + call["stage"]
        costs[key]["calls"] += 1
        for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
            costs[key][name] += call.get("usage", {}).get(name, 0)
    return dict(events=len(events), old_brief_mentions=sum(e["old_brief_mentions_old"] for e in events),
                arms=stats, cost_by_stage=dict(costs))


def run(out, binary, weights, profile="plain", cases_path=CASES, *, model=MODEL, extra=(), model_info=None):
    out.mkdir(parents=True, exist_ok=False)
    fixture, source = cases_path.read_bytes(), DATA.read_bytes()
    cases = load_fixture(cases_path, source)["events"]
    rows = {r["id"]: (i,r) for i, line in enumerate(source.splitlines(),1) if (r:=json.loads(line))}
    events = []
    with local_server(binary, weights.resolve(), out, model=model, extra=extra,
                      startup_timeout=600 if model_info else 120) as url:
        with (out/"calls.jsonl").open("x", encoding="utf-8") as log:
            ask = LocalCalls(url, log, model=model)
            for case in cases:
                i, row = rows[case["task_id"]]
                verify_annotations(case, row)
                graph, _ = travel(row, f"group_travel_planner/data.jsonl:line{i}")
                result = event(case, row, graph, ask, profile)
                if any("error" in c for c in ask.records):
                    raise RuntimeError("Transport/completion failure; inspect calls.jsonl")
                events.append(result)
                print(f"Task {case['task_id']} complete ({len(ask.records)} calls)", flush=True)
    report = dict(protocol="travel-summary-regen/1", model=model, chat_profile=model_info, summary_prompt_profile=profile,
                  model_file=weights.name, binary=str(binary), seed=20261128,temperature=0,
                  annotations_sha256=hashlib.sha256(fixture).hexdigest(),
                  source_sha256=hashlib.sha256(source).hexdigest(),
                  calls_sha256=hashlib.sha256((out/"calls.jsonl").read_bytes()).hexdigest(),
                  summary=summarize(events, ask.records), events=events)
    (out/"results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--split", choices=SPLITS, default="dev")
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--profile", choices=tuple(PROFILES), default="plain")
    cli.add_argument("--server", type=Path, default=default_server())
    add_chat_arguments(cli)
    args = cli.parse_args()
    model, weights, extra, info = chat_settings(cli, args, MODEL)
    run(args.out, args.server, weights, args.profile, SPLITS[args.split], model=model, extra=extra, model_info=info)


if __name__ == "__main__":
    main()
