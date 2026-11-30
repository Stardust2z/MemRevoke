"""Versioned artifact writes with auditable field reads and separate text evidence."""
from copy import deepcopy
import hashlib
import json
import re
from urllib.parse import quote

from memorepair import KINDS, Memory


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def token(key):
    return key.replace("~", "~0").replace("/", "~1")


def at(value, path):
    """JSON Pointer. An empty path selects the whole value."""
    if not isinstance(path, str) or (path and not path.startswith("/")):
        raise ValueError(f"Invalid JSON pointer {path!r}")
    for part in path.split("/")[1:]:
        if re.search("~(?![01])", part):
            raise ValueError(f"Invalid JSON pointer escape in {path!r}")
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch("0|[1-9][0-9]*", part):
                raise ValueError(f"Invalid list index {part}")
            value = value[int(part)]
        elif isinstance(value, dict):
            value = value[part]
        else:
            raise ValueError(f"Cannot traverse {path!r}")
    return value


class ArtifactGraph:
    """One task/run. An operation is committed only after all evidence validates."""

    def __init__(self):
        self._events = {}
        self._revisions = {}

    def _event(self, key, kind, operation, location, mode):
        if not isinstance(key, str) or not key or kind not in KINDS:
            raise ValueError("Expected an artifact key and supported kind")
        rev = self._revisions.get(key, 0) + 1
        return dict(ref=f"{quote(key, safe='')}@{rev}", key=key, revision=rev, kind=kind,
                    operation=operation, location=location, mode=mode,
                    reads=[], context=[], groups=[])

    def value(self, ref, path=""):
        return deepcopy(at(self._events[ref]["content"], path))

    def source(self, key, content, location, *, unknown=False, kind="record"):
        event = self._event(key, kind, "import", location, "unknown" if unknown else "source")
        event["content"] = content
        return self.ingest(event)

    def compute(self, key, fields, *, operation, location, kind="cache"):
        """Callbacks use read(ref, pointer) for data AND control/lookup inputs."""
        event = self._event(key, kind, operation, location, "program")
        content = {}
        for name, evaluate in fields.items():
            def read(ref, pointer=""):
                value = self.value(ref, pointer)
                witness = dict(source=ref, path=pointer, target="/" + token(name),
                               sha256=digest(value))
                if witness not in event["reads"]:
                    event["reads"].append(witness)
                return value
            content[name] = evaluate(read)
        event["content"] = content
        return self.ingest(event)

    def text(self, key, content, context, *, location, groups=(), kind="summary",
             operation="generate", matcher=None):
        """context lists exactly supplied artifact fields (source, path)."""
        event = self._event(key, kind, operation, location, "text")
        event.update(content=content, context=list(context), groups=list(groups))
        if matcher is not None:
            self._match(event, matcher)
        return self.ingest(event)

    def generate(self, key, context, generate, *, location, matcher=None, kind="summary"):
        """Use the SAME version/field selection to supply a generator and log exposure."""
        context = deepcopy(list(context))
        packet = [dict(item, value=self.value(item["source"], item["path"]))
                  for item in context]
        content = generate(packet)
        return self.text(key, content, context, location=location, matcher=matcher, kind=kind)

    def match_text(self, matcher):
        """Enrich previously unmatched text writes without modifying the recorded graph."""
        result = ArtifactGraph()
        for original in self._events.values():
            event = deepcopy(original)
            if event["mode"] == "text" and event["context"] and not event["groups"]:
                result._match(event, matcher)
            result.ingest(event)
        return result

    @staticmethod
    def _validate_group(group, content, exposed):
        target = at(content, group["target"])
        claim = group["claim"]
        if not isinstance(target, str) or not isinstance(claim, str) or not claim.strip() or claim not in target:
            raise ValueError("Claim must occur in the target field")
        if not isinstance(group["members"], list) or not group["members"]:
            raise ValueError("Empty support group")
        for item in group["members"]:
            pair = item["source"], item["path"]
            if pair not in exposed:
                raise ValueError("Citation outside supplied context")
            value = exposed[pair]
            excerpt = item["quote"]
            if not isinstance(value, str) or not isinstance(excerpt, str) or not excerpt.strip() or excerpt not in value:
                raise ValueError("Citation must occur verbatim in the source field")

    def _match(self, event, matcher):
        exposed = {(i["source"], i["path"]): self.value(i["source"], i["path"]) for i in event["context"]}
        packet = [dict(source=k, path=p, value=v) for (k, p), v in exposed.items()]
        groups = matcher(deepcopy(event["content"]), deepcopy(packet))
        if not isinstance(groups, list):
            raise ValueError("Matcher must return a list of proposed groups")
        event["groups"] = []
        event["matcher"] = getattr(matcher, "model", "callback")
        event["rejected_groups"] = []
        for index, group in enumerate(groups):
            try:
                self._validate_group(group, event["content"], exposed)
            except (KeyError, IndexError, ValueError, TypeError) as error:
                event["rejected_groups"].append(dict(index=index, reason=str(error), proposal=group))
            else:
                event["groups"].append(group)

    def ingest(self, event):
        """Replay a trusted write log. Digest checks establish consistency, not authenticity."""
        event = deepcopy(event)
        expected = self._event(event["key"], event["kind"], event["operation"],
                               event["location"], event["mode"])
        ref = event["ref"]
        if (expected["ref"] != ref or type(event["revision"]) is not int
                or event["revision"] != expected["revision"]):
            raise ValueError(f"Unexpected version {ref}")
        for key in ("operation", "location"):
            if not isinstance(event[key], str) or not event[key].strip():
                raise ValueError(f"Missing {key}")
        mode = event["mode"]
        if mode not in {"source", "unknown", "program", "text"}:
            raise ValueError(f"Unknown write mode {mode}")
        reads, context, groups = (event[k] for k in ("reads", "context", "groups"))
        if not all(isinstance(items, list) for items in (reads, context, groups)):
            raise ValueError("Expected lists of evidence")
        if (mode != "program" and reads) or (mode != "text" and (groups or context)):
            raise ValueError("Evidence incompatible with write mode")
        content = event["content"]
        digest(content)
        for item in reads:
            at(content, item["target"])
            if digest(self.value(item["source"], item["path"])) != item["sha256"]:
                raise ValueError("Field read digest mismatch")
        exposed = {}
        for item in context:
            ref_path = item["source"], item["path"]
            exposed[ref_path] = self.value(*ref_path)
        for group in groups:
            self._validate_group(group, content, exposed)
        self._events[ref] = event
        self._revisions[event["key"]] = event["revision"]
        return ref

    def export(self):
        edges = []
        for ref, event in self._events.items():
            for read in event["reads"]:
                edges.append(dict(read, destination=ref, evidence="field_read",
                                  location=event["location"], operation=event["operation"]))
            for index, group in enumerate(event["groups"]):
                for member in group["members"]:
                    edges.append(dict(member, destination=ref, evidence="text_support",
                                      target=group["target"], claim=group["claim"],
                                      group=f"{ref}:{index}", location=event["location"]))
        return {"schema": "artifact-writes/1", "writes": deepcopy(list(self._events.values())),
                "edges": deepcopy(edges)}

    @classmethod
    def replay(cls, bundle):
        if bundle.get("schema") != "artifact-writes/1" or not isinstance(bundle.get("writes"), list):
            raise ValueError("Expected artifact-writes/1 bundle")
        graph = cls()
        for index, event in enumerate(bundle["writes"]):
            try:
                graph.ingest(event)
            except (ValueError, KeyError, IndexError, TypeError) as error:
                raise ValueError(f"Invalid write {index}: {error}") from error
        if "edges" in bundle and bundle["edges"] != graph.export()["edges"]:
            raise ValueError("Stored edges differ from replayed evidence")
        return graph

    def to_memory(self, *, include_text=False):
        """Project this historical run into Memory, keyed by immutable version IDs.
        Text groups are flattened only for withdrawal; they are not repair prerequisites.
        """
        memory = Memory()
        for ref, event in self._events.items():
            parents = [r["source"] for r in event["reads"]]
            if include_text:
                for group in event["groups"]:
                    parents.extend(m["source"] for m in group["members"])
            memory.add(ref, event["kind"], event["content"], dict.fromkeys(parents))
        return memory
