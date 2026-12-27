"""Commands that control the search while it is running."""

import os
import threading

from describe import describe_roster, describe_table
from parallel import FINISHED, Computation
from verify import assignment_count, brute_force, violations

SHOWN_ROSTERS = 10
"""Number of rosters printed by the results command."""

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
    "failed": "INCOMPLETE, a worker process ended unexpectedly",
}
"""Explanations of Computation.ending."""


class Console:
    """Reads commands in the main thread. The search runs in the thread of the current Computation."""

    def __init__(self, config):
        """Prepare the commands. No search is started.

        :param config: validated Config
        """
        self.config = config
        self.computation = None
        self.commands = {
            "start": (self.start, "start the search"),
            "status": (self.status, "show the progress and what every worker is doing"),
            "watch": (self.watch, "show the status every second until Enter is pressed"),
            "pause": (self.pause, "suspend the search"),
            "resume": (self.resume, "continue the suspended search"),
            "restart": (self.restart, "throw the search away and start again from the beginning"),
            "stop": (self.stop, "end the search and keep the rosters found so far"),
            "results": (self.results, f"show the first {SHOWN_ROSTERS} rosters and their check"),
            "help": (self.help, "show this list"),
            "quit": (None, "end the application and all its processes at once (also Ctrl+C)"),
        }

    def loop(self):
        """Read and run commands until quit, Ctrl+C or the end of the input. Then end the search at once."""
        self.help()
        try:
            while (command := input("> ").strip().lower()) != "quit":
                if command in self.commands:
                    self.commands[command][0]()
                elif command:
                    print(f"Unknown command: {command}. Type help for the list of commands.")
        except (KeyboardInterrupt, EOFError):
            print()
        finally:
            self.cancel(QUIT_WAIT)

    def in_progress(self):
        """Return whether a search is running, being prepared or suspended."""
        return self.computation is not None and not self.computation.ended

    def cancel(self, wait=None):
        """Terminate the current search, if there is one.

        :param wait: longest time in seconds to wait for the end of its processes, None for no limit
        """
        if self.in_progress():
            self.computation.cancel()
            self.computation.join(wait)

    def help(self):
        """Print the list of commands."""
        print("\nCommands:")
        print(describe_table([[name, text] for name, (_, text) in self.commands.items()]))

    def start(self):
        """Start a new search unless one is in progress."""
        if self.in_progress():
            print("A search is already in progress. Use resume to continue a suspended one, restart to begin again.")
            return
        self.computation = Computation(self.config, self.announce)
        self.computation.start()
        print("The search has started. Use status or watch to see the progress.")

    def restart(self):
        """Terminate the current search and start a new one from the beginning."""
        self.cancel()
        self.start()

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
        print(f"\n{self.summary(computation)}\nUse results to see the rosters.\n> ", end="", flush=True)

    @staticmethod
    def summary(computation):
        """Return the state of a search, its time and the number of rosters as text."""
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
        lines = [f"Search: {state}", f"Time without pauses: {computation.elapsed:.1f} s{limit}",
                 f"Finished tasks: {sum(computation.shared.finished):,} of {len(computation.tasks):,}",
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

    def results(self):
        """Print the first stored rosters, the check of all stored ones and the state of the search.

        A complete search of a small problem is also compared with brute force.
        """
        computation = self.computation
        if computation is None:
            print("No search has been started.")
            return
        config, rosters = computation.config, list(computation.rosters)
        for number, roster in enumerate(rosters[:SHOWN_ROSTERS], 1):
            print(f"\nRoster {number}:\n{describe_roster(config, roster)}")
        broken = sum(bool(violations(config, roster)) for roster in rosters)
        print(f"\n{self.summary(computation)}\nStored rosters that break a rule: {broken}")
        total = assignment_count(config)
        if computation.ended and computation.ending() in ("complete", "impossible") and total <= PROOF_LIMIT:
            valid = sum(1 for _ in brute_force(config))
            verdict = "matches" if valid == computation.count() else "DOES NOT MATCH"
            print(f"Proof of completeness: brute force tried all {total} assignments, {valid} are valid, {verdict}.")
