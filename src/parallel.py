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


class Shared:
    """Memory and synchronization primitives shared by the main process and the workers.

    counter_lock guards the counters taken (assigned tasks) and claimed (rosters counted towards the quota).
    send_lock guards the sending end of the pipe, because a pipe allows only one writer at a time.
    stop is an event that asks all workers to finish.
    current, finished and found have one item per worker. Only that worker writes to it, so no lock is needed.
    """

    def __init__(self, workers):
        """Create the primitives with all counters at zero.

        :param workers: number of worker processes
        """
        self.counter_lock = multiprocessing.Lock()
        self.send_lock = multiprocessing.Lock()
        self.stop = multiprocessing.Event()
        self.receiver, self.sender = multiprocessing.Pipe(duplex=False)
        self.taken = RawValue("q", 0)
        self.claimed = RawValue("q", 0)
        self.current = RawArray("q", workers)
        self.finished = RawArray("q", workers)
        self.found = RawArray("q", workers)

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
    while not shared.stop.is_set() and (task := shared.claim(shared.taken, len(tasks))):
        shared.current[index] = task
        if search_task(index, solver, tasks[task - 1], shared):
            shared.finished[index] += 1
    shared.current[index] = 0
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
        elif shared.stop.is_set():
            return False
    return True


class Computation:
    """One run of the parallel search. A new run needs a new object.

    tasks is the list of prefixes, processes the list of workers, rosters the list of stored rosters.
    """

    def __init__(self, config):
        """Prepare a run. Nothing is started yet.

        :param config: validated Config
        """
        self.config = config
        self.shared = Shared(config.run.processes)
        self.tasks = []
        self.processes = []
        self.rosters = []
        self.stop_reason = None
        self.kill_time = None

    def stop(self, reason):
        """Ask the workers to finish. Only the first call has an effect.

        :param reason: "timeout" or "interrupted"
        """
        if self.stop_reason is None:
            self.stop_reason = reason
            self.kill_time = time.monotonic() + STOP_GRACE
            self.shared.stop.set()

    def run(self):
        """Divide the work, start the workers and collect rosters until every worker finishes.

        A worker that ends with an error may have held a lock and its task is lost.
        The other workers are then terminated and the run ends as failed.

        Windows sends Ctrl+C to every process of the console. A worker killed by it while starting
        would leave start() waiting forever. SetConsoleCtrlHandler(None, True) turns Ctrl+C off, the workers
        inherit that and keep it. The main process turns it on again after they are started.
        """
        run = self.config.run
        deadline = time.monotonic() + run.timeout
        self.tasks = Solver(self.config).split(TASKS)
        self.processes = [
            multiprocessing.Process(target=work, args=(index, self.config, self.tasks, self.shared), daemon=True)
            for index in range(run.processes)]
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
        for process in self.processes:
            process.start()
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        working = len(self.processes)
        while working:
            if any(process.exitcode for process in self.processes):
                self.stop_reason = self.stop_reason or "failed"
                break
            if self.kill_time and time.monotonic() > self.kill_time:
                break
            if run.mode == "timeout" and time.monotonic() > deadline:
                self.stop("timeout")
            try:
                if not self.shared.receiver.poll(CHECK_INTERVAL):
                    continue
            except InterruptedError:
                continue
            message = self.shared.receiver.recv()
            if message is None:
                working -= 1
            else:
                self.rosters.append(message)
        for process in self.processes:
            if working:
                process.terminate()
            process.join()

    def count(self):
        """Return the number of rosters found so far by all workers, including those not stored."""
        return sum(self.shared.found)

    def ending(self):
        """Return why a finished run ended: "complete", "limit", "timeout", "interrupted" or "failed"."""
        if sum(self.shared.finished) == len(self.tasks):
            return "complete"
        return self.stop_reason or "limit"
