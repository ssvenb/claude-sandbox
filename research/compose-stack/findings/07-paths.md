**Feasibility:** no assumptions

# 7. Mount sources: how services in containers hand the broker paths

Builds on docker-stack's [02-same-paths](../../docker-stack/findings/02-same-paths.md) and its lab
verdicts: lab/004 (ASM-04, confirmed: the broker accepts a same-path source made in a container,
and refuses container-only or renamed paths), lab/008 (ASM-08, **inconclusive**: every swept
source was accepted, but no real session ran) and lab/024 (ASM-24, confirmed: a marker's device
and inode tell a same-path mount from a missing or different one).

## The rule carries over unchanged

**Fact** (`src/broker/broker.py:77-132`, docker-stack 02): the broker resolves every mount source
**in the host's mount namespace**, component by component with `O_NOFOLLOW`, owned by the caller,
under the allowed roots. **So a path a container hands the broker must name the same file on the
host**: the container mounts it at its identical host path (ASM-04), and a start-up marker check
proves it (ASM-24).

**What changes in the compose stack** (inference, high confidence): the broker's caller no longer
needs to *see* every path it names. Only the container that **creates** a directory has to have it
at the same path. The sandbox service names other services' run directories for the agent container
(`/run/credentials` from the credentials service, CRED-01, SVC-40), but it never opens them. The
broker opens them on the host. So each container mounts **only its own state**, not all of
`$HOME` (A′'s decision D3).

## Same-path mounts per container

| Container | Mounted at the same path (rw unless noted) | Why |
|---|---|---|
| each service | `$HOME/.local/state/claude-sandbox/<its dir>/` | its state (SVC-10, rule 34) |
| sandbox | + `sessions/` (its dir), `${XDG_DATA_HOME:-~/.local/share}/claude-sandbox/` (project data dirs, SBX-09), `~/.agent-workspaces/` (mirrors), the checkout (the build context), the broker's `/run/claude-sandbox/` | it makes them and names them to the broker |
| credentials | + the settings dir (ro: `auth.json`), the files `auth.json` names (ro, e.g. an App key) | its mints and providers read them, through the run's executor (below) |
| agent | + `~/.claude`, `~/.claude.json`, `~/.copilot` | the home copies and the user's login (AGS-03, AGS-08) |
| credproxy | + the settings dir (ro: `auth.json`) | `auth.credential` is read per request (UPX-29) |
| `run-<R>` | the session's folder (shared with sandbox: `DIR/sock`, `DIR/out`), the checkout, the broker's socket dir | the holder and the run's process |
| `job-<R>` | the settings dir (ro), the files `auth.json` names (ro), `~/.claude*` and `~/.copilot` (ro, `on_home` hooks), `/usr/local/share/ca-certificates` (ro, ca-certs), the agent homes' run dirs | what the run's hooks and its executor's jobs read |
| `jobs` (no run) | the settings dir (ro), the files `auth.json` names (ro), `~/.config/gcloud` (ro) | polling jobs and view token providers |
| web | the settings dir (rw: the web UI edits it, SET-31), the checkout (rw: the update, WEB-64) | |

**Inference** (medium): the `job-<R>` and `jobs` rows are the brittle ones. Plugins read paths that
the user configures (an App key anywhere under `$HOME`), which is lab/008's open point. The
broker's `stack.run` could mount, read-only, exactly the files the run's resolved configuration
names, since the driver interface already resolves `auth.json`. That keeps the list closed
without guessing. It is open decision D5 in [../decisions.md](../decisions.md).

What no longer needs a same-path socket: credproxy's and delegation's run sockets, and
`pass_socket`'s directory. They become listeners on run R's box network ([../design.md](../design.md#networks)).
`/run/credentials` stays a read-only **files** mount (SVC-40, CRED-01, TOK-18): files are not
reachability, and the broker mounts them as today.
