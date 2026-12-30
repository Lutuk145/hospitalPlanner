"""Tests of the parallel search: completeness, no duplicates, modes and a killed worker.

Author: Lukáš Knejzlík
"""

import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
"""Project root directory."""

sys.path.insert(0, str(ROOT / "src"))

from config import load
from parallel import Computation
from solver import Solver
from verify import violations


def example(name, **run):
    """Load an example and replace some of its run options."""
    config = load(ROOT / "config" / f"{name}.json")
    return replace(config, run=replace(config.run, **run))


def compute(name, **run):
    """Run an example in parallel to the end and return the Computation."""
    computation = Computation(example(name, **run))
    computation.run()
    return computation


def unique(rosters):
    """Convert rosters to a set that ignores order."""
    return {frozenset(roster.items()) for roster in rosters}


class SplitTest(unittest.TestCase):
    """Division of the search into tasks."""

    def test_tasks_cover_everything_once(self):
        """The tasks give the same rosters in the same order as one search, for any number of tasks.

        The order matters, because preferred and less loaded doctors must be tried first.
        """
        config = replace(example("VT2"), days=2)
        solver = Solver(config)
        whole = [solver.as_dict() for is_roster in solver.search() if is_roster]
        for target in (1, 2, 7, 30, 2000):
            with self.subTest(target=target):
                found = []
                for prefix in solver.split(target):
                    solver.load(prefix)
                    found += [solver.as_dict() for is_roster in solver.search(len(prefix)) if is_roster]
                self.assertEqual(found, whole)


class ModesTest(unittest.TestCase):
    """The three modes of the application."""

    def test_all(self):
        """The number of rosters does not depend on the number of processes and matches the sequential search."""
        for processes in (3, 8):
            with self.subTest(processes=processes):
                computation = compute("VT2", mode="all", processes=processes)
                self.assertEqual(computation.count(), 4_066_278)
                self.assertEqual(computation.ending(), "complete")
                self.assertEqual(computation.finished(), computation.total)
                self.assertEqual(len(unique(computation.rosters)), 1000)

    def test_limit(self):
        """Exactly N different valid rosters are found although all processes compete for the last one."""
        computation = compute("VU3", mode="limit", limit=500, processes=8)
        self.assertEqual(computation.count(), 500)
        self.assertEqual(len(unique(computation.rosters)), 500)
        self.assertEqual(computation.ending(), "limit")
        self.assertFalse(any(violations(computation.config, roster) for roster in computation.rosters))

    def test_limit_above_total(self):
        """All rosters are found when there are fewer than N."""
        computation = compute("VO1", mode="limit", limit=10, processes=8)
        self.assertEqual((computation.count(), computation.ending()), (4, "complete"))

    def test_timeout(self):
        """The search ends soon after the limit even when the rosters come faster than they are stored."""
        started = time.monotonic()
        computation = compute("O4V", mode="timeout", timeout=2, stored=1_000_000, processes=4)
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual(computation.ending(), "timeout")
        self.assertEqual(len(computation.rosters), computation.count())


class FailureTest(unittest.TestCase):
    """Unexpected end of a worker."""

    def test_killed_worker(self):
        """The run ends as failed instead of waiting forever and no process is left."""
        computation = Computation(example("O4V", mode="all", processes=4))
        runner = threading.Thread(target=computation.run, daemon=True)
        runner.start()
        while not computation.count():
            time.sleep(0.05)
        computation.processes[0].kill()
        runner.join(10)
        self.assertFalse(runner.is_alive())
        self.assertEqual(computation.ending(), "failed")
        self.assertFalse(any(process.is_alive() for process in computation.processes))


if __name__ == "__main__":
    unittest.main()
