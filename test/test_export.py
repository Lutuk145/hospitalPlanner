"""Tests of the comparison of rosters and of the exported files.

Author: Lukáš Knejzlík
"""

import csv
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from test_solver import problem

from config import parse
from describe import describe_totals
from export import list_separator, write_calendars, write_csv
from rating import Rating, ranking, rate, totals

NIGHTS = {"type": "preference", "doctors": ["Adam"], "shifts": ["night"]}
"""Wish of Adam to work at night."""

ROSTER = {(0, "day"): ("Barbora",), (0, "night"): ("Adam",), (1, "day"): ("Adam",), (1, "night"): ("Cyril",),
          (2, "day"): ("Barbora",), (2, "night"): ("Adam",)}
"""Friday to Sunday. Adam has three shifts, two at night. David has none."""


def weekend(rules):
    """Return a problem from Friday to Sunday."""
    return problem(rules, start="2027-01-08")


class RatingTest(unittest.TestCase):
    """Values counted by hand."""

    def test_totals(self):
        """The night from Friday to Saturday belongs to Friday. A doctor without shifts is not left out."""
        result = totals(weekend([NIGHTS]), ROSTER)
        adam = result["Adam"]
        self.assertEqual((adam.worked, adam.shifts["night"], adam.weekend), (3, 2, 2))
        self.assertEqual((adam.hours, adam.fulfilled), (36, 2))
        self.assertEqual((result["David"].worked, result["David"].has_wish), (0, False))
        self.assertEqual(rate(weekend([NIGHTS]), ROSTER), Rating(2, 3, 0, 3))
        self.assertIn("2/3 (67 %)", describe_totals(weekend([NIGHTS]), ROSTER))

    def test_more_wishes_apply_together(self):
        """Nights at a weekend: only the last shift agrees with both wishes."""
        rule = {"type": "preference", "doctors": ["Adam"], "days": {"weekdays": ["sat", "sun"]}}
        self.assertEqual(rate(weekend([NIGHTS, rule]), ROSTER).fulfilled, 1)

    def test_ranking(self):
        """Wishes decide first, then the difference in the number of shifts, then the number of the roster."""
        fair = {**ROSTER, (0, "day"): ("David",)}
        happy = {**ROSTER, (1, "day"): ("Barbora",)}
        without_adam = {slot: ("Cyril",) if team == ("Adam",) else team for slot, team in ROSTER.items()}
        rosters = [without_adam, ROSTER, fair, happy, happy]
        self.assertEqual([number for number, _ in ranking(weekend([NIGHTS]), rosters)], [4, 5, 3, 2, 1])
        self.assertEqual([number for number, _ in ranking(weekend([]), rosters)][0], 3)


class FilesTest(unittest.TestCase):
    """Exported files read back."""

    def setUp(self):
        """Create a folder and a hospital with a name that is not allowed in a file name."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "export"
        self.names = {"Adam": "Žofie Nováková, Ph.D.; vedoucí oddělení chirurgie", "Barbora": "a/b:c?",
                      "Cyril": "A/B:C?", "David": "David"}
        raw = weekend([]).raw
        raw["doctors"] = [{"name": name} for name in self.names.values()]
        self.config = parse(raw)
        self.roster = {slot: tuple(self.names[name] for name in team) for slot, team in ROSTER.items()}
        self.roster[2, "night"] += (self.names["Barbora"],)

    def test_table(self):
        """The table has a header and one row per day, Czech letters and names with separators are kept."""
        path = self.folder / "roster.csv"
        for separator in ";,":
            with self.subTest(separator=separator), patch("export.list_separator", return_value=separator):
                write_csv(self.config, self.roster, path)
                header = separator.join(["date", "day", "night"]).encode()
                self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf" + header + b"\r\n"))
                with open(path, encoding="utf-8-sig", newline="") as file:
                    rows = list(csv.reader(file, delimiter=separator))
                self.assertEqual(rows[1], ["fri 2027-01-08", "a/b:c?", self.names["Adam"]])
                self.assertEqual(len(rows), 4)
        self.assertEqual(len(list_separator()), 1)

    def test_formula(self):
        """A name that Excel would calculate is written as text, an empty shift stays a dash."""
        raw = weekend([]).raw
        raw["doctors"][0]["name"] = "=1+1"
        write_csv(parse(raw), {(0, "day"): ("=1+1",)}, self.folder / "roster.csv")
        text = (self.folder / "roster.csv").read_text(encoding="utf-8-sig")
        self.assertIn(f"fri 2027-01-08{list_separator()}'=1+1{list_separator()}-\n", text)

    def test_calendars(self):
        """Every doctor with a shift has a valid file with exactly their shifts. An older file is removed."""
        folder = self.folder / "search 1 roster 1"
        folder.mkdir(parents=True)
        (folder / "04 David.ics").write_text("old", encoding="utf-8")
        self.assertEqual(write_calendars(self.config, self.roster, folder), ["David"])
        files = sorted(folder.iterdir())
        self.assertEqual([path.name for path in files], [
            "01 Žofie Nováková, Ph.D.; vedoucí oddělení chirurgie.ics", "02 a_b_c_.ics", "03 A_B_C_.ics"])
        identifiers = []
        for path, name in zip(files, self.names.values()):
            data = path.read_bytes()
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
            self.assertLessEqual(max(map(len, data.split(b"\r\n"))), 75)
            text = data.decode().replace("\r\n ", "")
            identifiers += re.findall("^UID:(.*)\r$", text, re.MULTILINE)
            pattern = r"BEGIN:VEVENT.*?DTSTART:(\S+)\r\nDTEND:(\S+)\r\nSUMMARY:Shift (\w+).*?END:VEVENT"
            events = re.findall(pattern, text, re.DOTALL)
            expected = {(day, shift) for (day, shift), team in self.roster.items() if name in team}
            self.assertEqual({((datetime.strptime(start, "%Y%m%dT%H%M%S").date() - self.config.start).days, shift)
                              for start, _, shift in events}, expected)
            self.assertEqual(len(events), len(expected))
        self.assertEqual(len(set(identifiers)), len(self.roster) + 1)
        adam = files[0].read_text(encoding="utf-8")
        self.assertIn("DTSTART:20270110T190000\nDTEND:20270111T070000", adam)
        barbora = files[1].read_bytes().decode().replace("\r\n ", "")
        self.assertIn(r"with: Žofie Nováková\, Ph.D.\; vedoucí oddělení chirurgie", barbora)


if __name__ == "__main__":
    unittest.main()
