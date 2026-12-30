# Hospital shift planner: documentation

| | |
|---|---|
| Project | Hospital shift planner |
| Author | Lukáš Knejzlík, class C4b |
| Contact | lukas.knej@gmail.com |
| School | Střední průmyslová škola elektrotechnická, Praha 2, Ječná 30 (SPŠE Ječná) |
| Date | 30 December 2026 |
| Version | 1.0.1 |
| Repository | https://github.com/Lutuk145/hospitalPlanner |

This is a school project for the subject PV.

## Contents

1. [Purpose](#1-purpose)
2. [Requirements](#2-requirements)
3. [Architecture](#3-architecture)
4. [Behaviour](#4-behaviour)
5. [Parallel processing](#5-parallel-processing)
6. [Recording and continuing](#6-recording-and-continuing)
7. [Installation and use](#7-installation-and-use)
8. [Configuration](#8-configuration)
9. [Import and export formats](#9-import-and-export-formats)
10. [Error states](#10-error-states)
11. [Testing and validation](#11-testing-and-validation)
12. [Interfaces and dependencies](#12-interfaces-and-dependencies)
13. [Licence and legal notes](#13-licence-and-legal-notes)
14. [Versions and known problems](#14-versions-and-known-problems)

## 1. Purpose

A console application that builds rosters of day and night shifts of hospital doctors.
The hospital, the doctors and the rules are described in a configuration. The source code stays the same for every hospital.
The search runs in several processes at the same time and can be controlled while it is running.

## 2. Requirements

The user is the person who plans the shifts of a department. The doctors only receive the finished roster.

```mermaid
flowchart LR
    planner["Shift planner"]
    doctor["Doctor"]
    subgraph app["Hospital shift planner"]
        enter(["Enter or change a hospital and its rules"])
        files(["Load and save a configuration"])
        search(["Start the search in a chosen mode"])
        control(["Pause, resume, restart, stop"])
        state(["See the state of every worker"])
        again(["Continue an interrupted search"])
        compare(["Compare the found rosters"])
        save(["Save a roster for Excel or as calendars"])
        log(["Read the log of a past search"])
    end
    planner --- enter
    planner --- files
    planner --- search
    planner --- control
    planner --- state
    planner --- again
    planner --- compare
    planner --- save
    planner --- log
    save --- doctor
```

*Use Case diagram. Mermaid has no notation for it, so it is drawn as a flowchart: people are outside the frame, the use cases are the rounded shapes in it.*

| ID | Requirement | Solution | Evidence |
|---|---|---|---|
| R1 | Search for admissible rosters in physically parallel way | worker processes in `parallel.py` | `ModesTest.test_all`, measured times in [section 5](#5-parallel-processing) |
| R2 | Usable for different hospitals | everything is in the configuration, none of the examples needs a change of the code | `SituationTest`, `RuleMeaningTest` |
| R3 | Input before the search, including the number of processes | `new`, `edit`, `load`, a JSON file | `test_wizard.py`, `test_config.py` |
| R4 | Mode without a limit | `mode` = `all` | `test_all` |
| R5 | Mode LIMIT N, or all rosters when there are fewer | `mode` = `limit` | `test_limit`, `test_limit_above_total` |
| R6 | Mode TIMEOUT X | `mode` = `timeout` | `test_timeout` |
| R7 | Nothing is computed without a command | only `start`, `restart` and `continue` start a search | `test_nothing_starts_by_itself` |
| R8 | State of the search and of every worker | `status`, `watch` | tried in a console, see [section 11](#11-testing-and-validation) |
| R9 | Pause and resume | `pause`, `resume` | `test_pause_and_resume`, `test_pause_does_not_change_the_result` |
| R10 | Restart from the beginning | `restart` | `test_restart` |
| R11 | Immediate end of the application with all threads and processes | `quit`, Ctrl+C, closing the window | `test_quit`, `test_quit_in_the_wizard` |
| R12 | Record of the activity that survives a crash of Windows | journal in `logs/`, `log` | `test_journal.py`; a real crash of Windows was not tried |
| R13 | No work done twice, no deadlock | disjoint tasks, one shared counter, no two locks held at once | `test_tasks_cover_everything_once`, `test_cut_anywhere`, `test_killed_worker` |
| R14 | Results understandable to doctors | `results`, `roster`, table for Excel, calendars | `test_rosters_and_exports`, `test_export.py` |
| R15 | Proof that the results are correct and complete | independent check, brute force for small problems | `BruteForceTest`, command `results` |
| R16 | Harmful combinations of rules | warning and a question before the search | `test_ethics.py`, `test_risks_need_an_agreement` |
| R17 | Two programs at once | the second one from the same folder refuses to start | `test_lock` |
| R18 | Change of the rules during the search | `edit` while the old search goes on, then an offer to restart | `test_change_during_the_search` |
| R19 | Further useful functions | continuing after a crash, calendars for doctors, order of the rosters by wishes and fairness | `test_killed_application`, `test_calendars`, `test_ranking` |
| R20 | Runs without an IDE on a school PC | `bin\start.bat`, no installed libraries | started from a clean folder; the school PC itself was not tried yet |

## 3. Architecture

### Modules

| File | Content | Classes |
|---|---|---|
| `src/main.py` | entry point | |
| `src/console.py` | commands that control the search | `Console` |
| `src/wizard.py` | questions that create and change a configuration | `Cancelled` |
| `src/config.py` | data model, JSON loading and validation | `Config`, `Shift`, `Doctor`, `Demand`, `Rule`, `RunOptions`, `ConfigError` |
| `src/describe.py` | configuration, rosters and tables as text | |
| `src/ethics.py` | warnings about harmful plans | |
| `src/solver.py` | backtracking search and its division into tasks | `Solver` |
| `src/parallel.py` | worker processes, synchronization, search modes | `Computation`, `Shared` |
| `src/journal.py` | recording of searches, reading them back, lock of the folder | `Journal`, `History`, `Activity` |
| `src/rating.py` | fulfilled wishes, work of every doctor, order of the rosters | `Totals`, `Rating` |
| `src/export.py` | CSV and iCalendar files | |
| `src/verify.py` | independent check of rosters, brute force | |

Other folders: `config/` example situations, `test/` tests, `bin/` launcher, `doc/` this documentation,
`logs/` journals (created on the first start), `export/` saved rosters (created by the first export).

### Classes

```mermaid
classDiagram
    class Console {
        config
        computation
        shown
        loop()
        execute(line)
    }
    class Computation {
        rosters
        elapsed
        run()
        pause()
        resume()
        stop(reason)
        cancel(reason)
    }
    class Shared {
        counter_lock, send_lock
        stop, running
        sender, receiver
        claim(counter, maximum)
        checkpoint(index)
        send(index, event)
    }
    class Solver {
        slots
        teams
        obstacles()
        split(target)
        search()
        position(first)
    }
    class Journal {
        write(record)
        sync()
        close()
    }
    class History {
        counts
        positions
        rosters
    }
    class Config {
        name, start, days
        demand_for(day, shift)
    }
    class Thread
    Thread <|-- Computation
    Console --> Config : next search
    Console --> "0..1" Computation : current search
    Console ..> History : reads
    Computation *-- Shared
    Computation --> Journal : writes
    Computation --> Config
    Computation ..> Solver : prepares tasks
    Solver --> Config
    History --> Config
    History *-- "1..*" Activity
    Config *-- "1..*" Shift
    Config *-- "1..*" Doctor
    Config *-- "1..*" Demand
    Config *-- "*" Rule
    Config *-- RunOptions
```

*Class diagram. Only the members needed to understand the relations are shown. `Thread` is `threading.Thread` from the standard library.*

Design decisions:

- **Producer and consumer:** the workers produce records, one thread of the main process takes them from a pipe and stores them.
- **Table of commands:** `Console.commands` maps the name of a command to its method and its help text. A new command is one line and one method.
- **Callback:** `Computation` gets the function `on_end` and calls it at the end. It knows nothing about the console.
- **The same interface of a running and a recorded search:** `Computation` and `History` both offer `config`, `rosters`, `count()`, `finished()` and `ending()`. The commands `results`, `roster`, `csv` and `ics` do not distinguish them.
- **Unchangeable configuration:** the classes of `config.py` are frozen. A change creates a new `Config`, so a running search cannot be affected by it.
- **Two separate implementations of the rules:** `solver.py` builds rosters, `verify.py` checks finished ones. An error in one of them is revealed by the other.

### Processes and threads

```mermaid
flowchart TB
    subgraph pc["Windows PC"]
        subgraph main["Main process (python.exe)"]
            commands["Main thread:<br>commands"]
            supervisor["Thread supervisor:<br>tasks, records, timeout"]
            refresher["Thread of watch:<br>redraws the status"]
        end
        memory[("Shared memory:<br>counters, states, locks, events")]
        pipe[["Pipe"]]
        subgraph worker["Worker process 1 to N (python.exe)"]
            solving["Main thread:<br>search"]
            guard["Thread:<br>waits for the end of the main process"]
        end
        configs[/"config/*.json"/]
        logs[/"logs/*.jsonl"/]
        exports[/"export/"/]
    end
    configs --> commands
    commands --> exports
    commands -->|"pause, stop"| memory
    refresher -->|reads| memory
    memory <--> solving
    solving -->|records| pipe
    pipe --> supervisor
    supervisor --> logs
    supervisor <-->|"counters, stop"| memory
    commands --> logs
```

*Deployment diagram, drawn as a flowchart for the same reason as the Use Case diagram. Everything runs on one computer.*

## 4. Behaviour

### States of a search

```mermaid
stateDiagram-v2
    [*] --> Preparing : start
    Preparing --> Running : workers started
    Preparing --> Closed : no roster exists, restart
    Preparing --> Interrupted : quit, crash
    Running --> Suspended : pause
    Suspended --> Running : resume
    Running --> Stopping : stop, timeout, limit reached
    Suspended --> Stopping : stop
    Stopping --> Closed : workers finished
    Running --> Closed : all tasks finished, restart
    Suspended --> Closed : restart
    Running --> Interrupted : quit, crash, killed worker
    Suspended --> Interrupted : quit, crash, killed worker
    Stopping --> Interrupted : quit, crash
    Interrupted --> Preparing : continue
    Closed --> [*]
```

*State diagram. `restart` closes the search and starts a new one. A closed search can be viewed, but cannot continue.*

The commands work also in the state Preparing. A pause or a stop then takes effect as soon as the workers start.
`restart` waits until the tasks are prepared, `quit` ends the application at once.

### Course of a search

```mermaid
sequenceDiagram
    actor User
    participant Main as Main thread
    participant Sup as Supervisor thread
    participant W as Workers 1 to N
    participant File as Journal
    User->>Main: start
    Main->>File: record "search" with the configuration
    Main->>Sup: start the thread
    Note over Main: accepts commands all the time
    Sup->>Sup: look for obstacles, prepare tasks
    Sup->>File: record "tasks"
    Sup->>W: start the processes
    loop until no task is left
        W->>W: take a task under counter_lock
        W->>Sup: records through the pipe under send_lock
        Sup->>File: write the records
        opt the user suspends the search
            User->>Main: pause
            Main->>W: clear the event running
            W->>Sup: position, paused
            User->>Main: resume
            Main->>W: set the event running
            W->>Sup: resumed
        end
    end
    W->>Sup: last record of every worker
    Sup->>W: join the processes
    Sup->>File: closing record
    Sup-->>User: announce the result
```

*Sequence diagram of a search that searches everything. The frame `opt` happens only when the user suspends it.*

### Work of one worker

```mermaid
flowchart TB
    begin([Worker started]) --> prepare[Prepare the teams of every shift]
    prepare --> wait1[Wait while the search is suspended]
    wait1 --> stop1{Stop requested?}
    stop1 -- yes --> finish([Send the last record and finish])
    stop1 -- no --> take[Take the number of the next task]
    take --> left{Any task left?}
    left -- no --> finish
    left -- yes --> load[Place the teams given by the task]
    load --> step[Try further teams]
    step --> what{What happened?}
    what -- roster found --> quota{"Mode LIMIT and N already reached?"}
    quota -- yes --> request[Request a stop] --> finish
    quota -- no --> count["Count the roster,<br>send it if it should be stored,<br>request a stop if it is the N-th"] --> step
    what -- 100 teams tried --> save["Send the position<br>every 3 s and before a pause"]
    save --> wait2[Wait while the search is suspended]
    wait2 --> stop2{Stop requested?}
    stop2 -- yes --> finish
    stop2 -- no --> step
    what -- nothing left to try --> done[Send that the task is done] --> wait1
```

*Activity diagram of the functions `work` and `search_task` in `parallel.py`.*

### Search for a roster

The solver goes through the shifts in chronological order and gives each of them a team of doctors.
Before the search it lists the teams that satisfy the number of doctors, the qualifications and the rules that concern a single shift.
During the search it checks the rules that connect more shifts. When no team can be placed, it returns to the previous shift and tries another team there (backtracking).
Less loaded doctors and doctors who wish for the shift are tried first, so good rosters are found early.

## 5. Parallel processing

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

Every process prepares its own list of teams. With 30 doctors and four of them on each shift for four weeks,
16 processes need 0.7 GB of memory and about 5 seconds before the first roster. The check after each change takes about 3 seconds in such a hospital.
The command `restart` waits for the preparation of the tasks to finish, here about 3 seconds. `quit` ends within about a second.

## 6. Recording and continuing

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

## 7. Installation and use

The installation, the start of the application and the list of commands are in [README.md](../README.md).

### Entering a situation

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

#### Harmful plans

The application warns when the rules allow a situation that would harm the doctors or the patients:

- two shifts without a break between them, for example a night and the following day (24 hours of work),
- more than 6 days of work in a row,
- a shift without any doctor.

The warning is printed after each change. `start` and `restart` print it again and need an agreement, which is valid until something else than the search settings changes.
The rules of each doctor are tried separately, so the warning does not mean that every roster contains the situation.

### Rosters and exports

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

## 8. Configuration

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

## 9. Import and export formats

The application uses no database.

| Format | Direction | Used for |
|---|---|---|
| JSON | import and export | configuration, `load` and `save` or the parameter of `start.bat` |
| JSON Lines | import and export | journal, see [section 6](#6-recording-and-continuing) |
| CSV | export | one roster as a table |
| iCalendar | export | shifts of one doctor |

**JSON:** UTF-8, with or without BOM. The required and optional fields are in [section 8](#8-configuration).
The whole file is refused when any item is wrong, and all errors are printed at once.
`save` writes the file to `config/`. The name may contain letters, digits, spaces, `-` and `_`.

**CSV:** UTF-8 with BOM, lines end with CR LF. The first row is `date` and the names of the shifts. Each further row is one day:

```
date;day;night
mon 2027-01-04;Adam;Barbora
tue 2027-01-05;Barbora;Adam
```

More doctors in one cell are separated by a comma and a space. A cell that contains the separator is in quotation marks. `-` means a shift without doctors.
A cell that Excel would calculate as a formula begins with an apostrophe.

**iCalendar:** version 2.0 according to RFC 5545, UTF-8, lines end with CR LF, longer lines than 75 bytes are folded. Each shift is one `VEVENT`:

| Property | Content |
|---|---|
| `UID` | identifier made from the hospital, the doctor, the begin and the name of the shift; the same shift always has the same one |
| `DTSTAMP` | time of the export in UTC |
| `DTSTART`, `DTEND` | begin and end in local time without a time zone |
| `SUMMARY` | `Shift` and the name of the shift |
| `DESCRIPTION` | name of the hospital and the colleagues on the shift |

## 10. Error states

The exit code is 0 after `quit` and 1 when the application did not start. `start.bat` then waits for a key, so the message can be read.

| Situation | What the application does | Solution |
|---|---|---|
| Python is not installed | Windows reports that `python` was not found | install Python 3.10 or newer |
| Python older than 3.10 | not supported, `results` and `roster` end with a Traceback | install a newer version |
| Second instance from the same folder | `The application is already running from this folder.`, exit code 1 | use the open window, or copy the application to another folder |
| Configuration file is missing, is not JSON or UTF-8 | names the file, for JSON also the line and column; exit code 1 at the start | correct the path or the file |
| Wrong value, unknown or missing field | lists all errors with the section and the number of the item, for example `rules 2: 'min' is greater than 'max'.` | correct the named items |
| Week outside of the planning period | `there is no week 2 in the planning period 2027-01-04 to 2027-01-05. Its weeks: 1.` | choose one of the listed weeks, or make the period longer in `edit`, `name and period` |
| Item without effect | `WARNING: ... no selected day lies in the planning period`, the configuration is used | check the dates |
| Too many possible teams for one shift | refuses the configuration with the number of teams | reduce the range of the number of doctors |
| Wrong answer to a question | explains the reason and asks again | answer again, Enter cancels |
| Unknown command | `Unknown command: ...` | `help` |
| Rules without any roster | the reason instead of a search, for example `fri 2027-01-08: the shifts cannot be staffed.` | change the rules or the staffing |
| Harmful rules | `WARNING` and the question `Search anyway?` | `edit`, or confirm |
| Folder `logs` is not writable, full disk | warning, the search goes on without recording and cannot continue later | free the disk, copy the application to a writable folder |
| Damaged journal | `The file ... is damaged and cannot be read`, other searches are not affected | the search has to be started again |
| Killed or crashed worker | ends the other workers, state `INCOMPLETE`, prints the PID and the exit code | `continue` |
| Crash of the application or of Windows, closed window | announces the interrupted search on the next start | `continue` |
| Search of another version | refuses to continue it, `results` and `log` still work | start it again |
| Exported file is open in Excel | `Roster ... cannot be saved` with the reason | close the file and repeat the command |

## 11. Testing and validation

The tests use the module `unittest` and are run from the root of the project. They take less than two minutes.

```
py -m unittest discover -s test
```

| File | Tests | Subject |
|---|---|---|
| `test/test_config.py` | 14 | loading of JSON, days, staffing, refusal of wrong values |
| `test/test_solver.py` | 16 | examples, comparison with brute force, meaning of the rules, reasons why no roster exists |
| `test/test_parallel.py` | 6 | division into tasks, three modes, killed worker |
| `test/test_console.py` | 17 | commands during a search, quit, change of the rules, exports |
| `test/test_journal.py` | 9 | recording, continuing after a crash, lock of the folder |
| `test/test_ethics.py` | 5 | harmful plans |
| `test/test_wizard.py` | 15 | entering whole situations, changes, wrong answers |
| `test/test_export.py` | 6 | rating, CSV, calendars |

Results of version 1.0.0 from 30 December 2026, run in a clean copy of the repository
on Windows 11 Pro with the processor AMD Ryzen 7 5800X3D (16 logical cores):

| Python | Passed | Time |
|---|---|---|
| 3.14.6 | 88 of 88 | 94 s |
| 3.10.11 | 88 of 88 | 101 s |

Version 1.0.1 changes only one message. It passed 88 of 88 tests on Python 3.14.6, the tests on Python 3.10 were not repeated.

The application was also started by `bin\start.bat` from a folder with a space in its name and controlled in a console window.
The situations below gave the stated results and no process was left after `quit`.
During VT2 `status` and `watch` showed 16 workers in the state `working`, after `pause` in the state `paused`, and `resume` and `stop` worked as described.

### How the correctness is ensured

- Two teams of one shift never contain the same doctors, so the solver cannot find a roster twice.
- Every stored roster is checked by `verify.py`, which shares no rule code with the solver.
- When a complete search has at most 100 000 possible assignments, `results` compares the number of rosters with brute force.
- The solver is compared with brute force on 300 random problems.
- VT2 has the same number of rosters with 3 and 8 processes as in a single search.
- VO1, VT2, VU3 and O4V are entered through the wizard and compared with the bundled files. The conference of R5X is entered as well and its reason is checked.
- A journal is cut after every line and the search continues from it, twice in a row. The number of rosters is always exact and none is repeated.
- The running application is killed twice in the middle of VT2 and then finishes with the exact number of rosters.

### Situations from the assignment

| Situation | Question | Result |
|---|---|---|
| VO1 | all rosters | 4 rosters, all 16 assignments tried by brute force |
| VT2 | does a roster exist, how many | 4 066 278 rosters |
| VU3 | ten different rosters | found, then the limit stops the search |
| O4V | one roster | found, 72 % of the shifts of Ivan and Jana agree with their wishes |
| R5X | does a roster exist | no, Friday cannot be staffed |

### Evaluation

The requirements R1 to R19 are met and covered by the tests or measurements in [section 2](#2-requirements).

Not verified:

- start on a school PC (R20), on Windows 10 and on other versions of Python than those above,
- a real crash of Windows or a power failure, only killed processes and damaged journals were tested,
- import of a calendar to a phone, only the format of the files was tested,
- CSV in Excel with Czech settings. English settings were tried in Excel, the semicolon only by a test.

## 12. Interfaces and dependencies

| Dependency | Version | Use |
|---|---|---|
| Windows | tested on Windows 11 | file lock, handling of Ctrl+C, registry |
| Python | 3.10 or newer | everything |

No third-party libraries are used, so the repository has no folder `lib`. No external service, web server or network connection is needed.
The processes communicate only inside one computer.

Important modules of the Python standard library: `multiprocessing` (processes, `Lock`, `Event`, `Pipe`, shared memory), `threading`,
`json`, `csv`, `uuid`, `itertools`, `unittest`. Three modules exist only in Windows or use its functions:

| Module | Use |
|---|---|
| `msvcrt` | lock of the folder `logs` against a second instance |
| `winreg` | reads the list separator for CSV from the settings of Windows |
| `ctypes` | `SetConsoleCtrlHandler` turns Ctrl+C off in the workers |

Specifications: [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259), [iCalendar (RFC 5545)](https://www.rfc-editor.org/rfc/rfc5545),
[JSON Lines](https://jsonlines.org), [multiprocessing](https://docs.python.org/3/library/multiprocessing.html).

## 13. Licence and legal notes

- All rights are reserved. The exact conditions are in the file [LICENSE](../LICENSE): teachers and students of the school may run, study and change the project for teaching, other use needs the permission of the author.
- The author of the source code, the scripts, the tests and this documentation is stated in the header of this document and in every source file. The files in `config/` cannot contain comments, their author is the same. The situations in them are taken from the assignment of the school.
- The repository contains no code of other authors. Python is distributed under the [PSF License](https://docs.python.org/3/license.html) and is not a part of the project.
- The rules of planning are a model for a school assignment. The application does not check labour law and must not be the only basis of plans of a real hospital.
- Configurations, journals and exports contain the names of doctors. With real names they are personal data. `logs/` and `export/` are left out of Git, files saved to `config/` are not.

## 14. Versions and known problems

| Version | Changes |
|---|---|
| 1.0.1 | clear message about a week outside of the planning period |
| 1.0.0 | documentation with UML diagrams, licence, authorship of every file, tests on Python 3.10 |
| 0.7.0 | list of the best rosters, one roster in detail, fulfilled wishes, export to CSV and to calendars, stronger influence of wishes on the search |
| 0.6.0 | entering and changing a situation step by step, change of the rules during a search, warnings about harmful plans, range of the number of doctors |
| 0.5.0 | recording of searches, continuing after an interruption, activity log, protection against a second instance |
| 0.4.0 | control during the search: status, watch, pause, resume, restart, stop, quit |
| 0.3.0 | parallel search in several processes, all three modes |
| 0.2.0 | search in a single process, independent check, reasons why no roster exists |
| 0.1.1 | application, examples and documentation in English |
| 0.1.0 | data model, configuration check, example situations |

Every change is in the [history of the repository](https://github.com/Lutuk145/hospitalPlanner/commits/main).

Known problems:

- Several very tight limits at once (for example 10 doctors with maximums that exactly cover four weeks,
  no night followed by a day and at most three days in a row) can keep the search busy for a long time before the first roster. More processes do not help in such a case.
- The check before the search finds only simple reasons why no roster exists: a minimum of a doctor above their other limits, a week or the whole period with too few doctors or holders of a qualification,
  a day or a pair of neighbouring days that cannot be staffed. It tries at most 20 000 teams. In a complicated case the search runs although no roster exists.
- The best roster is the best of the stored ones, not of all that exist.
- A CSV file made on a computer with another list separator opens in Excel as a single column.
- Importing a different roster to a calendar does not remove the events of the previous one.
- A search cannot continue in another version of the application.
- The application works only in Windows.
