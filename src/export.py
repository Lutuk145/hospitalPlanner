"""Files with one roster: a table for Excel and calendars for the phones of the doctors.

Author: Lukáš Knejzlík
"""

import csv
import re
import uuid
import winreg
from datetime import datetime, timedelta, timezone
from pathlib import Path

from describe import roster_rows

EXPORTS = Path(__file__).resolve().parent.parent / "export"
"""Folder of the exported files."""

LINE_BYTES = 75
"""Longest line of a calendar allowed by the format."""

LINE_PART = 35
"""Characters in one part of a longer line. A Czech letter takes two bytes."""


def list_separator():
    """Return the character that Excel expects between columns, a semicolon in Czech Windows, a comma in English."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International") as key:
        return winreg.QueryValueEx(key, "sList")[0][:1] or ";"


def write_csv(config, roster, path):
    """Write a roster as the table shown on the screen.

    The separator from the settings of Windows and the mark of UTF-8 at the beginning make Excel open it correctly.

    A name that looks like a formula gets an apostrophe, otherwise Excel would calculate it.

    :param path: Path of the file, its folder is created
    :raises OSError: when the file cannot be written, for example because it is open in Excel
    """
    rows = [["'" + cell if re.match("[=+@-].", cell) else cell for cell in row] for row in roster_rows(config, roster)]
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file, delimiter=list_separator()).writerows(rows)


def write_calendars(config, roster, folder):
    """Write one calendar for every doctor who has a shift. Calendars already in the folder are deleted.

    The number at the beginning of the file name keeps apart names that differ only in letter case
    or in the characters that Windows does not allow.

    :param folder: Path of the folder for this roster, it is created
    :return: list of names of the doctors without any shift, they have no file
    :raises OSError: when a file cannot be written
    """
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.ics"):
        old.unlink()
    idle = []
    for number, doctor in enumerate(config.doctors, 1):
        if not any(doctor.name in team for team in roster.values()):
            idle.append(doctor.name)
            continue
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", doctor.name)
        text = calendar(config, roster, doctor.name)
        (folder / f"{number:02} {name}.ics").write_bytes(text.encode())
    return idle


def calendar(config, roster, doctor):
    """Return the shifts of a doctor in the iCalendar format (RFC 5545).

    The times have no time zone, so the phone shows them as the local time of the hospital.
    The identifier of an event depends only on the hospital, doctor, day and shift,
    so a calendar application can recognise an event that was imported before.

    :param doctor: name of the doctor
    """
    shifts = {shift.name: shift for shift in config.shifts}
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Hospital shift planner//EN"]
    for (day, name), team in roster.items():
        if doctor in team:
            start = datetime.combine(config.date_of(day), shifts[name].start)
            others = ", ".join(other for other in team if other != doctor) or "nobody"
            lines += [
                "BEGIN:VEVENT",
                f"UID:{uuid.uuid5(uuid.NAMESPACE_URL, repr((config.name, doctor, str(start), name)))}",
                f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
                f"DTSTART:{start:%Y%m%dT%H%M%S}",
                f"DTEND:{start + timedelta(hours=shifts[name].hours):%Y%m%dT%H%M%S}",
                f"SUMMARY:{escape(f'Shift {name}')}",
                f"DESCRIPTION:{escape(f'{config.name}, on the shift with: {others}')}",
                "END:VEVENT",
            ]
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines)


def escape(text):
    """Mark the characters that have a special meaning in a calendar with a backslash.

    Line breaks cannot occur here, the configuration refuses them.
    """
    return re.sub(r"([\\;,])", r"\\\1", text)


def fold(line):
    """Divide a long line. Every further part begins with a space, the reader joins them again."""
    if len(line.encode()) <= LINE_BYTES:
        return line
    return "\r\n ".join(line[start:start + LINE_PART] for start in range(0, len(line), LINE_PART))
