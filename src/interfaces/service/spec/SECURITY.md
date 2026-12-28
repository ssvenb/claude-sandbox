# Security requirements of `src/interfaces/service`

What `src/interfaces/service` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Services › Callers

- **SEC-98** If what answers at a service's address does not complete the handshake of SEC-97 within 10 s of the connection's opening, however little or much it sends meanwhile (it does not know the key, offers a certificate, another version or another key exchange, answers with what is no handshake, or answers a byte at a time), then the client half shall end the connection having sent nothing of a request, take the service as one that does not answer, try again as SVC-08 says, and then fail with an error message naming the service and its address and saying that what answers there is not the user's service; nothing such an answer holds shall end a run, a session, an executor or a hold.
- **SEC-100** If the file that holds a container's own token (SEC-124: a driver's, the stack's executor's) is missing, is a link, is not the user's own or is open to its group or others, then the client half shall fail that caller's call with an error message naming the file and `./install.sh`, connecting to no service.
