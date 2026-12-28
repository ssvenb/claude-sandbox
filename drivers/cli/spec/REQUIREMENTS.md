# Requirements of `drivers/cli`

What `drivers/cli` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Installation and running

### Sessions

A run's arguments are those `run.sh` takes to start or resume a run (`--project`, `--resume`, `--task`, …); `run.sh` is in a terminal when its standard input and its standard output are both a terminal.

- **INST-01** When `run.sh` is given a run's arguments without `--chat` in a terminal, and no session of that run (the same run id, and the same project, project group or, without either, directory) is running, run.sh shall start the run as a new session of the [session daemon](../../../src/services/sandbox/spec/ARCHITECTURE.md#the-session-daemon) and attach the terminal to it, also where another run has the same run id (that of another project, project group or directory), which INST-147 keeps from running at the same time.
- **INST-116** When `run.sh` is given a run's arguments without `--chat` in a terminal, and a session of that run started from a terminal is running, run.sh shall attach the terminal to that session, saying so, and start no second one.
- **INST-115** When the user detaches run.sh's terminal from a session with **Ctrl-P Ctrl-Q**, run.sh shall print the `run.sh --attach` and `run.sh --stop` commands for that session and exit with status 0.
- **INST-03** When `run.sh --attach <id>` is given in a terminal, with `<id>` the id of a session started from a terminal or its run's id, run.sh shall attach the terminal to that session, from any terminal of the user on the host (the one it was started in, or one over another SSH connection).
- **INST-44** When the session run.sh has attached a terminal to ends, or has ended already when `run.sh --attach` attaches to it, run.sh shall exit with the session's exit status (128 + N where the run was ended by signal N).
- **INST-114** When the session run.sh has attached a terminal to ends, or has ended already when `run.sh --attach` attaches to it, run.sh shall remove the session from those the session daemon holds.
- **INST-06** When `run.sh --stop <id>` is given, with `<id>` the id of a session the session daemon holds or its run's id, run.sh shall, with or without a terminal, end the session and its container, remove it from those the session daemon holds and exit with status 0.
- **INST-110** When `run.sh --list` is given, run.sh shall, with or without a terminal, print every session the session daemon holds, whoever started it, a line each with its session id, project, run id, role, parent run, status, start time and title (`No sessions.` when there is none), and exit with status 0.
- **INST-143** Where a session is a project group's run started on a project, `run.sh --list` shall print that project as the session's project.
- **INST-111** When `run.sh` is given a run's arguments with `--chat` run.sh shall, with or without a terminal, start the run as a chat session of the session daemon, print the session's id as soon as the session has started, and, once the session has ended, print what the run printed outside its conversation (why it did not start, say) and exit with the run's exit status.
- **INST-07** If `run.sh` is given a run's arguments without `--chat`, or `--attach <id>`, and it is not in a terminal (a pipe, a script), then run.sh shall stop with an error message and exit status 1.
- **INST-112** If `run.sh --attach <id>` or `run.sh --stop <id>` is given an `<id>` that is neither the id of a session the session daemon holds nor its run's id, then run.sh shall stop with an error message and exit status 1.
- **INST-113** If `run.sh`, in a terminal, would attach the terminal to a session started from the web UI (named by `--attach <id>`, or a running session of the run its arguments name), then run.sh shall stop with an error message saying to open the session in the web UI, and exit status 1.
- **INST-162** run.sh shall ask nobody but the sandbox service, at its address on `127.0.0.1` (STK-10), and the Docker broker, for the token with which it proves to that service who it is (SEC-125) and for an export or an import (CFG-30, CFG-31), and open no file of the sandbox's settings, state or secrets but the one that an export or an import names: whatever else a start, an attachment, a list, a stop or a sweep takes, the sandbox service does or has done (USR-02, SBX-55).
- **INST-163** When `run.sh --log <id>` is given, with `<id>` a session's id or its run's, run.sh shall, with or without a terminal, print the diagnostics that the sandbox service has of that session (SBX-60), those of a session that runs as they are then, each container's under a line that names it, and exit with status 0; if there is no such session, it shall stop as INST-112 says.

### Drivers

- **INST-76** The cli driver shall declare the launcher `claude-sandbox`, which runs the checkout's `run.sh`.

## Services

### Runs

- **SVC-61** When `run.sh --sweep-runs` is run, with or without a terminal, run.sh shall have the sweep's container run the sweep once (SBX-55), print each run it deleted for good and each project it skipped with why (SVC-58), and exit with status 0, or with status 1 where the polling service did not answer, a deletion for good reported a failure (AGT-81) or no sweep's container was there to run it.
