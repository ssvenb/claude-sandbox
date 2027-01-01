**Feasibility:** open

# KVM, a guest's network, and connections into a sandbox

Of 2027-01-01, for [the design of page 15](15-levels.md). **Facts** are from OpenShell's documentation and source at v0.1.15 and were read, not run. Names in brackets are rows of [sources.md](../sources.md).

## Verdict

| Question | Answer |
|---|---|
| a. `/dev/kvm` in a sandbox, for a user without root | **Yes by the source**, by a detour meant for graphics cards. QEMU must run without its own `-sandbox`. **ASM-104** |
| b. The guest's network | TCP to what the policy allows, and names of allowed hosts. **No UDP, no ping.** Open internet by our forward proxy, set in the guest. **ASM-107** |
| c. Connections into a sandbox | From outside: **yes**, by the gateway. From another sandbox: **nothing offered**; unix sockets in a shared volume should do. **ASM-105, ASM-109** |
| d. Changing a policy while it runs | Network rules and credentials yes; files, devices, volumes, image, user no |

<a id="kvm"></a>
## a. KVM in a sandbox

**Facts:**

| Point | Found |
|---|---|
| A device of the host by its path | **Refused**: only names of the Container Device Interface (CDI) are taken ([os-gpu]) |
| A CDI name that is no graphics card's | **Taken.** "Explicit selectors are not restricted to NVIDIA names" ([os-sandboxes]); the check is the form `vendor/class=name` and the count ([os-gpu]). It needs a GPU request beside it, and `allow_driver_config = true`, which our volumes need anyway |
| The device's group | CDI can add a group to the container's process ([cdi-spec]). OpenShell checks the groups at the start and **allows additional ones where a GPU was requested** ([os-groups]). Its tests of CDI devices, one with a group among them, pass on the Docker driver, by a user's report ([osd-210]) |
| Docker | CDI is on by default since 28.2.0 by its release notes, **since 28.3.0 by its reference**: a contradiction that does not matter here. Groups from CDI were repaired in **29.5.0** ([docker-cdi]). lab/050 to 055 had 29.10.2 |
| seccomp | Allows by default and blocks a list. `ioctl` is free but for two requests on sockets' owners ([os-seccomp]). Blocked and of interest to QEMU: `memfd_create`, `io_uring_*`, namespaces, changing the user, **and installing a further seccomp filter** |
| Landlock | Only rights of version 3, which know no `ioctl` on devices, so it does not limit KVM's. The policy must name `/dev/kvm` under `read_write` ([os-landlock]) |
| User | never root, no capability, `no-new-privileges` ([os-docker]). KVM needs none of them, only the device's group |

So a file on the host, written by `install-host.sh` as root, would name the device once:

```yaml
# /etc/cdi/claude-sandbox.yaml
cdiVersion: "0.7.0"
kind: claude-sandbox.local/kvm
devices:
  - name: kvm
    containerEdits:
      deviceNodes: [{path: /dev/kvm}]
      additionalGids: [992]   # the group of the host's /dev/kvm
```

**Against pull request #606** (`host/vm.py`): QEMU is started with `-sandbox on`. It installs a seccomp filter of its own and ends if it cannot ([qemu-seccomp]). **Inference**, high: it ends here, so the option has to go. OpenShell's filter takes its place. It is another list, and it lets QEMU start programs, which `spawn=deny` forbids today.
Also `vm.py` listens at the container's address on a network; a sandbox allows listening at loopback only ([os-broker]).

**What speaks against it:**

- **The way is not promised.** OpenShell's documentation calls the exemption of GPU devices from its approval labels temporary, and says that it "does not approve … non-GPU devices" ([os-admission]). The source cannot tell them apart today. A later release may. Way back: one line in the driver, which we build from source as long as none is published.
- Any sandbox whose creator may pass driver settings can ask for the device. Only our adapter creates sandboxes, so the rule is ours.
- **The kernel's KVM is then reachable by QEMU as a normal user of the host's user namespace**, as the user accepted for #606. OpenShell's filter neither adds to nor takes from that.
- A restart of the gateway ends the VM ([15](15-levels.md#levels)).

**Another way, not recommended:** OpenShell's own MicroVM driver runs a whole sandbox in a VM ([os-runtimes]). That protects the host from the agent, but gives the agent no machine in which it is root, and a gateway has one driver.

<a id="guest"></a>
## b. The guest's network

QEMU's user-mode network opens ordinary sockets as the QEMU process. So OpenShell sees **one program**, `/usr/bin/qemu-system-x86_64`; a rule names it by its real path and cannot tell the guest's programs apart.

| Traffic | What happens | Source |
|---|---|---|
| **TCP to a name that the policy allows** | Works by the source: the guest asks QEMU's name server, QEMU asks the sandbox's (`127.0.0.53`, in its `resolv.conf`), which answers with a placeholder address, and the guest connects to that | [os-docker-src15], [slirp], [os-broker] |
| TCP elsewhere | Refused | [os-rules] |
| Names that the policy does not allow | Not resolved | [os-dns] |
| **UDP but for names**, so QUIC, NTP, a VPN in the guest | **Refused** | [os-broker] |
| Ping | Refused: no ICMP socket | [os-broker] |
| QEMU waiting | `connect` blocks until OpenShell has **decided**, not until the far end answers ([os-open]). QEMU connects in its main loop, so a slow decision stops the guest for that moment. **Inference**, medium: short | |
| A host that does not answer | The guest sees a connection that opens and then breaks, as OpenShell says yes before it connects ([os-open]) | |
| The sandbox's own ports | The guest reaches them at `10.0.2.2`, as today (SEC-152 of #606) | [qemu-net] |

**Open internet** (as lab/050): one rule for QEMU, `tcp` with `tls: skip`, to our forward proxy at `host.openshell.internal`. The guest needs the proxy set in its first boot's settings: `/etc/environment`, `apt`, Docker's daemon and client, systemd's units. **The guest loses against #606**, where it has an open network: programs that ignore the proxy, or
look up names themselves first, fail. The VM runs the agent's own system, so unlike in the agent's sandbox it may redirect such programs itself, as root.

The clock: KVM gives the guest its clock, so no NTP is needed. **Inference**, medium.

<a id="into"></a>
## c. Connections into a sandbox

**From outside, offered by OpenShell:**

| Way | For | Limits |
|---|---|---|
| **Service URL**, `openshell service expose` | HTTP and WebSocket from a browser, a host name for each service (`<workspace>--<sandbox>--<service>.openshell.localhost`) | Plain HTTP only from the host's loopback; else HTTPS at the gateway with a wildcard certificate. Without `enable_gateway_service_auth` **nobody is asked to sign in**. Requests from other origins are refused ([os-service]) |
| **`ForwardTcp`** of the gateway's API | any TCP to a loopback port in the sandbox | The caller needs the right to write sandboxes, which also allows `exec`: trusted code only ([os-forward]) |

**Recommendation for demo and VS Code:** our web server relays as today, at a name of each run's own (ASM-52), and the sandbox service opens the connection by `ForwardTcp`. Sign-in and addresses stay ours, one way serves HTTP, WebSocket and the KVM broker's word to `vm.py`, and the gateway's port stays closed to browsers. To build: a relay of bytes in
the gateway adapter. The price is our data through one more program; the speed is part of **ASM-109**.

**From another sandbox: nothing is offered.** The wish is #1049, open, on the roadmap and marked stale ([os-1049]). Child sandboxes let a parent run commands, not connect ([os-child]).

What is needed between sandboxes is little. The agent reaches the VM's `ssh` and its Docker. **The demo it does not reach today either** (NET-03); it has the project's server in its own sandbox (DEV-51).

| Way | How | Verdict |
|---|---|---|
| **1. Unix sockets in a volume of the session** (the "link") | The VM's sandbox listens at `/link/ssh.sock` and passes on to QEMU's port; the agent's `ssh` uses it by `ProxyCommand` | **Recommended.** **Fact:** OpenShell leaves unix sockets to the kernel; only INET sockets are its broker's ([os-broker], and a test there says so). Two containers with one volume on one host share the socket. No port, no rule, no secret |
| 2. A relay of ours | a port on the host that the agent's policy allows, then `ForwardTcp` | The way back. Needs a secret, as others reach the host's ports |
| 3. The service URL from the sandbox | a rule for the gateway's port | No: it opens the gateway's own port to the agent |

**What way 1 costs:** OpenShell neither sees nor logs it. And it is a **gap as much as a way**: any two sandboxes that share a writable volume can pass everything to each other, whatever their policies say. So:

- what shares a volume counts as **one** sandbox for its rights: a demo or an editor must not be allowed more than the agent, and the other way round;
- no volume is shared between sessions, nor writable with a trusted container that opens sockets or follows links in it.

That is so already with the checkout that the demo and VS Code see: an agent can put a script there that the demo runs. (It is the run's mirror, a directory in the stack's volume (MIR-01). OpenShell can mount such a part of a volume ([os-docker-src15]), but its approval label is the whole volume's, so the mirrors should get a volume of their own.) **It may change:** Landlock can limit unix sockets from version 9 on ([landlock]), and OpenShell asks for version 3 today. A path in `read_write` should then still be allowed (**inference**, low).

QEMU can listen at a unix socket itself (`hostfwd=unix:…`), but not in Debian 13's 10.0 (first seen in 10.2, [qemu-net]); until then a small relay does it.

<a id="change"></a>
## d. Changing a policy while the sandbox runs

**Facts** ([os-manage], [os-security]):

| Part | While it runs |
|---|---|
| Network rules, a new `tcp` host included | **Yes**, without a restart. Connections whose rule changed are closed, others stay. What `policy update` cannot say (`tls: skip`) needs the whole policy by `policy set` |
| Providers, and so credentials | **Yes**, attached and detached |
| A faulty new policy | By default **all traffic stops** until a good one comes (`fail_closed`) |
| Files, Landlock, user | No: a new sandbox. An added path is saved but has no effect |
| Image, volumes, devices, variables | No: they are the container's ([os-docker]) |

**For the design:** a VPN or a broker may be allowed to a running session by its policy alone. The link volume must be there **from the start**, also where no VM or Docker is asked for yet. The VM's device is no problem: `kvm up` makes a new sandbox.

## Also found

**A UDP server on loopback in a sandbox cannot answer its clients** ([os-6529], open). It meets project tests of DNS, QUIC or syslog code, in any use of OpenShell, not only in this design. Such tests would have to run in the agent's Docker or in a VM.

## Assumptions

| ID | In short |
|---|---|
| **ASM-104** | KVM in a sandbox |
| **ASM-105** | the link, with `ssh` into a VM's place |
| **ASM-107** | the guest's internet |
| **ASM-109** | a browser to VS Code and a demo |

**Confidence:** high on a's single facts, medium that they work together; high on b to d; medium on the link.
