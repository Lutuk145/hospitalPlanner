"""Parallel search: worker processes, their synchronization and the collection of rosters."""

import ctypes
import multiprocessing
import os
import threading
import time
from multiprocessing.sharedctypes import RawArray, RawValue

from solver import Solver

TASKS = 2000
"""Number of tasks to aim for. Many small tasks keep all processes busy until the end."""

CHECK_INTERVAL = 0.05
"""Longest wait for a message in seconds. The timeout and the state of the processes are checked in between."""

STOP_GRACE = 2
"""Seconds the workers get to finish after a stop request. Then they are terminated."""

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

    def __init__(self, workers):
        """Create the primitives with all counters at zero.

        :param workers: number of worker processes
        """
        self.counter_lock = multiprocessing.Lock()
        self.send_lock = multiprocessing.Lock()
        self.stop = multiprocessing.Event()
        self.running = multiprocessing.Event()
        self.running.set()
        self.receiver, self.sender = multiprocessing.Pipe(duplex=False)
        self.taken = RawValue("q", 0)
        self.claimed = RawValue("q", 0)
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
            self.running.wait()
        self.state[index] = WORKING
        return not self.stop.is_set()

    def send(self, message):
        """Send a roster, or None as the last message of a worker. Waits while the pipe is full."""
        with self.send_lock:
            self.sender.send(message)


def exit_with_parent():
    """Wait for the end of the main process and then end this worker at once.

    Without it the workers would keep running after the main process is killed.
    """
    multiprocessing.parent_process().join()
    os._exit(1)


def work(index, config, tasks, shared):
    """Run one worker process: take tasks until none is left or a stop is requested.

    :param index: position of the worker in the shared arrays
    :param config: validated Config
    :param tasks: list of prefixes from Solver.split, the same in every worker
    :param shared: Shared
    """
    threading.Thread(target=exit_with_parent, daemon=True).start()
    solver = Solver(config)
    while shared.checkpoint(index) and (task := shared.claim(shared.taken, len(tasks))):
        shared.current[index] = task
        if search_task(index, solver, tasks[task - 1], shared):
            shared.finished[index] += 1
        shared.steps[index] = solver.placed
    shared.current[index] = 0
    shared.state[index] = FINISHED
    shared.send(None)


def search_task(index, solver, prefix, shared):
    """Find all rosters that begin with a prefix.

    In the limit mode every roster needs a number from the quota, so exactly N rosters are counted.
    In the other modes all rosters are counted and the quota only selects those that are sent and stored.

    :return: True when the whole task was searched, False when it was stopped early
    """
    run = solver.config.run
    quota = run.limit if run.mode == "limit" else run.stored
    solver.load(prefix)
    for is_roster in solver.search(len(prefix)):
        if is_roster:
            number = shared.claim(shared.claimed, quota)
            if run.mode == "limit" and number is None:
                return False
            shared.found[index] += 1
            if number and number <= run.stored:
                shared.send(solver.as_dict())
            if run.mode == "limit" and number == run.limit:
                shared.stop.set()
        else:
            shared.steps[index] = solver.placed
            if not shared.checkpoint(index):
                return False
    return True


class Computation(threading.Thread):
    """One run of the parallel search. A new run needs a new object.

    It is a thread of the main process, so that the console can accept commands during the search.
    Only this thread writes to tasks, processes, rosters, obstacles, elapsed and ended. The console only reads them.

    tasks is the list of prefixes, processes the list of started workers, rosters the list of stored rosters.
    obstacles is the list of reasons why no roster can exist, error the text of an unexpected error.
    elapsed is the search time in seconds without pauses. ended is True once all workers are gone.
    """

    def __init__(self, config, on_end=lambda computation: None):
        """Prepare a run. Nothing is started before start().

        :param config: validated Config
        :param on_end: function called with this object from this thread when the run ends
        """
        super().__init__(daemon=True)
        self.config = config
        self.on_end = on_end
        self.shared = Shared(config.run.processes)
        self.tasks = []
        self.processes = []
        self.rosters = []
        self.obstacles = []
        self.error = None
        self.elapsed = 0
        self.paused = False
        self.ended = False
        self.stop_reason = None
        self.kill_time = None

    def pause(self):
        """Suspend the workers. Each of them stops at its next checkpoint and waits without using the processor."""
        self.paused = True
        self.shared.running.clear()

    def resume(self):
        """Let the suspended workers continue exactly where they stopped."""
        self.paused = False
        self.shared.running.set()

    def stop(self, reason):
        """Ask the workers to finish. Suspended workers are woken up, otherwise they would never notice it.

        :param reason: "timeout" or "interrupted"
        """
        self.stop_reason = self.stop_reason or reason
        self.kill_time = time.monotonic() + STOP_GRACE
        self.shared.stop.set()
        self.resume()

    def cancel(self):
        """Terminate the workers without waiting for them. The result is not complete and on_end is not called."""
        self.stop_reason = "cancelled"
        self.kill_time = time.monotonic()

    def run(self):
        """Body of the thread: prepare the tasks, start the workers, collect rosters and clean up.

        Workers that are still alive at the end are terminated, also after an unexpected error.
        """
        started = time.monotonic()
        try:
            solver = Solver(self.config)
            self.obstacles = solver.obstacles()
            if not self.obstacles:
                self.tasks = solver.split(TASKS)
                self._start_workers()
                self._collect(started)
        except Exception as error:
            self.stop_reason = "failed"
            self.error = repr(error)
        finally:
            for process in self.processes:
                process.terminate()
            for process in self.processes:
                process.join()
        self.ended = True
        if self.stop_reason != "cancelled":
            self.on_end(self)

    def _start_workers(self):
        """Start the processes one by one, unless the run is cancelled meanwhile.

        Windows sends Ctrl+C to every process of the console. A worker killed by it while starting
        would leave start() waiting forever. SetConsoleCtrlHandler(None, True) turns Ctrl+C off, the workers
        inherit that and keep it. The main process turns it on again after they are started.
        """
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
        try:
            for index in range(self.config.run.processes):
                if self.stop_reason == "cancelled":
                    break
                process = multiprocessing.Process(target=work, args=(index, self.config, self.tasks, self.shared),
                                                  daemon=True)
                process.start()
                self.processes.append(process)
        finally:
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)

    def _collect(self, last):
        """Receive rosters until every worker sends its last message.

        Ends early when a worker dies or when the time for a stop runs out. A worker that ends with an error
        may have held a lock and its task is lost, so the whole run ends as failed.
        The time is added up in small steps and the steps during a pause are left out.

        :param last: time when the run started
        """
        run = self.config.run
        working = len(self.processes)
        while working:
            now = time.monotonic()
            if not self.paused:
                self.elapsed += now - last
            last = now
            if any(process.exitcode for process in self.processes):
                self.stop_reason = self.stop_reason or "failed"
                break
            if self.kill_time and now > self.kill_time:
                break
            if run.mode == "timeout" and self.elapsed > run.timeout and not self.stop_reason:
                self.stop("timeout")
            if self.shared.receiver.poll(CHECK_INTERVAL):
                message = self.shared.receiver.recv()
                if message is None:
                    working -= 1
                else:
                    self.rosters.append(message)

    def count(self):
        """Return the number of rosters found so far by all workers, including those not stored."""
        return sum(self.shared.found)

    def ending(self):
        """Return why a finished run ended.

        :return: "impossible", "complete", "limit", "timeout", "interrupted", "failed" or "cancelled"
        """
        if self.obstacles:
            return "impossible"
        if self.stop_reason not in ("failed", "cancelled") and sum(self.shared.finished) == len(self.tasks):
            return "complete"
        return self.stop_reason or "limit"
