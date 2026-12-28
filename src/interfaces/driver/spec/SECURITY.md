# Security requirements of `src/interfaces/driver`

What `src/interfaces/driver` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Services › Jobs

- **SVC-43** If a job answers or writes to its standard error more than 64 MiB (a source's job worker, POLL-10: during one call, counted anew from its next call; the worker of a driver's settings, USR-19: during one request, counted anew from the next; any other job: over its whole life), then its executor shall kill it and every process it started (as SVC-42), and the service shall answer the call it ran for with the kind `too_large`.
- **SEC-129** The stack's executor shall listen on no address, take jobs from the services alone, of each service the kinds that JOB-09 leaves it, and do for a driver only what the sandbox and the credentials service ask of it for one (USR-02, USR-19, AUTH-44), which these shall do for the driver alone (SVC-27) and never for a run's plugin, agent or container.
