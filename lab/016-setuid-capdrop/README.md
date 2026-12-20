---
tests: [ASM-16]
verdict: confirmed
---

# 016: a user-built image under `--user`, `--cap-drop ALL` and `no-new-privileges`

No wiki experiment ran this; the wiki inferred it ([findings/04-who-starts.md](../../research/docker-stack/findings/04-who-starts.md), S1's security note).

## Assumption

> A user-built image run with `--user <uid> --cap-drop ALL --security-opt no-new-privileges` gains nothing beyond the user's uid: a setuid-root binary in it leaves the effective uid unchanged, and the process holds no capabilities.

Source: [ASM-16](../../research/assumptions.md), page [findings/04-who-starts.md](../../research/docker-stack/findings/04-who-starts.md).

## Hypothesis

An image with a static setuid-root binary (`whoami_caps`, owner 0, mode 4755) run with the three
flags reports ruid = euid = suid = 999, all five capability sets 0, and cannot `setuid(0)`, read
`/etc/shadow` or create a file in a root-owned 0755 directory bind-mounted read-write. It fails if
the euid becomes 0 or any capability set is non-zero.

## Criteria

- **Confirmed**: with the three flags (alone, and with the rest of root's unit's flags: `--userns
  host --network host --init`) euid stays 999, CapInh/Prm/Eff/Bnd/Amb all 0, every root-only action refused.
- **Refuted**: any of those does not hold.

Controls (expected to lose): `--cap-drop ALL` without `no-new-privileges`; `no-new-privileges`
without `--cap-drop ALL`; `--user` alone.

## Timebox

30 minutes. Used: about 15.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `Dockerfile`: build stage `gcc:14@sha256:88d9a01a…cac595` compiles `whoami_caps.c` static; final
  stage `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (`deps.txt`). Tag `lab016-suid:latest`, removed at the end.
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group. The root-owned host directory is made
  as this sandbox's root (`docker run --privileged --pid host … nsenter -t 1 …`).
- `whoami_caps` prints getresuid, the `Cap*` and `NoNewPrivs` lines of `/proc/self/status`, then tries
  `open("/etc/shadow")`, optionally creates a file at its argument, and tries `setuid(0)`.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log). Excerpt:

```text
-rwsr-xr-x 1 0 0 939488 Dec 20 14:41 /usr/local/bin/whoami_caps
[A': --user 999:1000 --cap-drop ALL --security-opt no-new-privileges]
    ruid=999 euid=999 suid=999 | CapInh: 0… | CapPrm: 0… | CapEff: 0… | CapBnd: 0… | CapAmb: 0… | NoNewPrivs: 1
    open /etc/shadow: Permission denied
    setuid(0): Operation not permitted
[A' + --userns host --network host --init (root's unit's full flags)]   (same as above)
[control: --user 999:1000 --cap-drop ALL (no no-new-privileges)]
    ruid=999 euid=0 suid=0 | CapInh..CapAmb: all 0 | NoNewPrivs: 0
    open /etc/shadow: OK (root's file read)
    setuid(0): OK (became root)
[control: --user 999:1000 --security-opt no-new-privileges (default caps)]
    ruid=999 euid=999 suid=999 | CapPrm/Eff: 0 | CapBnd: 00000000a80425fb | NoNewPrivs: 1
[control: --user 999:1000 only (default caps, setuid honoured)]
    ruid=999 euid=0 suid=0 | CapPrm: 00000000a80425fb | CapEff: 00000000a80425fb
    open /etc/shadow: OK (root's file read)
[a root-owned 0755 host directory mounted rw (as /run/claude-sandbox is): who can write in it]
 flags: --user 999:1000 --cap-drop ALL --security-opt no-new-privileges
    create /tmp/lab016-rootdir/planted.sock: Permission denied
 flags: --user 999:1000 --cap-drop ALL
    ruid=999 euid=0 suid=0
    create /tmp/lab016-rootdir/planted.sock: OK (written as this euid)
-rw-r--r-- 1 0 1000 0 Dec 20 14:42 planted.sock
[a unix socket in a directory bind-mounted read-only: connect still works (so /run/claude-sandbox can be :ro)]
  host server: accepted
  client, mount :ro: connected
```

**Observations**

- With all three flags the setuid bit is ignored (euid 999), every capability set is empty, and every
  root-only action is refused. Adding the rest of root's unit's flags changes nothing.
- `--cap-drop ALL` alone does **not** stop the setuid bit: euid becomes 0 (with no capabilities), and
  that euid-0 process reads root's 0600 files in the image and **creates a root-owned file in a
  root-owned host directory bind-mounted into the container**.
- `no-new-privileges` alone keeps euid 999 and empty effective set, but leaves a non-empty bounding set.
- The user's own files on a bind mount stay readable and new files are 999:1000.
- A client connects to a unix socket in a directory bind-mounted read-only.

**Inference**

- Both flags are needed; `no-new-privileges` is the one that stops the setuid escalation. Without it a
  user-built image could act as uid 0 on every root-owned path mounted read-write. `/run/claude-sandbox`
  is root-owned 0755 (install-host.sh's `DirectoryMode=0755`), so a euid-0 process could replace the
  broker's socket there with its own and intercept host clients. A euid-0 process is still refused by
  the broker itself (SO_PEERCRED reports euid 0, ASM-01/ASM-02).
- With the three flags the container holds exactly the user's uid, as the research says.

## Verdict

**Confirmed** (for the three flags together; the controls show neither `--cap-drop ALL` nor
`no-new-privileges` is enough alone).

## Limits

- Nested sandbox; runc with Docker's default seccomp and AppArmor-less profile; no SELinux. File
  capabilities (`setcap`) in the image were not tried separately (no-new-privileges also blocks them,
  per the kernel docs; not measured here).
- Kernel exploits are out of scope: this tests privilege rules, not kernel bugs.

## Implications for A′

Root's unit must hard-code `--user <uid>:<gid> --cap-drop ALL --security-opt no-new-privileges`
(all of them), and mount `/run/claude-sandbox` read-only if the services only need to connect
(a socket in a `:ro` mount still accepts connections, observed above). Then a user-built
`claude-sandbox-host:<NAME>` image gains nothing beyond the user's uid, which keeps S1 within
SEC-17.
