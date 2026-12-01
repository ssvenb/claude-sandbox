# shellcheck shell=bash
# Web stage: where host.sh mirrors a run's /workspace, so the page (web/) can open it in VS Code.
# Found by the RUN_ID alone, as host.sh does on --resume: the date in the name is the day the run began.

web_checkout "$HOME/.agent-workspaces/*-{run_id}"

# VS Code in the browser, on our origin under /plugins/vs-code/: started on its first use,
# in a container of its own that sees the mirrors, one for every project.
web_server "$PLUGIN_DIR/host/vscode.py" "$HOME/.agent-workspaces"
