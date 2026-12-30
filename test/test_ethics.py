"""Tests of the warnings about harmful configurations.

Author: Lukáš Knejzlík
"""

import unittest

from test_solver import ROOT, problem

from config import load
from ethics import risks

ONE_A_DAY = {"type": "count", "period": "day", "max": 1}
"""Rule of at most one shift a day."""

REST = {"type": "succession", "first": "night", "next": "day"}
"""Rule of a free day after a night."""


class RisksTest(unittest.TestCase):
    """Situations that a doctor should not get into."""

    def test_two_shifts_without_a_break(self):
        """The day followed by the night and the night followed by the next day are both without a break."""
        text = "two shifts without a break"
        self.assertIn(text, risks(problem([]))[0])
        self.assertIn(text, risks(problem([REST]))[0])
        self.assertIn(text, risks(problem([ONE_A_DAY]))[0])
        self.assertEqual(risks(problem([ONE_A_DAY, REST])), [])

    def test_only_the_concerned_doctors_are_named(self):
        """A doctor whose own rules prevent the situation is not listed."""
        nights = {"type": "count", "doctors": ["Adam"], "shifts": ["day"], "max": 0}
        self.assertEqual(risks(problem([nights, ONE_A_DAY]))[0].partition(": ")[2], "Barbora, Cyril, David.")

    def test_days_in_a_row(self):
        """Seven days are too many, a rule or a weekly maximum prevents them."""
        rules = [ONE_A_DAY, REST]
        self.assertEqual(risks(problem(rules, days=6)), [])
        self.assertIn("more than 6 days", risks(problem(rules, days=7))[0])
        self.assertEqual(risks(problem(rules + [{"type": "consecutive", "max": 6}], days=14)), [])
        self.assertEqual(risks(problem(rules + [{"type": "count", "period": "week", "max": 3}], days=14)), [])
        self.assertIn("more than 6 days",
                      risks(problem(rules + [{"type": "count", "period": "week", "max": 4}], days=14))[0])

    def test_shift_without_a_doctor(self):
        """A shift that no staffing entry covers is reported with its days."""
        config = problem([ONE_A_DAY, REST], demand=[{"doctors": 1, "shifts": ["day"]}])
        self.assertEqual(risks(config), ["No doctor is planned for the shift night: every day."])

    def test_examples(self):
        """VT2 forbids a day after a night, but not seven nights in a row."""
        found = risks(load(ROOT / "config" / "VT2.json"))
        self.assertEqual(len(found), 1)
        self.assertIn("days of work in a row", found[0])


if __name__ == "__main__":
    unittest.main()
