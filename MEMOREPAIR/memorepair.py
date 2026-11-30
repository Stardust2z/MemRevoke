"""Single-process reference implementation of MemoRepair Algorithm 1."""
from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock, RLock
from typing import Callable

from selection import Candidate, number, select


@dataclass(frozen=True)
class Version:
    key: str
    revision: int


@dataclass(frozen=True)
class Artifact:
    version: Version
    kind: str
    content: object
    parents: tuple[Version, ...]


@dataclass(frozen=True)
class Recipe:
    """A plan for the current event. inputs names exactly the support to supply."""
    inputs: tuple[str, ...]
    build: Callable
    validate: Callable
    value: float = 1
    cost: float = 1
    # Optional operator-owned partitions for a neural skill only.
    forget: tuple = ()
    reference: tuple = ()


@dataclass
class Report:
    withdrawn: set = field(default_factory=set)
    modes: dict = field(default_factory=dict)
    selected: list = field(default_factory=list)
    published: dict = field(default_factory=dict)
    failed: dict = field(default_factory=dict)
    cost: float = 0


KINDS = {"record", "cache", "summary", "prompt", "chain", "neural"}


class Memory:
    def __init__(self, interface=None):
        self._visible = {}
        self._archive = {}
        self._latest = {}
        self._semantic = set()
        self._interface = deepcopy(interface)
        self._writer = Lock()
        self._state = RLock()

    def _fresh(self, key, kind, content, parents):
        version = Version(key, self._latest.get(key, 0) + 1)
        self._latest[key] = version.revision
        return Artifact(version, kind, deepcopy(content), tuple(parents))

    def _publish(self, artifact):
        self._archive[artifact.version] = artifact
        self._visible[artifact.version.key] = artifact

    def add(self, key, kind, content, parents=()):
        with self._writer, self._state:
            if kind not in KINDS or key in self._latest:
                raise ValueError("Unknown artifact kind or reused logical ID")
            support = [self._visible[p].version for p in parents]
            node = self._fresh(key, kind, content, support)
            self._publish(node)
            return node.version

    def link_semantic(self, left, right):
        with self._writer, self._state:
            self._semantic.add((self._visible[left].version, self._visible[right].version))

    def read(self, key):
        with self._state:
            return deepcopy(self._visible[key])

    def visible_versions(self):
        with self._state:
            return {node.version for node in self._visible.values()}

    def repair(self, event, roots, recipes, *, replacements=None, interface=None,
               tradeoff=1, policy="mincut"):
        """Callbacks receive only declared input values plus current interface.
        Neural callbacks additionally receive explicit forget and reference partitions.
        Writers serialize; readers see withdrawal and publication as atomic batches.
        """
        roots = set(roots)
        replacements = {} if replacements is None else replacements
        if event not in {"delete", "correct", "migrate"} or not roots:
            raise ValueError("Invalid event or empty root set")
        if set(replacements) != (roots if event == "correct" else set()):
            raise ValueError("Correction requires a fresh value for each root")
        if (event == "migrate") != (interface is not None):
            raise ValueError("Supply the new interface for migration only")
        select({}, tradeoff, policy)
        for recipe in recipes.values():
            number(recipe.cost)
            number(recipe.value)
        with self._writer:
            with self._state:
                old = self._visible.copy()
                if not roots.issubset(old):
                    raise KeyError("Event root is not visible")
                children = {}
                for key, node in old.items():
                    for parent in node.parents:
                        children.setdefault(parent, []).append(key)
                affected = set(roots)
                pending = list(roots)
                while pending:
                    for child in children.get(old[pending.pop()].version, ()):
                        if child not in affected:
                            affected.add(child)
                            pending.append(child)
                report = Report(withdrawn={old[k].version for k in affected})
                for key in affected:
                    del self._visible[key]
                for key, value in replacements.items():
                    self._publish(self._fresh(key, old[key].kind, value, ()))
                if event == "migrate":
                    self._interface = deepcopy(interface)
                retained = self._visible.copy()

            descendants = affected - roots
            candidates = {}
            for key in sorted(descendants):
                recipe = recipes.get(key)
                kind = old[key].kind
                if recipe is None or (kind == "neural" and not (recipe.forget and recipe.reference)):
                    report.modes[key] = "remove"
                    continue
                mode = {"record": "recompute", "cache": "recompute", "neural": "param"}
                report.modes[key] = mode.get(kind, "regen")
                requires = tuple(p for p in recipe.inputs if p in descendants)
                available = all(p in retained or p in descendants for p in recipe.inputs)
                candidates[key] = Candidate(requires, recipe.value, recipe.cost, available)
            report.selected = select(candidates, tradeoff, policy)
            staged = {}
            for key in report.selected:
                recipe = recipes[key]
                if any(p not in staged for p in candidates[key].requires):
                    report.failed[key] = "required successor failed"
                    continue
                inputs = {p: staged[p] if p in staged else retained[p] for p in recipe.inputs}
                values = {p: deepcopy(node.content) for p, node in inputs.items()}
                context = {"interface": deepcopy(self._interface)}
                if report.modes[key] == "param":
                    context.update(forget=deepcopy(recipe.forget), reference=deepcopy(recipe.reference))
                report.cost += recipe.cost
                try:
                    content = recipe.build(deepcopy(values), deepcopy(context))
                    if recipe.validate(deepcopy(content), values, context) is not True:
                        raise ValueError("validation rejected successor")
                    staged[key] = self._fresh(key, old[key].kind, content,
                                              [node.version for node in inputs.values()])
                except Exception as error:
                    report.failed[key] = f"{type(error).__name__}: {error}"
            with self._state:
                for key, node in staged.items():
                    self._publish(node)
                    report.published[key] = node.version
            return report
