**Feasibility:** doable

# 7. What needs redesigning

Code at commit 075e1c18. The redesigns below assume the recommended shape A′ (one host-side
container, code bind-mounted, see [options.md](../options.md)) unless they say otherwise.

## 7.1 The web UI's update (WEB-64, `drivers/web/domain/system.py`)

Today it runs `git pull --ff-only origin main` in the checkout, then `install.sh --yes [--bind]`,
then `systemctl --user restart` on each running driver unit, and finally on its own unit, found
from `/proc/self/cgroup` (WEB-236..239, WEB-280; `system.py:22-104`).

In A′:

- `git pull` keeps working: the checkout is mounted read-write at its own path, and `git` is in
  the image. Pulling as the user over HTTPS needs no credentials for a public origin. A private
  one needs the user's git credentials (`~/.gitconfig`, a helper), which the `$HOME` mount gives
  (decision D3).
- `install.sh` splits in two. **Inside the container**: the uv sync into the container's venv and
  the web build. **Never inside**: unit registration and anything needing root. The web UI runs
  only the first part.
- Restart: `systemctl --user restart <unit>` becomes the supervisor's restart of the named
  program (`s6-svc -r`, `supervisorctl restart`, or a socket of the small supervisor). The web
  server's own restart is the same call, issued last. Holders and jobs survive
  ([E6](../experiments/e6-holder-survives.md)).
- **When the image itself must change** (`uv.lock`, Node, oauth2-proxy pins): the container must
  be re-created, which **ends every session** in it. With S1 ([problem 4](04-who-starts.md)) that
  needs root. The UI can only say what to run (`sudo systemctl restart claude-sandbox-host@NAME`),
  much as WEB-271 does today without systemd. With S2 it can ask the broker. Either way, the
  web UI should tell the two apart (does the image's input digest differ?) and warn before an
  update that ends sessions. That is new behaviour, so it needs a new requirement.

## 7.2 Lingering (SVC-04, `installer.py:515-524`)

**Goes away.** The container is started by dockerd (a system service) with a
`--restart unless-stopped` policy, or by root's unit. It runs whether the user is logged in or not.
SVC-04's check and its message are deleted, and so is the `loginctl` call.

## 7.3 The environment file (rule 15; INST-88..95, INST-140, SVC-07)

Today `install.sh` writes `PATH`, `SANDBOX_SETTINGS_DIR` and `CLAUDE_SANDBOX_LOG` from the
installing shell, and every daemon refuses to start without the file (INST-90, INST-91).

In a container, **`PATH` from the host is meaningless**: the image has its own. The file shrinks
to `SANDBOX_SETTINGS_DIR` and `CLAUDE_SANDBOX_LOG`. Its checks (mode, owner, no link: INST-93..95)
still make sense, because the file lives in the mounted `~/.config/claude-sandbox`. Two choices:

- **Keep the file** without `PATH` (INST-88, INST-89, INST-90 reworded). This is the smallest
  change, and rule 15 stays in substance.
- Pass the two variables as `docker run -e`, which root's unit would then own. That is worse,
  since the user could no longer change them without root.

Recommendation: keep the file without `PATH`, and give the image's `PATH` a fixed value.
`run.sh`'s INST-92 ("takes its shell's environment") changes as 7.4 says.

## 7.4 How run.sh attaches a terminal (INST-01..07, INST-110..116)

Today `run.sh` execs the checkout's venv Python, `drivers/cli/main.py`. It asks the session
daemon to **start a session whose argv is `runs.command()` = `[sys.executable, …/__main__.py, …]`,
with `cwd=os.getcwd()` and `env=dict(os.environ)`** (`src/interfaces/driver/host/sessions.py:134-140`).
Then it relays the terminal over the daemon's socket (`terminal.py`, standard library only).

In a container these three break: `sys.executable` is the **host's** interpreter path, the cwd
may not exist inside, and the env is the host shell's (its `PATH` among them). The user also
cannot `docker exec -it` into the container (not in the docker group).

Redesign:

- run.sh stays **on the host** as a **thin client** with no venv: the system `python3`, standard
  library only, which `drivers/cli` and `terminal.py` already nearly are (no third-party imports
  at top level, checked). It connects to `$HOME/.local/state/claude-sandbox/sessions/daemon.sock`
  as the user (E1: same uid, so the driver's token-less call is accepted).
- The **daemon builds the argv** (its own `runs.command()`), not the client. The client sends the
  run's arguments, its cwd (only as metadata, or mapped to `$HOME` where it does not exist
  inside), and a whitelisted subset of its environment, if any. INST-92 changes: a terminal's run
  takes the service environment plus named overrides, not the whole shell.
- `--list`, `--attach`, `--stop`: unchanged over the socket.

Option B changes nothing here beyond A′.

## 7.5 What install.sh becomes next to install-host.sh

| Today | A′ + S1 |
|---|---|
| install-host.sh (root): packages, Docker, Sysbox, build cache, broker | the same, **plus** root's `claude-sandbox-host@NAME.service` with fixed `docker run` flags and mounts; python3 for the broker only |
| install.sh (user): checks tools, uv, venv, environment file, drivers (setup.sh, launchers, **user units**, **lingering check**) | checks Docker and the broker; **builds `claude-sandbox-host:NAME`** through the broker (`image.build`; the tag fits); writes the environment file without `PATH`; links the `claude-sandbox` thin launcher; asks the user to `sudo systemctl restart …` when the image changed. **No user units, no lingering, no uv on the host** |
| `driver.json` `units` (web, orchestrator) and `service.json` (six services) | become **supervisor programs**. The manifests stay the source (rule 4: installers are driver-agnostic), and the installer generates the supervisor's config instead of systemd units |
| the web UI's `setup.sh` (Node into `~/.local/node`, build the pages) | runs in the image build, or in the container against the mounted checkout |

A sketch, as inference rather than tested code. The unit root would own:

```ini
[Service]
ExecStartPre=-/usr/bin/docker rm -f claude-sandbox-host-NAME
ExecStart=/usr/bin/docker run --rm --name claude-sandbox-host-NAME \
  --user UID:GID --userns host --network host --init \
  --cap-drop ALL --security-opt no-new-privileges \
  -e HOME=/home/NAME -v /home/NAME:/home/NAME -v /tmp:/tmp \
  -v /run/claude-sandbox:/run/claude-sandbox:ro \
  -v /usr/local/share/ca-certificates:/usr/local/share/ca-certificates:ro \
  IMAGE_ID_RECORDED_AT_BUILD
ExecStop=/usr/bin/docker stop -t 30 claude-sandbox-host-NAME
Restart=on-failure
```

After the lab ([lab-verdicts](../lab-verdicts.md)): the four flags `--user --userns host --cap-drop ALL --security-opt no-new-privileges` are unconditional (016, 014); `/run/claude-sandbox` is `:ro` (016); the unit runs a recorded image id, or checks the `claude-sandbox.owner` label against UID first, because tags are global to the daemon (015); a checkout outside `$HOME` needs its own same-path `-v` or is unsupported (008, D10).

A system unit of this kind is root's to write (INST-81 area). Its shape must be fixed in
install-host.sh, not read from the checkout (see [problem 4](04-who-starts.md)).

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-17**: the container runs after a reboot without the user logged in and without lingering (7.2). Not tested. **Lab verdict:** confirmed → doable, [lab/017-reboot-no-login](../../../lab/017-reboot-no-login/README.md) (2026-12-20).
- **ASM-18**: the web UI's update restarts the services and itself through the supervisor, and sessions survive (7.1). Not tested. It builds on ASM-13. **Lab verdict:** confirmed → doable, [lab/018-update-via-supervisor](../../../lab/018-update-via-supervisor/README.md) (2026-12-20).
- **ASM-19**: `git pull` and install.sh's in-container part work in the container as the user's uid (7.1). Not tested. **Lab verdict:** confirmed → doable, [lab/019-update-in-container](../../../lab/019-update-in-container/README.md) (2026-12-20).
- **ASM-20**: run.sh's thin client works with the system `python3` alone against a daemon in the container (7.4). Not tested. **Lab verdict:** confirmed → doable, [lab/020-thin-cli](../../../lab/020-thin-cli/README.md) (2026-12-20).
