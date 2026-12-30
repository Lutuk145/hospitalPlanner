"""Tests of the questions: the situations from the assignment are entered in the same way as by a user.

Author: Lukáš Knejzlík
"""

import contextlib
import io
import unittest
from unittest.mock import patch

from test_config import BASE, changed
from test_solver import ROOT

from config import load, parse
from describe import describe_config
from wizard import Cancelled, create, edit, to_days, to_doctors, to_headcount, to_options, to_qualified


def answer(function, *lines, arguments=()):
    """Call a function with prepared answers. An empty line is Enter.

    :param lines: answers, all of them must be used
    :return: tuple of the returned value and the printed text
    """
    output = io.StringIO()
    answers = iter(lines)
    with patch("builtins.input", side_effect=lambda prompt: next(answers)), contextlib.redirect_stdout(output):
        result = function(*arguments)
    assert next(answers, None) is None, "some answers were not used"
    return result, output.getvalue()


class ConversionTest(unittest.TestCase):
    """Conversion of single answers."""

    def test_days(self):
        """Words are combined to a day selector, unknown and useless ones are refused."""
        cases = {
            "mon, wed": {"weekdays": ["mon", "wed"]},
            "Workdays": {"weekdays": ["mon", "tue", "wed", "thu", "fri"]},
            "weekend week 2": {"weekdays": ["sat", "sun"], "weeks": [2]},
            "weeks 1-2": {"weeks": [1, 2]},
            "2027-01-05": {"dates": ["2027-01-05"]},
            "2027-01-05..2027-01-08": {"from": "2027-01-05", "to": "2027-01-08"},
            "mon except week 2": {"weekdays": ["mon"], "except": {"weeks": [2]}},
            "except 2027-01-05": {"except": {"dates": ["2027-01-05"]}},
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(to_days(parse(BASE).start, 14, text), expected)
        for text in ("someday", "week 3", "week 2-1", "2027-13-01", "2030-01-01", "2027-01-08..", "mon-", "week -"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                to_days(parse(BASE).start, 14, text)

    def test_headcount(self):
        """An exact number, a range and an open range."""
        for text, expected in (("2", 2), ("0", 0), ("2-3", {"min": 2, "max": 3}), ("2+", {"min": 2})):
            self.assertEqual(to_headcount(5, text), expected)
        for text in ("two", "3-2", "0-2", "-2", "2-x", "+"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                to_headcount(5, text)

    def test_names(self):
        """Doctors by names or by count, options by number or name, qualifications with a count."""
        self.assertEqual(to_doctors([], "Adam, Eva,"), [{"name": "Adam"}, {"name": "Eva"}])
        self.assertEqual(to_doctors(["Doctor 2"], "2"), [{"name": "Doctor 1"}, {"name": "Doctor 3"}])
        self.assertEqual(to_options(["Adam", "Eva"], "2, adam"), ["Eva", "Adam"])
        self.assertEqual(to_qualified(["intensive care", "surgery"], "Intensive care, surgery 2"),
                         {"intensive care": 1, "surgery": 2})
        cases = ((to_doctors, ["Adam"], "Adam"), (to_doctors, [], "Eva, Eva"), (to_doctors, [], "0"),
                 (to_doctors, [], ","), (to_options, ["Adam"], "2"), (to_options, ["Adam"], "0"),
                 (to_qualified, ["surgery"], "cardiology 1"))
        for convert, known, text in cases:
            with self.subTest(text=text), self.assertRaises(ValueError):
                convert(known, text)


class SituationTest(unittest.TestCase):
    """Whole situations entered from the beginning must mean the same as the bundled files."""

    def assert_same(self, name, *lines):
        """Compare the entered configuration with a file, without the search settings."""
        config, _ = answer(lambda: edit(create()), *lines, "")
        expected = load(ROOT / "config" / f"{name}.json")
        for field in ("start", "days", "shifts", "doctors"):
            self.assertEqual(getattr(config, field), getattr(expected, field))
        self.assertCountEqual(config.rules, expected.rules)
        for day in range(config.days):
            for shift in config.shifts:
                demands = [item.demand_for(day, shift.name) for item in (config, expected)]
                self.assertEqual(*[(demand.min, demand.max, demand.qualified) for demand in demands])

    def test_vo1(self):
        """The prepared rule of one shift a day is all that is needed."""
        self.assert_same("VO1", "VO1", "2027-01-04", "2", "Adam, Barbora", "1", "1")

    def test_vt2(self):
        """Availability of single doctors."""
        self.assert_same(
            "VT2", "VT2", "2027-01-04", "7", "Adam, Barbora, Cyril, David, Eva", "1", "1",
            "1", "1", "Adam", "", "mon wed",
            "1", "1", "Barbora", "", "weekend",
            "1", "2", "Cyril", "night", "",
            "1", "5", "David", "2", "week", "", "",
            "1", "4", "Eva", "3", "week", "", "",
            "1", "7", "", "night", "day")

    def test_vu3(self):
        """Qualifications and relations between doctors."""
        self.assert_same(
            "VU3", "VU3", "2027-01-04", "7", "Adam, Barbora, Cyril, David, Eva, Filip, Gabriela, Hana", "2", "2",
            "8", "Adam, Barbora, Cyril", "surgery",
            "8", "Gabriela", "surgery, intensive care",
            "8", "Hana", "anesthesiology",
            "4", "", "", "2", "surgery 1",
            "1", "9", "David", "Adam, Gabriela", "", "",
            "1", "8", "Barbora, Cyril", "", "",
            "1", "1", "Eva", "", "tue thu",
            "1", "3", "Filip", "", "workdays",
            "1", "6", "Gabriela", "1", "night",
            "1", "2", "Hana", "day", "")

    def test_o4v(self):
        """Rules that change during the period."""
        self.assert_same(
            "O4V", "O4V", "2027-02-01", "28", "Adam, Barbora, Cyril, David, Eva, Filip, Gabriela, Hana, Ivan, Jana",
            "3", "2",
            "4", "day", "weekend", "2",
            "1", "1", "Adam", "", "week 2",
            "1", "1", "Barbora", "", "mon except week 4",
            "1", "2", "Cyril", "day", "weeks 1-2",
            "1", "4", "David", "8", "", "", "",
            "1", "8", "Eva, Filip", "", "workdays",
            "1", "6", "Gabriela", "3", "",
            "1", "5", "Hana", "1", "week", "day", "",
            "1", "10", "Ivan", "night", "",
            "1", "10", "Jana", "day", "")

    def test_r5x(self):
        """The rule without any roster is accepted and explained at once."""
        config, output = answer(lambda: edit(create()), "R5X", "2027-01-04", "7", "6", "2", "2",
                                "1", "1", "1,2,3,4", "", "fri", "")
        self.assertEqual(len(config.rules), 2)
        self.assertIn("With these rules no roster exists", output)
        self.assertIn("fri 2027-01-08: the shifts cannot be staffed", output)


class EditTest(unittest.TestCase):
    """Changes of an existing configuration."""

    def setUp(self):
        """Prepare a configuration with rules that name the doctors."""
        rules = [{"type": "count", "doctors": ["Eva"], "max": 3},
                 {"type": "only_with", "doctors": ["Eva"], "with": ["Adam"], "days": {"weekdays": ["mon"]}}]
        self.config = parse(changed(rules=rules))

    def edit(self, *lines):
        """Answer the menu and finish it with Enter."""
        return answer(edit, *lines, "", arguments=(self.config,))

    def test_nothing_changed(self):
        """Enter at any question returns to the menu. A change with an error is refused as a whole."""
        for lines in ((), ("1", ""), ("1", "4", "Eva", ""), ("1", "2", "Eva", ""), ("9", "2", "Adam"), ("10", "Eva"),
                      ("2", "2", "9", "Eva", "Eva", "", ""), ("6", "1")):
            with self.subTest(lines=lines):
                config, _ = self.edit(*lines)
                self.assertEqual(config.raw, self.config.raw)

    def test_wrong_answer_is_asked_again(self):
        """The question is repeated with an explanation."""
        config, output = self.edit("99", "1", "1", "Karel", "Eva", "", "someday", "mon")
        self.assertIn("There is no option 99", output)
        self.assertIn("There is no option Karel", output)
        self.assertIn("The word someday is not known", output)
        self.assertEqual(sorted(config.rules[-1].days), [0, 7])

    def test_original_is_not_modified(self):
        """A running search keeps its configuration when the menu changes the current one."""
        before = describe_config(self.config)
        config, _ = self.edit("9", "2", "Jana", "3", "1", "8", "1,2", "surgery", "5", "1", "", "", "2+", "surgery 2")
        self.assertEqual(describe_config(self.config), before)
        self.assertEqual([rule.type for rule in config.rules], ["only_with"])
        self.assertEqual(config.rules[0].doctors, ("Jana",))
        self.assertEqual((config.demand[0].min, config.demand[0].qualified), (2, {"surgery": 2}))

    def test_rename_a_partner(self):
        """The new name is written to every rule."""
        config, _ = self.edit("9", "1", "Jana")
        self.assertEqual(config.rules[1].partners, ("Jana",))

    def test_period_shifts_and_search(self):
        """Enter keeps the shown value."""
        config, _ = self.edit("14", "New", "4.1.2027", "2027-02-01", "", "11", "evening", "17:00", "",
                              "15", "limit", "5", "2", "", "7", "Ivan", "10", "Ivan")
        self.assertEqual((config.name, str(config.start), config.days), ("New", "2027-02-01", 14))
        self.assertEqual((config.shifts[2].name, config.shifts[2].hours), ("evening", 12))
        run = config.run
        self.assertEqual((run.mode, run.limit, run.processes, run.stored), ("limit", 5, 2, 1000))
        self.assertEqual(len(config.doctors), 2)

    def test_contradiction_and_risks(self):
        """A contradiction is explained. Without it the harmful situations are named."""
        _, output = self.edit("1", "5", "Eva", "5", "", "", "")
        self.assertIn("Eva needs at least 5 shifts, but the other rules allow at most 3", output)
        _, output = self.edit("1", "8", "Adam, Eva", "", "weekend")
        self.assertIn("without a break", output)

    def test_new_hospital_can_be_cancelled(self):
        """Enter at a question without a default gives up."""
        with self.assertRaises(Cancelled):
            answer(create, "Name", "", "", "")


if __name__ == "__main__":
    unittest.main()
