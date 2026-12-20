---
tests: [ASM-03]
verdict: confirmed
---

# 003: a passwd entry for the user's uid in an image that has none

## Assumption

> In a container run with `--user <uid>` from an image that has no `/etc/passwd` entry for that uid, an entry written at start (or `nss_wrapper`) makes `pwd.getpwuid(os.getuid())` succeed for the token-auth plugin.

## Source

[research/docker-stack/findings/03-uid-broker.md](../../research/docker-stack/findings/03-uid-broker.md), row ASM-03 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

In `python:3.13-slim` run as `--user 999:1000 --cap-drop ALL --security-opt no-new-privileges`,
`pwd.getpwuid(999)` raises `KeyError`; after (a) an entrypoint appends an entry to `/etc/passwd`, or
(b) `nss_wrapper` is preloaded with a passwd file of its own, it returns the entry, and token-auth's
`_user()` returns that name. It fails if neither way gives an entry under those flags. A third way,
(c) baking the entry at build time from build args, is tested beside them.

## Criteria

- **Confirmed**: at least one of the ways the assumption names (entry written at start, or
  `nss_wrapper`) makes `getpwuid` succeed and token-auth's `_user()` return the name, under the
  flags.
- **Refuted**: neither does.

## Timebox

30 minutes. Used: about 15.

## Setup and versions

- Commit 5bfd281b. Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136. This sandbox is a
  container in a user namespace (uid 0 → 100000, 65536 ids) with its own dockerd; user `node`, uid
  999, gid 1000.
- `python:3.13-slim@sha256:608ead88…6534` (no entry for uid 999 in its `/etc/passwd`), with
  libnss-wrapper 1.1.16-1 and openssh-client 1:10.0p1-7+deb13u4 from Debian trixie.
- `probe.py` calls `pwd.getpwuid(os.getuid())`, then **token-auth's own `_user()`**, taken with `ast`
  from `plugins/token-auth/plugin.py` (mounted read-only; the function alone, not the module), then
  `ssh -V` (ssh also needs the entry: see [021](../021-host-image/README.md)), once with the process's
  environment and once with an environment of its own (`{"PATH": …}`), as jobs and sessions get.

## How to run

`./run.sh` (needs docker and network access for the apt packages). Output: `results/run.log`.

## Results

```text
(0) no entry for uid 999 in the image
  pwd.getpwuid(999) -> KeyError 'getpwuid(): uid not found: 999'
  token-auth _user() -> 'uid 999'
  ssh -V -> exit 255: No user exists for uid 999
(a0) entrypoint appends to /etc/passwd, as shipped (root 644)
/lab/entry-append.sh: 3: cannot create /etc/passwd: Permission denied
  pwd.getpwuid(999) -> KeyError 'getpwuid(): uid not found: 999'
(a) entrypoint appends to /etc/passwd made world-writable (666) in the image
  pwd.getpwuid(999) -> name=user home=/home/node
  token-auth _user() -> 'user'
  ssh -V -> exit 0
  ssh -V, clean env -> exit 0
(b) nss_wrapper: LD_PRELOAD=libnss_wrapper.so with its own passwd and group
  pwd.getpwuid(999) -> name=user home=/home/node
  token-auth _user() -> 'user'
  ssh -V -> exit 0
  ssh -V, clean env -> exit 255: No user exists for uid 999
(c) the entry baked at build time (build args USER_UID=999 USER_GID=1000)
  pwd.getpwuid(999) -> name=node home=/home/node
  token-auth _user() -> 'node'
  ssh -V -> exit 0
  ssh -V, clean env -> exit 0
```

**Observations**

- Without an entry, `getpwuid` raises `KeyError`. token-auth's `_user()` already catches it and says
  `uid 999`; it does not fail. `ssh` does fail.
- Writing the entry at start as the uid, with `--cap-drop ALL`, works only if the image makes
  `/etc/passwd` writable by that uid (here mode 666).
- `nss_wrapper` works for the process that has `LD_PRELOAD` and `NSS_WRAPPER_*` in its environment,
  and not for a child started with an environment of its own.
- An entry baked at build time works everywhere, with the user's real name.

**Inference**

- (a) is a smell: a world-writable `/etc/passwd` lets any process in the container rewrite any
  entry. It gains nothing here (no setuid, no capabilities: ASM-16), but it is needless.
- (b) is fragile in this codebase: jobs and sessions are started with environments built by the
  daemons (`jobs.run(argv, env, …)`), so each would have to carry the preload variables.
- (c) fits the design: the image is per user already (`claude-sandbox-host:NAME`), and the uid and
  gid are known when it is built.

## Verdict

**confirmed**: both ways the assumption names make `pwd.getpwuid` succeed for token-auth's
`_user()`. The recommended way is a third one, (c), the entry baked at build time.

## Limits

- Only `_user()` of token-auth was exercised, as a function lifted from the plugin file, not the
  plugin run by the agent service.
- The name in (a) and (b) is a stand-in (`user`); a real entrypoint would need the user's name
  from somewhere (an env var set by root's unit).
- A uid change of the user after the image is built needs a rebuild in (c).

## Implications for A′

Build `claude-sandbox-host:NAME` with `--build-arg USER_UID/GID/NAME/HOME` that write the entry
(as [021](../021-host-image/Dockerfile) does). No entrypoint writes, no `nss_wrapper`, no
world-writable `/etc/passwd`. The entry matters more for `ssh` (the gcp-vm broker) than for
token-auth, which tolerates its absence.
