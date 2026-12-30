"""Plain sentences describing a parsed configuration.

Author: Lukáš Knejzlík
"""

from config import WEEKDAYS
from rating import totals

PERIOD_TEXTS = {"day": "per day", "week": "per week", "whole": "in the whole period"}
"""Count rule period mapped to its wording."""

SHOWN_DAYS = 7
"""Number of dates listed before the rest is summarised by a count."""


def format_date(config, day):
    """Return a zero-based day index as weekday and date, for example "mon 2027-01-04"."""
    date = config.date_of(day)
    return f"{WEEKDAYS[date.weekday()]} {date}"


def describe_days(config, days):
    """List the selected days.

    :param days: set of zero-based day indexes
    :return: "every day" for the whole period, otherwise dates with a total for long lists
    """
    if len(days) == config.days:
        return "every day"
    if not days:
        return "no day"
    shown = ", ".join(format_date(config, day) for day in sorted(days)[:SHOWN_DAYS])
    return shown if len(days) <= SHOWN_DAYS else f"{shown} and more (days in total: {len(days)})"


def _describe_names(names, everything, all_text):
    """Join names with commas, or return all_text when every name is selected."""
    return all_text if len(names) == len(everything) else ", ".join(names)


def describe_demand(config, demand):
    """Return one line about the staffing of the selected shifts."""
    shifts = _describe_names(demand.shifts, config.shifts, "all shifts")
    count = demand.min if demand.min == demand.max else f"{demand.min} to {demand.max}"
    text = f"{shifts}, {describe_days(config, demand.days)}: number of doctors {count}"
    for name, count in demand.qualified.items():
        text += f", qualified in {name}: at least {count}"
    return text


def describe_rule(config, rule):
    """Return one line saying how the application understood a rule."""
    doctors = _describe_names(rule.doctors, config.doctors, "every doctor")
    shifts = _describe_names(rule.shifts, config.shifts, "all shifts")
    where = f"{shifts}, {describe_days(config, rule.days)}"
    if rule.type == "count":
        if rule.max == 0:
            return f"{doctors}: must not work ({where})"
        limits = []
        if rule.min is not None:
            limits.append(f"at least {rule.min}")
        if rule.max is not None:
            limits.append(f"at most {rule.max}")
        return f"{doctors}: number of shifts {PERIOD_TEXTS[rule.period]} {' and '.join(limits)} ({where})"
    if rule.type == "consecutive":
        return f"{doctors}: consecutive days at most {rule.max} ({shifts})"
    if rule.type == "succession":
        return f"{doctors}: shift {rule.first} must not be followed by shift {rule.next_shift} the next day"
    if rule.type == "not_together":
        return f"{doctors}: must not work together ({where})"
    if rule.type == "only_with":
        return f"{doctors}: works only together with at least one of: {', '.join(rule.partners)} ({where})"
    return f"{doctors}: prefers {where}, not binding"


def describe_run(run):
    """Return one line about the search mode and limits."""
    modes = {
        "all": "UNLIMITED, every roster",
        "limit": f"LIMIT, rosters: {run.limit}",
        "timeout": f"TIMEOUT, at most {run.timeout} s",
    }
    return f"{modes[run.mode]}; processes: {run.processes}; rosters stored at most: {run.stored}"


def describe_items(config, section):
    """Return one line for each item of a list in the configuration.

    :param section: "shifts", "doctors", "demand" or "rules"
    """
    if section == "shifts":
        return [f"{shift.name}: from {shift.start:%H:%M}, {shift.hours} h" for shift in config.shifts]
    if section == "doctors":
        return [f"{doctor.name}: {', '.join(doctor.qualifications) or 'no qualification'}" for doctor in config.doctors]
    if section == "demand":
        return [describe_demand(config, item) for item in config.demand]
    return [describe_rule(config, item) for item in config.rules]


def number_lines(lines):
    """Join lines to a text and number them from 1."""
    return "\n".join(f"  {number}. {line}" for number, line in enumerate(lines, 1))


def describe_config(config):
    """Return a multi-line summary of the whole configuration including warnings."""
    lines = [
        f"Configuration: {config.name}",
        f"Period: {format_date(config, 0)} to {format_date(config, config.days - 1)}, days: {config.days}",
    ]
    for section, title in (("shifts", "Shifts:"), ("doctors", "Doctors:"),
                           ("demand", "Staffing (a later item overrides an earlier one):"), ("rules", "Rules:")):
        lines += ["", title, number_lines(describe_items(config, section)) or "  none"]
    lines += ["", f"Search: {describe_run(config.run)}"]
    lines += [f"WARNING: {warning}" for warning in config.warnings]
    return "\n".join(lines)


def describe_table(rows):
    """Align rows of texts into columns.

    :param rows: list of rows with the same number of texts, the first one is the header
    """
    widths = [max(len(cell) for cell in column) for column in zip(*rows)]
    return "\n".join("  " + " | ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows)


def roster_rows(config, roster):
    """Return the rows of a table with one row per day and one column per shift, the first row is the header.

    :param roster: dict of (day, shift name) to a team
    """
    names = [shift.name for shift in config.shifts]
    rows = [["date"] + names]
    for day in range(config.days):
        rows.append([format_date(config, day)] + [", ".join(roster.get((day, name), ())) or "-" for name in names])
    return rows


def describe_totals(config, roster):
    """Return a table with the work of every doctor in a roster."""
    names = [shift.name for shift in config.shifts]
    rows = [["doctor"] + names + ["all shifts", "weekend shifts", "hours", "as wished"]]
    for name, doctor in totals(config, roster).items():
        rows.append([name] + [str(doctor.shifts[shift]) for shift in names]
                    + [str(doctor.worked), str(doctor.weekend), str(doctor.hours),
                       describe_share(doctor.fulfilled, doctor.worked) if doctor.has_wish else "-"])
    return describe_table(rows)


def describe_share(fulfilled, wished):
    """Return fulfilled wishes as text, for example "9/12 (75 %)". A dash means that there is nothing to count."""
    return f"{fulfilled}/{wished} ({fulfilled / wished:.0%})".replace("%", " %") if wished else "-"
