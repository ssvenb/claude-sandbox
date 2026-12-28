# Requirements of `src/interfaces/service`

What `src/interfaces/service` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Services

### The client half

- **SVC-47** The service interface's client half, the service client of layer 4, shall be the one way the sandbox's code above layer 3 reaches a service: the driver interface (for every driver), the job executors, a run's hooks, a job, a process a plugin or an agent starts, a page command or server of a plugin (SVC-67) and the container side; it shall use Python's standard library alone.
- **SVC-48** The service client shall offer each service's ops through typed wrappers: a function per op, taking the op's args as its parameters and returning its result, or raising an error that carries the error's kind and message.
- **SVC-49** If the service's `hello` does not list an op a client calls, or lists it with other args, then the client half shall fail with an error message naming the service and the op, sending nothing.
- **SVC-80** If a service's connection ends after a client has sent it a request and before its answer has come, then the client half shall fail with the kind `failed` and an error message naming the service and the op and saying that the op may have been carried out, and not send the request again itself.
- **SVC-81** If a service has not answered a request within 600 s, or within the shorter time the op's typed wrapper gives, then the client half shall end the connection and fail with the kind `timeout`, naming the service and the op; a stream (SVC-17) and a tunnel (SVC-87) shall have no such limit after the first answer.
