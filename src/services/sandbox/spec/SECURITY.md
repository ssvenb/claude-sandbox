# Security requirements of `src/services/sandbox`

What `src/services/sandbox` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Security model

- **DM-04** If the run's project name is empty, `.` or `..`, or holds a `/` or a NUL (a name that would make its data directory `~/.local/share/claude-sandbox/data` itself, a path outside it or a directory inside another project's), then the sandbox service shall refuse a plugin's `pass_data_dir` call (SBX-09), making and mounting nothing, and the run shall stop with an error message before its container starts.

## Services › Callers

- **SEC-116** The sandbox service shall hand the driver's token to a run's own container (SBX-32) alone of all the containers it starts, and to a run's executor, its plugins' processes, its agent's container and the containers beside it only the tokens of that run which SVC-45, JOB-02, SBX-36 and SBX-38 name.
- **SEC-117** The sandbox service shall hand the files of a run's plan (USR-03) to the run's executor's container and, of them, to a plugin's process those it names (SBX-38), and to no other container, the run's own container and the agent's among those that get none.

## Services › The runs' networks

- **SEC-107** While a container of SEC-110 is on more than one network, it shall forward no packet from one to another, and drop a packet whose source address is not one of the network it came in on.

## Services › The sandbox service

- **SEC-91** The sandbox shall hand a container of a run its plan (USR-02), its tokens and its environment only in a secret of the runtime port or in its environment (SEC-92), never on a command line.
- **SEC-114** When a plugin's page server starts for a run (SBX-23), the sandbox service shall make it a secret of 32 random bytes, and the server shall answer each request that does not carry it in the header `X-Claude-Sandbox-Page` with 403, doing nothing else with it; the web UI server shall add the header to each request it relays there, take one a browser sent out, and never send the secret to the page.
- **SEC-115** If a connection to a plugin's process that serves the agent (SBX-39) does not bring the secret of SBX-39 with its first request, then the process shall end it without carrying anything out, whoever reaches its port.
- **SEC-132** The sandbox service shall hand the container of an agent's sign-in (SBX-57) nothing of the user's but that agent's login file, and this for the sign-in check alone; it shall write that file, and the login that a sign-in left, to no log and no file of its own, and give the container no token, key or secret of the sandbox's, no mount, no capability and no way to gain one, and no network but an outbound one of its own, on which there is no service and no other container of the sandbox's.
