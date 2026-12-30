"""Comparison of admissible rosters: fulfilled wishes and evenly divided work.

Author: Lukáš Knejzlík
"""

from collections import Counter
from dataclasses import dataclass


@dataclass
class Totals:
    """Work of one doctor in one roster.

    shifts counts the shifts of each type. weekend is the number of shifts that begin on Saturday or Sunday.
    has_wish tells whether the doctor has a preference, fulfilled is the number of shifts that agree with it.
    """

    shifts: Counter
    weekend: int
    hours: int
    has_wish: bool
    fulfilled: int

    @property
    def worked(self):
        """Number of all shifts."""
        return self.shifts.total()


@dataclass(frozen=True)
class Rating:
    """Quality of one roster.

    fulfilled of wished shifts agree with the wishes, counted over the doctors who have some.
    least and most are the lowest and the highest number of shifts of a doctor.
    """

    fulfilled: int
    wished: int
    least: int
    most: int

    @property
    def share(self):
        """Fulfilled part of the wishes from 0 to 1. Without any such shift it is 0."""
        return self.fulfilled / self.wished if self.wished else 0


def totals(config, roster):
    """Add up the work of every doctor.

    A doctor with more preferences has a wish fulfilled only by a shift that agrees with all of them, as in the solver.

    :param roster: dict of (day, shift name) to a team
    :return: dict of doctor name to Totals, in the order of the configuration
    """
    hours = {shift.name: shift.hours for shift in config.shifts}
    wishes = {doctor.name: [rule for rule in config.rules if rule.type == "preference" and doctor.name in rule.doctors]
              for doctor in config.doctors}
    result = {name: Totals(Counter(), 0, 0, bool(rules), 0) for name, rules in wishes.items()}
    for (day, shift), team in roster.items():
        for name in team:
            doctor = result[name]
            doctor.shifts[shift] += 1
            doctor.weekend += config.date_of(day).weekday() >= 5
            doctor.hours += hours[shift]
            doctor.fulfilled += all(day in rule.days and shift in rule.shifts for rule in wishes[name])
    return result


def rate(config, roster):
    """Return the Rating of a roster."""
    doctors = totals(config, roster).values()
    wishing = [doctor for doctor in doctors if doctor.has_wish]
    worked = [doctor.worked for doctor in doctors]
    return Rating(sum(doctor.fulfilled for doctor in wishing), sum(doctor.worked for doctor in wishing),
                  min(worked), max(worked))


def ranking(config, rosters):
    """Order rosters from the best one: by fulfilled wishes, then by the smallest difference in the number of shifts.

    :param rosters: list of rosters
    :return: list of pairs of a roster number, counted from 1 in the order of rosters, and its Rating
    """
    rated = [(number, rate(config, roster)) for number, roster in enumerate(rosters, 1)]
    return sorted(rated, key=lambda item: (-item[1].share, item[1].most - item[1].least, item[0]))
