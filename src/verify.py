"""Independent check of rosters. Shares no rule code with the solver, so that one can test the other.

Author: Lukáš Knejzlík
"""

from itertools import chain, combinations, product
from math import comb, prod

from config import week_number


def violations(config, roster):
    """Find everything wrong with a roster.

    :param config: validated Config
    :param roster: dict of (day, shift name) to a tuple of doctors, unstaffed shifts are left out
    :return: list of messages, empty for an admissible roster
    """
    found = []
    qualifications = {doctor.name: doctor.qualifications for doctor in config.doctors}
    for day in range(config.days):
        for shift in config.shifts:
            demand = config.demand_for(day, shift.name)
            team = roster.get((day, shift.name), ())
            if len(set(team)) != len(team) or not (demand.min <= len(team) <= demand.max if demand else not team):
                found.append(f"day {day}, {shift.name}: wrong number of doctors")
            for name, count in (demand.qualified.items() if demand else ()):
                if sum(name in qualifications[doctor] for doctor in team) < count:
                    found.append(f"day {day}, {shift.name}: missing qualification {name}")
    for number, rule in enumerate(config.rules, 1):
        if not _rule_holds(config, roster, rule):
            found.append(f"rule {number} is broken")
    return found


def _rule_holds(config, roster, rule):
    """Evaluate one rule directly on a finished roster. A preference always holds."""
    if rule.type in ("not_together", "only_with"):
        for (day, shift), team in roster.items():
            listed = set(team) & set(rule.doctors)
            if day in rule.days and shift in rule.shifts:
                if rule.type == "not_together" and len(listed) > 1:
                    return False
                if rule.type == "only_with" and listed and not set(team) & set(rule.partners):
                    return False
        return True
    for doctor in rule.doctors:
        worked = {(day, shift) for (day, shift), team in roster.items() if doctor in team}
        if rule.type == "count":
            totals = {}
            for day in rule.days:
                period = {"day": day, "week": week_number(config.start, day), "whole": 0}[rule.period]
                totals[period] = totals.get(period, 0) + sum((day, shift) in worked for shift in rule.shifts)
            for total in totals.values():
                if rule.min is not None and total < rule.min or rule.max is not None and total > rule.max:
                    return False
        if rule.type == "consecutive":
            row = 0
            for day in range(config.days):
                row = row + 1 if any((day, shift) in worked for shift in rule.shifts) else 0
                if row > rule.max:
                    return False
        if rule.type == "succession":
            if any((day, rule.first) in worked and (day + 1, rule.next_shift) in worked for day in range(config.days)):
                return False
    return True


def _staffing(config):
    """Return a dict of (day, shift name) to the range of allowed headcounts, without unstaffed shifts."""
    return {(day, shift.name): range(demand.min, demand.max + 1)
            for day in range(config.days) for shift in config.shifts
            if (demand := config.demand_for(day, shift.name)) and demand.max > 0}


def assignment_count(config):
    """Return how many ways there are to staff all shifts when every rule is ignored."""
    return prod(sum(comb(len(config.doctors), size) for size in sizes) for sizes in _staffing(config).values())


def brute_force(config):
    """Yield every admissible roster by trying all assignments. Usable for small problems only."""
    staffing = _staffing(config)
    names = [doctor.name for doctor in config.doctors]
    choices = [chain.from_iterable(combinations(names, size) for size in sizes) for sizes in staffing.values()]
    for teams in product(*choices):
        roster = dict(zip(staffing, teams))
        if not violations(config, roster):
            yield roster
