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

    def test_start_day_phrasing_preserves_all_booking_fields(self):
        for possessive in ("her", "his", "their", "the"):
            for verb in ("will start", "starts"):
                for period in ("day", "morning", "itinerary"):
                    text = (f'Additionally, Dana {verb} {possessive} {period} with '
                            'breakfast at "Bakery, Boston".')
                    with self.subTest(text=text):
                        self.assertEqual(booking_errors(self.lunch + text, self.rows), [])
        text = 'Additionally, Dana will start her day with breakfast at "Bakery, Boston".'
        for wrong in (text.replace("Dana", "Lee"),
                      text.replace("breakfast", "dinner"),
                      text.replace("Bakery, Boston", "Bakery, Austin"),
                      text.replace("Bakery, Boston", "Bakery"),
                      text.replace("will start", "will not start"),
                      text.replace("breakfast at", "breakfast on day 5 at")):
            with self.subTest(wrong=wrong):
                self.assertTrue(booking_errors(self.lunch + wrong, self.rows))

    def test_overview_checks_evidence_and_still_requires_every_booking(self):
        rows = [*self.rows, dict(self.rows[1], person="Alex")]
        body = ('On day 4, Dana, Lee, and Alex have lunch at "Market / Hall B". '
                'Dana has breakfast at "Bakery, Boston".')
        intro = 'Several participants have scheduled activities at specific venues. '
        for text in (intro + body, body + ' ' + intro,
                     'On day 4, ' + intro + body.removeprefix('On day 4, '),
                     'Multiple travelers have scheduled bookings at specific locations. ' + body):
            with self.subTest(text=text):
                self.assertEqual(booking_errors(text, rows), [])
        for text in (intro, intro + body.replace(", and Alex", ""),
                     intro + body.replace('Dana has breakfast at "Bakery, Boston".', "")):
            with self.subTest(text=text):
                self.assertTrue(booking_errors(text, rows))
        two_people_body = self.lunch + 'Dana has breakfast at "Bakery, Boston".'
        self.assertIn("unsupported itinerary overview",
                      booking_errors(intro + two_people_body, self.rows)[0])
        one_place = [dict(r, venue="Market / Hall B") for r in rows]
        self.assertIn("unsupported itinerary overview", booking_errors(
            intro + body.replace("Bakery, Boston", "Market / Hall B"), one_place)[0])

    def test_overview_cannot_hide_unsupported_claims(self):
        rows = [*self.rows, dict(self.rows[1], person="Alex")]
        body = ('On day 4, Dana, Lee, and Alex have lunch at "Market / Hall B". '
                'Dana has breakfast at "Bakery, Boston".')
        intro = 'Several participants have scheduled activities at specific venues'
        for bad_intro in (intro + ' in Austin', intro + ', but breakfast is cancelled',
                          intro.replace('have scheduled', 'have no scheduled'),
                          intro.replace('specific venues', '"Bakery, Austin"'),
                          intro + '. Lee has dinner at "Bakery, Boston"',
                          intro + '. All bookings are cancelled',
                          'Several participants have scheduled activities at unknown venues'):
            with self.subTest(intro=bad_intro):
                self.assertTrue(booking_errors(body + ' ' + bad_intro + '.', rows))

    def test_overview_respects_day_context(self):
        rows = [*self.rows, dict(self.rows[1], person="Alex")]
        intro = 'Several participants have scheduled activities at specific venues. '
        body = ('Dana, Lee, and Alex have lunch at "Market / Hall B". '
                'Dana has breakfast at "Bakery, Boston".')
        self.assertEqual(booking_errors('On day 4, ' + intro + body, rows), [])
        for text in (intro + body, 'On day 5, ' + intro + body,
                     'On day 5, ' + intro + 'On day 4, ' + body):
            with self.subTest(text=text):
                self.assertTrue(booking_errors(text, rows))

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
