"""Command line entry point of the hospital shift planner."""

import sys
from pathlib import Path

from config import ConfigError, load
from console import Console
from describe import describe_config

VERSION = "0.4.0"
"""Application version, raised with every finished stage."""

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "VO1.json"
"""Configuration used when no path is given on the command line."""


def main():
    """Load the configuration named by the first argument, print it and read commands.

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
    Console(config).loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
