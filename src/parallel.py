"""Parallel search: worker processes, their synchronization and the collection of rosters.

Author: Lukáš Knejzlík
"""

import ctypes
import multiprocessing
import os
import threading
import time
from multiprocessing.sharedctypes import RawArray, RawValue

from config import VERSION
from journal import Journal, create_record, to_roster
from solver import Solver

TASKS = 2000
"""Number of tasks to aim for. Many small tasks keep all processes busy until the end."""

CHECK_INTERVAL = 0.05
"""Longest wait for a message in seconds. The timeout and the state of the processes are checked in between."""

STOP_GRACE = 2
"""Seconds the workers get to finish after a stop request. Then they are terminated."""

SAVE_INTERVAL = 3
"""Seconds between two saved positions of a worker. At most this much work is repeated after a crash."""

SYNC_INTERVAL = 1
"""Seconds between two moments when the journal is forced to the disk."""

STARTING, WORKING, PAUSED, FINISHED = range(4)
"""States of a worker, stored in Shared.state."""


class Shared:
    """Memory and synchronization primitives shared by the main process and the workers.

    counter_lock guards the counters taken (assigned tasks) and claimed (rosters counted towards the quota).
    send_lock guards the sending end of the pipe, because a pipe allows only one writer at a time.
    stop is an event that asks all workers to finish. running is an event that is cleared during a pause.
    state, current, finished, found and steps have one item per worker: its state, the number of its task,
    the number of searched tasks, found rosters and tried teams.
    Only that worker writes to its item, so no lock is needed.
    """

    def __init__(self, workers, claimed):
        """Create the primitives.

        :param workers: number of worker processes
        :param claimed: number of rosters already counted towards the quota, 0 for a new search
        """
        self.counter_lock = multiprocessing.Lock()
        self.send_lock = multiprocessing.Lock()
        self.stop = multiprocessing.Event()
        self.running = multiprocessing.Event()
        self.running.set()
        self.receiver, self.sender = multiprocessing.Pipe(duplex=False)
        self.taken = RawValue("q", 0)
        self.claimed = RawValue("q", claimed)
        self.state = RawArray("q", workers)
        self.current = RawArray("q", workers)
        self.finished = RawArray("q", workers)
        self.found = RawArray("q", workers)
        self.steps = RawArray("q", workers)

    def claim(self, counter, maximum):
        """Take the next number from a counter. No number is ever given to two workers.

        The check before the lock saves waiting once the counter is used up. The counter never decreases,
        so the check cannot be wrong. The check under the lock is the one that decides.

        :param counter: taken or claimed
        :param maximum: last number that can be given
        :return: number from 1 to maximum, None when all numbers are used up
        """
        if counter.value >= maximum:
            return None
        with self.counter_lock:
            if counter.value >= maximum:
                return None
            counter.value += 1
            return counter.value

    def checkpoint(self, index):
        """Wait here during a pause. Called by a worker between tasks and at every heartbeat of the search.

        The waiting is done by the operating system, a suspended worker does not use the processor.

        :param index: position of the worker in the shared arrays
        :return: False when the worker should finish
        """
        if not self.running.is_set():
            self.state[index] = PAUSED
            self.send(index, "paused")
            self.running.wait()
            self.send(index, "resumed")
        self.state[index] = WORKING
        return not self.stop.is_set()

    def send(self, index, event, **data):
        """Send a record for the journal to the main process. Waits while the pipe is full.

        Every record carries the number of rosters and tried teams of the worker.

        :param index: position of the worker in the shared arrays
        :param event: name of the event, "ended" is the last one of a worker
        :param data: further values of the record
        """
        record = create_record(f"worker {index + 1}", event, rosters=self.found[index], tried=self.steps[index], **data)
        with self.send_lock:
            self.sender.send(record)


def exit_with_parent():
    """Wait for the end of the main process and then end this worker at once.

    Without it the workers would keep running after the main process is killed.
    """
    multiprocessing.parent_process().join()
    os._exit(1)


def work(index, config, todo, shared):
    """Run one worker process: take tasks until none is left or a stop is requested.

    :param index: position of the worker in the shared arrays
    :param config: validated Config
    :param todo: list of unfinished tasks, the same in every worker. A task is a tuple of its number,
        its prefix, the saved position in it (empty for a new task) and the number of rosters found before that position
    :param shared: Shared
    """
    threading.Thread(target=exit_with_parent, daemon=True).start()
    shared.send(index, "started")
    solver = Solver(config)
    while shared.checkpoint(index) and (order := shared.claim(shared.taken, len(todo))):
        search_task(index, solver, todo[order - 1], shared)
        shared.steps[index] = solver.placed
    shared.current[index] = 0
    shared.state[index] = FINISHED
    shared.send(index, "ended")


def search_task(index, solver, item, shared):
    """Find all rosters that begin with the prefix of a task, from its saved position on.

    In the limit mode every roster needs a number from the quota, so exactly N rosters are counted.
    In the other modes all rosters are counted and the quota only selects those that are sent and stored.

    The position is sent every SAVE_INTERVAL seconds and before a pause, always together with the number of rosters
    found before it. The rosters themselves are sent earlier through the same pipe, so they are in the journal first.

    :param item: tuple from the list todo described in work
    """
    task, prefix, position, found = item
    run = solver.config.run
    quota = run.limit if run.mode == "limit" else run.stored
    saved = time.monotonic()
    shared.current[index] = task
    shared.send(index, "task", task=task, found=found)
    solver.load(prefix)
    for is_roster in solver.search(len(prefix), position=position):
        if is_roster:
            number = shared.claim(shared.claimed, quota)
            if run.mode == "limit" and number is None:
                shared.stop.set()
                return
            found += 1
            shared.found[index] += 1
            if number and number <= run.stored:
                shared.send(index, "roster", roster=[[*slot, team] for slot, team in solver.as_dict().items()])
            if run.mode == "limit" and number == run.limit:
                shared.stop.set()
        else:
            shared.steps[index] = solver.placed
            if not shared.running.is_set() or time.monotonic() - saved > SAVE_INTERVAL:
                shared.send(index, "position", task=task, found=found, position=solver.position(len(prefix)))
                saved = time.monotonic()
            if not shared.checkpoint(index):
                return
    shared.finished[index] += 1
    shared.send(index, "done", task=task, found=found)


def remaining(tasks, counts, positions):
    """Leave out the finished tasks and add the saved state to the others.

    :param tasks: list of all prefixes from Solver.split
    :param counts: task number to the number of rosters found in it, see History
    :param positions: task number to its saved position, None for a finished task, see History
    :return: list todo described in work
    """
    return [(number, prefix, positions.get(number, ()), counts.get(number, 0))
            for number, prefix in enumerate(tasks, 1) if positions.get(number, ()) is not None]


class Computation(threading.Thread):
    """One run of the parallel search. A new run needs a new object.

    It is a thread of the main process, so that the console can accept commands during the search.
    Only this thread writes to total, processes, rosters, obstacles, elapsed and ended. The console only reads them.

    total is the number of tasks, processes the list of started workers, rosters the list of stored rosters.
    counts and positions are the state of the tasks before this run, as described in History. Empty for a new search.
    obstacles is the list of reasons why no roster can exist, error the text of an unexpected error.
    elapsed is the search time in seconds without pauses. ended is True once all workers are gone.
    """

    def __init__(self, config, on_end=lambda computation: None, journal=None, history=None):
        """Prepare a run and write the first record. Nothing is started before start().

        :param config: validated Config
        :param on_end: function called with this object from this thread when the run ends
        :param journal: Journal, None when the run should not be recorded
        :param history: History of the unfinished search to continue, None for a new search
        """
        super().__init__(daemon=True, name="supervisor")
        self.config = config
        self.on_end = on_end
        self.journal = journal or Journal()
        self.path = self.journal.path
        self.counts = history.counts if history else {}
        self.positions = history.positions if history else {}
        self.rosters = history.rosters if history else []
        self.elapsed = history.elapsed if history else 0
        counted = sum(self.counts.values()) if config.run.mode == "limit" else len(self.rosters)
        self.shared = Shared(config.run.processes, counted)
        self.total = 0
        self.processes = []
        self.obstacles = []
        self.error = None
        self.paused = False
        self.ended = False
        self.stop_reason = None
        self.kill_time = None
        if history:
            self.log("continue")
        else:
            self.log("search", version=VERSION, config=config.raw)

    def log(self, event, **data):
        """Write a record of the calling thread to the journal, together with the search time."""
        who = threading.current_thread().name
        self.journal.write(create_record(who, event, elapsed=round(self.elapsed, 3), **data))

    def pause(self):
        """Suspend the workers. Each of them stops at its next checkpoint and waits without using the processor."""
        self.log("pause")
        self.paused = True
        self.shared.running.clear()

    def resume(self):
        """Let the suspended workers continue exactly where they stopped."""
        self.log("resume")
        self.paused = False
        self.shared.running.set()

    def stop(self, reason):
        """Ask the workers to finish. Suspended workers are woken up, otherwise they would never notice it.

        :param reason: "timeout" or "interrupted"
        """
        self.log("stop", reason=reason)
        self.stop_reason = self.stop_reason or reason
        self.kill_time = time.monotonic() + STOP_GRACE
        self.shared.stop.set()
        self.paused = False
        self.shared.running.set()

    def cancel(self, reason):
        """Terminate the workers without waiting for them. The result is not complete and on_end is not called.

        :param reason: "quit" when the search can continue later, "restarted" when it is thrown away
        """
        self.log(reason)
        self.stop_reason = reason
        self.kill_time = time.monotonic()

    def run(self):
        """Body of the thread: prepare the tasks, start the workers, collect rosters and clean up.

        The same configuration always gives the same tasks. When a search continues, the finished ones are left out.
        Workers that are still alive at the end are terminated, also after an unexpected error.
        The record "end" closes the search. Without it, after a quit, a failure or a crash, the search can continue.
        """
        started = time.monotonic()
        try:
            solver = Solver(self.config)
            self.obstacles = solver.obstacles()
            if not self.obstacles:
                tasks = solver.split(TASKS)
                self.total = len(tasks)
                self.log("tasks", count=self.total)
                self._start_workers(remaining(tasks, self.counts, self.positions))
                self._collect(started)
        except Exception as error:
            self.stop_reason = "failed"
            self.error = repr(error)
        finally:
            for process in self.processes:
                process.terminate()
            for process in self.processes:
                process.join()
        ending = self.ending()
        if ending == "failed":
            self.log("failed", error=self.error)
        elif ending == "quit":
            self.log("terminated")
        else:
            self.log("end", reason=ending, found=self.count(), obstacles=self.obstacles)
        self.journal.close()
        self.ended = True
        if ending not in ("quit", "restarted"):
            self.on_end(self)

    def _start_workers(self, todo):
        """Start the processes one by one, unless the run is cancelled meanwhile.

        Windows sends Ctrl+C to every process of the console. A worker killed by it while starting
        would leave start() waiting forever. SetConsoleCtrlHandler(None, True) turns Ctrl+C off, the workers
        inherit that and keep it. The main process turns it on again after they are started.

        :param todo: list of unfinished tasks described in work
        """
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
        try:
            for index in range(self.config.run.processes):
                if self.stop_reason in ("quit", "restarted"):
                    break
                process = multiprocessing.Process(target=work, args=(index, self.config, todo, self.shared),
                                                  name=f"worker {index + 1}", daemon=True)
                process.start()
                self.processes.append(process)
        finally:
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)

    def _collect(self, last):
        """Receive records until every worker sends its last one, and write them to the journal.

        Ends early when a worker dies or when the time for a stop runs out. A worker that ends with an error
        may have held a lock and its task is lost, so the whole run ends as failed.
        The time is added up in small steps and the steps during a pause are left out.

        :param last: time when the run started
        """
        run = self.config.run
        working = len(self.processes)
        synced = last
        while working:
            now = time.monotonic()
            if not self.paused:
                self.elapsed += now - last
            last = now
            if now - synced > SYNC_INTERVAL:
                self.journal.sync()
                synced = now
            dead = [f"{process.name} (PID {process.pid}, exit code {process.exitcode})"
                    for process in self.processes if process.exitcode]
            if dead:
                self.stop_reason = self.stop_reason or "failed"
                self.error = f"{', '.join(dead)} ended unexpectedly."
                break
            if self.kill_time and now > self.kill_time:
                break
            if run.mode == "timeout" and self.elapsed > run.timeout and not self.stop_reason:
                self.stop("timeout")
            if self.shared.receiver.poll(CHECK_INTERVAL):
                record = self.shared.receiver.recv()
                self.journal.write({**record, "elapsed": round(self.elapsed, 3)})
                if record["event"] == "roster":
                    self.rosters.append(to_roster(record["roster"]))
                elif record["event"] == "ended":
                    working -= 1

    def count(self):
        """Return the number of rosters found so far, including those not stored and those from before a crash."""
        return sum(self.counts.values()) + sum(self.shared.found)

    def finished(self):
        """Return the number of finished tasks, including those from before a crash."""
        return sum(position is None for position in self.positions.values()) + sum(self.shared.finished)

    def ending(self):
        """Return why a finished run ended.

        :return: "impossible", "complete", "limit", "timeout", "interrupted", "failed", "quit" or "restarted"
        """
        if self.obstacles:
            return "impossible"
        if self.stop_reason not in ("failed", "quit", "restarted") and self.finished() == self.total:
            return "complete"
        return self.stop_reason or "limit"
