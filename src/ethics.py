"""Warnings about configurations that can be searched, but would harm the doctors or the patients.

Author: Lukáš Knejzlík
"""

from describe import describe_days
from solver import Solver

MOST_DAYS = 6
"""Highest number of days of work in a row that gives no warning."""


def risks(config):
    """Find out what a configuration allows although it should not happen in a hospital.

    The rules of each doctor are tried separately. A warning means that nothing forbids the situation,
    not that every roster contains it.

    :param config: validated Config
    :return: list of messages, empty when nothing was found
    """
    solver = Solver(config)
    days = [[slot for slot, (slot_day, _) in enumerate(solver.slots) if slot_day == day] for day in range(config.days)]
    rows = [days[first:first + MOST_DAYS + 1] for first in range(config.days - MOST_DAYS)]
    found = _allowed(solver, _pairs_without_break(solver), "two shifts without a break between them")
    found += _allowed(solver, rows, f"more than {MOST_DAYS} days of work in a row")
    for shift in config.shifts:
        empty = {day for day in range(config.days) if (day, shift.name) not in solver.slots}
        if empty:
            found.append(f"No doctor is planned for the shift {shift.name}: {describe_days(config, empty)}.")
    return found


def _pairs_without_break(solver):
    """List the pairs of slots where one begins before the other ends or exactly at that moment.

    :return: list of pairs, each member is a list with one slot, as Solver.can_combine expects
    """
    shifts = {shift.name: shift for shift in solver.config.shifts}
    begins = [day * 24 + shifts[name].start.hour + shifts[name].start.minute / 60 for day, name in solver.slots]
    ends = [begin + shifts[name].hours for begin, (_, name) in zip(begins, solver.slots)]
    return [[[first], [second]] for second in range(len(begins)) for first in range(second)
            if begins[first] <= ends[second] and begins[second] <= ends[first]]


def _allowed(solver, cases, text):
    """Name the doctors whose rules allow at least one of the cases.

    :param cases: list of arguments for Solver.can_combine
    :param text: description of the cases
    :return: list with one message, empty when no doctor is concerned
    """
    everyone = [doctor.name for doctor in solver.config.doctors]
    names = [name for name in everyone if any(solver.can_combine(name, case) for case in cases)]
    if not names:
        return []
    return [f"The rules allow {text}: {'every doctor' if names == everyone else ', '.join(names)}."]
