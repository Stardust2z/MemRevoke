"""CLI for live chat tracing and offline provenance graph reconstruction."""
import argparse
import json
import os
from pathlib import Path

import requests

from trace_graph import TraceGraph, load_trace


def write_graph(graph, path):
    document = json.dumps(graph.export(), ensure_ascii=False, indent=2)
    if path is None:
        print(document)
    else:
        with Path(path).open("x", encoding="utf-8") as output:
            output.write(document + "\n")


def live_chat(trace_path, complete, read_line=input, emit=print):
    graph = TraceGraph()
    history = []
    with Path(trace_path).open("x", encoding="utf-8") as log:
        def persist(key, context=None):
            row = {"id": key, **graph.message(key)}
            if context is not None:
                row["context_ids"] = context
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
        while True:
            try:
                prompt = read_line("你> ")
            except EOFError:
                break
            if prompt == "/exit":
                break
            if not prompt.strip():
                continue
            user = graph.record({"role": "user", "content": prompt})
            persist(user)
            history.append(user)
            assistant = graph.invoke(history, complete)
            persist(assistant, history)
            history.append(assistant)
            emit(graph.message(assistant).get("content"))
    return graph


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    offline = sub.add_parser("import", help="build from JSON/JSONL")
    offline.add_argument("trace")
    offline.add_argument("--full-history", action="store_true",
                         help="caller confirms each model turn received all prior rows without truncation")
    chat = sub.add_parser("chat", help="chat with a compatible completions endpoint")
    chat.add_argument("--endpoint", required=True, help="full /v1/chat/completions URL")
    chat.add_argument("--model", required=True)
    chat.add_argument("--trace", required=True, help="new JSONL file; /exit ends the session")
    for mode in (offline, chat):
        mode.add_argument("--out", help="new graph JSON file; defaults to stdout")
    args = cli.parse_args()
    if args.command == "import":
        graph = load_trace(args.trace, full_history=args.full_history)
    else:
        def complete(messages):
            headers = {}
            if token := os.environ.get("MEMOREPAIR_CHAT_TOKEN"):
                headers["Authorization"] = f"Bearer {token}"
            response = requests.post(args.endpoint, json={"model": args.model, "messages": messages},
                                     headers=headers, timeout=(10, 120))
            response.raise_for_status()
            return response.json()["choices"][0]["message"]
        graph = live_chat(args.trace, complete)
    write_graph(graph, args.out)


if __name__ == "__main__":
    main()
