**Feasibility:** open

# Options and recommendation

| | A. Adopt OpenShell under our UI | B. Keep ours, borrow the egress control | C. Keep ours, simplify | D. Change nothing |
|---|---|---|---|---|
| Boundary | Stronger around the agent; weaker in who holds Docker and the keys | **Stronger**: the agent's open way out is closed, tokens can leave its container | Same or a little weaker | Same |
| Covers what we have | No: root, Docker, VPN and restarts conflict | Yes | Yes | Yes |
| Trusted code per run | No place for it | As today | As today, in fewer containers | As today |
| Our code that goes | about 1,450 lines, part of 12,700 more | None at first; perhaps the credential proxy's data plane later | Little: one container in runs with gcp-vm | None |
| New to write | A gateway client, policies, token pusher, perhaps a driver | One container for each run, its rules from the project's settings, a certificate authority | VS Code at its own address | Nothing |
| New dependence | A large, young project at the core | A small, young program at one replaceable place | None | None |

## Recommendation: B, with one step of C

**Keep our architecture. Give the agent a guarded way out, and VS Code an address of its own.**

The user's guess is **half right**. The core of the threat model is solved elsewhere: keys outside, a proxy that adds them, rules by method and path. We
have that too, in about 1,250 lines. What is most of our code, the trusted code of a run, conversations, roles, orchestration and the UI, no
project we found covers together. So adopting one would remove little and break four things we rely on.

What those projects do better, all of them, is the agent's way out. **Today it is open**: an agent that has been talked into it can send the repository and
its GitHub token, good for up to an hour, anywhere.

```mermaid
flowchart LR
  agent["agent: placeholders only"] -- "its isolated network, the only one" --> eg["egress proxy of this run"]
  agent -- "routes, as today" --> cp["credential proxy"]
  cred["credentials service"] -- "current token, a file" --> eg
  eg -- "allowed hosts, methods, paths" --> net(("internet"))
```

**In steps, each useful alone:**

1. **Watch.** An egress proxy for each run on the agent's network, in place of its open one, that lets everything through and logs. It shows what each project needs.
2. **Enforce by project.** A list of hosts in the project's settings; "open" stays possible.
3. **Take the GitHub token out** of the agent's container: the proxy puts it in, from the file our service renews already.
4. **Beside it:** VS Code at an address of its own ([why](findings/05-simpler-target.md)).

**Which proxy.** Try `iron-proxy` first: it has what steps 1 to 3 need, and it is one replaceable program. If it fails the PoC, extend our credential proxy.

## Trade-offs, said plainly

- **An allowlist does not stop leaks, it narrows them.** Whoever may push to GitHub or ask a model can carry data out that way. Agents that browse the web need
  an open list, and gain only the log and step 3.
- **The proxy reads the agent's HTTPS.** Programs that bring their own certificates or pin them will fail until they are excepted.
- **It carries web traffic only.** A VPN of a project, and `ssh vm` of gcp-vm, need a way of their own. Such runs keep today's network at first.
- **One more container for each run**, and one more program whose security notices must be followed.

## When to look again at OpenShell

When an agent's process survives a gateway restart on Docker, **and** it takes a federated Google credential (#5897), **and** either our projects no longer
need root, Docker or VPN in the sandbox or it allows them. Then option A would still need our glue, but no longer break anything known.

**Confidence:** high that A does not pay now; medium that B works with every tool our projects use (ASM-49 decides).

## Assumptions for a PoC

In this order; the first three decide B.

| ID | In short | On |
|---|---|---|
| ASM-48 | on its isolated network, even as root, the agent gets out through the proxy alone | this page |
| ASM-49 | git, gh, npm, pip and Claude Code work through it | this page |
| ASM-50 | git and gh work with a placeholder, across a renewal of the token | this page |
| ASM-51, ASM-52 | VS Code's address: the gap, and its repair | [05](findings/05-simpler-target.md#assumptions) |
| ASM-53 | only if the trusted containers are to be merged | [05](findings/05-simpler-target.md#assumptions) |
| ASM-45, ASM-46, ASM-47 | only if option A is still wanted | [04](findings/04-adopting.md#assumptions) |
