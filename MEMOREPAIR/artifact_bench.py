"""Evidence adapters for the public CoT sample and explicit travel join constraints."""
from collections import Counter
import json
import re

from artifact_graph import ArtifactGraph


def toolbench(task, trace, source, matcher=None):
    answer = trace["answer_generation"]
    if answer["query"].strip() != task["query"].strip():
        raise ValueError("Query ID matched different task text")
    graph = ArtifactGraph()
    results = {}
    for attempt, run in enumerate(trace["trys"]):
        action = None
        for index, node in enumerate(run["chain"]):
            location = f"{source}#/trys/{attempt}/chain/{index}"
            if node["node_type"] == "Action":
                action = node["description"]
                continue
            if node["node_type"] != "Action Input" or action is None:
                continue
            if action != "Finish" and "observation" in node:
                key = f"try{attempt}.step{index}"
                # This cache copy is executed here; the original API internals are opaque.
                raw = graph.source(key + ".call", {"api": action, "arguments": node["description"],
                                                   "observation": node["observation"]}, location,
                                   unknown=True)
                cache = graph.compute(key + ".cache", {
                    "result": lambda read: read(raw, "/observation")},
                    operation="materialize logged observation", location=location + "/observation")
                results.setdefault((action, node["observation"]), []).append(cache)
            action = None

    # Training prefixes end with the target message. Only matching tool payloads
    # before the corresponding Finish target constitute recorded exposure here.
    final = answer.get("final_answer")
    matched = False
    for index, messages in enumerate(answer.get("train_messages", [])):
        if not final or not messages:
            continue
        call = messages[-1].get("function_call") or {}
        if call.get("name") != "Finish":
            continue
        try:
            args = json.loads(call["arguments"])
        except (KeyError, ValueError):
            continue
        try:
            final_text = json.loads(final).get("final_answer")
        except (ValueError, AttributeError):
            final_text = final
        if not final_text or final_text != args.get("final_answer"):
            continue
        context = []
        for message in messages[:-1]:
            if message.get("role") != "function":
                continue
            candidates = results.get((message.get("name"), message.get("content")), [])
            if len(candidates) == 1:
                context.append(dict(source=candidates[0], path="/result"))
        # A projection to the tool-result part of the recorded prompt.
        graph.text("final", final_text, context, operation="import Finish (tool-result evidence only)",
                   location=f"{source}#/answer_generation/train_messages/{index}", matcher=matcher)
        matched = True
        break
    if final and not matched:
        graph.source("final", final, source + "#/answer_generation/final_answer", unknown=True)
    return graph, {"upstream_valid": answer["valid_data"], "matched_finish": matched,
                   "tool_cache_count": sum(map(len, results.values()))}


DAYS = dict(zip("first second third fourth fifth sixth seventh eighth ninth tenth".split(), range(1, 11)))
SLOTS = ("breakfast", "lunch", "dinner", "accommodation")
DAY = r"(?:(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)[ -]day|day (\d+))"
SLOT = "(" + "|".join(SLOTS) + ")"
GRAMMARS = (
    re.compile(r"For (?:my )?" + SLOT + r" on (?:the )?" + DAY + r", I'd like to join (?P<who>[A-Za-z]+)\."),
    re.compile(r"For my " + DAY + " " + SLOT + r", I'd like to join (?P<who>[A-Za-z]+)\."),
    re.compile(r"On (?:the )?" + DAY + r", I'd like to join (?P<who>[A-Za-z]+) for " + SLOT + r"\."),
)


def parse_join(line):
    match = next((m for rule in GRAMMARS if (m := rule.fullmatch(line))), None)
    if match is None:
        return None
    values = match.groups()
    day = next((DAYS[v] for v in values if v in DAYS), None)
    if day is None:
        day = next(int(v) for v in values if v and v.isdecimal())
    return match["who"], day, next(v for v in values if v in SLOTS)


def travel(row, source):
    graph = ArtifactGraph()
    counts = Counter()
    known = {}
    base = row["base_person"]
    # Persist each slot as a separate input version to avoid unrelated withdrawals.
    for index, plan in enumerate(base["daily_plans"]):
        day = int(plan["days"])
        for slot in SLOTS:
            value = plan.get(slot)
            if value and value != "-":
                ref = graph.source(f"base.{day}.{slot}", value,
                                   f"{source}#/base_person/daily_plans/{index}/{slot}")
                known[base["name"], day, slot] = (ref, "")
    for turn, question in enumerate(row["questions"]):
        actor = re.search(r"(?m)^I am ([A-Za-z]+)\.", question)
        # Each question describes a new person's plan. Supersede earlier slots
        # of the same actor when a fresh plan is requested.
        if actor:
            actor = actor[1]
            known = {k: v for k, v in known.items() if k[0] != actor}
        for index, line in enumerate(question.splitlines()):
            if "like to join " not in line:
                continue
            instruction = parse_join(line.strip())
            if not actor or not instruction:
                counts["unsupported_join"] += 1
                continue
            peer, day, slot = instruction
            if (peer, day, slot) not in known:
                counts["missing_peer_slot"] += 1
                continue
            location = f"{source}#/questions/{turn} (line {index + 1})"
            request = graph.source(f"turn{turn}.line{index}", line, location)
            def resolve(read):
                # Re-parse the actually read instruction and look up its selected slot.
                person, which_day, which_slot = parse_join(read(request).strip())
                return read(*known[person, which_day, which_slot])
            key = f"plan.{actor}.{day}.{slot}"
            ref = graph.compute(key, {"value": resolve}, operation="execute explicit join",
                                location=location)
            # Base inputs are scalar; derived plan artifacts wrap that scalar in /value.
            known[actor, day, slot] = (ref, "/value")
            counts["executed_join"] += 1
    return graph, dict(counts)
