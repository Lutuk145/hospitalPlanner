"""Questions that create or change a configuration. The answers are written in the same form as the JSON file.

Author: Lukáš Knejzlík
"""

import copy
from datetime import date, timedelta
from functools import partial

from config import (MAX_DAYS, MAX_PROCESSES, MODES, PERIODS, RULE_FIELDS, WEEKDAYS, ConfigError, parse,
                    parse_headcount, select_days)
from describe import describe_config, describe_items, describe_run, number_lines
from ethics import risks
from solver import Solver

MOST_NEW_DOCTORS = 100
"""Highest number of doctors created at once by their count."""

DAY_GROUPS = {"workdays": WEEKDAYS[:5], "weekend": WEEKDAYS[5:], "weekends": WEEKDAYS[5:]}
"""Words for more weekdays at once."""

DAYS_HELP = ("  mon wed / workdays / weekend / mon week 2 / weeks 1-2 / mon except week 4\n"
             "  2027-01-08 / 2027-01-08..2027-01-12\nOn which days? Use the words above.")
"""Question for a day selector with examples."""

SENTENCES = (
    ("cannot work (days, shifts)", {"type": "count", "max": 0}, ("doctors", "shifts", "days")),
    ("work only on some shifts", {"type": "count", "max": 0}, ("doctors", "only shifts", "days")),
    ("work only on some days", {"type": "count", "max": 0}, ("doctors", "shifts", "only days")),
    ("work at most N shifts", {"type": "count"}, ("doctors", "max", "period", "shifts", "days")),
    ("work at least N shifts", {"type": "count"}, ("doctors", "min", "period", "shifts", "days")),
    ("work at most N days in a row", {"type": "consecutive"}, ("doctors", "max", "shifts")),
    ("must not work one shift after another the next day", {"type": "succession"}, ("doctors", "first", "next")),
    ("must not work together", {"type": "not_together"}, ("doctors", "shifts", "days")),
    ("work only together with someone", {"type": "only_with"}, ("doctors", "with", "shifts", "days")),
    ("prefer some shifts or days (not binding)", {"type": "preference"}, ("doctors", "shifts", "days")),
)
"""Rules as sentences about doctors: the sentence, the fixed fields of the rule and the fields to ask for."""


class Cancelled(Exception):
    """Enter was pressed at a question that has no default answer, or a command cannot go on. It may have a text."""


def read_answer():
    """Read one line without surrounding spaces.

    :raises EOFError: for the answer quit, which ends the application like the end of the input does
    """
    answer = input("> ").strip()
    if answer.lower() == "quit":
        raise EOFError
    return answer


def ask(question, convert=str, default=None):
    """Ask until the answer is valid.

    :param question: text of the question
    :param convert: function that converts the answer and raises ValueError with an explanation
    :param default: answer used when only Enter is pressed, None when Enter cancels the question
    :return: converted answer
    :raises Cancelled: when Enter is pressed and there is no default
    """
    while True:
        print(question if default is None else f"{question} [Enter = {default}]")
        answer = read_answer()
        if not answer and default is None:
            raise Cancelled
        try:
            return convert(answer or str(default))
        except ValueError as error:
            print(f"  {error}")


def agree(question):
    """Ask a question and return True only for the answer y or yes."""
    print(f"{question} (y/n)")
    return read_answer().lower() in ("y", "yes")


def to_number(low, high, text):
    """Convert text to a whole number from low to high.

    :raises ValueError: when it is not a number or lies outside
    """
    if not text.isdecimal() or not low <= int(text) <= high:
        raise ValueError(f"Enter a whole number from {low} to {high}.")
    return int(text)


def to_date(text):
    """Check a date in the form YYYY-MM-DD and return it as text."""
    try:
        return str(date.fromisoformat(text))
    except ValueError:
        raise ValueError("Enter a date in the form YYYY-MM-DD.") from None


def to_index(options, text):
    """Find an option by its text or by its number counted from 1. Letter case does not matter.

    :return: index in options
    :raises ValueError: when there is no such option
    """
    names = [option.lower() for option in options]
    if text.lower() in names:
        return names.index(text.lower())
    if text.isdecimal() and 1 <= int(text) <= len(options):
        return int(text) - 1
    raise ValueError(f"There is no option {text}.")


def to_options(options, text):
    """Convert numbers or names separated by commas to a list of options."""
    return [options[to_index(options, part.strip())] for part in text.split(",")]


def to_headcount(total, text):
    """Convert "2", "2-3" or "2+" to the JSON form of a headcount.

    :param total: number of doctors in the hospital
    :raises ValueError: when the text has another form or the headcount is not possible
    """
    low, dash, high = text.replace("+", "-").partition("-")
    if not low.strip().isdecimal() or high.strip() and not high.strip().isdecimal():
        raise ValueError("Enter a number like 2, a range like 2-3, or 2+ for at least 2.")
    value = int(low)
    if dash:
        value = {"min": int(low), "max": int(high)} if high.strip() else {"min": int(low)}
    parse_headcount(value, total)
    return value


def to_qualified(known, text):
    """Convert text like "surgery 1, anesthesiology 2" to a dict. A missing number means 1."""
    qualified = {}
    for part in text.split(","):
        name, _, count = part.strip().rpartition(" ")
        if not count.isdecimal() or not name:
            name, count = part.strip(), "1"
        qualified[known[to_index(known, name)]] = int(count)
    return qualified


def to_days(start, length, text):
    """Convert words to a day selector. All kinds of conditions apply together, as in JSON.

    :param start: first date of the planning period
    :param length: number of days in the period
    :param text: weekdays, their groups, "week" with numbers, dates, a range "from..to" and "except" before the rest
    :raises ValueError: when a word is not known or the selection is not possible
    """
    words, _, excluded = text.lower().partition("except")
    selector = {}
    for word in words.replace(",", " ").split():
        first, _, last = word.partition("-")
        if word in DAY_GROUPS:
            selector.setdefault("weekdays", []).extend(DAY_GROUPS[word])
        elif word in WEEKDAYS:
            selector.setdefault("weekdays", []).append(word)
        elif first.isdecimal() and (last or first).isdecimal():
            selector.setdefault("weeks", []).extend(range(int(first), min(int(last or first), MAX_DAYS) + 1))
        elif ".." in word:
            selector["from"], _, selector["to"] = word.partition("..")
        elif word[:1].isdecimal():
            selector.setdefault("dates", []).append(word)
        elif word not in ("week", "weeks"):
            raise ValueError(f"The word {word} is not known.")
    if excluded.strip():
        selector["except"] = to_days(start, length, excluded)
    if not select_days(selector, start, length):
        raise ValueError("No day of the planning period is selected.")
    return selector


def to_doctors(taken, text):
    """Convert names separated by commas, or a number of doctors, to JSON objects.

    :param taken: names that are already used, new numbered names avoid them
    :raises ValueError: when a name is used twice
    """
    names = [name.strip() for name in text.split(",") if name.strip()]
    if text.isdecimal():
        count = to_number(1, MOST_NEW_DOCTORS, text)
        free = [f"Doctor {number}" for number in range(1, count + len(taken) + 1) if f"Doctor {number}" not in taken]
        names = free[:count]
    if not names or len(set(names) | set(taken)) < len(names) + len(taken):
        raise ValueError("Every doctor needs a different name.")
    return [{"name": name} for name in names]


def optional(question, convert, everything):
    """Ask a question that selects everything when only Enter is pressed.

    :param everything: text shown as the default answer
    :return: converted answer, None for everything
    """
    return ask(question, lambda text: None if text == everything else convert(text), everything)


def ask_field(config, rule_type, field):
    """Ask for one field of a rule or of a staffing item.

    :param rule_type: type of the rule, None for staffing
    :param field: name of the field in JSON
    :return: value for JSON, None when the field should be left out because it selects everything
    """
    doctors = [doctor.name for doctor in config.doctors]
    shifts = [shift.name for shift in config.shifts]
    if field in ("doctors", "with"):
        print(number_lines(doctors))
        question = "Together with whom?" if field == "with" else "Which doctors? Numbers or names separated by commas."
        if rule_type and field in RULE_FIELDS[rule_type][0]:
            return ask(question, partial(to_options, doctors))
        return optional(question, partial(to_options, doctors), "each doctor separately")
    if field == "shifts":
        return optional(f"Which shifts? ({', '.join(shifts)})", partial(to_options, shifts), "all shifts")
    if field == "days":
        return optional(DAYS_HELP, partial(to_days, config.start, config.days), "every day")
    if field == "period":
        return PERIODS[ask("Counted over which period? (day, week, whole)", partial(to_index, PERIODS), "whole")]
    if field in ("first", "next"):
        question = "Which shift comes first?" if field == "first" else "Which shift must not follow the next day?"
        return shifts[ask(f"{question} ({', '.join(shifts)})", partial(to_index, shifts))]
    return ask("How many?", partial(to_number, 0, config.days * len(shifts)))


def ask_rules(config):
    """Ask for one rule in the form of a sentence.

    "Only" is stored as a ban of the other shifts or days. Only everything would be no rule, so it is cancelled.

    :return: list with the rule as a JSON object
    """
    sentences = [sentence for sentence, _, _ in SENTENCES]
    print(f"Doctors ...\n{number_lines(sentences)}")
    _, fixed, fields = SENTENCES[ask("Which sentence?", partial(to_index, sentences))]
    rule = dict(fixed)
    for field in fields:
        name = field.removeprefix("only ")
        value = ask_field(config, rule["type"], name)
        if name != field and value is None:
            raise Cancelled
        if field == "only shifts":
            value = [shift.name for shift in config.shifts if shift.name not in value]
        elif field == "only days":
            value = {"except": value}
        if value is not None:
            rule[name] = value
    return [rule]


def ask_demand(config):
    """Ask for the staffing of some shifts on some days.

    :return: list with the staffing item as a JSON object
    """
    item = {field: value for field in ("shifts", "days") if (value := ask_field(config, None, field)) is not None}
    item["doctors"] = ask("How many doctors on each of these shifts? 2, 2-3, or 2+ for at least 2; 0 = nobody",
                          partial(to_headcount, len(config.doctors)))
    known = sorted({name for doctor in config.doctors for name in doctor.qualifications})
    if known and item["doctors"]:
        qualified = optional(f"How many of them need a qualification? For example: {known[0]} 1. "
                             f"Known: {', '.join(known)}", partial(to_qualified, known), "nobody")
        if qualified:
            item["qualified"] = qualified
    return [item]


def ask_doctors(config):
    """Ask for new doctors. Returns a list of JSON objects."""
    return ask("Names separated by commas, or only the number of doctors",
               partial(to_doctors, [doctor.name for doctor in config.doctors]))


def ask_shifts(config):
    """Ask for one shift. Returns a list with its JSON object."""
    return [{"name": ask("Name of the shift"), "start": ask("When does it start? (HH:MM)"),
             "hours": ask("How many hours does it take?", partial(to_number, 1, 24), 12)}]


ASK = {"rules": ask_rules, "demand": ask_demand, "doctors": ask_doctors, "shifts": ask_shifts}
"""Section of the configuration mapped to the function that asks for its new item."""


def choose_item(config, section):
    """Let the user choose an existing item of a section.

    :return: index of the item
    :raises Cancelled: also when the section is empty
    """
    items = describe_items(config, section)
    if not items:
        print("There is nothing to choose from.")
        raise Cancelled
    print(number_lines(items))
    if section in ("doctors", "shifts"):
        items = [item.name for item in getattr(config, section)]
    return ask("Which one?", partial(to_index, items))


def add(section, raw, config):
    """Add an item to the end of a section.

    :param raw: JSON object to be changed
    :param config: Config made from raw before the change. The other actions of the menu have the same parameters.
    """
    raw.setdefault(section, []).extend(ASK[section](config))


def change(section, raw, config):
    """Replace one item of a section, its position stays the same."""
    index = choose_item(config, section)
    raw[section][index:index + 1] = ASK[section](config)


def remove(section, raw, config):
    """Remove one item of a section."""
    del raw[section][choose_item(config, section)]


def rename_doctor(raw, config):
    """Change the name of a doctor, also in all rules."""
    index = choose_item(config, "doctors")
    old, new = config.doctors[index].name, ask("What is the new name?")
    raw["doctors"][index]["name"] = new
    for rule in raw.get("rules", []):
        for field in ("doctors", "with"):
            if field in rule:
                rule[field] = [new if name == old else name for name in rule[field]]


def set_qualifications(raw, config):
    """Replace the qualifications of the chosen doctors."""
    doctors = [doctor.name for doctor in config.doctors]
    print(number_lines(describe_items(config, "doctors")))
    names = ask("Which doctors? Numbers or names separated by commas.", partial(to_options, doctors))
    text = ask("Which qualifications do they have? Separate them by commas, enter - for none.")
    qualifications = [] if text == "-" else [name.strip() for name in text.split(",") if name.strip()]
    for doctor, item in zip(config.doctors, raw["doctors"]):
        if doctor.name in names:
            item["qualifications"] = qualifications


def set_period(raw, config):
    """Change the name of the situation, the first day and the number of days."""
    raw["name"] = ask("Name of the situation", default=config.name)
    raw["start"] = ask("First day (YYYY-MM-DD)", to_date, config.start)
    raw["days"] = ask("Number of days", partial(to_number, 1, MAX_DAYS), config.days)


def set_run(raw, config):
    """Change the search mode, the number of processes and the number of stored rosters."""
    run = config.run
    mode = MODES[ask("Search mode: all = every roster, limit = first N rosters, timeout = within a time limit",
                     partial(to_index, MODES), run.mode)]
    raw["run"] = {**raw.get("run", {}), "mode": mode}
    most = 10 ** 9
    if mode == "limit":
        raw["run"]["limit"] = ask("How many rosters?", partial(to_number, 1, most), run.limit)
    if mode == "timeout":
        raw["run"]["timeout"] = ask("How many seconds?", partial(to_number, 1, most), run.timeout)
    raw["run"]["processes"] = ask("Number of processes", partial(to_number, 1, MAX_PROCESSES), run.processes)
    raw["run"]["stored"] = ask("How many rosters should be stored at most? Others are only counted.",
                               partial(to_number, 0, most), run.stored)


ACTIONS = (
    ("add a rule", "rules", partial(add, "rules")),
    ("change a rule", "rules", partial(change, "rules")),
    ("remove a rule", "rules", partial(remove, "rules")),
    ("add staffing of shifts", "demand", partial(add, "demand")),
    ("change staffing", "demand", partial(change, "demand")),
    ("remove staffing", "demand", partial(remove, "demand")),
    ("add doctors", "doctors", partial(add, "doctors")),
    ("set qualifications", "doctors", set_qualifications),
    ("rename a doctor", "doctors", rename_doctor),
    ("remove a doctor", "doctors", partial(remove, "doctors")),
    ("add a shift", "shifts", partial(add, "shifts")),
    ("change a shift", "shifts", partial(change, "shifts")),
    ("remove a shift", "shifts", partial(remove, "shifts")),
    ("name and period", None, set_period),
    ("search mode and processes", None, set_run),
)
"""Menu of the command edit: the text, the section printed after the change and the function that changes the JSON."""


def print_errors(error):
    """Print all messages of a ConfigError."""
    print("The configuration contains errors:")
    for message in error.errors:
        print(f"  - {message}")


def review(config):
    """Print why no roster can exist, or else what the rules allow although they should not."""
    obstacles = Solver(config).obstacles()
    if obstacles:
        print("With these rules no roster exists:")
    for text in config.warnings + tuple(obstacles or risks(config)):
        print(f"  WARNING: {text}")


def edit(config):
    """Show the menu and change the configuration until the user presses Enter.

    Every change is made in a copy and checked. A change with an error is thrown away as a whole.

    :param config: Config, it is not modified because a running search may use it
    :return: Config after all changes, the same object when there were none
    """
    texts = [text for text, _, _ in ACTIONS]
    while True:
        print(f"\nChanges of the configuration:\n{number_lines(texts)}")
        try:
            _, section, action = ACTIONS[ask("What should be changed? Press Enter to finish.",
                                             partial(to_index, texts))]
        except Cancelled:
            return config
        raw = copy.deepcopy(config.raw)
        try:
            action(raw, config)
            config = parse(raw)
        except Cancelled:
            print("Nothing was changed.")
        except ConfigError as error:
            print_errors(error)
            print("Nothing was changed.")
        else:
            text = number_lines(describe_items(config, section)) if section else describe_config(config)
            print(f"\nNow it is:\n{text}")
            review(config)


def create():
    """Ask for the basic facts about a new hospital.

    It gets a day and a night shift of 12 hours and the rule of at most one shift a day.

    :return: Config
    :raises Cancelled: when the user gives up
    :raises ConfigError: when the answers do not fit together
    """
    monday = date.today() + timedelta(days=7 - date.today().weekday())
    raw = {"name": ask("Name of the situation"),
           "start": ask("First day (YYYY-MM-DD)", to_date, monday),
           "days": ask("Number of days", partial(to_number, 1, MAX_DAYS), 7),
           "shifts": [{"name": "day", "start": "07:00", "hours": 12}, {"name": "night", "start": "19:00", "hours": 12}],
           "doctors": ask("Doctors: names separated by commas, or only their number", partial(to_doctors, [])),
           "demand": [],
           "rules": [{"type": "count", "period": "day", "max": 1}]}
    for shift in raw["shifts"]:
        count = ask(f"How many doctors on every {shift['name']} shift? 2, 2-3, or 2+ for at least 2",
                    partial(to_headcount, len(raw["doctors"])))
        raw["demand"].append({"shifts": [shift["name"]], "doctors": count})
    config = parse(raw)
    print(f"\n{describe_config(config)}")
    review(config)
    return config
