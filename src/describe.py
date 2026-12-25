"""Czech sentences describing a parsed configuration."""

CZECH_DAYS = ("po", "út", "st", "čt", "pá", "so", "ne")
"""Weekday abbreviations, indexed like date.weekday()."""

CZECH_PERIODS = {"day": "za den", "week": "za týden", "whole": "za celé období"}
"""Count rule period mapped to its Czech wording."""

SHOWN_DAYS = 7
"""Number of dates listed before the rest is summarised by a count."""


def format_date(config, day):
    """Return a zero-based day index as Czech weekday and date, for example "po 4. 1."."""
    date = config.date_of(day)
    return f"{CZECH_DAYS[date.weekday()]} {date.day}. {date.month}."


def describe_days(config, days):
    """List the selected days.

    :param days: set of zero-based day indexes
    :return: "každý den" for the whole period, otherwise dates with a total for long lists
    """
    if len(days) == config.days:
        return "každý den"
    if not days:
        return "žádný den"
    shown = ", ".join(format_date(config, day) for day in sorted(days)[:SHOWN_DAYS])
    return shown if len(days) <= SHOWN_DAYS else f"{shown} a další (celkem dnů: {len(days)})"


def _describe_names(names, everything, all_text):
    """Join names with commas, or return all_text when every name is selected."""
    return all_text if len(names) == len(everything) else ", ".join(names)


def describe_demand(config, demand):
    """Return one line about the staffing of the selected shifts."""
    shifts = _describe_names(demand.shifts, config.shifts, "všechny služby")
    text = f"{shifts}, {describe_days(config, demand.days)}: počet lékařů {demand.doctors}"
    for name, count in demand.qualified.items():
        text += f", s kvalifikací {name} alespoň {count}"
    return text


def describe_rule(config, rule):
    """Return one line saying how the application understood a rule."""
    doctors = _describe_names(rule.doctors, config.doctors, "každý lékař")
    shifts = _describe_names(rule.shifts, config.shifts, "všechny služby")
    where = f"{shifts}, {describe_days(config, rule.days)}"
    if rule.type == "count":
        if rule.max == 0:
            return f"{doctors}: nesmí sloužit ({where})"
        limits = []
        if rule.min is not None:
            limits.append(f"alespoň {rule.min}")
        if rule.max is not None:
            limits.append(f"nejvýše {rule.max}")
        return f"{doctors}: počet služeb {CZECH_PERIODS[rule.period]} {' a '.join(limits)} ({where})"
    if rule.type == "consecutive":
        return f"{doctors}: počet dnů za sebou nejvýše {rule.max} ({shifts})"
    if rule.type == "succession":
        return f"{doctors}: po službě {rule.first} nesmí následující den na službu {rule.next_shift}"
    if rule.type == "not_together":
        return f"{doctors}: nesmějí sloužit společně ({where})"
    if rule.type == "only_with":
        return f"{doctors}: slouží jen společně s aspoň jedním z: {', '.join(rule.partners)} ({where})"
    return f"{doctors}: preferuje {where}, nezávazné"


def describe_run(run):
    """Return one line about the search mode and limits."""
    modes = {
        "all": "BEZ OMEZENÍ, všechny rozpisy",
        "limit": f"LIMIT, počet rozpisů {run.limit}",
        "timeout": f"TIMEOUT, nejdéle {run.timeout} s",
    }
    return f"{modes[run.mode]}; procesů: {run.processes}; rozpisů ukládaných na disk nejvýše: {run.stored}"


def describe_config(config):
    """Return a multi-line summary of the whole configuration including warnings."""
    lines = [
        f"Zadání: {config.name}",
        f"Období: {format_date(config, 0)} {config.start.year} až {format_date(config, config.days - 1)} "
        f"{config.date_of(config.days - 1).year}, dnů: {config.days}",
        "",
        "Služby:",
    ]
    lines += [f"  {shift.name}: od {shift.start:%H:%M}, {shift.hours} h" for shift in config.shifts]
    lines += ["", "Lékaři:"]
    lines += [f"  {doctor.name}: {', '.join(doctor.qualifications) or 'bez atestace'}" for doctor in config.doctors]
    lines += ["", "Obsazení (pozdější položka přebíjí dřívější):"]
    lines += [f"  {number}. {describe_demand(config, item)}" for number, item in enumerate(config.demand, 1)]
    lines += ["", "Pravidla:"]
    lines += [f"  {number}. {describe_rule(config, item)}" for number, item in enumerate(config.rules, 1)]
    lines += ["", f"Výpočet: {describe_run(config.run)}"]
    lines += [f"VAROVÁNÍ: {warning}" for warning in config.warnings]
    return "\n".join(lines)
