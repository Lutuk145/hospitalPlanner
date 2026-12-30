"""Tests of the control during the search: pause, resume, stop, restart and quit.

Author: Lukáš Knejzlík
"""

import contextlib
import io
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
"""Project root directory."""

sys.path.insert(0, str(ROOT / "src"))

from config import load, parse
from console import Console
from parallel import FINISHED, PAUSED


class ConsoleTest(unittest.TestCase):
    """Commands of the console called directly. The printed text is kept in self.output."""

    def setUp(self):
        """Prepare a console with a search that would take practically forever."""
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = load(ROOT / "config" / "O4V.json")
        config.raw["run"] = {"mode": "all", "processes": 4}
        self.console = Console(parse(config.raw), Path(folder.name))
        self.addCleanup(lambda: self.console.cancel("quit"))
        answers = patch("builtins.input", return_value="y")
        answers.start()
        self.addCleanup(answers.stop)

    def wait(self, condition):
        """Wait until a condition is met, at most 10 seconds."""
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)

    def start(self):
        """Start the search and wait for the first roster of every worker."""
        self.console.start()
        self.wait(lambda: all(self.console.computation.shared.found))

    def test_nothing_starts_by_itself(self):
        """No command except start and restart creates a search."""
        for command in ("status", "watch", "pause", "resume", "stop", "results", "help", "show"):
            with patch("builtins.input", return_value=""):
                self.console.commands[command][0]()
        self.assertIsNone(self.console.computation)

    def test_pause_and_resume(self):
        """Suspended workers do nothing, their time does not run and they continue where they stopped."""
        self.start()
        computation = self.console.computation
        self.console.pause()
        self.wait(lambda: all(state == PAUSED for state in computation.shared.state))
        count, steps, elapsed = computation.count(), list(computation.shared.steps), computation.elapsed
        time.sleep(0.5)
        self.assertEqual((computation.count(), list(computation.shared.steps)), (count, steps))
        self.assertAlmostEqual(computation.elapsed, elapsed, delta=0.1)
        self.console.resume()
        self.wait(lambda: computation.count() > count)
        self.assertEqual(list(computation.shared.finished), [0] * 4)

    def test_pause_does_not_change_the_result(self):
        """A search suspended several times finds the same number of rosters."""
        config = load(ROOT / "config" / "VT2.json")
        self.console.config = replace(config, run=replace(config.run, processes=8))
        self.start()
        computation = self.console.computation
        for _ in range(5):
            self.console.pause()
            time.sleep(0.1)
            self.console.resume()
            time.sleep(0.1)
        computation.join()
        self.assertEqual((computation.count(), computation.ending()), (4_066_278, "complete"))

    def test_stop_wakes_suspended_workers(self):
        """Stop works during a pause, the workers end by themselves and the rosters are kept."""
        self.start()
        self.console.pause()
        self.console.stop()
        computation = self.console.computation
        computation.join(5)
        self.assertEqual(computation.ending(), "interrupted")
        self.assertEqual(list(computation.shared.state), [FINISHED] * 4)
        self.assertTrue(computation.rosters)
        self.assertIn("stopped by the user", self.output.getvalue())

    def test_restart(self):
        """Restart ends the old processes and counts again from zero, also from a pause."""
        self.start()
        old = self.console.computation
        self.console.pause()
        self.console.restart()
        self.assertFalse(any(process.is_alive() for process in old.processes))
        self.assertIsNot(self.console.computation, old)
        self.assertFalse(self.console.computation.paused)
        self.wait(lambda: self.console.computation.count())

    def test_start_twice(self):
        """A second start does not replace the search in progress."""
        self.start()
        computation = self.console.computation
        self.console.start()
        self.assertIs(self.console.computation, computation)
        self.assertIn("already in progress", self.output.getvalue())

    def test_quit(self):
        """Quit and Ctrl+C end the processes at once, also during a pause."""
        for ending in ("quit", KeyboardInterrupt, EOFError):
            with self.subTest(ending=ending):
                self.start()
                computation = self.console.computation
                started = time.monotonic()
                with patch("builtins.input", side_effect=["pause", "nonsense", ending]):
                    self.console.loop()
                self.assertLess(time.monotonic() - started, 1)
                self.assertFalse(any(process.is_alive() for process in computation.processes))
        self.assertIn("Unknown command: nonsense", self.output.getvalue())

    def test_quit_in_the_wizard(self):
        """Quit works also as an answer to a question."""
        self.start()
        processes = self.console.computation.processes
        for answers in (["edit", "1", "quit"], ["edit", "14", "New", "", "", "", "quit"]):
            with patch("builtins.input", side_effect=answers):
                self.console.loop()
            self.assertFalse(any(process.is_alive() for process in processes))

    def test_impossible_situation(self):
        """The reason is announced and no process is started."""
        self.console.config = load(ROOT / "config" / "R5X.json")
        self.console.start()
        self.console.computation.join()
        self.assertEqual(self.console.computation.processes, [])
        self.assertIn("fri 2027-01-08: the shifts cannot be staffed", self.output.getvalue())

    def test_quit_and_continue(self):
        """A new window offers the interrupted search, continues it on request and never starts it by itself."""
        self.start()
        self.console.pause()
        self.wait(lambda: all(state == PAUSED for state in self.console.computation.shared.state))
        time.sleep(0.2)
        count = self.console.computation.count()
        self.console.cancel("quit")
        self.console = Console(load(ROOT / "config" / "VO1.json"), self.console.folder)
        with patch("builtins.input", side_effect=["log", "log 1", "results 1", "log 7", "log x", "start 1", "quit"]):
            self.console.loop()
        self.assertIsNone(self.console.computation)
        output = self.output.getvalue()
        for text in ("Search 1 (", f"found rosters: {count:,}.", "worker 4", "There is no search 7",
                     "Unknown command: log x", "Unknown command: start 1", "INTERRUPTED"):
            self.assertIn(text, output)
        self.console.continue_search()
        self.assertEqual(self.console.computation.config.name, load(ROOT / "config" / "O4V.json").name)
        self.wait(lambda: self.console.computation.count() > count)
        self.console.restart()
        self.assertEqual(self.console.computation.config.name, load(ROOT / "config" / "O4V.json").name)

    def test_log_of_the_running_search(self):
        """The search in progress is shown as such, not as an interrupted one, also when it is suspended."""
        (self.console.folder / "0001.jsonl").write_text('{"nonsense": 1}\n', encoding="utf-8")
        self.start()
        for state in ("running", "suspended"):
            self.console.log()
            self.console.log(2)
            self.console.results(2)
            self.assertEqual(self.output.getvalue().count(f"Search: {state}"), 2)
            self.console.pause()
        self.assertIn("in progress", self.output.getvalue())
        self.assertIn("damaged file", self.output.getvalue())
        self.assertNotIn("INTERRUPTED", self.output.getvalue())
        self.assertTrue(self.console.in_progress())

    def test_what_can_continue(self):
        """Stop and restart close a search, quit does not. A search of another version is refused."""
        self.start()
        self.console.stop()
        self.console.computation.join()
        self.start()
        self.console.restart()
        self.wait(lambda: self.console.computation.count())
        self.console.continue_search()
        self.assertIn("already in progress", self.output.getvalue())
        self.console.cancel("quit")
        self.console.continue_search(1)
        self.console.continue_search(2)
        self.assertIn("Search 1 cannot continue: stopped by the user", self.output.getvalue())
        self.assertIn("Search 2 cannot continue: thrown away", self.output.getvalue())
        self.assertEqual(self.console.unfinished(), 3)
        with patch("console.VERSION", "other"):
            self.assertIsNone(self.console.unfinished())
            self.console.continue_search(3)
        self.assertIn("Search 3 cannot continue, it was started in version", self.output.getvalue())
        self.assertFalse(self.console.in_progress())

    def test_risks_need_an_agreement(self):
        """A refusal starts nothing. The agreement is valid until the rules change, search settings do not matter."""
        with patch("builtins.input", return_value="n"):
            self.console.start()
            self.assertIsNone(self.console.computation)
        self.start()
        with patch("builtins.input", side_effect=AssertionError("no question expected")):
            self.console.restart()
        searching = self.console.computation
        with patch("builtins.input", side_effect=["15", "", "3", "", "", "y"]):
            self.console.edit()
        self.assertIsNot(self.console.computation, searching)
        self.assertEqual(self.console.computation.config.run.processes, 3)

    def test_change_during_the_search(self):
        """The old search goes on with the old rules, unless the user agrees with both the restart and the risks."""
        self.start()
        old, rules = self.console.computation, len(self.console.config.rules)
        for answers in (["n"], ["y", "n"]):
            with patch("builtins.input", side_effect=["1", "4", "Jana", "5", "", "", "", ""] + answers):
                self.console.edit()
            self.assertIs(self.console.computation, old)
            self.assertTrue(self.console.in_progress())
            self.assertEqual(len(old.config.rules), rules)
        self.assertEqual(len(self.console.config.rules), rules + 2)
        self.console.status()
        self.assertIn("This search uses an older configuration", self.output.getvalue())
        self.console.restart()
        self.assertEqual(len(self.console.computation.config.rules), rules + 2)
        self.wait(lambda: self.console.computation.count())

    def test_save_and_load(self):
        """A saved hospital can be opened again. Overwriting and losing changes need an agreement."""
        with patch("console.CONFIGS", self.console.folder):
            with patch("builtins.input", side_effect=["14", "Jiří", "", "", "", "../x", "save", "my file"]):
                self.console.edit()
                self.console.save()
                with contextlib.suppress(StopIteration):
                    self.console.loop()
            self.assertEqual([path.name for path in self.console.folder.glob("*.json")], ["my file.json"])
            self.assertFalse(self.console.unsaved)
            with patch("builtins.input", side_effect=["14", "Other", "", "", "", "my file", "n", "n"]):
                self.console.edit()
                self.console.save()
                self.console.load()
            self.assertEqual(self.console.config.name, "Other")
            with patch("builtins.input", side_effect=["y", "1"]):
                self.console.load()
            self.assertEqual((self.console.config.name, self.console.unsaved), ("Jiří", False))
            (self.console.folder / "a.json").write_text("{", encoding="utf-8")
            with patch("builtins.input", side_effect=["load", "1", "load", "", "new", "", "quit"]):
                self.console.loop()
        self.assertIn("is not valid JSON", self.output.getvalue())
        self.assertEqual(self.console.config.name, "Jiří")

    def test_rosters_and_exports(self):
        """Numbers of rosters belong to the search shown last. Without a number the best roster is used."""
        exports = self.console.folder / "export"
        with patch("console.EXPORTS", exports):
            with patch("builtins.input", side_effect=["roster", "csv 1", "ics", "quit"]):
                self.console.loop()
            self.assertEqual(self.output.getvalue().count("There are no rosters to choose from"), 3)
            large, self.console.config = self.console.config, load(ROOT / "config" / "VO1.json")
            self.console.start()
            self.console.computation.join()
            commands = ["results", "roster 5", "roster 0", "roster 4", "csv 4", "ics", "quit"]
            with patch("builtins.input", side_effect=commands):
                self.console.loop()
            text = self.output.getvalue()
            for expected in ("Best of the 4 stored rosters", "There is no roster 5", "There is no roster 0",
                             "VO1 - Simple planning, roster 4", "Check: no rule is broken"):
                self.assertIn(expected, text)
            self.assertEqual(sorted(path.name for path in exports.iterdir()),
                             ["search 1 roster 1", "search 1 roster 4.csv"])
            self.console.config = large
            self.start()
            self.console.results(1)
            table = exports / "search 1 roster 4.csv"
            table.write_text("notes", encoding="utf-8")
            with patch("builtins.input", return_value="n"):
                self.console.csv(4)
            self.assertEqual(table.read_text(encoding="utf-8"), "notes")
            with patch("console.write_csv", side_effect=PermissionError(13, "Permission denied")):
                self.console.csv(4)
            self.assertIn("Permission denied. Close it", self.output.getvalue())
            self.console.csv(3)
            self.assertTrue((exports / "search 1 roster 3.csv").exists())

    def test_unexpected_error(self):
        """An error in the thread of the search is announced and the console stays usable."""
        with patch("parallel.Solver", side_effect=MemoryError("test")):
            self.console.start()
            self.console.computation.join()
        self.assertIn("MemoryError", self.output.getvalue())
        self.start()


if __name__ == "__main__":
    unittest.main()
