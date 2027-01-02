# Requirements of `src/services/interface`

What every service shall do. What holds of more than that: [the root's requirements](../../../../spec/REQUIREMENTS.md). The gateway is no program of the sandbox's and built on none of this.

## Services

### Service daemons

- **SVC-01** Each service shall be one daemon in a container of its own, which serves every run and project, and call no other service.
- **SVC-02** Each service shall declare its name, its port and its command in its manifest, `src/services/<name>/service.json`, and be reached under that name.
- **SVC-37** When a service's daemon starts again, it shall go on with every run that was open on it, from what it kept, and no session shall end for it.
- **SVC-36** When a service is told that a run is deleted for good, it shall remove everything that it keeps of the run, and answer once that is done or with what could not be removed.

### The wire

- **SVC-90** A service shall take each operation as an HTTP request `POST /<operation>` with a JSON object as its body, and answer it with status 200 and a JSON value, so that the gateway can tell operations apart by their path.
- **SVC-18** If a service cannot do what it was asked, then it shall answer with a status of 400 or above and `{"kind", "message"}`, its kind one of `bad_request` (400), `refused` (403), `not_found` (404), `conflict` (409), `too_large` (413), `failed` (500) and `timeout` (504).
- **SVC-19** If a request names an operation that the service does not have, lacks an argument, has one that the operation does not take or one of another type, then the service shall answer `bad_request`, naming it, and do nothing.
- **SVC-22** If a request's body is larger than 1 MiB, then the service shall answer `too_large`, but for an operation that takes a file, whose limit is 64 MiB.
- **SVC-17** Where an operation is a stream, the service shall send its first state and then each change as one JSON line, until the client ends the connection or there is nothing more to come.
- **SVC-91** Where an operation is two-way (a terminal), the service shall take it as a WebSocket.

### Jobs

- **JOB-01** The job executor shall be one container of the stack, which connects to the services, takes the jobs that they have, and runs each as a process of its own.
- **JOB-15** The service shall hand a job its kind, its arguments and what it needs of settings and secrets on its standard input, and a job shall find nothing of another run's or project's there.
- **SVC-42** If a job runs longer than its time, 30 s where its kind says nothing else, or prints more than 64 MiB, then the job executor shall end it with every process that it started, and the service shall answer `timeout` or `too_large`.
- **SVC-46** If a job ends with another status than 0 or answers no JSON value, then the service shall answer `failed` with the first line of its standard error.
- **JOB-06** If no job executor is connected within 10 s, or its connection ends before a job has, then the service shall answer `failed`, saying which, and hand that job out no second time.
