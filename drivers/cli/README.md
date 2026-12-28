# The command line

`claude-sandbox`, a run with your terminal attached to it. `./install.sh` links the command into `~/.local/bin`; `run.sh` at the repository's root is the same.

```bash
claude-sandbox --project my-repo                   # build + fresh run (generates a RUN_ID)
claude-sandbox --project my-repo --resume a1b2c3   # re-attach to an existing run: its branch and its conversation
claude-sandbox --project my-repo --branch fix/x    # a fresh run on an existing branch (a pull request's), not one of its own
claude-sandbox --project my-repo --base fix/x      # a fresh run on a branch of its own, cut from that one
claude-sandbox --project my-repo --role coder --task "fix the login"   # as a role, with its first message
claude-sandbox --group work --role lead            # a project group's run, with no repo
claude-sandbox --list                              # what runs on this machine, whoever started it
claude-sandbox --attach a1b2c3                     # this terminal on one of them again (by its run's or its session's id)
claude-sandbox --stop a1b2c3                       # stop one, and forget it
claude-sandbox --log a1b2c3                        # the end of the logs of its run's own containers, also of one that has ended
claude-sandbox --sweep-runs                        # delete for good, at once, the kept runs that nothing keeps any more
```

- **Ctrl-P Ctrl-Q** leaves the terminal and lets the run go on; `--attach` comes back to it.
- **`--set NAME=VALUE`** (repeatable) sets a variable of the settings for this run alone; `--target BRANCH` says where its pull request goes; `--chat` runs the agent as a chat, without a terminal.
- A run takes the environment of the terminal it is started in: what `./install.sh --env` handed over is for the runs that are started elsewhere.

What a project, a group and a role may say: [src/interfaces/driver](../../src/interfaces/driver/README.md).
