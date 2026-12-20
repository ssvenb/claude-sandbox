**Feasibility:** no assumptions

# Affected rule and requirement IDs (blast radius)

Spec at commit 075e1c18. **A′** is the recommended shape (one host-side container, supervisor,
host network, same paths, root's unit S1). Column **B** marks what option B adds. An ID is listed
when its text names something that changes (systemd, units, lingering, install.sh's work, a host
program, "on the host"). IDs whose behaviour stays but whose wording says "host" are listed as
*wording*. Found by a sweep of spec/REQUIREMENTS.md and spec/SECURITY.md, spot-checked.

## spec/ARCHITECTURE.md rules (changed only on the user's explicit word)

| Rule | Today | Change in A′ | B adds |
|---|---|---|---|
| 4 | installers are driver-agnostic, from `driver.json` | stays. The installer generates supervisor programs instead of units | the same, per container |
| 15 | every host service takes its env from one file; "systemd never reads it" | **reworded**: the file without `PATH`; "no container runtime reads it" | — |
| 17 | sessions and run jobs "each in a systemd scope of its own" | **reworded**: "in a process group and session of their own, outside the daemon's, so a daemon's restart ends none". Name the exception: re-creating the host-side container ends them all | "in the runner container" |
| 28 | "the broker takes typed operations… its one client is layer 2" | unchanged with S1. **Changed with S2** (a second client, the host-side launcher, for `host.*` ops) | same |
| 31 | "host code runs in the uv environment" | reworded: the image's uv environment | — |
| 32 | host is Python; only the installation is bash; launchers are POSIX sh | stays. run.sh becomes a thin client; the supervisor config is generated | — |
| 33 | "one systemd daemon per user… none runs without systemd" | **reworded**: one daemon per user, supervised in the user's host-side container | "one container per service" |
| 34 | services write their own dirs under `$HOME/.local/state/claude-sandbox` | stays, but add "mounted at the same path" | — |
| 35 | jobs: own process and session, killed at timeout | stays | "in the runner container" |
| diagrams | "Host processes", "The service interface" (systemd units, scopes, `systemctl`), the L3 box, "The Docker broker" (S2) | redrawn | redrawn |

## spec/REQUIREMENTS.md and spec/SECURITY.md

**Services and processes** (A′ changes):
SVC-02 (service.json declares a *unit*), SVC-03, SVC-04 (lingering: deleted), SVC-05, SVC-06,
SVC-07, SVC-08 (message names the unit), SVC-38 (scope → process group; container re-creation
exception), SVC-52 (ExecStart files), SBX-07, POLL-01, ORC-58, ORC-63, ORC-76, INST-142, TOK-17,
LOG-04, LOG-09 (journal prefixes), LOG-20 (version from the checkout: still true when it is
mounted).
*B adds*: SVC-34, SVC-37 (shared PID namespace), SVC-41, SVC-42, POLL-36, POLL-38, SBX-04, SBX-05
(where jobs, holders and runs live), and new IDs for the spawner.

**Installers** (A′):
INST-08 (host prerequisites shrink), INST-19, INST-20, INST-21, INST-25, INST-107 (what install.sh
checks and installs), INST-26, INST-53..55 (skipping drivers: units → programs), INST-57..67
(manifests → programs; launchers), INST-68..75 (user units: deleted or replaced), INST-76,
INST-99..101 (host scripts), INST-109, INST-29, INST-30, INST-102 (`--bind` "its unit"), plus
**new** INST IDs for install-host.sh's unit (S1) and the image build. SPEC-09 (the installer
model's "Systemd units" section). WEB-07, WEB-08, WEB-245 (serve.sh's uv), WEB-209, WEB-210,
WEB-212, WEB-243, WEB-244, SEC-78 (Node into `~/.local/node`), WEB-09, WEB-10.
Unchanged: INST-10..18, INST-39..43, INST-104, INST-108 (install-host.sh's Docker, Sysbox, cache),
INST-13, INST-14, SEC-17 (still true; with S1 or S2 the user still never gets the docker group).

**Environment file** (A′):
INST-88, INST-89 (no `PATH`), INST-90, INST-91, INST-92 (run.sh: the shell's env no longer goes
whole), INST-93..95, INST-140 (`EnvironmentFile=` wording), SVC-44, POLL-21; WEB-04, WEB-235,
SET-31, AUTH-02, POLL-22 (wording only: the same paths hold).

**Paths and sockets** (wording, plus "mounted at the same path"):
INST-141, SVC-10..13, POLL-23, POLL-24, SEC-59, ORC-59, ORC-87, SVC-39, SVC-40, SBX-06, SBX-09,
CRED-01, CPX-01, UPX-03, SVC-50, DATA-10, DATA-12, AGS-02, SEC-18, SEC-19, DM-04, MIR-01, MIR-03,
MIR-06, MIR-11, WEB-142.

**Callers and trust** (stay true. Add a requirement that the host-side container runs as the
user's uid in the host's user namespace): SVC-24, SVC-26, SVC-33, SVC-29, SVC-30, SVC-47.

**Terminal and CLI** (A′, [7.4](findings/07-redesign.md)):
INST-01..07, INST-44, INST-110..116, AST-02, PLG-41, PLG-42 (signals of the run's process: now in
the container; Ctrl-C reaches it over the attach).

**Web UI update and restart** (A′, [7.1](findings/07-redesign.md)):
WEB-64, WEB-270, WEB-241, WEB-271, WEB-236..239, WEB-280, WEB-36 (an image update now ends
sessions: **new** requirement for the warning), INST-71.

**Network** (stay true under host networking. Add a requirement for host networking):
WEB-02, WEB-03, WEB-255, WEB-144, WEB-12..14, WEB-242, WEB-05, WEB-122, WEB-25, SEC-75, SET-32..34,
SET-40, DEV-59, WEB-23, WEB-20, WEB-22, WEB-24, WEB-249, DEV-68, DEV-73, WEB-15..19, WEB-120,
WEB-246..248, WEB-256, WEB-276, WEB-300, SEC-77 (oauth2-proxy in the image), WEB-116, WEB-143.

**Host programs and files** (oauth2-proxy, openconnect, the claude CLI move into the image;
stat-ed devices):
WEB-16, WEB-72, WEB-35, WEB-113, WEB-117, AC-03, AC-05, AC-17, VM-58, VM-83, VM-97, CA-02, VPN-06,
VIRT-03, VIRT-05, VIRT-06, VIRT-09, TOK-28, UPX-13, VM-59, AUTH-04, SET-07, SET-08, SET-11, SET-12,
SEC-13, SEC-24, AGS-03, AGS-08, AGT-11, AGT-27, AGT-40, AGT-62.

**Wording only** ("on the host", "the user's service"): ORC-02, ORC-56, ORC-60, ORC-61, ORC-64,
ORC-65, ORC-77, ORC-161, VSC-02, DEV-54, DEV-62, DEV-69, DEV-92.

**L1 (only with S2)**: the broker's ops table in ARCHITECTURE.md, rule 28, SEC-17's section, and
new SEC IDs for `host.up`, `host.down` and `host.status` (fixed shape, image tag, mounts through
`Sources`).

Rough count: about **55 IDs change in substance** in A′ (the systemd, installer, environment,
update and CLI groups), and about **95 more** need a wording check or a new "same path / host
network" clause. B adds about 10 in substance plus a new spawner section.

## Tests and CI

| Where | What changes |
|---|---|
| `tests/unit/test_architecture.py` | `SERVICE_MANIFEST` and the unit-name checks (`:64`, `:542-560`); `INSTALLATION` (`:724`) and LAUNCHERS (`:726`) if the thin launcher or a supervisor script is added; the host-shell check (`:756`) stays. A new check that nothing builds argv from `sys.executable` for a cross-boundary caller. SVC-50 and SVC-51 checks (`:984-1249`) stay |
| `tests/unit/test_manifests.py:261` | direct-entry list (serve.sh, daemon.py…) if entry points move |
| `tests/acceptance/` | **rewritten**: `test_units.py`, `test_services_install.py` (SVC-03..06, lingering), `test_unit_commands.py` (SVC-52), `test_environment.py` (PATH), `test_drivers.py`, `test_install_sh.py`, `test_host_prerequisites.py`, `test_session_daemon_home.py` (the error names the unit), and the stubs in `installers.py` and `services.py` (systemctl, loginctl). **New**: the image, root's unit, supervisor restart keeps sessions |
| `src/services/tests/` | `test_sandbox_service.py:182,222,615,643` (SVC-38 "systemd scope" → process group); `test_service_interface.py:462,557,568` (unit names, scopes); the "names the unit" tests in poll, delegation and plugin-data |
| `drivers/web/tests/` | `test_update_restart.py`, `unit/test_system.py` (systemctl → supervisor); `test_launch_scripts.py` (serve.sh, oauth2-proxy in the image) |
| `drivers/orchestrator/tests/acceptance/test_delegation_unit.py` | ORC-58, ORC-59, ORC-216 |
| `spec/tests/test_check.py` and `spec/models/` | every model whose requirement text changes goes stale (SPEC-13): installer, sessions, web-settings, web-access, dev-server, configuration, orchestrator; security-model with S2 |
| `.github/workflows/tests.yml` | `:400-436`: install-host.sh twice, install.sh, `systemctl --user stop claude-sandbox-web.service`, the real-broker check. **Becomes**: install-host.sh (with root's unit), build the host image through the broker, start it, run the acceptance tests against it. The path filters (`:135-146`) gain the host image's Dockerfile |

The research PR itself touches none of these (only `research/`). CI's path filters
(`tests.yml:94-150`) match none of its files, so only the always-run jobs check it. Among them,
`tests/unit/test_architecture.py` refuses host shell scripts anywhere, which is why the
experiments' scripts are kept as code blocks. `mermaid.yml` parses the Mermaid blocks of changed
Markdown once the PR is ready for review.
