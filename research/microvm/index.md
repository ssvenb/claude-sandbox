**Feasibility:** no assumptions

# MicroVMs for our sandboxes

Of 2027-01-01. [Plan](plan.md) · [1 Runtimes](findings/01-runtimes.md) · [2 What it changes in ours](findings/02-what-it-changes.md) · [3 OpenShell's MicroVM driver](findings/03-openshell-vm.md) · [Options and recommendation](options.md) · [Sources](sources.md)

Goes on from [alternatives](../alternatives/index.md) (Docker Sandboxes) and [existing-projects](../existing-projects/index.md) (OpenShell, option B). Nothing was run, nothing is decided.

## The answers

**Could we just use microVMs?** Yes, if the machine has `/dev/kvm`. One open-source runtime fits under our Docker: **Kata Containers with QEMU**, as another `--runtime`. Two things need work: names on our networks, and Docker inside.

**What would it make simpler?** **Little.** Installing gets easier, by about 90 lines; 100 to 150 come (estimate). Roles, rights, tokens, UI and networks do not know the runtime, so they neither change nor shrink. What you would get is a **stronger wall**, not a simpler sandbox.

**Would OpenShell's microVMs be better for us?** **No, not today.** Its agent is not root in the VM and has no Docker there, and the driver is experimental. A runtime of our own choice is the better of the two.

**Recommendation:** stay on Sysbox. If a microVM is wanted for the wall, try Docker Sandboxes first, as proposed before; Kata second. [Why, and in which order](options.md#recommendation).

## For you to answer

| Question | What it decides |
|---|---|
| Does the rented machine have `/dev/kvm`? (`ls /dev/kvm`) | Whether any of this can run there. The same as question 9 of [alternatives](../alternatives/index.md#questions-only-the-user-can-answer) |
| Is it a simpler sandbox you want, or a stronger wall? | For the first: nothing here. For the second: the order above |

## What we could not find out

- How long a Kata VM takes to start, how much memory it really uses, and how much slower files are: no figure in its documentation (ASM-126).
- Whether two Docker networks at once reach the guest (ASM-126).
- How large an adapter for Docker Sandboxes would be: it has not been tried.
