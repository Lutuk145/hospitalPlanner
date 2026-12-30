# Hospital shift planner

Console application that builds rosters of day and night shifts of hospital doctors.
The hospital, the doctors and the rules are described in a configuration. The source code stays the same for every hospital.
The search runs in several processes at the same time and can be controlled while it is running.

| | |
|---|---|
| Author | Lukáš Knejzlík, class C4b |
| Contact | lukas.knej@gmail.com |
| School | Střední průmyslová škola elektrotechnická, Praha 2, Ječná 30 |
| Version | 1.0.1 |
| Type | School project |

**The whole documentation is in [doc/documentation.md](doc/documentation.md):** requirements, UML diagrams, parallel processing,
configuration, file formats, error states, tests, versions and known problems.

## Installation and running

1. Install Python 3.10 or newer for Windows. No other libraries are needed.
2. Download the project (`git clone`, or Code > Download ZIP on GitHub) to a folder where files can be written.
3. Run `bin\start.bat`. A double click works as well.

```
bin\start.bat
bin\start.bat config\VT2.json
```

Without a parameter `config\VO1.json` is loaded. Nothing is computed until the command `start`.
The application needs no installation, it is removed by deleting its folder.

Tests are run from the root of the project:

```
py -m unittest discover -s test
```

## First use

| Step | Command |
|---|---|
| Open an example, or enter another hospital | `load` or `new` |
| Change the rules, or the search mode and the number of processes | `edit` |
| Search | `start`, then `y` when it warns about harmful rules and they are intended |
| Follow the workers | `watch`, Enter returns to the commands |
| Compare the rosters and show the best one | `results`, `roster` |
| Save it for Excel and for the phones of the doctors | `csv`, `ics` |
| End | `quit` |

How to write the rules of a hospital is explained with examples in [Entering a situation](doc/documentation.md#entering-a-situation).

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

## Structure

| Path | Content |
|---|---|
| `src/` | source code |
| `test/` | tests |
| `doc/` | documentation |
| `bin/` | launcher |
| `config/` | example situations |
| `logs/` | journals of the searches, created on the first start |
| `export/` | saved rosters, created by the first export |

## Licence

All rights reserved, teachers and students of the school may use the project for teaching. See [LICENSE](LICENSE).
