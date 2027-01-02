# Requirements of `src/interfaces/service`

What the service client shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Services

### The client half

- **SVC-48** The service client shall offer each operation of a service as a function that takes its arguments and returns its answer or raises an error with its kind and message, and be the one way the drivers' and the job executor's code reaches a service.
- **SVC-08** If a service does not answer within 10 s, then the service client shall try again until then and fail with an error message naming the service and `sudo journalctl -t claude-sandbox-<name>`.
- **SVC-80** If a connection ends after a request was sent and before its answer came, then the service client shall fail, saying that the operation may have been carried out, and not send it again.
- **SVC-76** When a stream that is to last ends, the service client shall open it again, trying once every second, and go on from the state that it then gets.
