# shellcheck shell=bash
# Web stage: the run's mirror of /workspace (the core's, which host.sh asks for), so
# the page (web/) can open it in VS Code.

# VS Code in the browser, on our origin under /plugins/vs-code/<run id>/: started on its first use,
# one container for each run, which sees that run's mirror alone.
web_server "$PLUGIN_DIR/host/vscode.py" "$WORKSPACE_MIRRORS"
