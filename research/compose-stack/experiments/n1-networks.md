**Feasibility:** no assumptions

# N1–N5: Docker networks as access control, tried in this sandbox

Run on 2026-12-20 in this research's sandbox: Docker Engine 29.10.2 (`docker version`), kernel
6.8.0, cgroup v2, a nested daemon (not a real host), with the iptables firewall backend. The
"host" below is a container with `--network host`, so it is in the Docker daemon's network
namespace, like any process on a real host. Its uid is 4242 with `--cap-drop ALL`: another,
unprivileged user. These runs are this research's own, not `lab/` experiments. The assumptions they
bear on (ASM-25..ASM-31) stay `untested` until a PoC engineer's verdict decides them.

The code is kept in fenced blocks only, as [../../SCHEMA.md](../../SCHEMA.md) asks (rule 32).

## The two programs

`srv.py`: one TCP listener on port 8000 per `ip:device` argument (`-` for no device). Each
connection is answered with the listener, the connection's local address and the peer's address.

```python
import socket, sys, threading
# one listener per (bind ip, device|-) given as args "ip:dev"; answers each connection with what it saw
def serve(ip, dev):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if dev != "-":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.bind((ip, 8000)); s.listen()
    while True:
        c, peer = s.accept()
        c.sendall(f"listener={ip}%{dev} local={c.getsockname()[0]} peer={peer[0]}\n".encode()); c.close()
for spec in sys.argv[1:]:
    ip, dev = spec.split(":")
    threading.Thread(target=serve, args=(ip, dev)).start()
print("ready", flush=True)
```

`cli.py`: connects to `argv[1]:8000` with a 3 s timeout and prints what it got, or the error.

```python
import socket, sys
s = socket.socket(); s.settimeout(3)
try:
    s.connect((sys.argv[1], 8000)); print("CONNECTED", s.recv(200).decode().strip())
except Exception as e:
    print("FAILED", type(e).__name__, e)
```

## Set-up

Four networks: `xa` and `xb` are plain user-defined bridges, `xi` is `--internal`, and `xiso` is
`--internal` with the isolated gateway mode. One "service" container `xs` runs as uid 1000 with
`--cap-drop ALL` and is connected to all four.

```sh
docker network create xa; docker network create xb
docker network create --internal xi
docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated xiso
docker run -d --name xs --user 1000 --cap-drop ALL --network xa -v /tmp/xp:/x:ro python:3.12-alpine sleep 600
for n in xb xi xiso; do docker network connect $n xs; done
```

Output (addresses of `xs`; each network's subnet and the gateway Docker gives the host's bridge):

```
xa: 172.18.0.2 gw=172.18.0.0/16 172.18.0.1
xb: 172.19.0.2 gw=172.19.0.0/16 172.19.0.1
xi: 172.21.0.2 gw=172.21.0.0/16 172.21.0.1
xiso: 172.22.0.1 gw=172.22.0.0/16 invalid IP
```

The isolated network has **no gateway address**, so the container takes `.1`. Inside `xs`:

```
default via 172.18.0.1 dev eth0
172.18.0.0/16 dev eth0 scope link  src 172.18.0.2
172.19.0.0/16 dev eth1 scope link  src 172.19.0.2
172.21.0.0/16 dev eth2 scope link  src 172.21.0.2
172.22.0.0/16 dev eth3 scope link  src 172.22.0.1
```

## N1: who reaches a container (plain listener, `python3 /x/srv.py 0.0.0.0:-`)

Each line is a fresh `docker run --rm` of `cli.py` with the network and flags named.

```
H(host netns, uid 4242, no caps) -> xa  : CONNECTED listener=0.0.0.0%- local=172.18.0.2 peer=172.18.0.1
H -> xi (internal)                    : CONNECTED listener=0.0.0.0%- local=172.21.0.2 peer=172.21.0.1
H -> xiso (internal, isolated)        : FAILED TimeoutError timed out
C@xa -> xa                            : CONNECTED listener=0.0.0.0%- local=172.18.0.2 peer=172.18.0.3
C@xa -> xb (other net)                : FAILED TimeoutError timed out
C@xi routes                           : 172.21.0.0/16 dev eth0 scope link  src 172.21.0.3 ;
C@xiso routes                         : 172.22.0.0/16 dev eth0 scope link  src 172.22.0.2 ;
C@xi -> xb (other net)                : FAILED OSError [Errno 101] Network unreachable
C@xiso -> xiso                        : CONNECTED listener=0.0.0.0%- local=172.22.0.1 peer=172.22.0.2
```

**What it shows:**

- An unprivileged process of **another uid on the host** reaches a container on a plain network and
  on a plain `--internal` network. It does not reach one on an `--internal` network with the
  isolated gateway mode.
- A container on one network does not reach a container's address on another network. A
  container on an internal network has no default route at all.

## N2: a caller with NET_ADMIN against a multi-homed service

The vpn plugin's `tun` feature and the `net_admin` feature give an agent container `NET_ADMIN`
(`src/broker/sandbox_api.py:37-38`). Here the caller is on `xa` (or `xiso`) only. It adds a route
to another network's subnet through its own interface and connects to the service's address on
that other network.

```
C@xa+NET_ADMIN route-> xb IP (spoof)  : CONNECTED listener=0.0.0.0%- local=172.19.0.2 peer=172.18.0.3
C@xiso+NET_ADMIN route-> xb IP        : CONNECTED listener=0.0.0.0%- local=172.19.0.2 peer=172.22.0.2
C@xiso+NET_ADMIN -> xi IP via eth0    : CONNECTED listener=0.0.0.0%- local=172.21.0.2 peer=172.22.0.2
```

The service is on both networks, so it accepts a packet for any of its addresses on any of its
interfaces (Linux's weak host model). **The connection's local address names the wrong network**
(`xb`, `xi`). The peer address is still the caller's own, on the network it really came from.

The same with one listener per interface, bound with `SO_BINDTODEVICE` by the unprivileged service
(uid 1000, `--cap-drop ALL`). The interface names are read first, because their order changes when
the container restarts:

```
lo=127.0.0.1/8 eth0=172.22.0.1/16 eth1=172.18.0.2/16 eth2=172.19.0.2/16 eth3=172.21.0.2/16
C@xa -> xa                   : CONNECTED listener=0.0.0.0%eth1 local=172.18.0.2 peer=172.18.0.3
C@xa+NET_ADMIN -> xb IP      : CONNECTED listener=0.0.0.0%eth1 local=172.19.0.2 peer=172.18.0.3
C@xiso+NET_ADMIN -> xi IP    : CONNECTED listener=0.0.0.0%eth0 local=172.21.0.2 peer=172.22.0.2
```

The connection arrives on the listener of the interface it really came through (`eth1` is `xa`,
`eth0` is `xiso`). **SO_BINDTODEVICE works without privileges on this kernel, and the ingress
device names the caller's network correctly. The local address does not.**

A caller that instead gives itself an address in the other network's subnet:

```
C@xa+NET_ADMIN src-spoof xb addr      : FAILED TimeoutError timed out
plain listener again; src-spoof       : FAILED TimeoutError timed out
```

The service's answer goes out through its `xb` interface, where the caller is not, so the
handshake never completes.

## N3: the default `bridge` network today

Two containers on Docker's default `bridge` network (where the broker puts every agent container,
`network` defaults to `bridge`, `src/broker/sandbox_api.py:181`):

```
default bridge peer -> default bridge peer:
  CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3
```

With the default `icc` (true, dockerd reference), any two agent containers on the host reach each
other: those of other runs, and those of other users.

## N4: inter-container communication off (`enable_icc=false`)

```
docker network create -o com.docker.network.bridge.enable_icc=false xnoicc
Error response from daemon: cannot restrict inter-container communication or run without the userland proxy: stat /proc/sys/net/bridge/bridge-nf-call-iptables: no such file or directory: set environment variable DOCKER_IGNORE_BR_NETFILTER_ERROR=1 to ignore
```

**Not run**: this sandbox's kernel has no `br_netfilter`, which Docker needs to filter traffic
inside one bridge. On a real host, `enable_icc=false` needs that module loaded (a host
prerequisite to check). This is ASM-29.

## N5: how many networks, and how fast

With the default address pools, network creation failed at the 26th new network. Seven networks
existed before: `bridge`, `host`, `none` and the four above.

```
failed at 26: Error response from daemon: all predefined address pools have been fully subnetted
```

Timings (20 networks, 10 connects and disconnects to `xs`, then 60 networks with explicit `/28`
subnets from `10.250.0.0/16`, which need no pool):

```
20 creates (pool): 0.08 s each
connect: 0.10 s each
disconnect: 0.07 s each
rm: 0.10 s each
60 explicit /28 creates: 0.07 s each
docker run --rm alpine true: 0.48 s
```

Everything was removed afterwards (`docker rm -f`, `docker network rm`).

## Limits

- A nested daemon in a sandbox, not a real host. Only the iptables backend; Docker 29's nftables
  backend was not tried.
- No ARP spoofing was tried. Within one network, a member with `NET_RAW` (a default capability,
  docs.docker.com/engine/containers/run/) can in principle answer for another member's address.
  The design therefore treats **one network as one principal** and never tells two members of one
  network apart.
- The scale run stopped at 60 networks and 10 connects to one container.
