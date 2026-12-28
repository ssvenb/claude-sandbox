# Requirements of `src/services/agent`

What `src/services/agent` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Services

### A run's plan and what the user has entered

- **USR-23** When a sign-in of an agent (AGS-11) succeeds, the login that its container left (AGS-16) shall be the login that the agent service keeps for that agent (AGS-08); where the container left none, the sign-in shall have failed and the login kept before be as it was.

### The agent service

The agent service is one daemon per user: what a plugin has for the agent and the agent for a
plugin, per run, the runs' home copies, and the agents' logins, which their sign-ins on the dashboard give.

- **AGS-01** The agent service shall keep, for each open run, what a plugin says for the agent and what the agent says for the plugins (`agent_auth_provide` and `agent_auth_provided`, the agent's home as handed for `agent_home_spec`), and answer it only to a plugin or the agent of that run.
- **AGS-02** When the agent's home hook asks for the run's home copy (`run.agent_home()`), the agent service shall make the copy, a volume of the runtime port (RTM-11), where there is none, and answer it, for the agent to mount in the run's container (`pass_volume`).
- **AGS-04** When the agent's code puts a file into the run's home copy (`run.agent_home_put(path, data)`), removes one (`run.agent_home_remove(path)`) or prunes the copy to the names it keeps (`run.agent_home_prune(keep)`), the agent service shall do so in the run's home copy.
- **AGS-05** When the driver tells the agent service that a run is deleted for good (SVC-36), the agent service shall remove the run's home copy, whatever the agent's `forget_run` hooks do (AGT-79), but for what another user of a container wrote there, which it shall leave to the sandbox service (SBX-47).
- **AGS-06** The agent service shall keep a run's home copy across the run's resumes and the service's restarts until the run is deleted for good.
- **AGS-08** The agent service shall keep, through the storage port, one login for each agent that has a sign-in: the login file that the agent's last successful sign-in left (USR-23) or that its credential provider (a job of the credential proxy, CPX-03) has refreshed since, replaced in one step; it shall answer it to the agent's own code in a job alone, and to no driver, no plugin and no container that runs the agent.
- **AGS-13** When an agent's credential provider finds that the login or a token in it is to be refreshed, it shall ask the agent service for that login's lock, a stream that the agent service answers once no other provider has it, with the login as it then is, refresh only what is still to be refreshed, and hold the stream until the refreshed login is kept (AGS-08); the lock shall go when the stream ends, however it ended, so that of two runs' providers that find the same login lapsed one refreshes it and the other takes the refreshed one.
- **AGS-09** Every agent under `agents/` shall keep its files on the host (its home copies, its login) through the agent service, and write no file on the host itself (SVC-50).
- **AGS-11** When the driver asks whether an agent is signed in, for its sign-in (the link it prints, then the code its page ends on, AGT-78), for its suggestions or for the models of a project group's agent, the agent service shall have the stack's executor run the command the agent's manifest declares for it (`suggest` and `models` itself, `signedIn` and `signIn` in a container, AGS-16), as `agent:<name>`, and answer the driver with what it gave or why it failed; a second sign-in of the agent shall end the one under way.
- **AGS-12** When the driver tells the agent service that a run is deleted for good (SVC-36), the agent service shall have the stack's executor run every agent's forget-run hooks for the run (AGT-79), each agent's as `agent:<name>`, and answer the driver with what failed (AGT-81).
- **AGS-16** When the stack's executor is to run an agent's `signIn` or `signedIn` (AGS-11), its job shall have the sandbox service run that command in a container made from that agent's session image (SBX-57), and start it nowhere else: for `signedIn` it shall hand over the login that the agent service keeps and take exit status 0 as signed in; of a `signIn` that ended with exit status 0 it shall take the login file it left, at the place that the manifest's `login` names, and have it kept as USR-23 says.
- **AGS-17** If the agent service keeps no login of an agent, then it shall answer that the agent is signed out and have no container started, so that the dashboard offers the sign-in also on a machine that has no image of the agent yet; where it keeps one of an agent whose manifest declares no `signedIn`, it shall answer that the agent is signed in.
