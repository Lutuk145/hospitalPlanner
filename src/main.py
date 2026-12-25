"""Command line entry point of the hospital shift planner."""

import sys
import time
from pathlib import Path

from config import ConfigError, load
from describe import describe_config, describe_roster
from solver import Solver
from verify import assignment_count, brute_force, violations

VERSION = "0.2.0"
"""Application version, raised with every finished stage."""

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "VO1.json"
"""Configuration used when no path is given on the command line."""

SHOWN_ROSTERS = 10
"""Number of rosters printed after the search."""

PROOF_LIMIT = 100_000
"""Highest number of assignments for which the result is compared with brute force."""


def run_search(config):
    """Search in this process according to the configured mode. Ctrl+C stops the search early.

    :return: tuple of the number of found rosters, the first SHOWN_ROSTERS of them and the reason of the end
    """
    solver = Solver(config)
    count = 0
    shown = []
    deadline = time.monotonic() + config.run.timeout
    try:
        for is_roster in solver.search():
            if is_roster:
                count += 1
                if len(shown) < SHOWN_ROSTERS:
                    shown.append(solver.as_dict())
                if config.run.mode == "limit" and count == config.run.limit:
                    return count, shown, "limit"
            elif config.run.mode == "timeout" and time.monotonic() > deadline:
                return count, shown, "timeout"
    except KeyboardInterrupt:
        return count, shown, "interrupted"
    return count, shown, "complete"


def print_result(config, count, shown, reason):
    """Print the found rosters, their check and whether the count is final.

    A complete search of a small problem is also compared with brute force.
    """
    for number, roster in enumerate(shown, 1):
        print(f"\nRoster {number}:\n{describe_roster(config, roster)}")
    endings = {
        "complete": "the whole space was searched, there are no other rosters",
        "limit": "stopped at the limit, more rosters may exist",
        "timeout": "stopped by the timeout, more rosters may exist",
        "interrupted": "interrupted by the user, more rosters may exist",
    }
    print(f"\nFound rosters: {count} ({endings[reason]}).")
    print(f"Printed rosters that break a rule: {sum(bool(violations(config, roster)) for roster in shown)}")
    total = assignment_count(config)
    if reason == "complete" and total <= PROOF_LIMIT:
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
    count, shown, reason = run_search(config)
    elapsed = time.monotonic() - started
    print_result(config, count, shown, reason)
    print(f"Search time: {elapsed:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
