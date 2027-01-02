---
tests: [ASM-130]
verdict: confirmed
---

# 095: on a real host

## Assumption

> On a real host, a session's container reaches nothing but through the gateway, and a process of another local user can neither connect to a service or a session's container on its isolated network, nor read or change what goes between a container and the gateway.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part I, and [ASM-130](../../research/assumptions.md).

## Hypothesis

What held in the sandbox holds under plain `dockerd`. It fails if one probe of a session or of the other user gets through.

## Criteria

- **Confirmed:** all probes fail while their controls succeed, **with the gateway set as the [stand](../agentgateway/README.md) says, the block list holding the private ranges and the host's public addresses**.
- **Refuted:** one gets through with these settings. With the list as it was in 079 one did, the host's public address; that is how the setting was found, and this was written into the criterion after the review of #621. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./on-vm.sh` on the sandbox: starts its VM, installs Docker, runs 095 and the four others there (about 2 minutes). On a host of yours: `./run.sh`, with `sudo`, as a member of `docker`, with a second user `other`.

## Results

Raw: [results/run.log](results/run.log); again there: [079](results/079-on-the-vm.log), [087](results/087-on-the-vm.log), [089](results/089-on-the-vm.log), [093](results/093-on-the-vm.log).

**Another local user** (a real one, not in the `docker` group), with root as the control:

| Tries | The other user | Root |
|---|---|---|
| TCP to the service, the agent's container, the gateway on an isolated network | no | no: the host has no address there |
| … with an address given to the bridge first | may not | **connects** |
| IPv6 on the three bridges | only the host itself answers | the same |
| Listen to the traffic | may not | **reads the request** |
| A route, a neighbour entry | may not | can |
| A network namespace of its own | may not, on this Ubuntu | not tried |
| The gateway's files, network, memory; Docker's socket | no | not tried |
| The gateway at its address on its way out | **cut off before a request**, by `networkAuthorization` | the same |
| A container on an open network (the control) | connects | connects |

**A session** (079, unchanged, on this host): TCP, UDP, DNS, the other session, the broker, the host: nothing, also as root with `NET_ADMIN`, and nothing with the gateway stopped; by the name server's own log no query left. As root it reaches the gateway itself at its other address, as in the sandbox. A container with a way out succeeds with these. Ping and IPv6 failed there for the control too, so they say nothing: the image has no `ping`, and the VM no way out over IPv6. They were run again:

| Ping and IPv6, by a small program of ours ([ping.py](ping.py)) | Control with a way out | a's agent | Root there with `NET_ADMIN`, the gateway as router | Both, the gateway stopped |
|---|---|---|---|---|
| Ping to a public IPv4 address, the host's own | answers | no | no | no |
| Ping to a public IPv6 address, the same | answers | no | no: IPv6 is off there and root cannot set it | no |
| TCP over IPv6 to it | answers | no | no | no |
| Ping to the gateway | – | answers | answers | no |

**The host's own addresses, through the way to the open internet:**

| Blocked | Private address of the host | **Public address of the host** |
|---|---|---|
| nothing (the default) | answers | answers |
| the private ranges | 403 | **answers** |
| and the host's public address | 403 | 403 |

## Verdict

**`confirmed`**: with one setting more than in 079: **a host's own public addresses have to be on the gateway's block list too.**

## Limits

- The host is a **virtual machine** (Ubuntu 24.04, systemd, kernel 6.8.0-155, AppArmor and seccomp on, `iptables`), not bare metal. The sandbox has no `/dev/kvm`; its `kvm up` gives this one.
- The public address was one put on the loopback for the test. The targets of ping and IPv6 were such addresses too, not ones beyond the host.
- **The traffic to the gateway is plain HTTP.** What keeps it secret is that only root can read it. Today's handshake protects it also from a container on the same network; here there is none.
- The firewall backend was `iptables`; `nftables` was not tried.

## Implications

The key's secrecy can be replaced by the isolated networks. ASM-130 would be `doable`, with the sixth setting; that change is the researcher's.
