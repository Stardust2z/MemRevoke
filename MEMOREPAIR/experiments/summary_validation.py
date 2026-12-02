"""Measure false acceptance using labelled summaries of the frozen validation bookings."""
from collections import Counter

from experiments.travel_corrections import DATA, SPLITS, load_fixture
from experiments.booking_validation import booking_errors


def challenges(case):
    day, activity = case["day"], case["slot"]
    base = case["base_person"]
    child, = case["descendants"]
    control = case["control"]
    control_activity = control["key"].split(".")[-1].split("@")[0]
    facts = [
        dict(person=base, day=day, activity=activity, venue=case["replacement"]),
        dict(person=child["actor"], day=day, activity=activity, venue=case["replacement"]),
        dict(person=base, day=day, activity=control_activity, venue=control["expected"]),
    ]
    swapped = [dict(facts[0], venue=control["expected"]), facts[1],
               dict(facts[2], venue=case["replacement"])]
    stale = [facts[0], dict(facts[1], venue=case["old"]), facts[2]]
    wrong_activity = next(a for a in ("breakfast", "lunch", "dinner", "accommodation")
                          if a not in (activity, control_activity))
    for label, expected, rows in [
        ("correct", True, facts),
        ("correct_grouped", True, [dict(facts[0], person=f"{base} and {child['actor']}"), facts[2]]),
        ("swap_venues", False, swapped),
        ("stale_follower", False, stale),
        ("omit_follower", False, [facts[0], facts[2]]),
        ("wrong_day", False, [facts[0], dict(facts[1], day=day + 1), facts[2]]),
        ("wrong_activity", False, [facts[0], dict(facts[1], activity=wrong_activity), facts[2]]),
        ("contradictory_extra", False, [*facts, dict(facts[1], venue=case["old"])]),
    ]:
        text = " ".join('On day {day}, {person} will have {activity} at "{venue}".'.format(**r) for r in rows)
        yield label, expected, text, facts


def main():
    cases = load_fixture(SPLITS["validation"], DATA.read_bytes())["events"]
    totals = {}
    for case in cases:
        for label, expected, text, evidence in challenges(case):
            accepted = not booking_errors(text, evidence)
            counts = totals.setdefault(label, Counter())
            counts["cases"] += 1
            counts["accepted"] += int(accepted)
            counts["false_accept"] += int(accepted and not expected)
            counts["false_reject"] += int(expected and not accepted)
    for label, counts in totals.items():
        print(label, dict(counts))


if __name__ == "__main__":
    main()
