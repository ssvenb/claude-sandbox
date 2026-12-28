# Requirements of `src/services/credproxy`

What `src/services/credproxy` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Services

### The credential proxy

The credential proxy is one daemon for every project: its data plane is HTTP, carried in the service
interface's tunnels (SVC-87); its control (`serve`, `stop`) is on the service interface too.

- **CPX-01** When a run's plugin or agent asks the credential proxy to serve routes (`credential_proxy_serve(name, routes)`), the credential proxy shall serve them as a route set of the run's own, to the containers of the run that each route is for alone (CPX-07), until the run stops them (`stop`) or closes.
- **CPX-02** The credential proxy shall take a route set's `${VAR}`s and its proxy variables (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, and their lower-case names) from the environment of the run that serves it, handed with `serve`, never from its own.
- **CPX-03** Where a route names a provider (an agent's or a plugin's code that gives the route its credential: an agent's login, say), the credential proxy shall run it as a job (SVC-41), as the agent or plugin of the run that served the route, only to obtain the credential, and reuse that credential for the time the job's answer gives, but for no request that comes 2 s or more after the agent service keeps another login than the one the answer was made from (AGS-08), nor for one that comes after the authentication the route's options name has changed, so that a new login takes effect for every request that comes 2 s or more after the sign-in.
- **CPX-04** If a route's provider job fails or runs longer than 30 s, then the credential proxy shall answer each request that needs its credential with 502 without relaying it, and run the provider again for the next such request.
- **CPX-05** The credential proxy shall run no provider in its own process: each runs as a job (SVC-41).
- **CPX-06** If a route's provider job fails with a message for the user, then the credential proxy shall answer each request that needs its credential with 502 and that message in its JSON body's `error` field, in place of the generic `sandbox proxy could not obtain upstream credentials`.
- **CPX-07** When a container of a run opens a tunnel (SVC-87) to a route, naming the route set and the route, the credential proxy shall take what the tunnel carries as HTTP requests on that route; if the run serves no such route, or the route is not for that container (the route's `containers`: `sandbox` is `container@<run>`, `siblings` is `sibling@<run>`), then it shall refuse the tunnel with the kind `not_found`, naming the route.
- **CPX-08** In each container a route is for, the sandbox shall listen on the route's `port` on the container's loopback address alone and carry each connection there over a tunnel of its own (CPX-07), with the container's token (SBX-36).
- **CPX-09** If a route that a run's plugin or agent asks to serve (CPX-01) names, in its `auth.credential` or in its provider's options, an entry of the authentication file that the run's configuration does not name (USR-03), then the credential proxy shall refuse the request with the kind `refused`, naming the route and the entry, serve none of its routes and ask nothing of the stack's executor.
- **CPX-10** If the `upstream` of a route that a run's plugin or agent asks to serve, its `${VAR}`s expanded, or the `tokenUrl` of the authentication the route names is an address on the host's loopback (USR-15), then the credential proxy shall refuse the request with the kind `refused`, naming the route and the address and saying to have that service listen on an address of Docker's bridge too and to name it as `host.docker.internal` (NET-09), and serve none of its routes, so that the run stops before its agent container starts.
