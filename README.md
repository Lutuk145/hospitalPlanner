# Hospital shift planner

Console application that builds rosters of day and night shifts of hospital doctors.
The hospital, the doctors and the rules are described in a configuration. The source code stays the same for every hospital.

| | |
|---|---|
| Author | Lutuk145 (full name and class: TO BE ADDED) |
| Contact | lukas.knej@gmail.com |
| School | SPŠE Ječná |
| Version | 0.7.0 |
| Type | School project |

## Status

Version 0.7.0 loads a situation from JSON or asks for it step by step, prints how it was understood
and searches for rosters in several processes. The rules can be changed at any time, also during a search.
The found rosters are ordered by quality and can be saved for Excel and for the calendars of the doctors.
The search is controlled by commands while it is running. Every search is recorded on the disk
and an interrupted one can continue, also after a crash of the application or of Windows.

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
| `show` | the current hospital, its rules and the search settings |
| `edit` | menu for changing the rules, staffing, doctors, shifts and search settings, also during a search |
| `new` | enter a new hospital |
| `load`, `save` | open a hospital from the folder `config/`, or save the current one there |
| `start` | start the search |
| `status` | progress and the activity of every worker |
| `watch` | the status refreshed every second until Enter is pressed |
| `pause` | suspend the search |
| `resume` | continue exactly where the search was suspended |
| `restart` | throw the search away and start again from the beginning |
| `stop` | end the search and keep the rosters found so far |
| `results`, `results 3` | list of the ten best rosters and the check of all stored ones, also during the search; with a number those of a recorded search |
| `roster`, `roster 5` | the whole best roster, or roster 5, with the work of every doctor |
| `csv`, `csv 5` | save the roster as a table for Excel |
| `ics`, `ics 5` | save the roster as calendars for the phones of the doctors |
| `continue`, `continue 3` | go on with the last interrupted search, or with the search of the given number |
| `log`, `log 3` | list of all recorded searches, or the activity of every process and thread in one of them |
| `help` | list of commands |
| `quit`, Ctrl+C | end the application and all its processes at once |

The end of the search is announced by itself. A closed window also ends all processes.
After Ctrl+C the Windows launcher asks `Terminate batch job (Y/N)?`, the application has already ended at that moment. `quit` does not ask.
Commands are not read during `watch`, Enter has to be pressed first.
Rosters of earlier searches stay in the journal, `log` lists them and `results 3` shows those of search 3.

The table in `status` shows for every worker its PID, its state (`starting`, `working`, `paused`, `finished`, `terminated`),
the number of its current task, the number of finished tasks, found rosters and tried teams.

## Entering a situation

`new` asks for the name, the first day, the number of days, the doctors and the number of doctors on each shift.
A day shift (07:00) and a night shift (19:00) of 12 hours and the rule of at most one shift a day are prepared.
Then the menu of `edit` opens. Enter accepts the value in brackets. Where there is none, Enter cancels the question. `quit` ends the application at any question.

- **Choosing** doctors, shifts and items: numbers or names separated by commas.
- **Doctors:** names separated by commas, or only their number. The number 10 creates `Doctor 1` to `Doctor 10`.
- **Number of doctors on a shift:** `2`, `2-3`, or `2+` for at least two. `0` means that the shift is not staffed.
- **Days:** `mon wed`, `workdays`, `weekend`, `week 2`, `weeks 1-2`, `2027-01-08`, `2027-01-08..2027-01-12`. More kinds apply together, `mon week 2` is the Monday of the second week. `except` removes days: `mon except week 4`.

Rules are chosen as sentences:

| Sentence | Choice in the menu and answers |
|---|---|
| Adam cannot work on Monday and Wednesday | 1, `Adam`, Enter, `mon wed` |
| Cyril works only at night | 2, `Cyril`, `night`, Enter |
| Filip works only on workdays | 3, `Filip`, Enter, `workdays` |
| Eva has at most three shifts a week | 4, `Eva`, `3`, `week`, Enter, Enter |
| David has at least two shifts a week | 5, `David`, `2`, `week`, Enter, Enter |
| Gabriela works at most three days in a row | 6, `Gabriela`, `3`, Enter |
| Nobody works a day shift after a night shift | 7, Enter, `night`, `day` |
| Eva and Filip work together only at weekends | 8, `Eva, Filip`, Enter, `workdays` |
| David works only with Adam or Gabriela | 9, `David`, `Adam, Gabriela`, Enter, Enter |
| Ivan prefers nights | 10, `Ivan`, `night`, Enter |

After each change the application prints how it was understood. A change that makes no sense
(an unknown doctor, a minimum above the maximum of the same rule) is refused as a whole.
Rules that contradict each other are accepted, because a situation without any roster is also a valid question. The reason is printed at once.
A doctor or a shift that some rule names cannot be removed before that rule. Renaming a doctor changes the rules as well.

**Change during a search:** the search goes on with the old rules while the menu is open. Then the application offers a restart.
After a refusal the old search continues and the new rules are used by the next `start` or `restart`.

Changes are kept only in the memory until `save`. `quit` ends at once and does not ask about them,
but every started search has its whole configuration in the journal.

### Harmful plans

The application warns when the rules allow a situation that would harm the doctors or the patients:

- two shifts without a break between them, for example a night and the following day (24 hours of work),
- more than 6 days of work in a row,
- a shift without any doctor.

The warning is printed after each change. `start` and `restart` print it again and need an agreement, which is valid until something else than the search settings changes.
The rules of each doctor are tried separately, so the warning does not mean that every roster contains the situation.

## Rosters and exports

Rosters have numbers in the order in which they were found. The number stays the same after the search ends and in later starts of the application.
Only rosters stored after the last saved position are lost in an interruption, the numbers after them then move.

`results` orders the stored rosters from the best one:

1. The higher part of shifts that agree with the wishes. When Ivan prefers nights and 9 of his 12 shifts are nights, it is 9/12 (75 %). The shifts of all doctors with a wish are added up. A doctor with more wishes needs a shift that agrees with all of them.
2. The smaller difference between the highest and the lowest number of shifts of a doctor.
3. The lower number of the roster.

Only the stored rosters are compared (`stored`, by default the first 1000), not all that exist.

`roster`, `csv` and `ics` work with the search shown last by `results`, or started last. Without a number they take the best roster.
Weekend shifts are those that begin on Saturday or Sunday.

| Export | Path | Format |
|---|---|---|
| `csv 5` | `export/search 3 roster 5.csv` | one row per day, one column per shift, UTF-8 with BOM. The separator is taken from the settings of Windows (a semicolon in Czech ones), so Excel of the same computer opens the file directly |
| `ics 5` | `export/search 3 roster 5/01 Adam.ics` | iCalendar (RFC 5545), one file for each doctor with a shift. An event has the name of the shift, its begin and end, and the colleagues on the shift |

A file sent by e-mail or a message can be opened on a phone and added to its calendar. The times have no time zone, they are the local time of the hospital.
Importing a different roster does not remove the events of the previous one, they have to be deleted in the calendar first.
An existing export is replaced only after an agreement.

## Structure

| Path | Content |
|---|---|
| `src/config.py` | data model, JSON loading and validation |
| `src/describe.py` | readable description of a configuration |
| `src/wizard.py` | questions that create and change a configuration |
| `src/rating.py` | fulfilled wishes, work of every doctor, order of the rosters |
| `src/export.py` | CSV and iCalendar files |
| `src/ethics.py` | warnings about harmful plans |
| `src/solver.py` | backtracking search and its division into tasks |
| `src/parallel.py` | worker processes, synchronization, search modes |
| `src/journal.py` | recording of searches, reading them back, lock of the folder |
| `src/console.py` | commands that control the search |
| `src/verify.py` | independent check of rosters, brute force |
| `src/main.py` | entry point |
| `config/` | example situations |
| `test/` | tests |
| `bin/` | launcher |
| `logs/` | journals of the searches, created on the first start |
| `export/` | saved rosters, created by the first export |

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

`doctors` is the number of doctors on a shift: an exact number, or a range `{"min": 2, "max": 3}`. Without `max` it means at least `min`.
At most 100 000 different teams can be possible for one shift, a wider range is refused. `qualified` is the minimum number of doctors with a qualification.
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
| `threading.Lock` (in `Journal`) | writing to the journal | the main thread records commands while the supervising thread records the workers |
| file lock (`logs/lock`) | second instance | Windows releases it by itself, also after a crash |
| `Lock` (`send_lock`) | writing to the pipe | a pipe allows only one writer at a time |
| `Pipe` | rosters and events from the workers to the main process | a full pipe makes the workers wait, so unsent rosters do not pile up |
| `Event` (`stop`) | request to finish | one signal for all workers |
| `Event` (`running`) | pause | a suspended worker sleeps in `wait()` and does not use the processor |
| `RawValue`, `RawArray` | counters and the state of the workers | each item of an array is written by a single worker and needs no lock |

A worker never holds two locks at once, so the workers cannot block each other in a circle.

- **Timeout:** the time includes the preparation of the tasks and the start of the processes. Pauses are left out.
- **Stop during a pause:** the workers are woken up, otherwise they would never notice the request.
- **Quit and restart:** the processes are terminated without waiting, because their results are not needed any more.
- **Worker that does not stop:** it is terminated 2 seconds after the time limit or the command `stop`.
- **Killed worker:** it may have held a lock and its task is lost. The other workers are terminated and the result is marked as incomplete. `continue` finishes the search.
- **Ctrl+C:** only the main process reacts to it. The workers are started with Ctrl+C turned off.
- **Killed main process:** each worker has a thread that waits for the end of the main process and then ends the worker.

VT2, all 4 066 278 rosters, processor with 16 logical cores:

| Processes | 1 | 2 | 4 | 8 | 16 |
|---|---|---|---|---|---|
| Time | 22 s | 19 s | 10 s | 5 s | 4 s |

The time depends on what else the computer is doing, with two processes it varied between 12 and 20 s.
Two separate programs that share nothing also slowed each other down (20 s alone, 31 s side by side), so the synchronization is not the cause.

## Recording and continuing

Every search has its own journal `logs/0001.jsonl`, `logs/0002.jsonl` and so on. It is a text file with one JSON object per line:
time, PID, name of the thread or worker, event and its details. Lines are only added, never changed. The application deletes no journals.

| Event | Written by | Meaning |
|---|---|---|
| `search` | main thread | start, with the version and the whole configuration |
| `tasks` | supervising thread | number of prepared tasks |
| `started`, `ended` | worker | begin and end of the process |
| `task`, `done` | worker | begin and end of a task, `found` is the number of rosters in the task so far |
| `position` | worker | exact place in the task and the number of rosters found before it |
| `roster` | worker | stored roster |
| `paused`, `resumed` | worker | the worker really stopped and continued |
| `pause`, `resume`, `quit`, `restarted` | main thread | command of the user |
| `stop` | main or supervising thread | command of the user or the timeout |
| `continue` | main thread | the search continues after an interruption |
| `failed`, `terminated`, `end` | supervising thread | end of the run, only `end` closes the search |

1. The workers send their events through the pipe. Only the main process writes to the file, so two lines never mix.
2. Every line is handed over to Windows at once, so it survives a crash of the application. Once a second it is forced to the disk, so that it also survives a crash of Windows.
3. A worker saves its position every 3 seconds and before a pause. After a crash at most about 3 to 4 seconds of work are repeated.
4. When the application starts, it announces the last interrupted search. Nothing continues without the command `continue`.
5. The same configuration always gives the same tasks. Finished tasks are left out, the others continue from their saved position.
6. A roster recorded after the last saved position of its worker is ignored, because it will be found again. No roster is therefore counted twice.
7. A last line that was not written completely is cut off.

A search can continue after `quit`, a closed window, a crash and a killed worker. `stop`, `restart`, the limit and the timeout close it.
It continues with its own configuration, also when another one is loaded. The time from before the interruption counts towards the timeout.
The table in `status` counts only the work since the continuation, the lines above it count everything.
A search started in another version of the application can be viewed, but cannot continue, because the order of the search may have changed.

When the folder is not writable or the disk is full, the application prints a warning and searches without recording.
Only one instance can run from one folder, a second one refuses to start. Copies in different folders do not affect each other.
With 16 workers and a planning period of four weeks the journal grows by about 7 MB per hour.

## Correctness

- The solver (`solver.py`) places one team after another in chronological order and returns as soon as a rule cannot be met. Two teams of one shift never contain the same doctors, so no roster is found twice.
- Every stored roster is checked by `verify.py`, which shares no rule code with the solver.
- When a complete search has at most 100 000 possible assignments, the number of rosters is compared with brute force.
- The tests compare the solver with brute force on 300 random problems.
- The tests check that VT2 has the same number of rosters with 3 and 8 processes as in a single search.
- The tests enter the situations VO1, VT2, VU3 and O4V through the wizard and compare the result with the bundled files.
- The tests cut a journal after every line and continue the search from it, twice in a row. The number of rosters is always exact and none is repeated.
- The tests kill the running application twice in the middle of VT2 and then finish it with the exact number of rosters.
- Before the search the application looks for simple reasons why no roster exists: a minimum of a doctor above their other limits, a week or the whole period with too few doctors or holders of a qualification, or a day or a pair of neighbouring days that cannot be staffed. Such a reason is printed instead of searching.
  The check tries at most 20 000 teams, so in a complicated case it may find no reason although no roster exists.
- Less loaded doctors are tried first, so that nobody uses up their limit early. For a range of the number of doctors smaller teams are tried first for the same reason.

Known limitation: several very tight limits at once (for example 10 doctors with maximums that exactly cover four weeks,
no night followed by a day and at most three days in a row) can keep the search busy for a long time before the first roster. More processes do not help in such a case.

Every process prepares its own list of teams. With 30 doctors and four of them on each shift for four weeks,
16 processes need 0.7 GB of memory and about 5 seconds before the first roster. The check after each change takes about 3 seconds in such a hospital.
The command `restart` waits for the preparation of the tasks to finish, here about 3 seconds. `quit` ends within about a second.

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
| 0.7.0 | list of the best rosters, one roster in detail, fulfilled wishes, export to CSV and to calendars, stronger influence of wishes on the search |
| 0.6.0 | entering and changing a situation step by step, change of the rules during a search, warnings about harmful plans, range of the number of doctors |
| 0.5.0 | recording of searches, continuing after an interruption, activity log, protection against a second instance |
| 0.4.0 | control during the search: status, watch, pause, resume, restart, stop, quit |
| 0.3.0 | parallel search in several processes, all three modes |
| 0.2.0 | search in a single process, independent check, reasons why no roster exists |
| 0.1.1 | application, examples and documentation in English |
| 0.1.0 | data model, configuration check, example situations |
