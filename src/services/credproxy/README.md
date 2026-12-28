# The credential proxy

It lets a container use an API without having its key. An agent or a plugin declares a route: a port on the container's loopback, the upstream it leads to, the methods and paths that may
pass, and which authentication goes with it. The container speaks plain HTTP to that port, with a placeholder for a key. The proxy checks the request, adds the credential here, and
passes it on.

- **A route is one run's**: it is served from the run's start to its end, and another run with the same routes has its own.
- **What a route takes** is at the head of `host/proxy.py`. `python3 host/proxy.py --check routes.json` takes a file of routes as a start would, and says what is wrong with it.
- **A credential** is asked for with each request, so a new key counts at once. Where an agent's or a plugin's own code says what authenticates a request, that code runs as a job and not in this process.
- An authentication that cannot be had is answered `502`, with the reason in the answer, and nothing is passed on.

`container/` is its half in the container: `forward.py` listens at the routes' ports and tunnels each connection here; its own log is `~/.cache/credential-proxy.log` there.

**Its log:** `sudo journalctl -t claude-sandbox-credproxy`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
