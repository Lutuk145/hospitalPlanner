"""Tests of the solver against the independent checker and brute force.

Author: Lukáš Knejzlík
"""

import random
import sys
import time
import unittest
from dataclasses import replace
from itertools import islice
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
"""Project root directory."""

sys.path.insert(0, str(ROOT / "src"))

from config import load, parse
from rating import rate
from solver import Solver
from verify import assignment_count, brute_force, violations

NAMES = ("Adam", "Barbora", "Cyril", "David")
"""Doctors of the generated problems."""

SHIFTS = ("day", "night")
"""Shifts of the generated problems."""


def problem(rules, days=3, doctors=4, demand=({"doctors": 1},), start="2027-01-04"):
    """Build a small configuration. Every second doctor is a surgeon."""
    return parse({
        "name": "test",
        "start": start,
        "days": days,
        "shifts": [{"name": "day", "start": "07:00"}, {"name": "night", "start": "19:00"}],
        "doctors": [{"name": name, "qualifications": ["surgery"] if index % 2 == 0 else []}
                    for index, name in enumerate(NAMES[:doctors])],
        "demand": list(demand),
        "rules": rules,
    })


def solve(config):
    """Return all rosters found by the solver as a list of dicts."""
    solver = Solver(config)
    return [solver.as_dict() for is_roster in solver.search() if is_roster]


def as_set(rosters):
    """Convert rosters to a set that ignores order."""
    return {frozenset(roster.items()) for roster in rosters}


def random_rule(rng, days):
    """Generate one valid rule of a random type."""
    kind = rng.choice(["count", "count", "consecutive", "succession", "not_together", "only_with", "preference"])
    chosen = rng.sample(NAMES, 2)
    rule = {"type": kind}
    if kind == "succession":
        return {**rule, "first": rng.choice(SHIFTS), "next": rng.choice(SHIFTS)}
    if rng.random() < 0.5:
        rule["shifts"] = [rng.choice(SHIFTS)]
    if kind == "consecutive":
        return {**rule, "max": rng.randint(0, 2)}
    if rng.random() < 0.5:
        rule["days"] = {"dates": [f"2027-01-{9 + day:02}" for day in rng.sample(range(days), rng.randint(1, days))]}
    if kind == "count":
        rule["period"] = rng.choice(["day", "week", "whole"])
        rule[rng.choice(["min", "max"])] = rng.randint(0, 2)
        if rng.random() < 0.8:
            rule["doctors"] = chosen[:1]
    elif kind == "only_with":
        rule.update({"doctors": chosen[:1], "with": chosen[1:]})
    else:
        rule["doctors"] = chosen
    return rule


class ExamplesTest(unittest.TestCase):
    """Situations from the assignment."""

    def test_vo1_has_four_rosters(self):
        """Two doctors and two days have two independent orders each."""
        config = load(ROOT / "config" / "VO1.json")
        found = solve(config)
        self.assertEqual(len(found), 4)
        self.assertEqual(as_set(found), as_set(brute_force(config)))
        self.assertEqual(assignment_count(config), 16)

    def test_first_rosters_are_valid(self):
        """First ten rosters of the larger examples are different and break no rule."""
        for name in ("VT2", "VU3", "O4V"):
            with self.subTest(name=name):
                config = load(ROOT / "config" / f"{name}.json")
                solver = Solver(config)
                self.assertEqual(solver.obstacles(), [])
                found = []
                for is_roster in solver.search():
                    if is_roster:
                        found.append(solver.as_dict())
                    if len(found) == 10:
                        break
                self.assertEqual(len(as_set(found)), 10)
                self.assertEqual([violations(config, roster) for roster in found], [[]] * 10)

    def test_r5x_names_friday(self):
        """The staff shortage is reported with its date."""
        obstacles = Solver(load(ROOT / "config" / "R5X.json")).obstacles()
        self.assertEqual(len(obstacles), 1)
        self.assertIn("fri 2027-01-08", obstacles[0])


class BruteForceTest(unittest.TestCase):
    """Comparison with all assignments."""

    def test_random_problems(self):
        """The solver finds exactly the rosters found by brute force, each of them once.

        The period starts on Saturday, so it spans two calendar weeks.
        Reported obstacles must never contradict an existing roster.
        """
        rng = random.Random(1)
        solvable = 0
        for number in range(300):
            days = rng.randint(1, 3)
            demand = [{"doctors": 1}]
            if days < 3:
                demand = [{"doctors": rng.choice([2, {"min": 1, "max": 2}, {"min": 1}]), "qualified": {"surgery": 1}},
                          {"doctors": 1, "shifts": ["night"]}]
            rules = [random_rule(rng, days) for _ in range(rng.randint(1, 4))]
            config = problem(rules, days, demand=demand, start="2027-01-09")
            with self.subTest(number=number, rules=rules):
                found = solve(config)
                expected = as_set(brute_force(config))
                self.assertEqual(as_set(found), expected)
                self.assertEqual(len(found), len(expected))
                if expected:
                    solvable += 1
                    self.assertEqual(Solver(config).obstacles(), [])
        self.assertGreater(solvable, 100)


class RuleMeaningTest(unittest.TestCase):
    """Decisions about the meaning of rules, checked on hand-counted cases."""

    def test_minimum_ignores_unselected_weeks(self):
        """A weekly minimum limited to the first week does not demand anything in the second one."""
        rule = {"type": "count", "doctors": ["Adam"], "period": "week", "min": 1, "days": {"weeks": [1]}}
        config = problem([rule], days=2, doctors=2, start="2027-01-10")
        self.assertEqual(len(solve(config)), 3 * 4)

    def test_unreachable_minimum(self):
        """A minimum above the number of possible shifts gives no roster and a reason."""
        solver = Solver(problem([{"type": "count", "doctors": ["Adam"], "min": 7}]))
        self.assertFalse(any(solver.search()))
        self.assertIn("Adam", solver.obstacles()[0])

    def test_contradicting_rules(self):
        """A minimum above the maximum of the same doctor is explained, also when the two rules differ in period."""
        for other in ({"type": "count", "doctors": ["David"], "max": 2}, {"type": "count", "period": "day", "max": 1}):
            with self.subTest(other=other):
                solver = Solver(problem([{"type": "count", "doctors": ["David"], "min": 8}, other], days=7))
                self.assertIn("David needs at least 8 shifts, but the other rules allow at most", solver.obstacles()[0])

    def test_weekly_shortage(self):
        """Every day can be staffed, but the weekly maximums do not add up to the need of the week."""
        rules = [{"type": "count", "period": "day", "max": 1}, {"type": "count", "period": "week", "max": 3}]
        obstacles = Solver(problem(rules, days=7)).obstacles()
        self.assertIn("14 places to fill, but the doctors can cover at most 12", obstacles[0])

    def test_shortage_of_qualification(self):
        """Enough doctors, but the two surgeons cannot cover every shift that needs one."""
        rules = [{"type": "count", "period": "week", "max": 6}]
        demand = [{"doctors": 1, "qualified": {"surgery": 1}}]
        obstacles = Solver(problem(rules, days=7, demand=demand)).obstacles()
        self.assertIn("at most 12", obstacles[0])

    def test_tight_totals(self):
        """The search does not get stuck when the maximums leave almost no spare capacity."""
        config = load(ROOT / "config" / "O4V.json")
        others = tuple(doctor.name for doctor in config.doctors if doctor.name != "David")
        everywhere = config.rules[3]
        config = replace(config, rules=config.rules + (replace(everywhere, doctors=others, max=14),))
        solver = Solver(config)
        self.assertEqual(solver.obstacles(), [])
        self.assertTrue(any(islice(solver.search(), 5)))
        self.assertEqual(violations(config, solver.as_dict()), [])

    def test_range_does_not_waste_doctors(self):
        """At least two doctors are as easy as exactly two, although the weekly maximums leave almost nothing."""
        doctors = [{"name": f"D{number}"} for number in range(10)]
        rules = [{"type": "count", "period": "day", "max": 1}, {"type": "count", "period": "week", "max": 3}]
        raw = problem(rules, days=28, demand=[{"doctors": {"min": 2}}]).raw
        solver = Solver(parse({**raw, "doctors": doctors}))
        self.assertTrue(any(islice(solver.search(), 5)))

    def test_obstacles_are_not_searched_forever(self):
        """Two days need 16 different doctors out of 15. Trying all their teams would take too long."""
        doctors = [{"name": f"D{number}"} for number in range(15)]
        rules = [{"type": "count", "period": "day", "max": 1}, {"type": "consecutive", "max": 1}]
        solver = Solver(parse({**problem(rules, days=7, demand=[{"doctors": 4}]).raw, "doctors": doctors}))
        started = time.monotonic()
        self.assertEqual(solver.obstacles(), [])
        self.assertLess(time.monotonic() - started, 10)
        self.assertFalse(any(solver.roster))

    def test_impossible_pair_of_days(self):
        """Two days that work alone but not together are reported."""
        rules = [{"type": "count", "period": "day", "max": 1}, {"type": "consecutive", "max": 1}]
        obstacles = Solver(problem(rules, days=2, doctors=3)).obstacles()
        self.assertIn(" and ", obstacles[0])

    def test_preferred_team_comes_first(self):
        """The first roster never puts a doctor on a shift against a preference that nothing prevents."""
        config = problem([{"type": "preference", "doctors": ["David"], "shifts": ["night"]}])
        first = solve(config)[0]
        self.assertFalse(any("David" in team for (_, shift), team in first.items() if shift == "day"))

    def test_wishes_in_the_first_roster(self):
        """The first roster of O4V agrees with most of the wishes of Ivan and Jana."""
        solver = Solver(load(ROOT / "config" / "O4V.json"))
        next(is_roster for is_roster in solver.search() if is_roster)
        self.assertGreater(rate(solver.config, solver.as_dict()).share, 0.7)

    def test_long_period(self):
        """A whole year has more slots than the recursion limit would allow."""
        solver = Solver(problem([{"type": "count", "period": "day", "max": 1}], days=366))
        self.assertTrue(next(is_roster for is_roster in solver.search() if is_roster))


if __name__ == "__main__":
    unittest.main()
