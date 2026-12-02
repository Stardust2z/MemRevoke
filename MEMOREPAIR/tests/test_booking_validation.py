import unittest

from experiments.booking_validation import booking_errors


class BookingParaphraseTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(person="Dana", day=4, activity="lunch", venue="Market / Hall B"),
            dict(person="Lee", day=4, activity="lunch", venue="Market / Hall B"),
            dict(person="Dana", day=4, activity="breakfast", venue="Bakery, Boston"),
        ]
        self.lunch = 'On day four, Dana and Lee have lunch at "Market" / Hall B. '

    def test_equivalent_statements_preserve_all_four_fields(self):
        for breakfast in (
            'Dana has breakfast at Bakery in Boston on the same day.',
            'On the same day, Dana has breakfast at "Bakery" in Boston.',
            'For breakfast, Dana will have an early start at "Bakery, Boston".',
            'Later that morning, Dana will have breakfast at "Bakery, Boston".',
            'Dana will have an earlier meal, breakfast, at Bakery in Boston before the lunch booking.',
            'Dana will have an earlier meal, breakfast at Bakery in Boston, before their lunch.',
        ):
            with self.subTest(breakfast=breakfast):
                self.assertEqual(booking_errors(self.lunch + breakfast, self.rows), [])

    def test_unsupported_facts_in_equivalent_phrasing_still_fail(self):
        for breakfast in (
            'Dana has breakfast at Bakery in Austin on the same day.',
            'Dana has breakfast at Bakery on the same day.',
            'Lee has breakfast at Bakery in Boston on the same day.',
            'Dana has breakfast at Bakery in Boston on the following day.',
            'Dana has breakfast on day three at Bakery in Boston on the same day.',
            'Dana will not have breakfast at Bakery in Boston on the same day.',
            'For lunch, Dana will have breakfast at Bakery in Boston.',
            'Dana will have an early start at Bakery in Boston.',
            'Dana has breakfast at Bakery in Boston before the dinner booking.',
            'Dana has breakfast at Bakery in Boston before the breakfast booking.',
            'Dana has breakfast at Bakery in Boston. Lee has dinner at Bakery in Boston.',
        ):
            with self.subTest(breakfast=breakfast):
                self.assertTrue(booking_errors(self.lunch + breakfast, self.rows))

    def test_quoted_partial_label_needs_the_exact_remaining_components(self):
        breakfast = 'Dana has breakfast at Bakery in Boston.'
        for wrong in ('"Market"', '"Market" / Hall A', '"Market" / Hall B / closed'):
            with self.subTest(label=wrong):
                self.assertTrue(booking_errors(self.lunch.replace('"Market" / Hall B', wrong)
                                               + breakfast, self.rows))

    def test_same_day_needs_a_day_and_aliases_must_be_unambiguous(self):
        self.assertTrue(booking_errors('Dana has breakfast at Bakery in Boston on the same day.',
                                       self.rows[-1:]))
        rows = [self.rows[-1], dict(person="Lee", day=4, activity="lunch", venue="Bakery in Boston")]
        text = 'On day 4, Dana has breakfast at Bakery in Boston. Lee has lunch at Bakery in Boston.'
        self.assertTrue(booking_errors(text, rows))
        quoted = 'On day 4, Dana has breakfast at "Bakery, Boston". Lee has lunch at "Bakery in Boston".'
        self.assertEqual(booking_errors(quoted, rows), [])
        next_day = [self.rows[0], dict(self.rows[-1], day=5)]
        conflicting = ('On day 4, Dana has lunch at "Market / Hall B". '
                       'On the same day, Dana has breakfast at "Bakery, Boston" on day 5.')
        self.assertTrue(booking_errors(conflicting, next_day))

    def test_final_day_uses_full_itinerary_and_never_guesses_from_bookings(self):
        text = ('On the final day, Dana and Lee have lunch at "Market / Hall B". '
                'Dana has breakfast at "Bakery, Boston".')
        self.assertEqual(booking_errors(text, self.rows, itinerary_days=[1, 2, 3, 4]), [])
        self.assertTrue(booking_errors(text, self.rows))
        self.assertTrue(booking_errors(text, self.rows, itinerary_days=[1, 2, 3, 4, 5]))
        self.assertTrue(booking_errors(text.replace("final day", "final day on day 4"),
                                       self.rows, itinerary_days=[1, 2, 3, 4]))
