"""Tests of configuration parsing and validation."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
"""Project root directory."""

sys.path.insert(0, str(ROOT / "src"))

from config import ConfigError, load, parse
from describe import describe_config

BASE = {
    "name": "test",
    "start": "2027-01-04",
    "days": 14,
    "shifts": [{"name": "denni", "start": "07:00"}, {"name": "nocni", "start": "19:00"}],
    "doctors": [{"name": "Adam", "qualifications": ["chirurgie"]}, {"name": "Eva"}],
    "demand": [{"doctors": 1}],
}
"""Smallest valid configuration. Starts on Monday and covers two weeks."""


def changed(**fields):
    """Return a deep copy of BASE with some top-level fields replaced."""
    return {**copy.deepcopy(BASE), **fields}


def rule_days(selector, **fields):
    """Return sorted day indexes selected by a day selector in a rule."""
    rule = {"type": "count", "max": 0, "days": selector}
    return sorted(parse(changed(rules=[rule], **fields)).rules[0].days)


class DaySelectorTest(unittest.TestCase):
    """Conversion of day selectors to day indexes."""

    def test_conditions_combine(self):
        """Weekday and week must both match."""
        self.assertEqual(rule_days({"weekdays": ["mon", "sun"]}), [0, 6, 7, 13])
        self.assertEqual(rule_days({"weekdays": ["mon"], "weeks": [2]}), [7])

    def test_except_removes_days(self):
        """Every Monday except the last one."""
        self.assertEqual(rule_days({"weekdays": ["mon"], "except": {"weeks": [2]}}), [0])

    def test_dates_and_range(self):
        """Explicit dates and an inclusive date range."""
        self.assertEqual(rule_days({"dates": ["2027-01-05", "2027-01-17"]}), [1, 13])
        self.assertEqual(rule_days({"from": "2027-01-06", "to": "2027-01-08"}), [2, 3, 4])

    def test_week_changes_on_monday(self):
        """A period starting on Thursday has its second week from the next Monday."""
        self.assertEqual(rule_days({"weeks": [2]}, start="2027-01-07", days=6), [4, 5])

    def test_days_outside_period_give_warning(self):
        """A rule without any day is accepted with a warning."""
        rule = {"type": "count", "max": 0, "days": {"dates": ["2030-01-01"]}}
        self.assertEqual(len(parse(changed(rules=[rule])).warnings), 1)


class DemandTest(unittest.TestCase):
    """Staffing lookup."""

    def test_later_entry_overrides(self):
        """The weekend entry replaces the general one, other days keep it."""
        config = parse(changed(demand=[
            {"doctors": 2}, {"doctors": 1, "shifts": ["denni"], "days": {"weekdays": ["sat"]}}]))
        self.assertEqual(config.demand_for(5, "denni").doctors, 1)
        self.assertEqual(config.demand_for(5, "nocni").doctors, 2)
        self.assertEqual(config.demand_for(4, "denni").doctors, 2)

    def test_unstaffed_shift(self):
        """A shift without a matching entry has no demand."""
        config = parse(changed(demand=[{"doctors": 1, "shifts": ["denni"]}]))
        self.assertIsNone(config.demand_for(0, "nocni"))


class InvalidConfigTest(unittest.TestCase):
    """Rejection of wrong input."""

    def assert_rejected(self, raw, expected):
        """Check that parsing fails and some message contains the expected text."""
        with self.assertRaises(ConfigError) as caught:
            parse(raw)
        self.assertIn(expected, str(caught.exception))

    def test_invalid_rules(self):
        """Each malformed rule is reported with its reason."""
        cases = [
            ({"type": "count", "mx": 1}, "mx"),
            ({"type": "count"}, "min"),
            ({"type": "count", "max": None}, "max"),
            ({"type": "count", "max": True}, "max"),
            ({"type": "count", "min": 3, "max": 1}, "větší"),
            ({"type": "count", "max": 1, "period": "month"}, "period"),
            ({"type": "count", "max": 1, "doctors": ["Karel"]}, "Karel"),
            ({"type": "count", "max": 1, "doctors": []}, "doctors"),
            ({"type": "count", "max": 1, "days": {"weekdays": ["pondeli"]}}, "pondeli"),
            ({"type": "count", "max": 1, "days": {"from": "2027-01-09", "to": "2027-01-05"}}, "from"),
            ({"type": "succession", "first": ["nocni"], "next": "denni"}, "first"),
            ({"type": "not_together", "doctors": ["Adam", "Adam"]}, "dva"),
            ({"type": "only_with", "doctors": ["Adam"], "with": ["Adam"]}, "with"),
            ({"type": "unknown"}, "type"),
            ("text", "type"),
        ]
        for rule, expected in cases:
            with self.subTest(rule=rule):
                self.assert_rejected(changed(rules=[rule]), expected)

    def test_invalid_sections(self):
        """Wrong values outside of rules are reported."""
        cases = [
            ({"days": 0}, "days"),
            ({"days": None}, "days"),
            ({"start": "4.1.2027"}, "RRRR-MM-DD"),
            ({"doctors": []}, "prázdný"),
            ({"doctors": [{"name": "Eva"}, {"name": "Eva"}]}, "vícekrát"),
            ({"shifts": [{"name": "denni", "start": "25:00"}]}, "HH:MM"),
            ({"demand": []}, "prázdný"),
            ({"demand": [{"doctors": 1, "qualified": {"chirurgie": 2}}]}, "chirurgie"),
            ({"demand": [{"doctors": 1, "qualified": {"kardiologie": 1}}]}, "kardiologie"),
            ({"run": {"mode": "fast"}}, "mode"),
            ({"run": {"limit": None}}, "limit"),
            ({"run": {"processes": 1000}}, "processes"),
            ({"extra": 1}, "extra"),
        ]
        for fields, expected in cases:
            with self.subTest(fields=fields):
                self.assert_rejected(changed(**fields), expected)

    def test_all_errors_are_reported(self):
        """Two broken rules give two messages."""
        with self.assertRaises(ConfigError) as caught:
            parse(changed(rules=[{"type": "count"}, {"type": "unknown"}]))
        self.assertEqual(len(caught.exception.errors), 2)


class LoadTest(unittest.TestCase):
    """Reading of configuration files."""

    def test_examples_are_valid(self):
        """Every bundled example loads without warnings and can be described."""
        paths = sorted((ROOT / "config").glob("*.json"))
        self.assertEqual(len(paths), 5)
        for path in paths:
            with self.subTest(path=path.name):
                config = load(path)
                self.assertEqual(config.warnings, ())
                self.assertIn(config.name, describe_config(config))

    def test_unreadable_files(self):
        """A missing file, broken JSON and a wrong encoding raise ConfigError."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            self.assertRaises(ConfigError, load, path)
            for content in (b"{", '{"name": "služby"}'.encode("cp1250")):
                path.write_bytes(content)
                self.assertRaises(ConfigError, load, path)

    def test_byte_order_mark_is_accepted(self):
        """Files saved by Notepad with BOM load."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(BASE), encoding="utf-8-sig")
            self.assertEqual(load(path).days, 14)


if __name__ == "__main__":
    unittest.main()
