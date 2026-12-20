**Feasibility:** doable

# 4. Who starts the stack

Code at commit 075e1c18.

## The claim checked

The claim: "The user is deliberately not in the docker group (install-host.sh, the broker's
docstring), so they cannot run `docker compose up` themselves."

**Confirmed.** SEC-17 ("shall not be in the `docker` group (which is root on the host)"), INST-13,
INST-14 (`--remove-from-docker-group`). The broker's docstring reads: "The `docker` group is root
on the host (`docker run --privileged -v /:/host …`)".

The second claim, "the broker also only runs images tagged claude-agent or claude-sandbox-*", is
also **confirmed** (`src/broker/sandbox_api.py` `_image`; E2 e: `python:3.12-slim` refused). The
broker **cannot** start a services container today, whatever its tag:

- `sandbox.create`'s `network` is `bridge` or `none` only (`sandbox_api.py`, `OPS["sandbox.create"]`),
  and host networking is required ([problem 5](05-networking.md)).
- It has no `pid`, `restart` or `userns` field.
- What it creates is labelled with the caller's uid, and the caller may `stop`, `remove` and
  `exec` it. That is fine for the user's own stack, but nothing restarts it at boot.

## Options

| | How | Cost | Security | Changes |
|---|---|---|---|---|
| **S1. Root's system unit** (recommended first) | `install-host.sh --user NAME` writes `claude-sandbox-host@NAME.service` (root-owned, `/etc/systemd/system`) that runs **`docker run` with fixed flags**: `--user uid:gid --network host --init --cap-drop ALL --security-opt no-new-privileges --userns host --restart unless-stopped` and the same-path mounts. The image `claude-sandbox-host:NAME` can be built by the user through the existing `image.build` op (its tag fits `claude-sandbox-*`) | Small: ~1 unit and ~40 lines in install-host.sh. Restarting or re-creating the container needs root (`sudo systemctl restart …`) | **Holds** if the flags live only in root-owned files. A user-built image cannot escalate under `--user`, `--cap-drop ALL` and `no-new-privileges`: setuid bits are ignored and no capabilities are held. **Inference, medium-high confidence**: it never gets more than the user already has on the host | install-host.sh (INST-10..18 area); no L1 change |
| **S2. New broker ops** (`host.up`, `host.down`, `host.status`; an L1 change) | The broker creates exactly one fixed-shape container per user (the S1 flags hard-coded in root's code; image `claude-sandbox-host:*`; mounts through `Sources.open`) | Medium: about 150–250 lines in broker.py and sandbox_api.py, plus root-side tests. Rule 28's "its one client is layer 2" gets a second client (the host CLI, or install.sh) | Same as S1 if the shape is hard-coded. It widens the root surface a little: one more op on a root daemon | L1, rule 28, SEC-17's section, ARCHITECTURE's broker table |
| S3. The user's own rootless Docker for the stack | `dockerd-rootless` as the user, the stack in it, the broker for agent containers | High: two daemons; rootless needs a user systemd and lingering again, which defeats the point | OK | Many |
| S4. Add the user to the docker group | — | — | **Refused by SEC-17**: root-equivalent | — |

**Recommendation**: S1 for the first phases. Add S2 only if self-update of the *image* without
sudo is wanted (decision D2). Code updates do not need either, because the code is bind-mounted
from the checkout and the in-container supervisor restarts daemons ([options.md](../options.md)).

**Security note (high confidence):** root's unit must not read its `docker run` flags, mounts or
compose file from anything the user can write. A user-writable `compose.yml` run by root equals
docker-group membership (`privileged: true`, `/:/host`). This is the same rule the broker follows
by being copied into a root-owned directory ("nothing the user may write is ever run as root",
broker docstring).

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-14**: root's system unit runs the container with its fixed flags on a userns-remap host (`--userns host`), and the container reaches the broker as the user. Not tested: this sandbox has no daemon-wide userns-remap. [E1](../experiments/e1-peercred.md)'s last line only simulated a remapped namespace (uid 0 seen as 50000). **Lab verdict:** confirmed → doable, [lab/014-userns-remap-unit](../../../lab/014-userns-remap-unit/README.md) (2026-12-20).
- **ASM-15**: the user can build `claude-sandbox-host:<NAME>` through `image.build`. Not tested. [E2](../experiments/e2-broker-paths.md) (e) shows only that `sandbox.create` refuses other image names. **Lab verdict:** confirmed → doable, [lab/015-image-build-host](../../../lab/015-image-build-host/README.md) (2026-12-20).
- **ASM-16**: a user-built image under `--user`, `--cap-drop ALL` and `no-new-privileges` gains nothing beyond the user's uid. Not tested: inference, as the table says. **Lab verdict:** confirmed → doable, [lab/016-setuid-capdrop](../../../lab/016-setuid-capdrop/README.md) (2026-12-20).
