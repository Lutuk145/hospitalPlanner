"""Command line entry point of the hospital shift planner."""

import sys
from pathlib import Path

from config import VERSION, ConfigError, load
from console import Console
from describe import describe_config
from journal import LOGS, lock_folder

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "VO1.json"
"""Configuration used when no path is given on the command line."""


def main():
    """Load the configuration named by the first argument, print it and read commands.

    The lock is held by the open file in the variable lock until the application ends.

    :return: process exit code, 0 on success, 1 for an invalid configuration or a second instance
    """
    sys.stdout.reconfigure(encoding="utf-8")
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG
    print(f"Hospital shift planner {VERSION}\n")
    try:
        lock = lock_folder(LOGS)
        if lock is None:
            print("The application is already running from this folder. Use the window that is already open.")
            return 1
    except OSError as error:
        print(f"Warning: searches cannot be recorded, the folder {LOGS} is not writable ({error.strerror}).\n")
    try:
        config = load(path)
    except ConfigError as error:
        print("The configuration contains errors:")
        for message in error.errors:
            print(f"  - {message}")
        return 1
    print(describe_config(config))
    Console(config, LOGS).loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
