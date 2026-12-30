**Feasibility:** no assumptions

# Plan

Written 2026-12-30, before the research. Code and spec at `3fe72bbc`.

## Question

How can an update of an installed claude-sandbox be done with **one** `docker compose` command, run by root with sudo, and which of our own systemd units can go with that?

## The decision it serves

How much that one command updates. The user has decided that it runs with sudo and that they stay out of the `docker` group. Open is the level:

1. images only,
2. images and the compose file,
3. everything, the Docker broker as a container of the same file.

Also asked: would an image for each service help? And, added while the work ran: which choice keeps a later move to NVIDIA OpenShell possible
([pull request #573](https://github.com/ssvenb/claude-sandbox/pull/573))?

## Constraints

- SEC-17: the user is not in the `docker` group. SEC-108, SEC-109, SEC-111, SEC-122 to SEC-124: root's file, the mounts, the broker's socket, the secrets.
- A run's containers outlive an update (SVC-38, rule 17).
- Migration code is a script of its own (`CLAUDE.md`). Nothing in `spec/` is changed here.

## Criteria

| | Weight |
|---|---|
| One command updates what the level promises, and says so when it cannot | high |
| Nothing becomes root on the host that is not today | high |
| Comes up after a boot and after a restart of Docker, without a login | high |
| Only what changed is made anew; runs go on | high |
| Our own code and units that go | medium |
| Effort and migration | medium |
| Carries over to OpenShell | weighed apart |

## Method

1. List all that `stack.py` does around Compose, from the code.
2. Read Compose's and Docker's documentation and source for what could take its place.
3. Try each candidate on Docker Engine 29.10.2 with Compose 5.8.1, a restart of Docker in a nested daemon among them.
4. Compare the levels, list the requirement IDs, write assumptions for what a real host must show.

## After the PoC (2026-12-30)

The user's aim, stated since: **the change makes the project simpler, and no systemd unit of ours remains except the Docker broker's.** "Our own code and units that go" therefore weighs high, the second half of it as a condition. The question whether to publish the file is weighed anew by that,
from the PoC's balance; [options.md](options.md) has the result.

## After the second PoC (2026-12-30)

The user has decided on a fixed tag for each release. Written before this part of the research:

- **Questions:** how CI numbers releases without a person; where the version lives on the host and what an update's commands are; what of lab/050 and 051 carries over; the balance.
- **Criteria, by weight:** the least logic, counted as what goes and what comes; no unit, timer or drop-in; images that do not fit the file cannot arrive, or are refused clearly; the fewest steps, and nothing to know beforehand; a tag that cannot be overwritten; what the registry's writer gets.
- **Method:** the code of `.github/` and of the two halves of `stack.py`; CI's logs for how often something is released; GitHub's, Docker's and Compose's documentation and source; small experiments with a registry of its own ([fixed-tags.md](experiments/fixed-tags.md)).

## After the user's versions (2026-12-30)

The user has given a scheme, `<major>.<minor>.<bugfix>`, and what sets each part. Written before this part of the research:

- **Questions:** which tags, and which the file names; what "fetched automatically" can mean; what has to count as an interface, from the code; how CI decides; the risk of a rule by paths and the least guard; the digest against a bugfix without a new file; what a major is.
- **Criteria:** as above, and: a bugfix is one command; the rule cannot be forgotten.
- **Method:** the code on both sides of the host's boundary; the rule run over the pushes to `main`; Compose with a tag that moves within a minor ([F8 to F12](experiments/fixed-tags.md#f8)).

## After the third PoC (2026-12-30)

- **Task:** fold in the verdicts of lab/065 to 072 and the user's decisions after them. No new research question.
- **Method:** each experiment's README and log against the pages; correct the migration's order and the balance; keep apart what is decided, what was run and what stays open.
