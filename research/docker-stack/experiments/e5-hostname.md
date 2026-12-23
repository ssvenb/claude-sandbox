**Feasibility:** no assumptions

# E5: the hostname under host networking

It bears on ASM-11 ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this session's sandbox (see [E1](e1-peercred.md) for the setup).

Why it matters: the gcp-vm plugin's broker labels the VMs it may sweep with
`sha256(gethostname():uid)` (`plugins/gcp-vm/host/broker.py`, `host_id`; VM-83). A host side whose
hostname changes would stop sweeping the VMs that the earlier one made.

```sh
hostname
docker run --rm --network host python:3.12-slim hostname
docker run --rm python:3.12-slim hostname
```

```text
d49a16c2ad71
d49a16c2ad71
69766eaed3c9
```

A container on host networking reports the host's hostname. Docker's reference says that such a
container still has a UTS namespace of its own ("By default, all containers, including those with
`--network=host`, have their own UTS namespace": https://docs.docker.com/reference/cli/docker/container/run/,
accessed 2026-12-20), but fills it with the host's name. A bridged container gets its container id
as its hostname, which changes with every re-creation. So a bridged host side needs `hostname:` set
explicitly, or the label changes.
