"""Journal of a search: activity of every process and thread, and the state needed to continue after a crash.

A journal is a text file with one JSON object (record) per line. Lines are only added, never changed.
Whatever part of the end is lost in a crash, the remaining lines describe a correct earlier state.

Author: Lukáš Knejzlík
"""

import json
import msvcrt
import os
import threading
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from config import parse

LOGS = Path(__file__).resolve().parent.parent / "logs"
"""Folder with the journals, one file for each search."""

TAIL = 65536
"""Number of bytes read from the end of a journal to find its last record."""

SHOWN_EVENTS = 20
"""Number of last events kept for the log command."""


def lock_folder(folder):
    """Create the folder and lock it for this instance of the application.

    The lock belongs to the open file. Windows releases it when the process ends in any way,
    so a crash never leaves the folder locked.

    :param folder: Path of the journals
    :return: open file that must stay open as long as the application runs, None when another instance holds the lock
    :raises OSError: when the folder is not writable
    """
    folder.mkdir(exist_ok=True)
    file = open(folder / "lock", "a")
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        file.close()
        return None
    return file


def journals(folder):
    """Return a dict of search number to the path of its journal, from the oldest search."""
    return dict(sorted((int(path.stem), path) for path in folder.glob("*.jsonl") if path.stem.isdecimal()))


def new_path(folder):
    """Return the path for the journal of a new search, numbered one higher than the last one."""
    return folder / f"{max(journals(folder), default=0) + 1:04}.jsonl"


def create_record(who, event, **data):
    """Create a record of something that has just happened in this process.

    :param who: name of the thread or the worker
    :param event: name of the event
    :param data: further values that can be written as JSON
    """
    return {"time": datetime.now().isoformat(timespec="milliseconds"), "pid": os.getpid(),
            "who": who, "event": event, **data}


def read_record(line):
    """Decode one line of a journal.

    :param line: bytes including the end of the line
    :return: record, None for a line that was not written completely
    """
    if not line.endswith(b"\n"):
        return None
    try:
        return json.loads(line)
    except ValueError:
        return None


def read_ends(path):
    """Return the first and the last complete record of a journal without reading the whole file.

    :return: pair of records, both None when the file cannot be read or does not begin with the record "search"
    """
    try:
        with open(path, "rb") as file:
            first = read_record(file.readline())
            file.seek(max(0, path.stat().st_size - TAIL))
            records = [record for line in file if (record := read_record(line))]
    except OSError:
        return None, None
    if not isinstance(first, dict) or first.get("event") != "search":
        return None, None
    return first, records[-1] if records else first


def to_roster(items):
    """Convert the JSON form of a roster, a list of [day, shift, doctors], to a dict of (day, shift) to a team."""
    return {(day, shift): tuple(team) for day, shift, team in items}


class Journal:
    """Writer of one journal. Only the main process writes, but more of its threads do, so writing is locked.

    A failed write turns the journal off and the search goes on without it. error then holds the reason.
    Without a path nothing is written.
    """

    def __init__(self, path=None, size=0):
        """Open the file for adding lines.

        :param path: Path of the journal, None for no journal
        :param size: length of the valid part in bytes, the incomplete rest is cut off; 0 for a new file
        """
        self.path = path
        self.lock = threading.Lock()
        self.file = None
        self.error = None
        if path:
            try:
                self.file = open(path, "ab", buffering=0)
                self.file.truncate(size)
            except OSError as error:
                self._fail(error)

    def _fail(self, error):
        """Turn the journal off after an error."""
        self.file = None
        self.error = str(error)

    def write(self, record):
        """Add one line. It is handed over to Windows at once, so it survives a crash of the application."""
        line = json.dumps(record, ensure_ascii=False).encode() + b"\n"
        with self.lock:
            if self.file:
                try:
                    if self.file.write(line) < len(line):
                        raise OSError("the disk is full")
                except OSError as error:
                    self._fail(error)

    def sync(self):
        """Wait until the lines are really on the disk, so that they survive a crash of Windows as well."""
        with self.lock:
            if self.file:
                try:
                    os.fsync(self.file.fileno())
                except OSError as error:
                    self._fail(error)

    def close(self):
        """Save and close the file. Later records are ignored."""
        self.sync()
        with self.lock:
            if self.file:
                self.file.close()
                self.file = None


class Activity:
    """Summary of the records of one thread or worker, used by the log command.

    first and last are the times of its first and last record, event is the last event.
    tasks is the number of finished tasks. rosters and tried are None for the threads of the main process.
    idle is the total time spent suspended.
    """

    def __init__(self, record):
        """Start with the first record."""
        self.first = datetime.fromisoformat(record["time"])
        self.tasks = 0
        self.idle = timedelta()
        self.add(record)

    def add(self, record):
        """Include a further record. The time between the events paused and resumed counts as idle."""
        time = datetime.fromisoformat(record["time"])
        if record["event"] == "resumed":
            self.idle += time - self.last
        self.last = time
        self.event = record["event"]
        self.tasks += record["event"] == "done"
        self.rosters = record.get("rosters")
        self.tried = record.get("tried")


class History:
    """Search read back from its journal. Offers the same results as a Computation that has ended.

    counts maps a task number to the rosters found in it. positions maps it to the place where the search
    of the task was saved, None for a finished task. A roster is accepted only when a later record of the same worker
    saves the position behind it. The others would be found again after continuing.
    rosters has the accepted ones in the order of their lines, which is the order in which the search stored them.
    pending and accepted map the place of the line to a roster, pending separately for each worker.

    version is the version of the application that made the journal. size is the length of the complete lines in bytes.
    total is the number of tasks. reason tells how the search ended, None when it can continue.
    activity maps (PID, name) to Activity. events holds the last records except those of rosters.
    """

    ended = True
    """A search from a journal is never running."""

    def __init__(self, path):
        """Read the journal up to the first incomplete line.

        :param path: Path of the journal
        :raises OSError: when the file cannot be read
        :raises ValueError: when the beginning is missing
        """
        self.path = path
        self.config = None
        self.version = None
        self.size = 0
        self.total = 0
        self.elapsed = 0
        self.counts = {}
        self.positions = {}
        self.obstacles = []
        self.reason = None
        self.error = None
        self.activity = {}
        self.events = deque(maxlen=SHOWN_EVENTS)
        self.pending = {}
        self.accepted = {}
        with open(path, "rb") as file:
            for line in file:
                record = read_record(line)
                if record is None:
                    break
                self.size += len(line)
                self._apply(record)
        if self.config is None:
            raise ValueError("the beginning of the file is missing")
        self.rosters = [self.accepted[place] for place in sorted(self.accepted)]

    def _apply(self, record):
        """Change the state by one record. Records must come in the order in which they were written."""
        event, who = record["event"], record["who"]
        self.elapsed = record.get("elapsed", self.elapsed)
        if event == "search":
            self.config, self.version = parse(record["config"]), record["version"]
        elif event == "tasks":
            self.total = record["count"]
        elif event == "continue":
            self.pending.clear()
            self.error = None
        elif event == "roster":
            self.pending.setdefault(who, {})[self.size] = to_roster(record["roster"])
        elif event in ("position", "done"):
            self.counts[record["task"]] = record["found"]
            self.positions[record["task"]] = record.get("position")
            self.accepted.update(self.pending.pop(who, {}))
        elif event == "failed":
            self.error = record["error"]
        elif event == "end":
            self.reason, self.found, self.obstacles = record["reason"], record["found"], record["obstacles"]
            for rosters in self.pending.values():
                self.accepted.update(rosters)
        key = record["pid"], who
        if key in self.activity:
            self.activity[key].add(record)
        else:
            self.activity[key] = Activity(record)
        if event != "roster":
            self.events.append(record)

    def count(self):
        """Return the number of found rosters. For an unfinished search only those behind a saved position."""
        return self.found if self.reason else sum(self.counts.values())

    def finished(self):
        """Return the number of finished tasks."""
        return sum(position is None for position in self.positions.values())

    def ending(self):
        """Return how the search ended, "unfinished" when it can continue."""
        return self.reason or "unfinished"
