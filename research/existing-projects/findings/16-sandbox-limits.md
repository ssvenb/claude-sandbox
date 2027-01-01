**Feasibility:** open

# KVM, a guest's network, and connections into a sandbox

Of 2027-01-01, for [the design of page 15](15-levels.md). **Facts** are from OpenShell's documentation and source at v0.1.15 and were read, not run. Names in brackets are rows of [sources.md](../sources.md).

## Verdict

| Question | Answer |
|---|---|
| a. `/dev/kvm` in a sandbox, for a user without root | **Yes by the source**, by a setting meant for graphics cards. Recommended, against decisions 1 and 4: QEMU in the agent's own sandbox. It must run without its own `-sandbox`. **ASM-104** |
| b. The guest's network | TCP to what the policy allows, and names of allowed hosts. **No UDP, no ping.** Open internet by our forward proxy, set in the guest. **ASM-107** |
| c. Connections into a sandbox | From a browser: **yes**, by the gateway's service URL. From another sandbox: **nothing offered**. **ASM-109** |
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
A sandbox allows listening at loopback only ([os-broker]), which is enough for `ssh` from the same sandbox.

**Whose sandbox?** Two places, as the agent must reach the VM by `ssh`:

| | **QEMU in the agent's sandbox** | A sandbox of its own for the VM |
|---|---|---|
| `ssh` from the agent | `localhost`, nothing to build | **OpenShell offers nothing** ([below](#into)) |
| KVM broker | not needed: the agent starts QEMU itself | needed |
| The VM's rights | the agent's policy | a policy of its own |
| What breaks out of QEMU | is where the agent is already | is alone |
| **`/dev/kvm`** | **open to every program of the agent** | open to QEMU alone |
| The device | from the sandbox's start, by the project's setting | when asked for |

**Recommendation: the agent's sandbox. Not decided, and against two of the [user's decisions](15-levels.md#the-decisions):** 1 gives the KVM broker a container of its own, and 4 gives everything that the agent controls a sandbox of its own. It fits 5 (QEMU in an OpenShell sandbox) and 7 (all access through OpenShell, which offers nothing between two sandboxes). The user has to choose ([question 2](15-levels.md#questions)). What it costs:

- **The host's KVM is reached by the agent's programs directly**, not only from inside a guest. A fault in the kernel's KVM weighs more. #606 avoids that.
- **Nobody enforces how QEMU is started.** Nested virtualization off (#606's SEC-157), a limit on VMs for the host and the end of an idle VM go. What stays is the sandbox's limit on memory and CPU.

**What else speaks against KVM in OpenShell:**

- **The way is not promised.** OpenShell's documentation calls the exemption of GPU devices from its approval labels temporary, and says that it "does not approve … non-GPU devices" ([os-admission]). The source cannot tell them apart today. A later release may; then only a changed driver helps, which the user's rule excludes.
- A restart of the gateway ends the VM ([15](15-levels.md#levels)).

**Another way, not recommended:** OpenShell's own MicroVM driver runs a whole sandbox in a VM ([os-runtimes]). That gives the agent no machine in which it is root, and a gateway has one driver. Checked again on 2027-01-01, and as a question of its own: [microvm](../../microvm/findings/03-openshell-vm.md#one-driver).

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
| The sandbox's own ports | The guest reaches them at `10.0.2.2` | [qemu-net] |

**Open internet** (as lab/050): one rule for QEMU, `tcp` with `tls: skip`, to our forward proxy at `host.openshell.internal`. The guest needs the proxy set in its first boot's settings: `/etc/environment`, `apt`, Docker's daemon and client, systemd's units. **The guest loses against #606**, where it has an open network: programs that ignore the proxy, or
look up names themselves first, fail. The VM runs the agent's own system, so unlike in the agent's sandbox it may redirect such programs itself, as root.

The clock: KVM gives the guest its clock, so no NTP is needed. **Inference**, medium.

<a id="into"></a>
## c. Connections into a sandbox

### From a browser: the service URL

**Facts** ([os-service], [os-auth]): `openshell service expose` gives a port on a sandbox's loopback a host name of its own, `<workspace>--<sandbox>--<service>.openshell.localhost`, for HTTP and WebSocket. Requests from other origins, other sandboxes' names included, are refused.

| From | Sign-in | Cost |
|---|---|---|
| **The host itself** | none, plain HTTP, loopback only | Any program on the host can open it, as the web UI without a sign-in today |
| **Another machine** | HTTPS with a wildcard name and certificate, and `enable_gateway_service_auth`: a client certificate in the browser, or **an access token typed in by hand, for 10 minutes at most** | No sign-in through our `oauth2-proxy`. A second port and name beside the web UI's, against WEB-143 |

**Recommendation:** use it as it is. Our buttons link to the URL; VS Code's secret and our relays for both go. **ASM-109.** For access from elsewhere the user has to choose ([question 5](15-levels.md#questions)). The exception would be our web server as a relay, by the gateway's `ForwardTcp` ([os-forward]): more code, but our own sign-in and address.

### From another sandbox: nothing is offered

The wish is #1049, open, on the roadmap and marked stale ([os-1049]). Child sandboxes let a parent run commands, not connect, and have the parent's policy ([os-child]). What that costs:

| Wanted | Without it |
|---|---|
| Agent to its VM | The VM runs in the agent's sandbox, above |
| Agent to its Docker | In that VM ([17](17-docker-broker.md)) |
| Agent to the demo | **Nothing lost:** it does not reach it today either (NET-03). It has the project's server in its own sandbox (DEV-51) |
| Agent to our brokers | They are no sandboxes, but trusted containers that a rule names |

A service URL as a host in the agent's policy would open the gateway's own port to the agent: no.

**A gap to know of.** OpenShell leaves unix sockets to the kernel; only INET sockets are checked ([os-broker], and a test there says so). **So two sandboxes that share a writable volume can pass everything to each other**, whatever their policies say. The demo and VS Code see the run's checkout by the mirror (MIR-01), so:

- the sandboxes of a session count as **one** for their rights: a demo or an editor must not be allowed more than the agent;
- no volume is shared between sessions. OpenShell's approval label holds for a whole volume, though it can mount a part ([os-docker-src15]), so the mirrors need volumes of their own.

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

**For the design:** a VPN host, a broker or a GCP VM's address may be allowed to a running session by its policy alone. **`/dev/kvm` and the memory for a VM must be there from the sandbox's start**, so they follow the project's settings, not a wish in between.

## Also found

**A UDP server on loopback in a sandbox cannot answer its clients** ([os-6529], open). It meets project tests of DNS, QUIC or syslog code, in any use of OpenShell, not only in this design. Such tests would have to run in the agent's VM.

## Assumptions

| ID | In short |
|---|---|
| **ASM-104** | KVM in the agent's sandbox |
| **ASM-107** | the guest's internet |
| **ASM-109** | VS Code and a demo by the service URL |
| **ASM-111** | a shared service told apart by path, and a rule added while the sandbox runs ([15](15-levels.md#callers)) |

**Confidence:** high on a's single facts, medium that they work together; high on b to d.
