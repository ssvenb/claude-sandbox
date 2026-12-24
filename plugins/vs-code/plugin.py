"""The vs-code plugin's host side: the run's /workspace mirrored on this machine, so you can open
what the agent is doing in an editor while it works, and the page's VS Code in the browser.

    on_start      the run's mirror of /workspace (the core's workspace_mirror); the user's settings of VS Code, for
                  its container (sibling_pass), which host/vscode.py mounts there
    server        VS Code in the browser, on our origin under /plugins/vs-code/<run id>/ (host/vscode.py):
                  started on its first use, one container for each run, which sees that run's mirror
                  alone; the page (web/) opens it
"""
import json
import os

from interfaces.plugin.host.plugins import workspace_mirrors

# Workspace trust is application-scoped, so only read from the user's settings: that file comes from this machine, in a
# secret mounted read-only as its directory, so nothing in VS Code can turn trust off (WEB-114).
USER = {
    "security.workspace.trust.enabled": True,  # off would trust every folder
    "security.workspace.trust.startupPrompt": "never",  # no dialog whose button trusts the folder
    "security.workspace.trust.banner": "always",
}
USER_DIR = "/data/data/User"  # under the server's data directory, /data (host/vscode.py)


def register(api):
    api.on_start(start)
    # Where every run's mirror is: the page opens the run's own by that path (`?folder=`), which its container has it at too.
    api.server(["host/vscode.py", workspace_mirrors(dict(os.environ))])


def start(run):
    run.workspace_mirror()
    run.sibling_pass("pass_files", USER_DIR, {"settings.json": json.dumps(USER, indent=2) + "\n"})
