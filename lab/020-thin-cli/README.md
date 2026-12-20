---
tests: [ASM-20]
verdict: confirmed
---

# 020: run.sh's driver as a thin host client, with the system python3 alone

No wiki experiment covered this. It tests 7.4 of the redesign.

## Assumption

> `drivers/cli` with `terminal.py` imports and attaches a terminal with the host's system `python3` and its standard library alone (no venv), over the socket of a session daemon running in the container.

## Source

[research/docker-stack/findings/07-redesign.md](../../research/docker-stack/findings/07-redesign.md)
(7.4), row ASM-20 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

`drivers/cli/main.py` (which imports `interfaces.driver.host` with `terminal.py`, `sessions.py`, `runs.py`
and the sandbox service's client half) imports under `python3 -I` with no venv. Started that way on the
host as the user, `--list`, `--attach` and `--stop` work against the real sandbox daemon running in a
host-side-like container, through its socket under the same-path mount. A typed line reaches the
session and its output comes back, and Ctrl-P Ctrl-Q detaches. It fails if any import needs a
third-party package, or if attaching, typing, reading or detaching fails.

A side check, expected to fail and named in 7.4: **starting** a run from the host as run.sh does today
hands the container's daemon the host's `sys.executable`, cwd and environment.

## Criteria

- **Confirmed**: the import loads nothing outside the standard library and the checkout, on the
  host's Python 3.13 and on Pythons 3.9–3.12 (standing in for other hosts' system pythons, as
  images). `--list` shows the session, `--attach` on a pty shows its first line, the typed line comes
  back as the session's echo, Ctrl-P Ctrl-Q detaches with exit status 0, and `--stop` stops it.
- **Refuted**: an import fails, or attach, type, read or detach fails.

## Timebox

1 hour. Took about 40 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic, commit 5bfd281b.
- Host side: this sandbox's `/usr/bin/python3` (Python 3.13.5, Debian), run with `-I`, cwd `/`, no venv.
  Other system pythons: `python:3.9-slim`, `3.10-slim`, `3.11-slim`, `3.12-slim` (tags as pulled on
  2026-12-20: 3.9.25, 3.10.22, 3.11.18, 3.12.16).
- The container: `python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534`
  (`Dockerfile`), with `--user 999:1000 --userns host --network host --init --cap-drop ALL
  --security-opt no-new-privileges`, `/tmp` at `/tmp`, and the checkout read-only at its own path. It
  runs the real `src/services/sandbox/host/daemon.py`. The lab's HOME is `/tmp/lab020/home`, with the
  environment file and service key install.sh would write.
- `start.py` starts a terminal session in the container (as the web UI's server would). `attach.py`
  drives `main.py --attach` on a pseudo-terminal of its own. `imports.py` checks what the import
  loaded. `start_from_host.py` calls the real driver code that starts a run (`sessions.terminal()`).
- This sandbox is itself a container in a user namespace (uid 0 → 100000, 65536 ids) with its own
  dockerd. The user is `node`, uid 999, gid 1000.

## How to run

`./run.sh` (needs Docker). It writes `results/run.log`.

## Results

[results/run.log](results/run.log), abridged:

```text
== (a) drivers/cli/main.py imported by a python3 alone (-I, no venv), from /
    python 3.13.5 at /usr/bin/python3: imported; modules from neither the standard library nor the checkout: {'sitecustomize': '/usr/lib/python3.13/sitecustomize.py'}
    python 3.9.25 at /usr/local/bin/python3: imported (no stdlib list before 3.10 to check the rest against)
    python 3.10.22 …: imported; … {'_distutils_hack': '/usr/local/lib/python3.10/site-packages/_distutils_hack/__init__.py'}
    python 3.12.16 …: imported; … none
== (c) on the host, the system python3, no venv: run.sh --list, --attach (on a pty), --stop
    SESSION   PROJECT  RUN  ROLE  PARENT  STATUS   STARTED           TITLE
    1aa61b5d  -        -    -     -       working  2026-12-20 14:47  lab020
    attached, the session's first line seen: True
    typed 'hello from the host', the session's echo seen: True
    Ctrl-P Ctrl-Q, detached: True
    run.sh --attach exit status: 0
      | ready in pid 65, uid 999
      | hello from the host
      | the container got: hello from the host
      | ⏏  Detached: session 1aa61b5d runs on.  run.sh --attach 1aa61b5d   run.sh --stop 1aa61b5d
    --list from a python:3.9-slim container (its system python3), on the same socket: (the same row)
    Stopped 1aa61b5d.
== (d) a run started from the host as run.sh starts one today (argv, cwd and env the host's)
    runs.command() -> ['/usr/bin/python3', '/workspace/src/interfaces/driver/host/__main__.py'], cwd /home/node/lab020-cwd
    held.terminal() refused: Failed: FileNotFoundError: [Errno 2] No such file or directory: '/home/node/lab020-cwd'
    runs.command() -> ['/usr/bin/python3', '/workspace/src/interfaces/driver/host/__main__.py'], cwd /tmp/lab020/cwd
    held.terminal() refused: Failed: FileNotFoundError: [Errno 2] No such file or directory
```

**Observations**

- (a) The import loads only the standard library and the checkout's own packages. The extra modules
  are the interpreters' own site hooks (`sitecustomize`, setuptools' `_distutils_hack`), not
  dependencies. Python 3.9 imports it too.
- (c) With the system `python3` and no venv, `--list`, `--attach` (typing, reading, detaching) and
  `--stop` all work against the daemon in the container, over
  `$HOME/.local/state/claude-sandbox/sessions/daemon.sock`. The daemon accepted the host process as
  its driver (same uid, no token). `--list` also worked from Python 3.9 and 3.11.
- (d) Starting a run the way run.sh does today is refused by the daemon in the container. The host's
  cwd does not exist there (`/home/node/lab020-cwd`: this lab container mounts only `/tmp`), and even
  with a cwd that does exist, the argv's `/usr/bin/python3` (the host's `sys.executable`) is not in
  the image, so the holder cannot start it. A shell command in the same call starts fine (checked by
  hand while debugging; not in the log).

**Inference**: the attach half of the thin client works today, unchanged. The start half needs the
change 7.4 names: the daemon builds the run's argv (its own interpreter and venv) and does not take
the client's `sys.executable`. The client's cwd and env need a mapping or a whitelist. With all of
`$HOME` mounted (D3), a cwd under `$HOME` would exist, but a cwd outside the mounts would not.

## Verdict

**Confirmed** (import and attach with the system python3 alone). Starting a run from the host is
refused as it is today, which the redesign 7.4 already plans for.

## Limits

- No real run (agent container) was attached: the session runs a shell loop. A chat session's attach
  path (`--attach` of a chat) was not driven.
- `run.sh` itself was not used: it still execs the checkout's `.venv/bin/python` and runs `uv sync`
  when that is missing. `main.py` was run directly. A thin `run.sh` has to drop its venv check.
- The "other hosts' pythons" were official Python images (`/usr/local/bin/python3`), not distribution
  packages (Debian's or Ubuntu's `/usr/bin/python3`), apart from this sandbox's Debian Python 3.13.
- Nested sandbox, not a real host.

## Implications for A′

D6 (a thin stdlib client on the host) is sound for `--list`, `--attach` and `--stop`. Phase 4 of the
migration must move argv building into the daemon (`runs.command()` there), and must decide what the
client may hand as cwd and env. Today's start path fails against a container daemon (observed). The
host then needs only `python3`, with no uv and no venv, for the CLI.
