"""The vs-code plugin's host side: the run's /workspace mirrored on this machine, so you can open
what the agent is doing in an editor while it works, and the page's VS Code in the browser.

    on_start      the run's mirror of /workspace (the core's workspace_mirror)
    server        VS Code in the browser, on our origin under /plugins/vs-code/<run id>/ (host/vscode.py):
                  started on its first use, one container for each run, which sees that run's mirror
                  alone; the page (web/) opens it
"""
import os

from interfaces.plugin.host.plugins import workspace_mirrors


def register(api):
    api.on_start(start)
    # Where every run's mirror is: the page opens the run's own by that path (`?folder=`), which its container has it at too.
    api.server(["host/vscode.py", workspace_mirrors(dict(os.environ))])


def start(run):
    run.workspace_mirror()
