"""Command line entry point of the hospital shift planner."""

import signal
import sys
import time
from pathlib import Path

from config import ConfigError, load
from describe import describe_config, describe_roster
from parallel import Computation
from solver import Solver
from verify import assignment_count, brute_force, violations

VERSION = "0.3.0"
"""Application version, raised with every finished stage."""

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "VO1.json"
"""Configuration used when no path is given on the command line."""

SHOWN_ROSTERS = 10
"""Number of rosters printed after the search."""

PROOF_LIMIT = 100_000
"""Highest number of assignments for which the result is compared with brute force."""


def print_result(computation):
    """Print the first stored rosters, their check, the work of each process and whether the count is final.

    A complete search of a small problem is also compared with brute force.

    :param computation: finished Computation
    """
    config, rosters, count = computation.config, computation.rosters, computation.count()
    for number, roster in enumerate(rosters[:SHOWN_ROSTERS], 1):
        print(f"\nRoster {number}:\n{describe_roster(config, roster)}")
    endings = {
        "complete": "the whole space was searched, there are no other rosters",
        "limit": "stopped at the limit, more rosters may exist",
        "timeout": "stopped by the timeout, more rosters may exist",
        "interrupted": "interrupted by the user, more rosters may exist",
        "failed": "INCOMPLETE, a worker process ended unexpectedly",
    }
    print("\nWork of the processes:")
    for index, process in enumerate(computation.processes):
        print(f"  {index + 1:2}. PID {process.pid}: finished tasks {computation.shared.finished[index]}, "
              f"found rosters {computation.shared.found[index]}")
    print(f"Finished tasks: {sum(computation.shared.finished)} of {len(computation.tasks)}")
    print(f"\nFound rosters: {count} ({endings[computation.ending()]}).")
    broken = sum(bool(violations(config, roster)) for roster in rosters)
    print(f"Stored rosters: {len(rosters)}, of which break a rule: {broken}")
    total = assignment_count(config)
    if computation.ending() == "complete" and total <= PROOF_LIMIT:
        valid = sum(1 for _ in brute_force(config))
        verdict = "matches" if valid == count else "DOES NOT MATCH"
        print(f"Proof of completeness: brute force tried all {total} assignments, {valid} are valid, {verdict}.")


def main():
    """Load the configuration named by the first argument, print it and search after the user confirms.

    :return: process exit code, 0 on success, 1 for an invalid configuration
    """
    sys.stdout.reconfigure(encoding="utf-8")
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG
    print(f"Hospital shift planner {VERSION}\n")
    try:
        config = load(path)
    except ConfigError as error:
        print("The configuration contains errors:")
        for message in error.errors:
            print(f"  - {message}")
        return 1
    print(describe_config(config))
    try:
        input("\nPress Enter to start the search, Ctrl+C to quit or to stop a running search. ")
    except (KeyboardInterrupt, EOFError):
        return 0
    obstacles = Solver(config).obstacles()
    if obstacles:
        print("\nNo roster exists:")
        for message in obstacles:
            print(f"  - {message}")
        return 0
    started = time.monotonic()
    computation = Computation(config)
    signal.signal(signal.SIGINT, lambda *_: computation.stop("interrupted"))
    computation.run()
    elapsed = time.monotonic() - started
    signal.signal(signal.SIGINT, signal.default_int_handler)
    print_result(computation)
    print(f"Search time: {elapsed:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
