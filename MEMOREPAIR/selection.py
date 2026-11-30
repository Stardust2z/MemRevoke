"""Fixed-lambda maximum-weight predecessor closure (paper section 2.4)."""
from dataclasses import dataclass
from fractions import Fraction
import networkx as nx


@dataclass(frozen=True)
class Candidate:
    requires: tuple[str, ...]
    value: float
    cost: float
    available: bool = True


def number(value):
    result = Fraction(str(value))
    if result < 0:
        raise ValueError("Cost, value and lambda must be nonnegative")
    return result


def select(candidates, tradeoff=1, policy="mincut"):
    """Return a feasible execution order. Cycles and their consumers are blocked."""
    if policy not in {"mincut", "all", "remove", "greedy"}:
        raise ValueError(f"Unknown policy: {policy}")
    penalty = number(tradeoff)
    graph = nx.DiGraph()
    graph.add_nodes_from(candidates)
    blocked = set()
    profits = {}
    for key, item in candidates.items():
        profits[key] = number(item.value) - penalty * number(item.cost)
        if not item.available or set(item.requires).difference(candidates):
            blocked.add(key)
        graph.add_edges_from((parent, key) for parent in item.requires if parent in candidates)
    for group in nx.strongly_connected_components(graph):
        if len(group) > 1 or any(graph.has_edge(k, k) for k in group):
            blocked.update(group)
    pending = list(blocked)
    while pending:
        for child in graph.successors(pending.pop()):
            if child not in blocked:
                blocked.add(child)
                pending.append(child)
    graph.remove_nodes_from(blocked)
    order = list(nx.lexicographical_topological_sort(graph))
    if policy == "all":
        return order
    if policy == "remove" or not order:
        return []
    if policy == "greedy":
        # Prioritize executable positive-return nodes by value/cost.
        chosen = set()
        while True:
            ready = [k for k in order if k not in chosen and profits[k] > 0
                     and chosen.issuperset(graph.predecessors(k))]
            if not ready:
                break
            def ratio(key):
                cost = number(candidates[key].cost)
                return number(candidates[key].value) / cost if cost else float("inf")
            chosen.add(max(ready, key=ratio))
        return [key for key in order if key in chosen]
    source, sink = object(), object()
    network = nx.DiGraph()
    network.add_nodes_from([source, sink, *order])
    large = 1 + sum(abs(profits[key]) for key in order)
    for key in order:
        gain = profits[key]
        if gain > 0:
            network.add_edge(source, key, capacity=gain)
        elif gain < 0:
            network.add_edge(key, sink, capacity=-gain)
        for parent in graph.predecessors(key):
            network.add_edge(key, parent, capacity=large)
    _, (chosen, _) = nx.minimum_cut(network, source, sink)
    return [key for key in order if key in chosen]
