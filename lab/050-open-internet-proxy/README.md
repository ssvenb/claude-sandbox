---
tests: [ASM-79]
verdict: confirmed
---

# 050: open internet by a proxy of ours, GitHub and a model host by OpenShell

## Assumption

> On OpenShell v0.1.15 or later with the stock Docker driver, one sandbox has a policy that allows only GitHub's and a model's host, by request rules and with a provider's credential each, and a forward proxy of ours as one `tcp` host; its start script sets the proxy variables, with these two hosts in `NO_PROXY`. Then (1) `curl` gets an answer over HTTPS from 20 public hosts that the policy does not name; (2) `gh api user` and a `git clone` of a private repository succeed though the sandbox holds only a placeholder, and a GitHub path outside the rules is refused by OpenShell; (3) the model's host answers as to a request that carries a key, though the sandbox holds only a placeholder; (4) without the proxy a host that the policy does not name is refused, and through it a private address is. Refuted if one of these four does not hold.

Source: [ASM-79](../../research/assumptions.md), page [research/existing-projects/findings/12-poc-openshell.md](../../research/existing-projects/findings/12-poc-openshell.md).

## Hypothesis

One sandbox can have both ways out: a start script that sets the proxy variables keeps them (OpenShell strips them only as it starts a process), the one `tcp` rule covers every program, and GitHub and the model host still go through OpenShell's request rules with its credential. It fails if the proxy variables are lost, a program cannot be covered by one rule, a rule or credential does not apply, or a private address is reached through the proxy.

## Criteria

- **Confirmed:** all four parts of the assumption hold in one sandbox with one policy.
- **Refuted:** one of the four does not hold after the workarounds named in the assumption. A part that the available credentials cannot exercise is reported as untested and named.
- **Inconclusive:** neither could be shown here.

## Timebox

120 minutes.

Used: about 45, without the time for the machine (below).

## Setup and versions

- OpenShell v0.1.15: the published gateway, supervisor and sandbox images and CLI. **The Docker driver is built from source**, unchanged, at tag
  `v0.1.15` of ai-openshell/desktop (`c56a2d2e`): [no binary of it is published since v0.1.13](https://github.com/ai-openshell/openshell/issues/6705).
- Gateway in a container with Docker's socket, `supervisor_network_mode = "bridge"`, mutual TLS ([stand.sh](stand.sh)).
- [The machine](#the-machine): Debian 13, kernel 6.12, Docker 29.10.2.
- Forward proxy of ours, 50 lines ([fwdproxy.py](fwdproxy.py)), published on the Docker host's bridge address, port 3128. It resolves a name, refuses it if any address is not public, and connects to the address it checked.
- The model's host is a stand-in ([model.py](model.py)) over TLS that answers 200 to the right key alone. GitHub is the real one, with this engineer's own token for one repository.

### The machine

**OpenShell cannot run inside a Sysbox container**, which this engineer's sandbox is. `openshell-sandbox` needs a seccomp filter with a user-notification
listener. The kernel allows one for each chain of processes, and Sysbox has it already: `EBUSY`, also for a privileged, unconfined container inside
([results/sysbox-no-listener.log](results/sysbox-no-listener.log), [seccomp-probe.py](seccomp-probe.py)). So 050 to 055 ran in a
virtual machine ([openshell-vm](../openshell-vm/README.md)): a real kernel, a real Docker, the real OpenShell and, for 051, a real Sysbox. A first round of this experiment ran in software emulation, with the same results; what is in `results/` ran with KVM.

## How to run

`GH_TOKEN=… REPO=owner/name ./run.sh` on a host with Docker 28 or later, Linux 6.2 or later with Landlock, not in a Sysbox container. The first run
builds the driver (3 minutes on 8 cores).

## Results

Raw: [results/run.log](results/run.log).

| Part | Observed |
|---|---|
| **1. Open internet** | 20 of 20 public hosts answered `curl` over HTTPS (two of them with a 403 of their own). `python3` and `git ls-remote` from gitlab.com pass by the same rule: `path: "/**"` covers all programs |
| **2. GitHub** | The sandbox holds `openshell:resolve:env:v…_GH_TOKEN`. `gh api installation/repositories`, which needs a token, answers. A `git clone` succeeds. `git-upload-pack` by basic auth: 200 with the placeholder, 401 with a wrong token. `/repos/cli/cli` and a `POST` to issues: `policy_denied` by OpenShell |
| **3. Model's host** | 200 and "right key" with the placeholder; 401 without; another path `policy_denied` |
| **4. Refused** | Without the proxy: `example.com` and `1.1.1.1` refused by OpenShell. Through it: a container's address, the gateway, loopback, `169.254.169.254` and a public name for `127.0.0.1` get our proxy's 403, by `CONNECT` and by `GET` |
| GitHub through our proxy instead | 401 *Bad credentials*: only the placeholder goes there |

**What it took beyond the assumption's words:**

- **`tls: skip` on the proxy's endpoint.** With `protocol: tcp` alone OpenShell still recognises HTTP and refuses the `CONNECT` line ("request-target is not a valid origin-form path"): nothing gets through. Both fields are the stock policy's. The change was made on the running sandbox.
- **Commands started by `sandbox exec` have no proxy variables** (0 found), only what the start script starts. So each exec must set them again; here it sources a file.
- **With an additional CA the gateway's state directory must have the same path on the host as in its container**: the driver mounts a file of it.

## Verdict

**Confirmed**, with two parts that this token could not show literally:

- `gh api user` got GitHub's 403 *Resource not accessible by integration*. That answer is to an app's valid token; it has no user.
- **The cloned repository is public**: the token reaches no private one. That the credential is added to git's requests is shown by 200 against 401 instead.

## Limits

- The proxy refuses private addresses. **The host's own public address, if it has one, is not private**: a service of the host that listens there is reachable through the proxy. The proxy must refuse that address too.
- Programs that ignore proxy variables reach listed hosts alone. Not tried: UDP, long-lived WebSockets.
- OpenShell's log shows only the connection to the proxy; which host was meant is in our proxy's log.
- The proxy has no login: every container on the host's bridge can use it. It leads to public addresses only.

## Implications

Condition 1 of option A holds. The workaround is small and needs no change to OpenShell. The runs' launcher must give the proxy variables to every command that it starts by exec.
