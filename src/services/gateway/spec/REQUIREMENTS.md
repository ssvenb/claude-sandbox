# Requirements of `src/services/gateway`

What the gateway shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md); who may reach what is in
[its security requirements](../../../../spec/SECURITY.md#who-may-reach-what). The gateway is an existing product, [Envoy](https://www.envoyproxy.io), and these requirements ask of it only what
its parts that are rated for untrusted clients do from their configuration.

No experiment confirms yet that it does GATE-02, GATE-03, GATE-06 and GATE-09 so, nor [who may reach what](../../../../spec/SECURITY.md#who-may-reach-what).

## The product

- **GATE-01** The gateway's container shall run Envoy's official image, named by its digest, with no code of the sandbox's in it.
- **GATE-02** The gateway shall take its configuration from files alone, which the sessions service (who may reach what) and the tokens service (secrets) write, each file replaced in one step, and go by a changed one within 2 s.
- **GATE-03** When its configuration changes, the gateway shall keep every connection open that the change does not concern.
- **GATE-04** The gateway shall use no part of Envoy that Envoy's documentation does not rate as stable and as robust to untrusted clients; if its configuration names another, then `tests/unit/test_gateway.py` shall fail, naming it.
- **GATE-05** The gateway shall offer its administration interface to nobody.

## Targets

- **GATE-06** Each target that the policy gives a caller shall be reached from that caller's container by a name on its cable: a service by its own name, a sidecar by the name it declares, for a driver `<run ID>-<name>`, a secret route as `http://<route>.gateway`, and a host behind a program route by its real name and port, with no program of the sandbox's in the caller's container.
- **GATE-07** The gateway shall hand a service a request only where the policy names its operation for the caller, and answer any other with 403.
- **GATE-13** When the policy gives a caller a sidecar that is ready, the gateway shall pass the connection on to it.
- **GATE-08** When a run's container asks for a connection that the policy does not give it, the gateway shall log one line naming the run, the container and the target.

## Secret routes

- **GATE-09** When a request comes in on a secret route and none of UPX-16, UPX-19 and UPX-34 applies, the gateway shall send it to the route's upstream alone, over TLS with its certificate checked, with the route's headers, the secret among them, in the place of those of the same name that the request has.
- **UPX-16** If a request that UPX-19 lets through has a method that is not one of the route's `allowMethods` or a path that is under none of its `allowPaths`, each where the route has it, then the gateway shall answer it with 403 and not send it on.
- **UPX-19** The gateway shall resolve `.`, `..` and doubled slashes in a path before it compares it with `allowPaths`, and answer a path with an escaped slash with 400.
- **UPX-34** While a route has no secret that is valid, the gateway shall answer each request that UPX-16 and UPX-19 let through with 503.
- **UPX-21** The gateway shall hand back a redirect of an upstream as it is and not follow it.
- **CPX-11** The gateway shall pass on a streamed answer as it comes, and end no request before 600 s without a byte.

## Program routes

- **GATE-10** When a connection comes in for a host and port behind a program route, the gateway shall pass it on unread to the sidecar that the route names, which connects to that host and port.
- **GATE-11** If a run's program routes name two hosts with one port of which one does not speak TLS, then the sessions service shall refuse the run, naming both, since the gateway could not tell them apart.
- **GATE-12** While a program route's sidecar is not ready, the gateway shall refuse its connections, and send none of them another way.

## Settings

A project, a project group and a role can have secret routes of their own, without a plugin.

- **UPX-03** Where the settings have `routes`, each with a `name`, an `upstream`, and, optional, `authentication`, `header`, `allowMethods`, `allowPaths`, `stream` and `variables`, the run shall have these secret routes.
- **UPX-43** A route's secret shall go to the upstream as `Authorization: Bearer <secret>`, or, where the route names a `header`, as it is in that header.
- **UPX-05** The agent's container shall have each variable of a route's `variables`, `{url}` in its value replaced by the route's address.
- **CPX-10** If a route's upstream or `--proxy` is an address of the host's loopback, then the sandbox shall refuse it, saying to let that program listen on an address of Docker's bridge and to name it `host.docker.internal`, which shall lead to the host in the gateway's and the job executor's container.
