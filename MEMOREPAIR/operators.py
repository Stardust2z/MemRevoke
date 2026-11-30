"""Adapters for trusted repair operators. Application validators define task semantics."""
from memorepair import Recipe


def replay(inputs, execute, *, value=1, cost=1):
    def consistent(result, evidence, context):
        return result == execute(evidence, context)

    return Recipe(tuple(inputs), execute, consistent, value, cost)


def regenerate(inputs, generate, schema, regression, *, sandbox=None, value=1, cost=1):
    """For chain skills supply a sandbox that executes the candidate on trusted fixtures."""
    def validate(result, evidence, context):
        if not schema(result) or not regression(result, evidence, context):
            return False
        return sandbox is None or sandbox(result, evidence, context) is True

    return Recipe(tuple(inputs), generate, validate, value, cost)


def parametric(inputs, train, evaluate, forget, reference, *,
               min_suppression, min_utility, value=1, cost=1):
    """train builds a new checkpoint; evaluate returns two fractions on held-out probes."""
    if not (0 <= min_suppression <= 1 and 0 <= min_utility <= 1):
        raise ValueError("Parametric thresholds must be fractions")

    def validate(checkpoint, evidence, context):
        suppression, utility = evaluate(checkpoint, evidence, context)
        return min_suppression <= suppression <= 1 and min_utility <= utility <= 1

    return Recipe(tuple(inputs), train, validate, value, cost, tuple(forget), tuple(reference))
