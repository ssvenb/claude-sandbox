**Feasibility:** no assumptions

# E3: loopback ports under host networking

It bears on ASM-09 and ASM-10 ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this research session's sandbox: Docker Engine 29.10.2 (cgroup v2, runc),
kernel 6.8.0. The sandbox itself is a container in a user namespace (uid 0 maps to 100000, 65536 ids),
with its own dockerd, so "the host" below is that sandbox. Image: `python:3.12-slim`.

The scripts are kept here as code blocks, not as files: the repository's architecture test refuses any
host shell script outside the installation and the launchers (rule 32, INST-100). To run one again,
save each block under its name in one directory and run the `.sh` from there.

## Output

```text
agent's port published on 127.0.0.1:32768
(a) web UI container, network_mode host:
    http://127.0.0.1:32768/ -> 200
(b) web UI container, default bridge:
    http://127.0.0.1:32768/ -> URLError <urlopen error [Errno 111] Connection refused>
(c) web UI container, bridge + host-gateway, to the host's gateway address:
    http://host.docker.internal:32768/ -> URLError <urlopen error [Errno 111] Connection refused>
(d) web UI container with host networking listening on 127.0.0.1:18787, probed from the host:
    http://127.0.0.1:18787/ -> 200
(e) the same, from a bridged container (another user's container could not either):
    http://host.docker.internal:18787/ -> URLError <urlopen error [Errno 111] Connection refused>
```

## Scripts

### `e3_loopback.sh`

```sh
#!/bin/sh
# E3: loopback ports under host networking (problem 5). An "agent" container publishes its port on
# the host's 127.0.0.1 (as the broker's sandbox.create does by default, sandbox_api.PORT host_ip);
# a "web UI" container reaches it, or not, by its network mode; and a web UI container with host
# networking that listens on 127.0.0.1 is reached from the host's loopback.
img=python:3.12-slim
docker rm -f e3-agent e3-web >/dev/null 2>&1
docker run -d --name e3-agent -p 127.0.0.1::8000 $img python3 -m http.server 8000 >/dev/null
sleep 2
port=$(docker port e3-agent 8000/tcp | head -1 | sed 's/.*://')
echo "agent's port published on 127.0.0.1:$port"
probe='import sys,urllib.request as u
try: print("   ", sys.argv[1], "->", u.urlopen(sys.argv[1], timeout=3).status)
except Exception as e: print("   ", sys.argv[1], "->", type(e).__name__, e)'
echo "(a) web UI container, network_mode host:"
docker run --rm --network host $img python3 -c "$probe" http://127.0.0.1:$port/
echo "(b) web UI container, default bridge:"
docker run --rm $img python3 -c "$probe" http://127.0.0.1:$port/
echo "(c) web UI container, bridge + host-gateway, to the host's gateway address:"
docker run --rm --add-host host.docker.internal:host-gateway $img python3 -c "$probe" http://host.docker.internal:$port/
echo "(d) web UI container with host networking listening on 127.0.0.1:18787, probed from the host:"
docker run -d --name e3-web --network host $img python3 -m http.server 18787 --bind 127.0.0.1 >/dev/null
sleep 2; python3 -c "$probe" http://127.0.0.1:18787/
echo "(e) the same, from a bridged container (another user's container could not either):"
docker run --rm --add-host host.docker.internal:host-gateway $img python3 -c "$probe" http://host.docker.internal:18787/
docker rm -f e3-agent e3-web >/dev/null 2>&1
```
