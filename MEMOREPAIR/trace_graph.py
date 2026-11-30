"""Construct a provenance graph from a single session of recorded messages."""
from copy import deepcopy
import json
from pathlib import Path

from memorepair import Memory


ROLES = {"system", "developer", "user", "assistant", "tool"}
MESSAGE_FIELDS = ("role", "content", "name", "tool_call_id", "tool_calls")


class TraceGraph:
    """IDs identify immutable occurrences. Use a fresh instance per task/session."""

    def __init__(self):
        self._messages = {}
        self._calls = {}
        self._edges = []
        self._unresolved = {}

    def record(self, message, *, key=None, context_ids=None, full_history_declared=False):
        """context_ids is the complete observed message input of this invocation.
        None means unavailable. Empty means the caller observed an empty context.
        """
        if not isinstance(message, dict) or message.get("role") not in ROLES:
            raise ValueError("Expected a chat message with a supported role")
        role = message["role"]
        if "content" not in message and not message.get("tool_calls"):
            raise ValueError("Each message needs content or tool_calls")
        if key is None:
            index = len(self._messages) + 1
            key = f"m{index}"
            while key in self._messages:
                index += 1
                key = f"m{index}"
        if not isinstance(key, str) or not key or key in self._messages:
            raise ValueError(f"Invalid or duplicate artifact ID: {key!r}")
        edges = []
        unknown = []
        if context_ids is not None:
            if not isinstance(context_ids, (tuple, list)):
                raise ValueError("context_ids must be a list of earlier artifact IDs")
            for parent in dict.fromkeys(context_ids):
                if parent not in self._messages:
                    raise ValueError(f"{key} references missing or forward input {parent}")
                relation = "declared_full_history" if full_history_declared else "in_context"
                edges.append((parent, key, relation))
        elif role == "assistant":
            unknown.append("model input context unavailable")

        calls = message.get("tool_calls", [])
        if not isinstance(calls, list) or (calls and role != "assistant"):
            raise ValueError("tool_calls must be a list on an assistant message")
        call_ids = []
        for call in calls:
            call_id = call.get("id") if isinstance(call, dict) else None
            if not isinstance(call_id, str) or not call_id or call_id in self._calls or call_id in call_ids:
                raise ValueError(f"Missing or duplicate tool call ID: {call_id!r}")
            call_ids.append(call_id)
        if role == "tool":
            parent = self._calls.get(message.get("tool_call_id"))
            if parent is None:
                unknown.append("tool invocation unavailable")
            else:
                edges.append((parent, key, "tool_result"))
        self._messages[key] = deepcopy({k: message[k] for k in MESSAGE_FIELDS if k in message})
        self._edges.extend(edges)
        self._calls.update(dict.fromkeys(call_ids, key))
        if unknown:
            self._unresolved[key] = unknown
        return key

    def invoke(self, context_ids, complete, *, key=None):
        """The same snapshot goes to the model and into the output's provenance."""
        snapshot = list(context_ids)
        messages = [deepcopy(self._messages[parent]) for parent in snapshot]
        result = complete(messages)
        if not isinstance(result, dict) or result.get("role") != "assistant":
            raise ValueError("Completion must return an assistant message")
        return self.record(result, key=key, context_ids=snapshot)

    def message(self, key):
        return deepcopy(self._messages[key])

    def export(self):
        return {"nodes": [{"id": k, **deepcopy(m)} for k, m in self._messages.items()],
                "edges": [{"source": p, "target": k, "evidence": reason}
                          for p, k, reason in self._edges],
                "unresolved": deepcopy(self._unresolved)}

    def to_memory(self):
        """Materialize observed message inputs as conservative influence candidates."""
        if self._unresolved:
            raise ValueError("Incomplete trace; inspect unresolved artifacts before repair")
        parents = {k: {} for k in self._messages}
        for source, target, _ in self._edges:
            parents[target][source] = None
        memory = Memory()
        for key, message in self._messages.items():
            kind = "cache" if message["role"] == "tool" else "record"
            memory.add(key, kind, message, parents[key])
        return memory


def _load_exchanges(exchanges):
    """Replay exact request/response pairs. Stable IDs join repeated input versions."""
    if not isinstance(exchanges, list) or not exchanges:
        raise ValueError("Expected a nonempty exchanges list")
    graph = TraceGraph()
    known = set()
    for index, exchange in enumerate(exchanges, 1):
        try:
            inputs = exchange["request"]["messages"]
            if not isinstance(inputs, list):
                raise ValueError("request.messages must be a list")
            context = []
            for row in inputs:
                key = row["id"]
                if not isinstance(key, str) or not key:
                    raise ValueError("Snapshot messages require stable IDs")
                message = {k: row[k] for k in MESSAGE_FIELDS if k in row}
                if key not in known:
                    graph.record(message, key=key)
                    known.add(key)
                elif graph.message(key) != message:
                    raise ValueError(f"Conflicting versions under ID {key}")
                context.append(key)
            result = exchange["response"]["choices"][0]["message"]
            output = graph.invoke(context, lambda _: result, key=exchange["output_id"])
            known.add(output)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid exchange {index}: {exc}") from exc
    return graph


def load_trace(path, *, full_history=False):
    """Import ordered messages or JSONL rows. No chronological-edge heuristic."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    else:
        payload = json.loads(raw)
        if isinstance(payload, dict) and "exchanges" in payload:
            if full_history:
                raise ValueError("Full history mode is unnecessary for request snapshots")
            return _load_exchanges(payload["exchanges"])
        rows = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty message list, or JSONL containing one message per row")
    graph = TraceGraph()
    history = []
    for index, row in enumerate(rows, 1):
        try:
            context = row.get("context_ids")
            declared = full_history and context is None and row.get("role") == "assistant"
            if declared:
                context = history
            key = graph.record(row, key=row.get("id"), context_ids=context,
                               full_history_declared=declared)
            history.append(key)
        except (AttributeError, ValueError, TypeError) as exc:
            raise ValueError(f"Invalid trace row {index}: {exc}") from exc
    return graph
