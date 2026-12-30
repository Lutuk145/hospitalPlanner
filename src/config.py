"""Hospital configuration: data model, JSON loading and validation.

Author: Lukáš Knejzlík
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import comb

VERSION = "1.0.1"
"""Application version, raised with every finished stage. A search continues only in the version that started it."""

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
"""Weekday names accepted in JSON, indexed like date.weekday()."""

PERIODS = ("day", "week", "whole")
"""Periods over which a count rule adds up shifts."""

MODES = ("all", "limit", "timeout")
"""Search modes: every roster, first N rosters, rosters found within a time limit."""

MAX_DAYS = 366
"""Longest planning period in days."""

MAX_PROCESSES = 61
"""Upper bound of worker processes. Windows cannot wait for more than 63 handles at once."""

MAX_TEAMS = 100_000
"""Highest number of different teams for one shift. Every process keeps all of them in memory."""

DAY_FIELDS = {"weekdays", "weeks", "dates", "from", "to", "except"}
"""Fields of a day selector."""

RULE_FIELDS = {
    "count": (set(), {"doctors", "shifts", "days", "period", "min", "max"}),
    "consecutive": ({"max"}, {"doctors", "shifts"}),
    "succession": ({"first", "next"}, {"doctors"}),
    "not_together": ({"doctors"}, {"shifts", "days"}),
    "only_with": ({"doctors", "with"}, {"shifts", "days"}),
    "preference": ({"doctors"}, {"shifts", "days"}),
}
"""Rule type mapped to its required and optional fields."""


class ConfigError(ValueError):
    """Invalid configuration. Carries every problem found, not only the first one."""

    def __init__(self, errors):
        """Store the messages.

        :param errors: list of messages for the user
        """
        super().__init__("\n".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class Shift:
    """Shift type repeated every day, for example day or night.

    name is unique among shifts. start is the begin time. hours is the length, 1 to 24.
    """

    name: str
    start: time
    hours: int


@dataclass(frozen=True)
class Doctor:
    """Doctor with any number of qualifications.

    name is unique among doctors. qualifications is a tuple of text values, possibly empty.
    """

    name: str
    qualifications: tuple


@dataclass(frozen=True)
class Demand:
    """Staffing of the selected shifts on the selected days.

    min and max limit the headcount, they are equal for an exact number.
    qualified maps a qualification to the minimum number of its holders.
    """

    shifts: tuple
    days: frozenset
    min: int
    max: int
    qualified: dict


@dataclass(frozen=True)
class Rule:
    """Planning rule. Fields that the rule type does not use stay None.

    days holds zero-based day indexes. partners is the JSON field "with", next_shift is "next".
    """

    type: str
    doctors: tuple
    shifts: tuple
    days: frozenset
    period: str = "whole"
    min: int = None
    max: int = None
    partners: tuple = None
    first: str = None
    next_shift: str = None


@dataclass(frozen=True)
class RunOptions:
    """Search settings.

    limit applies to the "limit" mode, timeout (seconds) to the "timeout" mode.
    stored is the number of rosters written to disk. All found rosters are always counted.
    """

    mode: str
    limit: int
    timeout: int
    processes: int
    stored: int


@dataclass(frozen=True)
class Config:
    """Validated configuration of one planning problem.

    start is the first date. days is the period length. warnings holds non-fatal messages
    about items that have no effect. raw is the JSON object the configuration was made from.
    """

    name: str
    start: date
    days: int
    shifts: tuple
    doctors: tuple
    demand: tuple
    rules: tuple
    run: RunOptions
    warnings: tuple
    raw: dict

    def date_of(self, day):
        """Return the calendar date of a zero-based day index.

        :param day: zero-based day index
        :return: date
        """
        return self.start + timedelta(days=day)

    def demand_for(self, day, shift):
        """Return the staffing of one shift.

        A later demand entry overrides an earlier one.

        :param day: zero-based day index
        :param shift: shift name
        :return: Demand, or None when the shift is not staffed that day
        """
        for demand in reversed(self.demand):
            if day in demand.days and shift in demand.shifts:
                return demand
        return None


def week_number(start, day):
    """Return the calendar week (Monday to Sunday) of a day, counted from 1 at the week of start.

    :param start: first date of the planning period
    :param day: zero-based day index
    :return: week number, starting at 1
    """
    return (start.weekday() + day) // 7 + 1


def _check_fields(data, required, optional):
    """Check that data is a JSON object with all required and no unknown fields.

    :param data: decoded JSON value to check
    :param required: set of field names that must be present
    :param optional: set of field names that may be present
    :return: None
    :raises ConfigError: listing every missing and unknown field, or when data is not an object
    """
    if not isinstance(data, dict):
        raise ConfigError(["expected an object in braces { }."])
    errors = [f"missing field '{key}'." for key in sorted(required - data.keys())]
    errors += [f"unknown field '{key}'." for key in sorted(data.keys() - required - optional)]
    if errors:
        raise ConfigError(errors)


def _integer(data, key, low, high=None, default=None):
    """Read a whole number. Booleans and null are rejected.

    :param data: JSON object
    :param key: field name
    :param low: smallest accepted value
    :param high: largest accepted value, None for no limit
    :param default: value used when the field is missing
    :return: int, or default when the field is missing
    :raises ConfigError: when the value is not a whole number in the range
    """
    if key not in data:
        return default
    value = data[key]
    if type(value) is not int or value < low or (high is not None and value > high):
        limit = f"from {low} to {high}" if high is not None else f"of at least {low}"
        raise ConfigError([f"'{key}' must be a whole number {limit}."])
    return value


def _text(data, key):
    """Read a non-empty string without surrounding spaces.

    :param data: JSON object
    :param key: field name, required in data
    :return: stripped str
    :raises KeyError: when the field is missing
    :raises ConfigError: when the value is not a string, is blank or contains a line break or another control character
    """
    value = data[key]
    if not isinstance(value, str) or not value.strip():
        raise ConfigError([f"'{key}' must be a non-empty text."])
    if re.search(r"[\x00-\x1f\x7f]", value.strip()):
        raise ConfigError([f"'{key}' must be a single line without control characters."])
    return value.strip()


def _choices(data, key, allowed, message="'{key}' contains an unknown value: {unknown}. Allowed: {known}."):
    """Read a list of values chosen from allowed. A missing field selects everything.

    :param data: JSON object
    :param key: field name
    :param allowed: iterable of accepted values
    :param message: text of the error, {key}, {unknown} and {known} are filled in
    :return: tuple without duplicates, in the order used in JSON
    :raises ConfigError: when the list is empty or contains an unknown value
    """
    if key not in data:
        return tuple(allowed)
    values = data[key]
    if not isinstance(values, list) or not values:
        raise ConfigError([f"'{key}' must be a non-empty list in brackets [ ]."])
    unknown = [str(value) for value in values if value not in allowed]
    if unknown:
        known = ", ".join(str(value) for value in allowed)
        raise ConfigError([message.format(key=key, unknown=", ".join(unknown), known=known)])
    return tuple(dict.fromkeys(values))


def _date(value, key):
    """Parse a YYYY-MM-DD date.

    :param value: text to parse, any other type is rejected
    :param key: field name used in the error message
    :return: date
    :raises ConfigError: when the value is not a valid date
    """
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ConfigError([f"'{key}' must be a date in the form YYYY-MM-DD."]) from None


def select_days(selector, start, length):
    """Convert a day selector to day indexes.

    Conditions combine with AND. Days matching the nested "except" selector are removed.

    :param selector: JSON object, None selects the whole period
    :param start: first date of the planning period
    :param length: number of days in the period
    :return: frozenset of zero-based day indexes, possibly empty
    :raises ConfigError: when the selector is malformed
    """
    if selector is None:
        return frozenset(range(length))
    _check_fields(selector, set(), DAY_FIELDS)
    weekdays = _choices(selector, "weekdays", WEEKDAYS)
    end = start + timedelta(days=length - 1)
    weeks = _choices(selector, "weeks", range(1, week_number(start, length - 1) + 1),
                     f"there is no week {{unknown}} in the planning period {start} to {end}. Its weeks: {{known}}.")
    first = _date(selector["from"], "from") if "from" in selector else start
    last = _date(selector["to"], "to") if "to" in selector else end
    if first > last:
        raise ConfigError(["'from' is later than 'to'."])
    dates = None
    if "dates" in selector:
        if not isinstance(selector["dates"], list) or not selector["dates"]:
            raise ConfigError(["'dates' must be a non-empty list in brackets [ ]."])
        dates = [_date(value, "dates") for value in selector["dates"]]
    excluded = select_days(selector["except"], start, length) if "except" in selector else frozenset()
    selected = set()
    for day in range(length):
        current = start + timedelta(days=day)
        if (WEEKDAYS[current.weekday()] in weekdays and week_number(start, day) in weeks
                and first <= current <= last and (dates is None or current in dates)):
            selected.add(day)
    return frozenset(selected - excluded)


def _parse_shift(data):
    """Create a Shift from its JSON object.

    :param data: JSON object with "name", "start" (HH:MM) and optional "hours" (default 12)
    :return: Shift
    :raises ConfigError: when a field is missing, unknown or invalid
    """
    _check_fields(data, {"name", "start"}, {"hours"})
    try:
        start = datetime.strptime(data["start"], "%H:%M").time()
    except (TypeError, ValueError):
        raise ConfigError(["'start' must be a time in the form HH:MM."]) from None
    return Shift(_text(data, "name"), start, _integer(data, "hours", 1, 24, 12))


def _parse_doctor(data):
    """Create a Doctor from its JSON object.

    :param data: JSON object with "name" and optional "qualifications" (list of text)
    :return: Doctor
    :raises ConfigError: when a field is missing, unknown or invalid
    """
    _check_fields(data, {"name"}, {"qualifications"})
    qualifications = data.get("qualifications", [])
    if not isinstance(qualifications, list) or not all(isinstance(item, str) for item in qualifications):
        raise ConfigError(["'qualifications' must be a list of texts."])
    return Doctor(_text(data, "name"), tuple(qualifications))


def parse_headcount(value, total):
    """Read the number of doctors needed on a shift.

    An exact number can be 0, which means an unstaffed shift. A range starts at 1.

    :param value: whole number, or JSON object with "min" and optional "max" (default is every doctor)
    :param total: number of doctors in the hospital
    :return: tuple of the lowest and the highest headcount
    :raises ConfigError: when the value is malformed or allows more than MAX_TEAMS different teams
    """
    if isinstance(value, dict):
        _check_fields(value, {"min"}, {"max"})
        low = _integer(value, "min", 1)
        high = max(low, min(_integer(value, "max", low, default=total), total))
    else:
        low = high = _integer({"doctors": value}, "doctors", 0)
    teams = sum(comb(total, size) for size in range(low, high + 1))
    if teams > MAX_TEAMS:
        raise ConfigError([f"{teams:,} different teams are possible for one shift, the maximum is {MAX_TEAMS:,}. "
                           "Use a narrower range of the number of doctors."])
    return low, high


def _parse_demand(data, start, length, shifts, doctors):
    """Create a Demand from its JSON object.

    :param data: JSON object with "doctors" and optional "shifts", "days" and "qualified"
    :param start: first date of the planning period
    :param length: number of days in the period
    :param shifts: names of all shifts
    :param doctors: all Doctor objects
    :return: Demand
    :raises ConfigError: when a field is invalid, or when nobody holds a required qualification
    """
    _check_fields(data, {"doctors"}, {"shifts", "days", "qualified"})
    low, high = parse_headcount(data["doctors"], len(doctors))
    qualified = data.get("qualified", {})
    if not isinstance(qualified, dict):
        raise ConfigError(["'qualified' must be an object, for example {\"surgery\": 1}."])
    for name in qualified:
        if not any(name in doctor.qualifications for doctor in doctors):
            raise ConfigError([f"no doctor has the qualification '{name}'."])
        _integer(qualified, name, 1, high)
    days = select_days(data.get("days"), start, length)
    return Demand(_choices(data, "shifts", shifts), days, low, high, qualified)


def _parse_rule(data, start, length, shifts, doctors):
    """Create a Rule from its JSON object.

    :param data: JSON object with a "type" field and the fields that type allows
    :param start: first date of the planning period
    :param length: number of days in the period
    :param shifts: names of all shifts
    :param doctors: names of all doctors
    :return: Rule
    :raises ConfigError: when a field is missing, unknown or contradicts another one
    """
    kind = data.get("type") if isinstance(data, dict) else None
    if not isinstance(kind, str) or kind not in RULE_FIELDS:
        raise ConfigError([f"'type' must be one of: {', '.join(RULE_FIELDS)}."])
    required, optional = RULE_FIELDS[kind]
    _check_fields(data, required | {"type"}, optional)
    rule = Rule(
        type=kind,
        doctors=_choices(data, "doctors", doctors),
        shifts=_choices(data, "shifts", shifts),
        days=select_days(data.get("days"), start, length),
        period=data.get("period", "whole"),
        min=_integer(data, "min", 0),
        max=_integer(data, "max", 0),
        partners=_choices(data, "with", doctors) if kind == "only_with" else None,
        first=data.get("first"),
        next_shift=data.get("next"),
    )
    if rule.period not in PERIODS:
        raise ConfigError([f"'period' must be one of: {', '.join(PERIODS)}."])
    if kind == "count" and rule.min is None and rule.max is None:
        raise ConfigError(["a count rule needs 'min' or 'max'."])
    if rule.min is not None and rule.max is not None and rule.min > rule.max:
        raise ConfigError(["'min' is greater than 'max'."])
    if kind == "succession" and (rule.first not in shifts or rule.next_shift not in shifts):
        raise ConfigError([f"'first' and 'next' must be shift names: {', '.join(shifts)}."])
    if kind == "not_together" and len(rule.doctors) < 2:
        raise ConfigError(["a not_together rule needs at least two different doctors."])
    if kind == "only_with" and set(rule.doctors) & set(rule.partners):
        raise ConfigError(["a doctor cannot be in both 'doctors' and 'with'."])
    return rule


def _parse_run(data):
    """Create RunOptions from the "run" object. Every field has a default.

    Processes default to the CPU count, capped at MAX_PROCESSES.

    :param data: JSON object with optional "mode", "limit", "timeout", "processes" and "stored"
    :return: RunOptions
    :raises ConfigError: when a field is unknown or invalid
    """
    _check_fields(data, set(), {"mode", "limit", "timeout", "processes", "stored"})
    mode = data.get("mode", "all")
    if mode not in MODES:
        raise ConfigError([f"'mode' must be one of: {', '.join(MODES)}."])
    return RunOptions(
        mode=mode,
        limit=_integer(data, "limit", 1, default=1),
        timeout=_integer(data, "timeout", 1, default=60),
        processes=_integer(data, "processes", 1, MAX_PROCESSES, min(os.cpu_count() or 1, MAX_PROCESSES)),
        stored=_integer(data, "stored", 0, default=1000),
    )


def _parse_items(data, key, parse_item, errors):
    """Parse every item of a list and collect errors instead of stopping at the first one.

    A missing field yields an empty tuple. A non-list value adds one error.

    :param data: JSON object holding the list
    :param key: field name, also used as a prefix of error messages
    :param parse_item: function that converts one JSON value
    :param errors: list extended with the messages
    :return: tuple of successfully parsed items
    """
    items = data.get(key, [])
    if not isinstance(items, list):
        errors.append(f"{key}: expected a list in brackets [ ].")
        return ()
    parsed = []
    for number, item in enumerate(items, 1):
        try:
            parsed.append(parse_item(item))
        except ConfigError as error:
            errors.extend(f"{key} {number}: {message}" for message in error.errors)
    return tuple(parsed)


def _check_unique(items, key, errors):
    """Report an empty list and names used more than once.

    The empty-list message is added only when no other error exists.

    :param items: parsed objects with a name attribute
    :param key: list name used as a prefix of error messages
    :param errors: list extended with the messages
    :return: None
    """
    names = [item.name for item in items]
    if not names and not errors:
        errors.append(f"{key}: the list is empty.")
    for name in sorted({name for name in names if names.count(name) > 1}):
        errors.append(f"{key}: the name '{name}' is used more than once.")


def parse(raw):
    """Validate decoded JSON and build a Config.

    Shifts and doctors are checked first, because demand and rules refer to them.

    :param raw: decoded JSON document
    :return: Config
    :raises ConfigError: with all problems found
    """
    _check_fields(raw, {"name", "start", "days", "shifts", "doctors", "demand"}, {"rules", "run"})
    name = _text(raw, "name")
    start = _date(raw["start"], "start")
    length = _integer(raw, "days", 1, MAX_DAYS)
    errors = []
    shifts = _parse_items(raw, "shifts", _parse_shift, errors)
    _check_unique(shifts, "shifts", errors)
    doctors = _parse_items(raw, "doctors", _parse_doctor, errors)
    _check_unique(doctors, "doctors", errors)
    if errors:
        raise ConfigError(errors)
    shift_names = [shift.name for shift in shifts]
    doctor_names = [doctor.name for doctor in doctors]
    demand = _parse_items(
        raw, "demand", lambda item: _parse_demand(item, start, length, shift_names, doctors), errors)
    rules = _parse_items(
        raw, "rules", lambda item: _parse_rule(item, start, length, shift_names, doctor_names), errors)
    if not demand and not errors:
        errors.append("demand: the list is empty.")
    run = None
    try:
        run = _parse_run(raw.get("run", {}))
    except ConfigError as error:
        errors.extend(f"run: {message}" for message in error.errors)
    if errors:
        raise ConfigError(errors)
    warnings = [f"{key} {number}: no selected day lies in the planning period, the item has no effect."
                for key, items in (("demand", demand), ("rules", rules))
                for number, item in enumerate(items, 1) if not item.days]
    config = Config(name, start, length, shifts, doctors, demand, rules, run, tuple(warnings), raw)
    staffed = [config.demand_for(day, shift) for day in range(length) for shift in shift_names]
    if not any(item and item.max for item in staffed):
        raise ConfigError(["demand: no shift needs any doctor."])
    return config


def load(path):
    """Read and validate a configuration file.

    :param path: path to a UTF-8 JSON file, with or without BOM
    :return: Config
    :raises ConfigError: when the file cannot be read, is not JSON or is invalid
    """
    try:
        with open(path, encoding="utf-8-sig") as file:
            raw = json.load(file)
    except OSError as error:
        raise ConfigError([f"file {path} cannot be opened: {error.strerror}."]) from None
    except UnicodeDecodeError:
        raise ConfigError([f"file {path} is not encoded in UTF-8."]) from None
    except json.JSONDecodeError as error:
        raise ConfigError([f"file {path} is not valid JSON, line {error.lineno}, "
                           f"column {error.colno}: {error.msg}."]) from None
    return parse(raw)
