# Requirements of `plugins/vs-code`

What `plugins/vs-code` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Web UI

### VS Code

- **WEB-108** Where the vs-code plugin is enabled for a session's project and its run has a mirror of `/workspace` (MIR-01), while the session runs, when the user clicks the VS Code button among the session's buttons, the web UI shall open a browser tab of the run's own (one tab per run: a second click brings that tab back) and, once the run's VS Code server answers without an error (WEB-251), show in it VS Code in the browser on that mirror.
- **WEB-328** While a session has ended, the web UI shall show no VS Code button among the session's buttons.
- **WEB-334** While a session's agent is not ready yet (its run still boots), the web UI shall show no VS Code button among the session's buttons, so that nobody is offered a server that the run cannot start yet.
- **WEB-109** Each run's VS Code shall run in a Docker container of its own (`claude-sandbox-vscode-<uid>-<RUN_ID>`), not on the host machine.
- **WEB-110** When a run's VS Code server is started (on the first request for it while a session of the run runs and no VS Code server of the run does), the web UI shall build its image `claude-sandbox-vscode` where it is not up to date (Debian, VS Code's standalone CLI and its server of a pinned release, each checked against its SHA-256) and start `code serve-web` in the run's container, accepting the VS Code Server license terms on the user's behalf.
- **WEB-111** The VS Code container shall run as the user, with no capabilities, on a network of its own that leads nowhere outside and whose only other member is the web UI's container (NET-03, RTM-08).
- **WEB-142** The VS Code container shall see only that run's mirror, the run's own VS Code data (extensions, settings: SBX-37) and, read-only, the settings of WEB-114 and the vs-code plugin's own program that starts and guards its server there (WEB-116), beside that server's secret (SEC-114): nothing shared between runs, its other programs being in its image.
- **WEB-112** When the run's last session is deleted while the web UI server runs, by the web UI or another way (another driver, an orchestrator's `delete_session`), the run's VS Code server shall be stopped where it still runs and its data removed (SBX-37), which a resumed run has kept until then; the run's VS Code container shall be one the vs-code plugin registers as tied to the run's session (SBX-13), so that it is gone once the session has ended (SBX-14).
- **WEB-113** The checkout's tasks, debug configs, `.git/config` and the integrated terminal shall all run in the VS Code container, never on the host machine.
- **WEB-115** VS Code shall have Copilot's chat switched off (`chat.disableAIFeatures`).
- **WEB-116** VS Code's container shall answer no request on its port that does not carry the server's secret (SEC-114), whoever sends it, with 403, and hand none of it to VS Code.
- **WEB-143** The web UI shall serve VS Code under its own `/plugins/vs-code/<RUN_ID>/`, so there is no second port to open or to forward over an SSH tunnel.
- **WEB-252** If a request under `/plugins/vs-code/` that the web UI server lets through names no run (`/plugins/vs-code/<RUN_ID>/`), or a run that has no running session (none of the web UI server's sessions is the run's, or all of the run's have ended), or a project the vs-code plugin is not enabled for, or the run's VS Code server exits before it listens, then the web UI server shall answer it with 502 and the reason (a WebSocket: it refuses the WebSocket handshake).
- **WEB-253** While a session of the run runs and the vs-code plugin's part of the run's project's view has not come, the web UI server shall hold a request for the run's VS Code that it lets through for up to 20 s, then answer it with 503 and `Retry-After: 5` (a WebSocket: it refuses the WebSocket handshake).
- **WEB-251** If the run's VS Code server answers the web UI's first request with an error, then the web UI shall close the tab it opened for it and show the error.
- **WEB-254** When a session's page goes away with its session (stopped and deleted, or gone), the web UI shall close the VS Code tab it opened from that page.

## Plugins

### vs-code

- **VSC-01** The vs-code plugin shall be available for any agent.
- **VSC-02** The vs-code plugin shall have the sandbox mirror the run's `/workspace` (MIR-01), so that the run's VS Code container can show the agent's checkout.
