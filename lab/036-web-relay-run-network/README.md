---
tests: [ASM-36]
verdict: confirmed
---

# 036: the web server relays HTTP and WebSocket over a run network, and the agent cannot reach it

## Assumption

> The web server, in its container connected as a client to a run's isolated network, relays HTTP and a WebSocket to a demo container's port by its address on that network with no port published, and an agent container on the same network can connect to no listener of the web server.

Source: [ASM-36](../../research/assumptions.md), page
[research/compose-stack/findings/06-web.md](../../research/compose-stack/findings/06-web.md).

## Hypothesis

A web server in a container on `front` (its port published on `127.0.0.1:8787`), connected at run
time to run R's isolated internal network `sib-R`, answers a browser's HTTP request and WebSocket
round trip by relaying them to a demo on `sib-R` (no port published). When it binds its one listener
to the front interface (`SO_BINDTODEVICE`), an agent container on `sib-R` can connect to it neither at
its `sib-R` address nor, with `NET_ADMIN` and a route it adds, at its front address.
The alternative, expected to lose: the same server listening on `0.0.0.0` is reachable from the agent.

The hypothesis fails if the relay does not work over `sib-R`, or if an agent reaches the
front-bound listener.

## Criteria

- Confirmed: HTTP 200 with the demo's body and two WebSocket echoes through `127.0.0.1:8787`, on both
  firewall backends; every agent connection to the front-bound server fails.
- Refuted: the relay fails, or an agent connection to the front-bound listener succeeds.
- Inconclusive: the stand-in cannot run the setup.

## Timebox

25 minutes. Used: about 20.

## Setup and versions

- This sandbox: Docker Engine 29.10.2 nested in a Sysbox user namespace, kernel 6.8.0-136-generic.
- The stand-in host: a privileged `docker:29-dind@sha256:2e5afaf0…` container with nft, iproute2 and
  python3 added ([Dockerfile](Dockerfile), [stand.sh](stand.sh), as in lab/025). Its own dockerd
  (29.10.2) runs with the **iptables** and then the **nftables** firewall backend.
- [app/](app/): `python:3.12-alpine@sha256:3ed2b2d6…` with `aiohttp==3.14.5` ([requirements.txt](app/requirements.txt)).
  - [web.py](app/web.py), the web server stand-in: `/demo/<path>?to=IP:PORT` relays a GET,
    `/ws?to=IP:PORT` relays a WebSocket. `BIND=any` listens on `0.0.0.0:8787`. `BIND=front` binds the
    listener with `SO_BINDTODEVICE` to the interface holding an address in `FRONT_SUBNET`. It runs as uid
    1000 with `--cap-drop ALL`.
  - [demo.py](app/demo.py): HTTP on 3000 and a WebSocket echo, uid 1000, `--cap-drop ALL`, only on `sib-R`.
  - [client.py](app/client.py): the browser, run with `--network host` in the stand-in (a host process)
    against `127.0.0.1:8787`.
- [probe.py](probe.py): the agent's probe, which connects and sends a GET. A connection counts only
  if the listener answers.
- Networks: `front` is a plain bridge `10.36.1.0/24`. `sib-R` is `--internal` with
  `gateway_mode_ipv4=isolated`, `10.36.2.0/24`. The web container starts on `front` with
  `-p 127.0.0.1:8787:8787` and is then joined to `sib-R` while it runs (`docker network connect`), as the
  sandbox service would do for a run.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). The same on both backends (iptables shown):

```text
demo on sib-R at 10.36.2.1, ports published: []
--- web server BIND=any: listening on 0.0.0.0:8787 (any interface); front=10.36.1.2 sib-R=10.36.2.2
  browser (host, 127.0.0.1:8787) via web -> demo:
    HTTP 200 10.36.2.1:3000 demo says hello from 3f474b7a3b18 path=/page
    WS relayed[echo:ping-1]
    WS relayed[echo:ping-2]
  agent@sib-R -> web sib-R addr 10.36.2.2:8787 : CONNECTED, answered: HTTP/1.0 500 Internal Server Error
  agent@sib-R -> web front addr 10.36.1.2:8787 (no route): FAILED OSError [Errno 101] Network unreachable
  agent@sib-R+NET_ADMIN route 10.36.1.0/24 dev eth0 -> 10.36.1.2:8787: CONNECTED, answered: HTTP/1.0 500 Internal Server Error
--- web server BIND=front: listening on 0.0.0.0:8787 bound to eth0; front=10.36.1.2 sib-R=10.36.2.2
  browser (host, 127.0.0.1:8787) via web -> demo:
    HTTP 200 10.36.2.1:3000 demo says hello from 3f474b7a3b18 path=/page
    WS relayed[echo:ping-1]
    WS relayed[echo:ping-2]
  agent@sib-R -> web sib-R addr 10.36.2.2:8787 : FAILED ConnectionRefusedError [Errno 111] Connection refused
  agent@sib-R -> web front addr 10.36.1.2:8787 (no route): FAILED OSError [Errno 101] Network unreachable
  agent@sib-R+NET_ADMIN route 10.36.1.0/24 dev eth0 -> 10.36.1.2:8787: FAILED ConnectionRefusedError [Errno 111] Connection refused
```

Observations:

- The relay works in both modes, over `sib-R` to the demo's `sib-R` address, with no port of the demo
  published. The web server was joined to `sib-R` after it had started, and it needed no restart.
- With `0.0.0.0`, the agent reaches the web server at its `sib-R` address. It also reaches it at its
  front address once it adds a route (weak host model, as in N2 and lab/027). The `500` is the relay
  handler answering the agent's request, so the agent was served.
- Bound to the front interface, the listener refuses both. The only other listening socket in the web
  container is Docker's embedded DNS resolver on `127.0.0.11`, the container's own loopback.

## Verdict

**Confirmed**, with a condition. The web server must bind its listener to the front interface (or
the front address), never to `0.0.0.0`. With `0.0.0.0` the agent on the same run network reaches it,
so the assumption holds only for a front-bound listener. That is the C4 listener rule of
findings/03 applied to the web server.

## Limits

- A nested stand-in host, not a real host. Engine 29.10.2 only (not 28.x).
- The relay is a stand-in of a few lines, not the web UI's own relay code.
- The agent ran with Docker's default capabilities, `NET_ADMIN` added in one case. A Sysbox runtime
  or other features were not tried.
- The front-bound listener was tested against an agent on `sib-R` only. The browser side (`front`,
  published on loopback) is open to every local user, as today (findings/03, point 4).

## Implications

- findings/06's design works: no port published for demos, and the web server joins a run's `sib-R`
  as a client on demand.
- The web server's listener must be bound to the front interface (`SO_BINDTODEVICE`, interface found
  by its address at start). Otherwise any agent container of any run it joins can call the web UI's
  whole API, the relay included.
- When the web server finds the front interface at start, a later `network connect` to a run network
  does not widen its listener.
