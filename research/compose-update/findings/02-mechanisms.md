**Feasibility:** open

# Mechanisms that could replace the unit and `stack.py up`

## In short

- **Mount the files from disk.** That alone lets the unit go.
- **The compose file can come from a registry**, and best through a small local file that includes it.
- **A required variable is the guard** against a release that is too new for the host part.
- **A preparing container** is fit for making what is missing, and unfit for refusing.

<a id="oci"></a>
## A compose file from a registry

**Fact.** `docker compose -f oci://…` exists. Loading came with v2.22/v2.23 (2023), `publish` became a regular command in v2.34.0 (2025-03), and it is on unless
`COMPOSE_EXPERIMENTAL_OCI_REMOTE=false` ([oci-src], [compose-rel]).

| Limit | Source |
|---|---|
| **Bind mounts.** The documentation says a file with them cannot be published. That is **out of date**: v2.38.0 (2025-06) removed the limit; `publish` asks, and `-y` answers | [oci-doc] against [compose-rel], [E1](../experiments/compose.md#e1) |
| Run directly, it asks about variables and the remote source, and stops without a terminal; `-y` answers | [E1](../experiments/compose.md#e1) |
| No local file by `include`, no service with `build` alone | [oci-doc] |
| Every command on a tag asks the registry, `ps` too. By digest the cache does | [oci-src], [E1](../experiments/compose.md#e1), [E1b](../experiments/compose.md#e1b) |
| Short-form ports with variables cannot be published (5.8.1) | [E1b](../experiments/compose.md#e1b) |
| **Compose applies it as written**: "treats every Compose file as trusted input" | [trust] |
| The cache is not checked again: a changed file in it was run as root | [E1b](../experiments/compose.md#e1b) |
| Young: fixes for overrides (v2.40.3), digests and the cache (v5.7.1, 2026-11), so 5.7.1 is the least to ask for (inference) | [compose-rel] |

**The cache matters** because it lies in the caller's home. `sudo` gives root's own unless `HOME` is in `env_keep`, which its manual discourages ([sudoers]).

**The better form** ([E1](../experiments/compose.md#e1), [E1b](../experiments/compose.md#e1b)): root's own `/etc/claude-sandbox/compose.yml`, which hardly ever changes:

```yaml
name: claude-sandbox
include:
  - path: ["oci://ghcr.io/ssvenb/claude-sandbox-stack:main", ./host.yml]
```

Beside it `.env` (uid, gid, address blocks, profiles, digests of the secrets) and `host.yml` (what only this host has: the sign-in's port, say). The command is then

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

It asks nothing. To go back to a release, or to hold one, root writes its digest in place of `:main`.
The artifact names each image by digest, so it is what `images.json` is today: one consistent set. Whether our CI can publish it so that root fetches it without a login is ASM-57.

<a id="guard"></a><a id="the-guard"></a>
## The guard

The one command must say when it is not enough. **A variable that the release requires** does it: the host part writes `HOST_PART_2=1` into `.env`, the release says
`${HOST_PART_2:?run install-host.sh of the new archive}`. The update stops with that sentence and nothing is touched ([E8](../experiments/compose.md#e8)). A container cannot do this:
when a preparing container fails, the others are already replaced and **the stack is down** ([E7](../experiments/compose.md#e7)).

Level 1 has no such place, since no new file arrives. There the images' tag has to carry it: CI moves `:v11` only while the template's version is 11.

## A preparing container

Two forms, both tried:

| | `depends_on: {condition: service_completed_successfully}` | `pre_start` (Compose 5.3.0 or later, [svc-doc]) |
|---|---|---|
| Runs | at each `up` | when its service is made anew |
| At a boot | no | no |
| Fit for | what all need: keys, directories | what one needs |

The first is simpler and does not need the newest Compose. It would be root's, without a network, with `CHOWN` and `DAC_OVERRIDE` alone, and make only what is missing
([E2](../experiments/volumes-and-boot.md#e2)). It is an exception to SEC-110, and it would hold the service key while it runs. **Without it**, a new secret or
directory needs the host part again; with the guard that is said clearly. So it is optional.

## Rejected

| Mechanism | Why not |
|---|---|
| Compose's `secrets:` and `configs:` from files | the same bind mount, and a change is noticed no better ([E3](../experiments/compose.md#e3)) |
| Inline `configs:` | not with a read-only root ([E3b](../experiments/compose.md#e3b)) |
| Staging kept, filled by a preparing container | runs at no boot, and mounting needs `SYS_ADMIN` |
| Keep the unit, `stack.py` writes `.env` and the options' file to disk | the least work, and gives one command. But the unit is what the user wants gone |

## Assumptions

| ID | In short |
|---|---|
| ASM-54 | our real stack runs from such a file, without `stack.py up` |
| ASM-57 | our CI publishes it, and root fetches it without a login |
| ASM-60 | a run that ends while a service is down leaves no container that `up` cannot start |

**Confidence:** high for what Compose does (tried), medium for our containers on it (ASM-54).
