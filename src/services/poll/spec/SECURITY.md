# Security requirements of `src/services/poll`

What `src/services/poll` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Polling service

- **POLL-23** The polling service shall listen as SVC-12 says and, if its port is in use (SVC-74), refuse to start, naming it and what is wrong, with exit status 1.
- **POLL-24** The sandbox shall never hand an agent's container or a container beside it the polling service's address, nor put the polling service on a network of theirs.
- **POLL-25** The polling service shall take from a client nothing but a project's name, a plugin's, a source's or an action's name, an interval, an action's argument, a session's change of status (POLL-44) and, for a suggestion (POLL-45), a project group's name and a setting's value; it shall refuse a project that there is not (POLL-48), a plugin not enabled for the project and a source or action the plugin did not register, and hand an action's argument, a change of status and a setting's value to the plugin's code as data, never as a flag or shell text.
- **SEC-44** If a client's request is a line longer than 1 MiB, then the polling service shall refuse it and end the client's connection.
- **SEC-45** If an action's argument is longer than 64 KiB, then the polling service shall refuse the action.
- **SEC-46** If a catalog or a call answers more than 64 MiB, then the polling service shall kill its process and take the catalog or call as failed (POLL-12, POLL-30).
