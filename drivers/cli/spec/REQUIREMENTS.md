# Requirements of `drivers/cli`

What the CLI driver shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## The command line

The driver runs in its container; `run.sh`, which the launcher `claude-sandbox` links to, hands it the terminal through the Docker broker (STK-50).

- **INST-171** `run.sh` shall need nothing on the host but `python3` and the broker's host socket, and do nothing but hand its arguments and its terminal, or its input and output, to the CLI driver.
- **INST-172** If the broker's host socket does not answer, then `run.sh` shall stop with an error message naming `sudo ./install.sh --user NAME`, and exit status 1.
- **INST-01** When `run.sh` is given a project or a project group, and, optional, a role, a branch, a target branch and a task, it shall start a run and attach the terminal to its session.
- **INST-173** When `run.sh --resume ID` is given a run's ID, it shall resume the run in the terminal, or attach the terminal to the run's session where one runs in a terminal.
- **INST-115** When the user presses **Ctrl-P Ctrl-Q**, `run.sh` shall leave the session running, print how to come back to it and how to stop it, and exit with status 0.
- **INST-44** When the session that the terminal is attached to ends, `run.sh` shall exit with the session's exit status.
- **INST-111** When `run.sh --chat` starts a run, it shall start it as a chat, print the session's ID and exit with status 0.
- **INST-110** When `run.sh --list` is given, it shall print each session with its run ID, project, role, status, start and title, a line each.
- **INST-06** When `run.sh --stop ID` is given, it shall stop that run's session and exit with status 0.
- **INST-163** When `run.sh --log ID` is given, it shall print the logs that there are of that run's containers.
- **INST-112** If an ID is no run's, or a chat's where a terminal is asked for, then `run.sh` shall stop with an error message and exit status 1.
- **INST-07** If `run.sh` is to attach and is not in a terminal, then it shall stop with an error message and exit status 1.
