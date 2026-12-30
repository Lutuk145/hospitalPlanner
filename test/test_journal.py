"""Tests of the journal: continuing after an interruption at any moment, a killed application, the folder lock.

Author: Lukáš Knejzlík
"""

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
"""Project root directory."""

sys.path.insert(0, str(ROOT / "src"))

from config import VERSION, load, parse
from journal import History, Journal, create_record, journals, lock_folder, new_path, read_ends
from parallel import Computation, Shared, remaining, search_task
from solver import Solver

KILLED = """
import sys
from pathlib import Path
sys.path.insert(0, {source!r})
from journal import History, Journal
from parallel import Computation
if __name__ == "__main__":
    path = Path({path!r})
    history = History(path)
    Computation(history.config, journal=Journal(path, history.size), history=history).run()
"""
"""Program that continues a search. The test kills it."""


def example(name, days=None, **run):
    """Load an example with other run options and possibly a shorter period."""
    raw = load(ROOT / "config" / f"{name}.json").raw
    raw["run"] = run
    raw["days"] = days or raw["days"]
    return parse(raw)


def unique(rosters):
    """Convert rosters to a set that ignores order."""
    return {frozenset(roster.items()) for roster in rosters}


class JournalTest(unittest.TestCase):
    """Every test has its own folder."""

    def setUp(self):
        """Create the folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_order_of_rosters(self):
        """A roster keeps its number when the search is read back from the journal."""
        path = new_path(self.folder)
        computation = Computation(example("VT2", mode="limit", limit=2000, processes=4), journal=Journal(path))
        computation.run()
        self.assertEqual(len(computation.rosters), 1000)
        self.assertEqual(History(path).rosters, computation.rosters)

    def test_position(self):
        """A search cut at any heartbeat continues with the next roster, none is lost or repeated."""
        with patch("solver.HEARTBEAT", 1):
            config = example("VT2", days=2)
            solver, found, cuts = Solver(config), [], []
            for is_roster in solver.search():
                if is_roster:
                    found.append(solver.as_dict())
                else:
                    cuts.append((len(found), solver.position(0)))
            self.assertGreater(len(cuts), len(found))
            for count, position in cuts:
                solver = Solver(config)
                rest = [solver.as_dict() for is_roster in solver.search(position=position) if is_roster]
                self.assertEqual(rest, found[count:])

    def simulate(self, path, stop_after=None):
        """Continue a search in this process with a position saved after every tried team.

        :param stop_after: number of records after which the search ends as if the computer was switched off
        """
        history = History(path)
        journal = Journal(path, history.size)
        journal.write(create_record("supervisor", "continue"))
        limited = history.config.run.mode == "limit"
        shared = Shared(1, history.count() if limited else len(history.rosters))
        records = []
        shared.send = lambda index, event, **data: records.append(create_record("worker 1", event, **data))
        solver = Solver(history.config)
        for item in remaining(solver.split(5), history.counts, history.positions):
            if not shared.stop.is_set():
                search_task(0, solver, item, shared)
        for record in json.loads(json.dumps(records[:stop_after])):
            journal.write(record)
        journal.close()

    def test_cut_anywhere(self):
        """Whatever part of the end of a journal is lost, also twice, the final result is exact."""
        with patch("solver.HEARTBEAT", 1), patch("parallel.SAVE_INTERVAL", -1):
            for run, expected in (({"mode": "all"}, None), ({"mode": "limit", "limit": 7}, 7)):
                config = example("VT2", days=2, **run)
                solver = Solver(config)
                every = unique(solver.as_dict() for is_roster in solver.search() if is_roster)
                expected = expected or len(every)
                path = self.folder / "0001.jsonl"
                path.write_text(json.dumps(create_record("main", "search", version=VERSION, config=config.raw)) + "\n",
                                encoding="utf-8")
                self.simulate(path)
                lines = path.read_bytes().splitlines(keepends=True)
                self.assertGreater(len(lines), 20)
                for cut in range(1, len(lines)):
                    with self.subTest(run=run, cut=cut):
                        path.write_bytes(b"".join(lines[:cut]) + lines[cut][:cut % len(lines[cut])] + b"\0" * (cut % 3))
                        self.simulate(path, stop_after=cut % 11)
                        self.simulate(path)
                        history = History(path)
                        self.assertEqual((history.count(), len(history.rosters)), (expected, expected))
                        self.assertEqual(len(unique(history.rosters)), expected)
                        self.assertLessEqual(unique(history.rosters), every)

    def killed(self, path, seconds):
        """Continue a search in another process and kill that process after some time."""
        program = self.folder / "killed.py"
        program.write_text(KILLED.format(source=str(ROOT / "src"), path=str(path)), encoding="utf-8")
        process = subprocess.Popen([sys.executable, str(program)], stdin=subprocess.DEVNULL)
        time.sleep(seconds)
        self.assertIsNone(process.poll())
        process.kill()
        process.wait()

    def prepare(self, config):
        """Create a journal that contains only its first record."""
        path = new_path(self.folder)
        journal = Journal(path)
        journal.write(create_record("main", "search", version=VERSION, config=config.raw))
        journal.close()
        return path

    def finish(self, path):
        """Continue a search to the end and return the state read back from its journal."""
        history = History(path)
        computation = Computation(history.config, journal=Journal(path, history.size), history=history)
        computation.run()
        saved = History(path)
        self.assertEqual((saved.count(), saved.ending(), len(saved.rosters), saved.finished()),
                         (computation.count(), computation.ending(), len(computation.rosters), computation.finished()))
        return saved

    def test_killed_application(self):
        """VT2 killed twice in the middle has the exact number of rosters in the end."""
        path = self.prepare(example("VT2", mode="all", processes=2))
        self.killed(path, 4)
        first = History(path).count()
        self.assertGreater(first, 0)
        self.killed(path, 4)
        self.assertGreater(History(path).count(), first)
        history = self.finish(path)
        self.assertEqual((history.count(), history.ending()), (4_066_278, "complete"))
        self.assertEqual(len(unique(history.rosters)), 1000)

    def test_killed_inside_of_a_task(self):
        """A search too large to finish a single task does not start again from zero."""
        path = self.prepare(example("O4V", mode="timeout", timeout=8, processes=4))
        self.killed(path, 6)
        history = History(path)
        self.assertEqual(history.finished(), 0)
        self.assertGreater(history.count(), 0)
        before, elapsed = history.count(), history.elapsed
        started = time.monotonic()
        history = self.finish(path)
        self.assertGreater(history.count(), before)
        self.assertLess(time.monotonic() - started, 8 - elapsed + 3)
        self.assertEqual(history.ending(), "timeout")

    def test_killed_worker(self):
        """A search that failed because of a killed worker can continue and nothing is missing."""
        path = new_path(self.folder)
        computation = Computation(example("VT2", mode="all", processes=4), journal=Journal(path))
        computation.start()
        while not computation.finished():
            time.sleep(0.05)
        computation.processes[2].kill()
        computation.join(10)
        self.assertEqual(computation.ending(), "failed")
        self.assertIn("worker 3", History(path).error)
        history = self.finish(path)
        self.assertEqual((history.count(), history.ending(), history.error), (4_066_278, "complete", None))

    def test_numbers(self):
        """The next number follows the highest one and the ends of a journal are read, also a damaged one."""
        (self.folder / "0009.jsonl").write_bytes(b"")
        (self.folder / "notes.jsonl").write_bytes(b"")
        self.assertEqual(new_path(self.folder).name, "0010.jsonl")
        self.assertEqual(read_ends(journals(self.folder)[9]), (None, None))
        self.assertRaises(ValueError, History, self.folder / "0009.jsonl")

    def test_failed_write(self):
        """An error of the disk turns the journal off, the search still ends correctly."""
        journal = Journal(self.folder / "missing" / "0001.jsonl")
        self.assertTrue(journal.error)
        with patch("journal.os.fsync", side_effect=OSError("disk removed")):
            computation = Computation(example("VO1", processes=2), journal=Journal(new_path(self.folder)))
            computation.run()
        self.assertEqual((computation.count(), computation.ending()), (4, "complete"))
        self.assertEqual(computation.journal.error, "disk removed")

    def test_lock(self):
        """The folder can be locked once. The lock ends with the process that holds it, even a killed one."""
        program = (f"import sys, pathlib; sys.path.insert(0, {str(ROOT / 'src')!r}); import journal; "
                   f"file = journal.lock_folder(pathlib.Path({str(self.folder)!r})); "
                   "print(1, flush=True); sys.stdin.read()")
        holder = subprocess.Popen([sys.executable, "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        holder.stdout.readline()
        self.assertIsNone(lock_folder(self.folder))
        holder.kill()
        holder.communicate()
        file = lock_folder(self.folder)
        self.assertIsNotNone(file)
        file.close()


if __name__ == "__main__":
    unittest.main()
