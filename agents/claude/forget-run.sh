# Run by sh on the host by a driver once a run is gone for good (its last session deleted in the
# web UI; src/interfaces/driver/host/agents.py): the run's copy of your Claude config (home.sh),
# with its conversations, goes too. Nothing else keeps it, and it would pile up run after run.
rm -rf -- "${XDG_STATE_HOME:-$HOME/.local/state}/claude-sandbox/claude-home/${RUN_ID:?}"
