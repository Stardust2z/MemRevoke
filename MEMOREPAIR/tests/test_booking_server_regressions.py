"""Replay reported server candidates; do not change generation or QA scoring."""
import json
from pathlib import Path
import unittest

from experiments.booking_validation import booking_errors
from memorepair import Memory
from operators import regenerate


SAMPLES = json.loads((Path(__file__).parent / "fixtures/booking_bindings3_rejections.json").read_text(
    encoding="utf-8"))["samples"]


class BookingServerRegressionTests(unittest.TestCase):
    def test_actual_server_candidates(self):
        for sample in SAMPLES:
            with self.subTest(model=sample["model"], task=sample["task_id"]):
                self.assertEqual(booking_errors(sample["candidate"], sample["rows"]), [])

    def test_actual_candidates_with_incorrect_bindings_are_rejected(self):
        for sample in SAMPLES:
            text, rows = sample["candidate"], sample["rows"]
            first = rows[0]
            wrongs = [
                text.replace(first["person"], "Unknown Traveller", 1),
                text.replace("first day", "second day").replace("fourth day", "fifth day"),
                text.replace(first["activity"] + " at", "lunch at", 1),
                text.replace(first["activity"] + " booking", "lunch booking", 1),
                text.replace(first["venue"], "Different Venue, Other City"),
                text.replace(first["venue"], "Eval venue"),
                text + f' {first["person"]} has dinner at "Unsupported Venue".',
            ]
            for wrong in wrongs:
                if wrong == text:
                    continue
                with self.subTest(model=sample["model"], task=sample["task_id"], text=wrong):
                    self.assertTrue(booking_errors(wrong, rows))
            # Dropping one required fact must not be repaired by inference.
            if sample["task_id"] == 15:
                incomplete = text.replace(", and Olivia", "")
            else:
                incomplete = text.split(". ", 1)[0] + "."
            self.assertTrue(booking_errors(incomplete, rows))

    def test_pronoun_requires_a_single_traveller_and_previous_booking(self):
        rows = [dict(person="Dana", day=1, activity="dinner", venue="Cafe"),
                dict(person="Dana", day=1, activity="accommodation", venue="Hotel")]
        first = 'On day 1, Dana has a dinner booking at "Cafe". '
        for pronoun in ("he", "she"):
            stay = f'Afterward, {pronoun} will be accommodated at "Hotel".'
            self.assertEqual(booking_errors(first + stay, rows), [])
            for wrong in (stay, 'On day 1, ' + stay,
                          first + stay.replace("Hotel", "Other Hotel"),
                          first + stay.replace("will be", "will not be"),
                          first + stay.replace("Afterward,", "On day 2,")):
                with self.subTest(text=wrong):
                    self.assertTrue(booking_errors(wrong, rows))
        # Even when only one matching booking exists, evidence is not used
        # to guess the referent of an ambiguous pronoun.
        two_people = [*rows, dict(person="Lee", day=1, activity="dinner", venue="Cafe")]
        prefix = 'On day 1, Dana and Lee have dinner at "Cafe". '
        self.assertTrue(booking_errors(prefix + 'He will be accommodated at "Hotel".', two_people))
        prefix = first + 'Lee has dinner at "Cafe". '
        self.assertTrue(booking_errors(prefix + 'He will be accommodated at "Hotel".', two_people))
        # A previous day or an overview cannot establish the antecedent.
        next_day = [rows[0], dict(rows[1], day=2)]
        self.assertTrue(booking_errors(first + 'On day 2, he will be accommodated at "Hotel".', next_day))
        three_people = [*two_people, dict(person="Alex", day=1, activity="dinner", venue="Cafe")]
        prefix = ('On day 1, Dana, Lee, and Alex have dinner at "Cafe". '
                  'Several participants have scheduled activities at specific venues. ')
        self.assertTrue(booking_errors(prefix + 'He will be accommodated at "Hotel".', three_people))

    def test_booking_reservation_and_stay_forms_preserve_bindings(self):
        for meal in ("breakfast", "lunch", "dinner"):
            rows = [dict(person="Dana", day=3, activity=meal, venue="Cafe"),
                    dict(person="Dana", day=3, activity="accommodation", venue="Hotel")]
            for predicate in (f"has a {meal} booking", f"has a {meal} reservation",
                              f"is booked for {meal}", f"will be booked for {meal}",
                              f"will start her itinerary with a {meal}"):
                first = f'On day 3, Dana {predicate} at "Cafe". '
                stay = 'Dana will be staying at the "Hotel" for her accommodation needs.'
                with self.subTest(predicate=predicate):
                    self.assertEqual(booking_errors(first + stay, rows), [])
                    for wrong in (first.replace(" at", " not at") + stay,
                                  first + stay.replace("Hotel", "Other Hotel"),
                                  first + stay.replace("will be", "will not be"),
                                  first.replace('"Cafe".', '"Cafe" for her accommodation needs.') + stay):
                        self.assertTrue(booking_errors(wrong, rows))
        grouped = SAMPLES[1]
        for wrong in (grouped["candidate"].replace("are all booked", "are not booked"),
                      grouped["candidate"].replace("a lunch reservation", "a cancelled lunch reservation")):
            self.assertTrue(booking_errors(wrong, grouped["rows"]))

    def test_saved_candidates_publish_only_after_validation_against_new_parents(self):
        for sample in SAMPLES:
            for corrupt in (False, True):
                with self.subTest(model=sample["model"], task=sample["task_id"], corrupt=corrupt):
                    rows = sample["rows"]
                    old_rows = [dict(r, venue="Old venue") if r["venue"] == rows[0]["venue"] else r
                                for r in rows]
                    memory = Memory()
                    old_root = memory.add("bookings", "record", old_rows)
                    old_brief = memory.add("brief", "summary", "Old brief", parents=("bookings",))
                    candidate = sample["candidate"]
                    if corrupt:
                        candidate = candidate.replace(rows[0]["venue"], "Wrong venue")

                    def validate(text, evidence, context):
                        self.assertEqual(evidence["bookings"], rows)
                        return not booking_errors(text, evidence["bookings"])

                    recipe = regenerate(("bookings",), lambda values, ctx: candidate,
                                        lambda text: isinstance(text, str), validate, value=3, cost=2)
                    report = memory.repair("correct", ["bookings"], {"brief": recipe},
                                           replacements={"bookings": rows})
                    self.assertEqual(report.selected, ["brief"])
                    self.assertFalse({old_root, old_brief} & memory.visible_versions())
                    self.assertEqual("brief" in report.published, not corrupt)
                    if corrupt:
                        self.assertIn("validation rejected", report.failed["brief"])
                        with self.assertRaises(KeyError):
                            memory.read("brief")
                    else:
                        self.assertFalse(report.failed)
                        current = memory.read("brief")
                        self.assertEqual(current.content, candidate)
                        self.assertEqual(current.version.revision, 2)
                        self.assertEqual(current.parents, (memory.read("bookings").version,))


if __name__ == "__main__":
    unittest.main()
