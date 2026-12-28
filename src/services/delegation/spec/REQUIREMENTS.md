# Requirements of `src/services/delegation`

What `src/services/delegation` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Plugins

### orchestrator

#### Delegation service

The **delegation service** is the service of layer 3 that takes the orchestrator runs' requests, which their
containers send it over their network (NET-02), checks their shape and answers them. The **orchestrator driver** (`drivers/orchestrator`), a
driver like the web UI, does the work: it takes the requests from the delegation service, starts and
steers the sessions, asks for the forge operations and delivers the events, all through the driver
interface, so that no service calls another (SVC-01). Where a requirement says what the delegation
service does or answers for a tool of ORC-55, it does so through the orchestrator driver (ORC-295).

- **ORC-58** The delegation service shall run as one long-running service per user, in its container (STK-01).
- **ORC-161** If the delegation service's address (SVC-71) is in use, by another delegation service say, then the delegation service shall stop with an error message and exit status 1, leaving what listens there running.
- **ORC-59** The delegation service shall keep which runs' requests it takes, and with what, in its state (SVC-10), whatever environment the runs are started in.
- **ORC-60** A run shall never start the delegation service.
- **ORC-61** When an orchestrator run starts and none of ORC-157, ORC-160 and ORC-87 has stopped it, the orchestrator plugin shall ask the delegation service to take the run's requests (`delegation_serve`), so that the agent's container reaches the service (NET-02).
- **ORC-62** When an orchestrator run is over, the orchestrator plugin shall ask the delegation service to take the run's requests no longer, and the service shall answer each later request of the run's container that ORC-159 does not refuse with the kind `refused`, naming the run, and hand it to no orchestrator driver.
- **ORC-77** If an orchestrator run's host stage is gone, then the delegation service shall by itself take the run's requests no longer within 10 s.
- **ORC-63** If the delegation service does not answer when an orchestrator run starts, then the orchestrator plugin shall stop the run with the error message of SVC-08, before the run's container starts.
- **ORC-160** If the orchestrator's `maxSessions` is not a whole number from 1 on, or its `roles` is not a list, then the orchestrator plugin shall stop the run with an error message before the run's container starts.
- **ORC-64** When the delegation service starts again and neither ORC-161 nor SEC-59 has stopped it, it shall take the requests of each run it took them of before whose host stage still runs, with no change in that run's container, and of no other run.
- **ORC-65** The delegation service shall check every request on the host and refuse it unless: the project is one of the group's; the role is not the orchestrator's own, does not orchestrate the group (ORC-222), and is one of `roles` unless `roles` is not set or empty; a session asked about (`delete_session`'s `id` and `wait_sessions`' `ids` included) is one this orchestrator started (its `parent`), and a kept run `resume_session` names by its run id (ORC-268) one whose record names this orchestrator's run as its parent (SET-83); and a `start_session` or `resume_session` would not make more than `maxSessions` (default 3) of its sessions run at once.
- **ORC-66** The delegation service shall trust nothing a run's request carries: names and text shall be treated as data.
- **ORC-159** If a request of an orchestrator run's container names no tool of ORC-55, gives an argument its tool does not take, lacks one it needs, or has a `task` or `text` that is empty or longer than 100,000 characters, `ids` that is not a list of 1 to 100 session ids, or a `project` or `role` that is not a name of 1 to 100 letters, digits, `_`, `.` and `-` not starting with `.` or `-`, then the delegation service shall refuse it.
- **ORC-184** If the project `create_branch` or `merge_pull_request` names has no repo, no plugin enabled for its group provides the forge operation (PLG-59), or more than one does (PLG-60), then the delegation service shall refuse the request, saying which.
- **ORC-185** If `merge_pull_request`'s `number` is not a whole number from 1 to 2,147,483,647, then the delegation service shall refuse the request.
- **ORC-216** The delegation service's ops shall be ops of the service interface: taking a run's requests and taking them no longer (`delegation_serve`, ORC-61, ORC-62) callable by a plugin of that run and by the driver, and the tools of ORC-55 callable by the run's container alone, as `container@<run>` (SVC-26), each refused as ORC-159 says: a request naming no tool of ORC-55 with the kind `unknown_op` (SVC-20), every other refusal of ORC-159 with the kind `bad_request`.
- **ORC-295** When a request of an orchestrator run's container names a tool of ORC-55 and neither ORC-159 nor ORC-62 refuses it, the delegation service shall hand it to the orchestrator driver connected to it, and answer it with what the orchestrator driver answers: its result, or its error's kind and message.
- **ORC-296** If no orchestrator driver is connected to the delegation service within 10 s after an orchestrator run asks it to take its requests (ORC-61), then the orchestrator plugin shall stop the run with an error message naming `sudo journalctl -t claude-sandbox-orchestrator` and `./install.sh`, before the run's container starts.
- **ORC-297** If no orchestrator driver is connected to the delegation service within 10 s after a request it is to hand over (ORC-295), then the delegation service shall answer the request, whatever its tool's own requirements say, with the kind `failed` and an error message naming `sudo journalctl -t claude-sandbox-orchestrator`.
- **ORC-298** If the orchestrator driver's connection ends before it has answered a request handed to it, then the delegation service shall answer the request, whatever its tool's own requirements say, with the kind `failed` and an error message saying that it may have been carried out, and hand it to no orchestrator driver again.
- **ORC-269** The sandbox shall take a role's triggers from its `triggers` in `roles.json`, beside its `briefing`: a list of `{event, message}`, each `event` the name of an event (PLG-69) and `message` the text to send a session of the role when that event comes, both non-empty strings; a role without `triggers`, and a session with no role, has none.
