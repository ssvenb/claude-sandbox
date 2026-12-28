# VS Code

A button in a session's chat opens the run's `/workspace` in VS Code in the browser, while the agent works on it.

Switched on per project: `"plugins": {"vs-code": {"enabled": true}}` in the project's file. It has no settings. Each run has a VS Code container of its own, started when the button is first used; its settings and extensions are kept with the run.

What you change there is a mirror of the agent's `/workspace`: both see the same files.

**Security.** The agent writes everything in that folder, its `.vscode/` tasks, settings and launch configurations and `.git/config` among it: **never grant it workspace trust**. The container has no address that this machine's users reach: the web UI alone does,
over a network that leads nowhere else.
