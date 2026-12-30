"""Commands that control the search while it is running.

Author: Lukáš Knejzlík
"""

import json
import os
import re
import threading
from functools import partial
from pathlib import Path

from config import VERSION, ConfigError, load
from describe import (describe_config, describe_share, describe_table, describe_totals, number_lines,
                      roster_rows)
from ethics import risks
from export import EXPORTS, write_calendars, write_csv
from journal import History, Journal, journals, new_path, read_ends
from parallel import FINISHED, Computation
from rating import ranking
from verify import assignment_count, brute_force, violations
from wizard import Cancelled, agree, ask, create, edit, print_errors, to_index

CONFIGS = Path(__file__).resolve().parent.parent / "config"
"""Folder of the commands load and save."""

SHOWN_ROSTERS = 10
"""Number of the best rosters listed by the results command."""

PROOF_LIMIT = 100_000
"""Highest number of assignments for which the result is compared with brute force."""

REFRESH = 1
"""Seconds between two refreshes of the watch command."""

QUIT_WAIT = 1
"""Longest time in seconds that quit waits for the processes to end. The rest is ended together with the application."""

WORKER_STATES = ("starting", "working", "paused", "finished")
"""Names of the worker states, in the order of the constants in parallel.py."""

ENDINGS = {
    "impossible": "no roster exists",
    "complete": "the whole space was searched, there are no other rosters",
    "limit": "stopped at the limit, more rosters may exist",
    "timeout": "stopped by the timeout, more rosters may exist",
    "interrupted": "stopped by the user, more rosters may exist",
    "failed": "INCOMPLETE, use continue to finish it",
    "unfinished": "INTERRUPTED, use continue to finish it",
    "restarted": "thrown away by the command restart",
}
"""Explanations of Computation.ending and History.ending."""

NUMBERED = ("continue", "results", "log", "roster", "csv", "ics")
"""Commands that accept a number: the first three of a recorded search, the others of a roster."""


class Console:
    """Reads commands in the main thread. The search runs in the thread of the current Computation.

    computation is the last search started in this window, None before the first one. It keeps its own configuration,
    config is the one for the next start.
    shown is the search whose rosters the user is looking at, a Computation or a History.
    accepted is the configuration without search settings whose risks the user agreed with.
    unsaved is True after a change that is not in any file.
    """

    def __init__(self, config, folder):
        """Prepare the commands. No search is started.

        :param config: validated Config
        :param folder: Path of the journals
        """
        self.config = config
        self.folder = folder
        self.computation = None
        self.shown = None
        self.accepted = None
        self.unsaved = False
        self.commands = {
            "show": (self.show, "show the hospital, its rules and the search settings"),
            "edit": (self.edit, "change the rules, staffing, doctors, shifts or search settings, also during a search"),
            "new": (self.new, "enter a new hospital"),
            "load": (self.load, "open a hospital from the folder config"),
            "save": (self.save, "save the current hospital to the folder config"),
            "start": (self.start, "start the search"),
            "status": (self.status, "show the progress and what every worker is doing"),
            "watch": (self.watch, "show the status every second until Enter is pressed"),
            "pause": (self.pause, "suspend the search"),
            "resume": (self.resume, "continue the suspended search"),
            "restart": (self.restart, "throw the search away and start again from the beginning"),
            "stop": (self.stop, "end the search and keep the rosters found so far"),
            "results": (self.results, f"list the {SHOWN_ROSTERS} best rosters and check all, "
                                      "results 3 lists those of search 3"),
            "roster": (self.roster, "show the best roster of the last results, roster 5 shows roster 5"),
            "csv": (self.csv, "save the best roster for Excel, csv 5 saves roster 5"),
            "ics": (self.ics, "save the best roster as calendars for the doctors' phones, ics 5 saves roster 5"),
            "continue": (self.continue_search, "go on with the last interrupted search, continue 3 with search 3"),
            "log": (self.log, "list all recorded searches, log 3 shows the processes and events of search 3"),
            "help": (self.help, "show this list"),
            "quit": (None, "end the application and all its processes at once (also Ctrl+C)"),
        }

    def loop(self):
        """Read and run commands until quit, Ctrl+C or the end of the input. Then end the search at once."""
        self.help()
        try:
            self.offer()
            while (line := input("> ").strip().lower()) != "quit":
                try:
                    self.execute(line)
                except Cancelled as reason:
                    print(str(reason) or "Cancelled, nothing was changed.")
                except ConfigError as error:
                    print_errors(error)
        except (KeyboardInterrupt, EOFError):
            print()
        finally:
            self.cancel("quit", QUIT_WAIT)

    def execute(self, line):
        """Run one command.

        :param line: command in lower case, with a number where it is allowed
        """
        command, _, number = line.partition(" ")
        if command in self.commands and not number:
            self.commands[command][0]()
        elif command in NUMBERED and number.isdecimal():
            self.commands[command][0](int(number))
        elif line:
            print(f"Unknown command: {line}. Type help for the list of commands.")

    def in_progress(self):
        """Return whether a search is running, being prepared or suspended."""
        return self.computation is not None and not self.computation.ended

    def cancel(self, reason, wait=None):
        """Terminate the current search, if there is one.

        :param reason: "quit" or "restarted", see Computation.cancel
        :param wait: longest time in seconds to wait for the end of its processes, None for no limit
        """
        if self.in_progress():
            self.computation.cancel(reason)
            self.computation.join(wait)

    def help(self):
        """Print the list of commands."""
        print("\nCommands:")
        print(describe_table([[name, text] for name, (_, text) in self.commands.items()]))

    def show(self):
        """Print the current configuration."""
        print(describe_config(self.config))

    def edit(self):
        """Change the current configuration in the menu of the wizard."""
        self.use(edit(self.config))

    def new(self):
        """Enter a new hospital and offer the menu for its rules."""
        if self.may_replace():
            self.use(edit(create()))

    def load(self):
        """Let the user choose a file from the folder CONFIGS and open it."""
        names = sorted(path.stem for path in CONFIGS.glob("*.json"))
        print(number_lines(names))
        if self.may_replace():
            config = load(CONFIGS / f"{names[ask('Which one?', partial(to_index, names))]}.json")
            print(describe_config(config))
            self.use(config, saved=True)

    def save(self):
        """Write the current configuration to a file in the folder CONFIGS. An existing file needs an agreement."""
        name = ask("Name of the file, for example VT2")
        if not re.fullmatch(r"[\w -]+", name):
            print("Use only letters, digits, spaces, - and _.")
            return
        path = CONFIGS / f"{name}.json"
        if path.exists() and not agree(f"The file {path.name} already exists. Overwrite it?"):
            return
        try:
            path.write_text(json.dumps(self.config.raw, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as error:
            print(f"The file cannot be saved: {error.strerror}.")
            return
        self.unsaved = False
        print(f"Saved to {path}")

    def may_replace(self):
        """Ask before unsaved changes are lost. Return True when the configuration can be replaced."""
        return not self.unsaved or agree("The current hospital has unsaved changes. Throw them away?")

    def use(self, config, saved=False):
        """Make a configuration current. A search in progress keeps the old one, so its restart is offered.

        :param saved: True when the configuration comes from a file
        """
        changed = config.raw != self.config.raw
        self.config = config
        self.unsaved = not saved and (changed or self.unsaved)
        if not changed:
            print("The configuration is the same as before.")
        elif not self.in_progress():
            print("Use start to search." if saved else "Use start to search, save to keep the changes in a file.")
        elif agree("The search in progress still uses the old configuration. Restart it with the new one?"):
            self.restart()
        else:
            print("The old search goes on. The new configuration is used by the next start or restart.")

    def accept_risks(self):
        """Print what the rules allow although it is harmful and ask whether to search anyway.

        The answer yes is valid until something else than the search settings changes.

        :return: True when the search can start
        """
        content = {**self.config.raw, "run": None}
        found = risks(self.config) if content != self.accepted else []
        for text in found:
            print(f"WARNING: {text}")
        if found and not agree("Search anyway?"):
            print("No new search was started. Use edit to change the rules.")
            return False
        self.accepted = content
        return True

    def start(self):
        """Start a new search unless one is in progress."""
        if self.in_progress():
            print("A search is already in progress. Use resume to continue a suspended one, restart to begin again.")
        elif self.accept_risks():
            self.begin()

    def begin(self):
        """Start a new search with the current configuration."""
        self.launch(Journal(new_path(self.folder)))
        print(f"The search has started ({self.config.name}). Use status or watch to see the progress.")

    def launch(self, journal, history=None):
        """Start a Computation and warn when it is not being recorded. The parameters are described there."""
        self.computation = Computation(self.config, self.announce, journal, history)
        self.shown = self.computation
        self.computation.start()
        self.warn()

    def warn(self):
        """Print a warning when the journal of the current search cannot be written."""
        if self.computation.journal.error:
            print(f"Warning: the search is not being recorded ({self.computation.journal.error}). "
                  "It cannot continue after a crash.")

    def unfinished(self):
        """Return the number of the last search that can continue, None when there is none."""
        for number, path in reversed(journals(self.folder).items()):
            first, last = read_ends(path)
            if first and first["version"] == VERSION and last["event"] != "end":
                return number
        return None

    def offer(self):
        """Tell the user about an interrupted search. It is not continued without the command."""
        number = self.unfinished()
        if number and (history := self.read(number)):
            print(f"\nSearch {number} ({history.config.name}) was interrupted, "
                  f"the last record is from {history.events[-1]['time'][:19].replace('T', ' ')}.\n"
                  f"Finished tasks: {history.finished():,} of {history.total:,}, found rosters: {history.count():,}.\n"
                  "Use continue to go on with it.\n")

    def is_current(self, path):
        """Return whether a journal belongs to the search in progress."""
        return self.in_progress() and self.computation.journal.path == path

    def read(self, number):
        """Read a recorded search.

        :return: History, None after printing why it cannot be read
        """
        path = journals(self.folder).get(number)
        if path is None:
            print(f"There is no search {number}. Use log for the list.")
            return None
        try:
            return History(path)
        except (OSError, ValueError, KeyError, TypeError, ConfigError) as error:
            print(f"The file {path} is damaged and cannot be read: {error}")
            return None

    def continue_search(self, number=None):
        """Continue an interrupted search with its own configuration, from the saved positions of its workers.

        The configuration also replaces the current one, so that restart begins the same search again.

        :param number: number of the search, None for the last interrupted one
        """
        if self.in_progress():
            print("A search is already in progress.")
            return
        number = number or self.unfinished()
        if number is None:
            print("There is no interrupted search.")
            return
        history = self.read(number)
        if history is None:
            return
        if history.reason:
            print(f"Search {number} cannot continue: {ENDINGS[history.reason]}.")
        elif history.version != VERSION:
            print(f"Search {number} cannot continue, it was started in version {history.version}.")
        elif self.may_replace():
            self.config = history.config
            self.unsaved = False
            self.launch(Journal(history.path, history.size), history)
            print(f"Search {number} ({history.config.name}) continues with {history.count():,} rosters found so far.")

    def restart(self):
        """Terminate the current search and start a new one from the beginning.

        The risks are accepted first. A refusal leaves the current search running.
        """
        if self.accept_risks():
            self.cancel("restarted")
            self.begin()

    def pause(self):
        """Suspend the search."""
        if not self.in_progress() or self.computation.stop_reason:
            print("No search is running.")
        elif self.computation.paused:
            print("The search is already suspended.")
        else:
            self.computation.pause()
            print("The search is suspended. Use resume to continue.")

    def resume(self):
        """Continue the suspended search."""
        if self.in_progress() and self.computation.paused:
            self.computation.resume()
            print("The search continues.")
        else:
            print("No search is suspended.")

    def stop(self):
        """End the search early. The result is announced when the workers finish."""
        if self.in_progress():
            self.computation.stop("interrupted")
        else:
            print("No search is in progress.")

    def announce(self, computation):
        """Print how a search ended. Called from the thread of the search, so the prompt is printed again."""
        print(f"\n{self.summary(computation)}\nUse results to see the rosters.")
        self.warn()
        print("> ", end="", flush=True)

    @staticmethod
    def summary(computation):
        """Return the state of a search, its time and the number of rosters as text.

        :param computation: Computation or History
        """
        run = computation.config.run
        if computation.ended:
            state = f"ended, {ENDINGS[computation.ending()]}"
        elif computation.stop_reason:
            state = "stopping"
        elif computation.paused:
            state = "suspended"
        else:
            state = "running" if computation.processes else "preparing the tasks"
        limit = f" of at most {run.timeout} s" if run.mode == "timeout" else ""
        lines = [f"Hospital: {computation.config.name}", f"Search: {state}",
                 f"Time without pauses: {computation.elapsed:.1f} s{limit}",
                 f"Finished tasks: {computation.finished():,} of {computation.total:,}",
                 f"Found rosters: {computation.count():,}, stored: {len(computation.rosters):,}"]
        lines += [f"  - {reason}" for reason in computation.obstacles]
        if computation.error:
            lines.append(f"Error: {computation.error}")
        return "\n".join(lines)

    def status(self):
        """Print the state of the search and a table with the activity of every worker."""
        if self.computation is None:
            print("No search has been started.")
            return
        shared, ended = self.computation.shared, self.computation.ended
        rows = [["worker", "PID", "state", "task", "finished tasks", "found rosters", "tried teams"]]
        for index, process in enumerate(self.computation.processes):
            state = "terminated" if ended and shared.state[index] != FINISHED else WORKER_STATES[shared.state[index]]
            rows.append([str(index + 1), str(process.pid), state,
                         str(shared.current[index] or "-"), f"{shared.finished[index]:,}",
                         f"{shared.found[index]:,}", f"{shared.steps[index]:,}"])
        print(f"{self.summary(self.computation)}\n{describe_table(rows)}")
        if self.computation.config.raw != self.config.raw:
            print("This search uses an older configuration than the command show prints.")
        self.warn()

    def watch(self):
        """Refresh the status until Enter is pressed. The refreshing ends by itself when the search ends."""
        left = threading.Event()
        refresher = threading.Thread(target=self._refresh, args=(left,), daemon=True)
        refresher.start()
        try:
            input()
        finally:
            left.set()
            refresher.join()

    def _refresh(self, left):
        """Body of the thread that redraws the status.

        :param left: threading.Event that is set when the user leaves. Waiting for it also measures the time.
        """
        while True:
            os.system("cls")
            self.status()
            print("\nPress Enter to return to the commands.")
            if not self.in_progress() or left.wait(REFRESH):
                return

    def log(self, number=None):
        """Print the list of recorded searches, or the activity of all processes and threads of one search.

        The table has one row for each process or thread and each start of the application.
        Active time leaves out the pauses.

        :param number: number of the search, None for the list
        """
        if number is None:
            rows = [["search", "started", "last record", "hospital", "mode", "state"]]
            for number, path in journals(self.folder).items():
                first, last = read_ends(path)
                if first is None:
                    rows.append([str(number), "", "", "", "", "damaged file"])
                    continue
                state = ENDINGS[last["reason"]] if last["event"] == "end" else ENDINGS["unfinished"]
                if self.is_current(path):
                    state = "in progress"
                rows.append([str(number), first["time"][:19].replace("T", " "), last["time"][:19].replace("T", " "),
                             first["config"]["name"], first["config"].get("run", {}).get("mode", "all"), state])
            print(describe_table(rows) if len(rows) > 1 else "No search has been recorded.")
        elif history := self.read(number):
            rows = [["process or thread", "PID", "first record", "last record", "last event", "active time",
                     "finished tasks", "found rosters", "tried teams"]]
            for (pid, who), activity in history.activity.items():
                row = [who, str(pid), f"{activity.first:%d.%m. %H:%M:%S}", f"{activity.last:%d.%m. %H:%M:%S}",
                       activity.event]
                if activity.tried is not None:
                    active = activity.last - activity.first - activity.idle
                    row += [f"{active.total_seconds():.1f} s", f"{activity.tasks:,}", f"{activity.rosters:,}",
                            f"{activity.tried:,}"]
                rows.append(row + [""] * (len(rows[0]) - len(row)))
            computation = self.computation if self.is_current(history.path) else history
            print(f"{self.summary(computation)}\n\n{describe_table(rows)}\n\nLast events:")
            for record in history.events:
                details = ", ".join(f"{key} {value}" for key, value in record.items()
                                    if key in ("task", "found", "reason", "error", "count"))
                print(f"  {record['time'].replace('T', ' ')}  {record['who']:<10}  {record['event']}  {details}")
            print(f"\nAll events are in {history.path}")

    def results(self, number=None):
        """List the best stored rosters, check all stored ones and print the state of the search.

        The commands roster, csv and ics then work with this search.

        A complete search of a small problem is also compared with brute force.

        :param number: number of a recorded search, None for the search started in this window
        """
        current = number is None or self.is_current(journals(self.folder).get(number))
        computation = self.computation if current else self.read(number)
        if computation is None:
            if number is None:
                print("No search has been started in this window. Use log for the list of recorded searches.")
            return
        self.shown = computation
        config, rosters = computation.config, list(computation.rosters)
        if rosters:
            rows = [["roster", "shifts as wished", "fewest shifts of a doctor", "most shifts of a doctor"]]
            for number, rating in ranking(config, rosters)[:SHOWN_ROSTERS]:
                rows.append([str(number), describe_share(rating.fulfilled, rating.wished),
                             str(rating.least), str(rating.most)])
            print(f"\nBest of the {len(rosters):,} stored rosters:\n{describe_table(rows)}\n"
                  f"Use roster {rows[1][0]} to see the first of them, csv {rows[1][0]} or ics {rows[1][0]} to save it.")
        broken = sum(bool(violations(config, roster)) for roster in rosters)
        print(f"\n{self.summary(computation)}\nStored rosters that break a rule: {broken}")
        total = assignment_count(config)
        if computation.ended and computation.ending() in ("complete", "impossible") and total <= PROOF_LIMIT:
            valid = sum(1 for _ in brute_force(config))
            verdict = "matches" if valid == computation.count() else "DOES NOT MATCH"
            print(f"Proof of completeness: brute force tried all {total} assignments, {valid} are valid, {verdict}.")

    def choose_roster(self, number):
        """Find a stored roster of the search shown last.

        :param number: number of the roster, None for the best stored one
        :return: tuple of Config, the number and the roster
        :raises Cancelled: with the reason why there is no such roster
        """
        rosters = list(self.shown.rosters) if self.shown else []
        if not rosters:
            raise Cancelled("There are no rosters to choose from. Use start, or results with the number of a search.")
        if number is None:
            number = ranking(self.shown.config, rosters)[0][0]
        if not 1 <= number <= len(rosters):
            raise Cancelled(f"There is no roster {number}. The stored ones have numbers from 1 to {len(rosters)}.")
        return self.shown.config, number, rosters[number - 1]

    def roster(self, number=None):
        """Print one roster, the work of every doctor in it and the rules it breaks. See choose_roster."""
        config, number, roster = self.choose_roster(number)
        check = ", ".join(violations(config, roster)) or "no rule is broken"
        print(f"\n{config.name}, roster {number}:\n{describe_table(roster_rows(config, roster))}\n\n"
              f"{describe_totals(config, roster)}\n\nCheck: {check}")

    def export(self, number, suffix, write):
        """Save one roster to the folder EXPORTS and print where it is. Replacing an older export needs an agreement.

        :param number: see choose_roster
        :param suffix: end of the name of the file, empty for a folder
        :param write: function that gets Config, the roster and the path
        :return: result of write, None when nothing was saved
        """
        config, number, roster = self.choose_roster(number)
        journal = self.shown.path
        path = EXPORTS / f"search {int(journal.stem) if journal else 'unrecorded'} roster {number}{suffix}"
        if path.exists() and not agree(f"{path} already exists. Replace it?"):
            return None
        try:
            result = write(config, roster, path)
        except OSError as error:
            print(f"Roster {number} cannot be saved to {path}: {error.strerror}. Close it if it is open in Excel.")
            return None
        print(f"Roster {number} of {config.name} was saved to {path}")
        return result

    def csv(self, number=None):
        """Save one roster as a table for Excel. See choose_roster."""
        self.export(number, ".csv", write_csv)

    def ics(self, number=None):
        """Save one roster as a folder with a calendar for every doctor. See choose_roster."""
        if idle := self.export(number, "", write_calendars):
            print(f"Without any shift and without a calendar: {', '.join(idle)}")
