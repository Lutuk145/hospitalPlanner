# Hospital shift planner

Console application that builds rosters of day and night shifts of hospital doctors.
The hospital, the doctors and the rules are described in a configuration. The source code stays the same for every hospital.

| | |
|---|---|
| Author | Lutuk145 (full name and class: TO BE ADDED) |
| Contact | lukas.knej@gmail.com |
| School | SPŠE Ječná |
| Version | 0.4.0 |
| Type | School project |

## Status

Version 0.4.0 loads a situation from JSON, prints how it was understood and searches for rosters in several processes.
The search is controlled by commands while it is running. The stored rosters are kept in memory only.

## Running

Windows and Python 3.10 or newer are required. No other libraries are installed.

```
bin\start.bat
bin\start.bat config\VT2.json
```

Without a parameter `config\VO1.json` is loaded. Nothing is computed until the command `start`. Tests are run from the project root:

```
py -m unittest discover -s test
```

## Commands

| Command | Meaning |
|---|---|
| `start` | start the search |
| `status` | progress and the activity of every worker |
| `watch` | the status refreshed every second until Enter is pressed |
| `pause` | suspend the search |
| `resume` | continue exactly where the search was suspended |
| `restart` | throw the search away and start again from the beginning |
| `stop` | end the search and keep the rosters found so far |
| `results` | the first ten rosters and their check, also during the search |
| `help` | list of commands |
| `quit`, Ctrl+C | end the application and all its processes at once |

The end of the search is announced by itself. A closed window also ends all processes.
After Ctrl+C the Windows launcher asks `Terminate batch job (Y/N)?`, the application has already ended at that moment. `quit` does not ask.
Commands are not read during `watch`, Enter has to be pressed first.
A new `start` after a finished search discards the previous rosters.

The table in `status` shows for every worker its PID, its state (`starting`, `working`, `paused`, `finished`, `terminated`),
the number of its current task, the number of finished tasks, found rosters and tried teams.

## Structure

| Path | Content |
|---|---|
| `src/config.py` | data model, JSON loading and validation |
| `src/describe.py` | readable description of a configuration |
| `src/solver.py` | backtracking search and its division into tasks |
| `src/parallel.py` | worker processes, synchronization, search modes |
| `src/console.py` | commands that control the search |
| `src/verify.py` | independent check of rosters, brute force |
| `src/main.py` | entry point |
| `config/` | example situations |
| `test/` | tests |
| `bin/` | launcher |

## Configuration

A JSON file encoded in UTF-8. An unknown or missing field is an error, so that a typo cannot silently change the meaning of a rule.

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | name of the situation |
| `start` | yes | first day, `YYYY-MM-DD` |
| `days` | yes | number of days, 1 to 366 |
| `shifts` | yes | shifts: `name`, `start` (`HH:MM`), `hours` (default 12) |
| `doctors` | yes | doctors: `name`, `qualifications` (optional list) |
| `demand` | yes | staffing of the shifts |
| `rules` | no | rules |
| `run` | no | search settings |

### Day selection (`days`)

All conditions apply together. Without a selection the item applies every day.

| Field | Example | Meaning |
|---|---|---|
| `weekdays` | `["mon", "fri"]` | days of the week: `mon tue wed thu fri sat sun` |
| `weeks` | `[2]` | calendar weeks (Monday to Sunday), the first week of the period is 1 |
| `dates` | `["2027-01-08"]` | specific dates |
| `from`, `to` | `"2027-01-08"` | range including both ends |
| `except` | `{"weeks": [4]}` | selection of days to be removed |

### Staffing (`demand`)

`doctors` is the exact number of doctors on a shift, `qualified` the minimum number of doctors with a qualification.
Optional `shifts` and `days` say where the item applies. When several items match one shift, the last one applies.

```json
{"shifts": ["day"], "days": {"weekdays": ["sat", "sun"]}, "doctors": 2, "qualified": {"surgery": 1}}
```

### Rules (`rules`)

Where `doctors` is optional and missing, the rule applies to every doctor separately.

| `type` | Required | Optional | Meaning |
|---|---|---|---|
| `count` | `min` or `max` | `doctors`, `shifts`, `days`, `period` | number of shifts of a doctor per `day`, `week` or `whole` period (default) |
| `consecutive` | `max` | `doctors`, `shifts` | highest number of days in a row |
| `succession` | `first`, `next` | `doctors` | shift `first` must not be followed by shift `next` the next day |
| `not_together` | `doctors` | `shifts`, `days` | no two of the listed doctors share a shift |
| `only_with` | `doctors`, `with` | `shifts`, `days` | the doctor works only with at least one doctor from `with` |
| `preference` | `doctors` | `shifts`, `days` | a wish that is not binding, other shifts are tried later |

A minimum with the period `day` or `week` applies to every day or week that contains at least one day selected by `days`,
including an incomplete week at the start or end of the planning period.

Common sentences:

| Sentence | Rule |
|---|---|
| Adam cannot work on Mondays | `{"type": "count", "doctors": ["Adam"], "days": {"weekdays": ["mon"]}, "max": 0}` |
| Cyril works only at night | `{"type": "count", "doctors": ["Cyril"], "shifts": ["day"], "max": 0}` |
| At most one shift a day | `{"type": "count", "period": "day", "max": 1}` |
| No two nights in a row | `{"type": "consecutive", "shifts": ["night"], "max": 1}` |

### Search (`run`)

| Field | Default | Meaning |
|---|---|---|
| `mode` | `all` | `all` every roster, `limit` first N rosters, `timeout` until the time limit |
| `limit` | 1 | N for the `limit` mode |
| `timeout` | 60 | seconds for the `timeout` mode |
| `processes` | number of logical processors | number of worker processes, 1 to 61 |
| `stored` | 1000 | highest number of stored rosters, further ones are only counted |

## Parallel processing

The search itself runs in processes, not in threads. In the standard build of Python only one thread of a process runs Python code at a time (GIL), so threads would not speed up the search.

1. The main process fills the first shifts in every admissible way until there are about 2000 beginnings of a roster. Each beginning is one task.
2. Every worker gets the whole list of tasks and repeatedly takes the number of the next free task.
3. A worker finds all rosters with the given beginning, counts them and sends the first ones to the main process.
4. A thread of the main process collects the rosters, watches the time limit and the state of the workers. The main thread stays free for commands.
5. After every 100 tried teams and between tasks a worker checks whether it should wait or finish.

Two tasks never have the same beginning and no task is given to two workers, so no work is done twice.

| Primitive | Used for | Reason |
|---|---|---|
| `Lock` (`counter_lock`) | taking the next task, counting rosters towards the limit | reading and raising a counter must be one indivisible step |
| `Lock` (`send_lock`) | writing to the pipe | a pipe allows only one writer at a time |
| `Pipe` | rosters from the workers to the main process | a full pipe makes the workers wait, so unsent rosters do not pile up |
| `Event` (`stop`) | request to finish | one signal for all workers |
| `Event` (`running`) | pause | a suspended worker sleeps in `wait()` and does not use the processor |
| `RawValue`, `RawArray` | counters and the state of the workers | each item of an array is written by a single worker and needs no lock |

A worker never holds both locks at once, so the workers cannot block each other in a circle.

- **Timeout:** the time includes the preparation of the tasks and the start of the processes. Pauses are left out.
- **Stop during a pause:** the workers are woken up, otherwise they would never notice the request.
- **Quit and restart:** the processes are terminated without waiting, because their results are not needed any more.
- **Worker that does not stop:** it is terminated 2 seconds after the time limit or the command `stop`.
- **Killed worker:** it may have held a lock and its task is lost. The other workers are terminated and the result is marked as incomplete.
- **Ctrl+C:** only the main process reacts to it. The workers are started with Ctrl+C turned off.
- **Killed main process:** each worker has a thread that waits for the end of the main process and then ends the worker.

VT2, all 4 066 278 rosters, processor with 16 logical cores:

| Processes | 1 | 2 | 4 | 8 | 16 |
|---|---|---|---|---|---|
| Time | 22 s | 19 s | 10 s | 5 s | 4 s |

The time depends on what else the computer is doing, with two processes it varied between 12 and 20 s.
Two separate programs that share nothing also slowed each other down (20 s alone, 31 s side by side), so the synchronization is not the cause.

## Correctness

- The solver (`solver.py`) places one team after another in chronological order and returns as soon as a rule cannot be met. Two teams of one shift never contain the same doctors, so no roster is found twice.
- Every stored roster is checked by `verify.py`, which shares no rule code with the solver.
- When a complete search has at most 100 000 possible assignments, the number of rosters is compared with brute force.
- The tests compare the solver with brute force on 300 random problems.
- The tests check that VT2 has the same number of rosters with 3 and 8 processes as in a single search.
- Before the search the application looks for simple reasons why no roster exists: a week or the whole period with too few doctors or holders of a qualification, or a day or a pair of neighbouring days that cannot be staffed. Such a reason is printed instead of searching.
- Less loaded doctors are tried first, so that nobody uses up their limit early.

Known limitation: several very tight limits at once (for example 10 doctors with maximums that exactly cover four weeks,
no night followed by a day and at most three days in a row) can keep the search busy for a long time before the first roster. More processes do not help in such a case.

Every process prepares its own list of teams. With 30 doctors and four of them on each shift for four weeks,
16 processes need 2.6 GB of memory and more than 10 seconds before the first roster.
The command `restart` waits for the preparation of the tasks to finish, here about 6 seconds. `quit` ends within about a second.

| Example | Result |
|---|---|
| VO1 | 4 rosters, confirmed by brute force |
| VT2 | 4 066 278 rosters |
| VU3 | ten different rosters, then the limit stops the search |
| O4V | a roster exists |
| R5X | no roster, Friday cannot be staffed |

## Versions

| Version | Changes |
|---|---|
| 0.4.0 | control during the search: status, watch, pause, resume, restart, stop, quit |
| 0.3.0 | parallel search in several processes, all three modes |
| 0.2.0 | search in a single process, independent check, reasons why no roster exists |
| 0.1.1 | application, examples and documentation in English |
| 0.1.0 | data model, configuration check, example situations |
