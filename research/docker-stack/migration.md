**Feasibility:** open

# Phased migration outline (option A′)

The effort figures are rough: working days for one developer or agent who knows the codebase,
including tests and spec text, not including review rounds. They are inference, with low-medium
confidence. Each phase ends with the system working, and phases 1–2 change no deployment.

| Phase | What | Rules and IDs | Effort |
|---|---|---|---|
| **0. Decide** | The user answers D1–D6 ([decisions.md](decisions.md)). Rules 15, 17, 31 and 33 (and 28 with S2) are reworded in ARCHITECTURE.md **once the user says so**. The changed and new requirements are written | see [affected-ids](affected-ids.md) | 1–2 |
| **1. Container-ready code, still on systemd** | (a) A "process home" abstraction in the job runner and `sessions.py`: a systemd scope where `systemd-run --user` answers, else an own session and process group (already the fallback), and the SVC-38 test made to accept both. (b) `runs.command()` built by the session daemon, not handed in by the CLI; the CLI hands args, cwd metadata and named env. (c) venv path from `UV_PROJECT_ENVIRONMENT`. (d) `TMPDIR`-clean plugin servers. (e) `/dev/kvm` and `/dev/net/tun` checks that tolerate a container (stat a read-only bind, or `host.info`). Everything still deploys as user units | SVC-38, INST-92, INST-01..07 (wording), VPN-06, VIRT-05 | 4–6 |
| **2. The host image and the supervisor** | `Dockerfile.host` (or a stage of the Dockerfile): Python, uv and the locked env, git, jq, openssl, ssh, openconnect, oauth2-proxy (pinned and checked), Node and the claude CLI, the web build. Built through the broker as `claude-sandbox-host:<user>` (existing `image.build`, tag fits). The supervisor reads `service.json` and `driver.json` (rule 4) and starts programs in their own process groups. A restart socket for the web UI. Run by hand in CI and locally with `docker run` (as root in CI) | INST-08 (new list), new INST IDs for the image, WEB-16, WEB-72, AC-17 | 4–6 |
| **3. Starting it: root's unit (S1)** | install-host.sh writes `claude-sandbox-host@NAME.service` with fixed `docker run` flags and same-path mounts ([7.5](findings/07-redesign.md)). install.sh builds the image, writes the environment file without `PATH`, registers **no** user units, checks **no** lingering, and links the thin launcher. A migration step stops and disables the old user units (as install.sh already does for old system units). Old sessions end once: a release note | SVC-03..06, SVC-08, INST-68..75, INST-88..91, INST-142, SBX-07, POLL-01, ORC-58, ORC-63, ORC-76, rule 15 | 3–5 |
| **4. run.sh as a thin host client** | the system `python3`, standard library only: start, attach, list, stop over the session daemon's socket; the daemon builds argv (from phase 1) | INST-01..07, INST-44, INST-110..116, AST-02, PLG-41, PLG-42 | 2–3 |
| **5. The web UI's update** | `git pull` + the in-container install part + supervisor restarts; image-input digest check; "this update ends N sessions: restart the host container (sudo …)" prompt via `ask()` (CLAUDE.md: no native popups) | WEB-64, WEB-236..239, WEB-270, WEB-271, WEB-280, WEB-36, new WEB ID | 2–3 |
| **6. Tests, CI, docs** | Rewrite the installer and unit acceptance tests; SVC-38 tests on the supervisor; CI job: install-host.sh with the unit, build the image, run acceptance against it; README; spec models refreshed (SPEC-13) | [affected-ids § Tests and CI](affected-ids.md#tests-and-ci) | 4–6 |
| **(7. optional) Broker ops (S2)** | `host.up`, `host.down` and `host.status` in broker.py and sandbox_api.py, with a fixed shape; root-side tests; rule 28; security review | L1, rule 28, new SEC IDs | 3–5 |

**Total: about 20–31 days** for phases 0–6, plus 3–5 for S2.

```
 phase 0 ──► 1 ──► 2 ──► 3 ──► 4 ──► 5 ──► 6         (7: any time after 3, if D2 says so)
            │ deploys as today │ │ deploys as a container from here on
```

Risks to watch:

- **Same-path drift**: a path that the services hand the broker but that is not mounted. Guard
  it with a start-up check in the supervisor: every root in the table of
  [problem 2](findings/02-same-paths.md) exists and is the same inode as the host's (compare a
  marker file written by install.sh).
- **First switch-over ends running sessions**, once. Plan it, and say so in the release notes.
- **The `/etc/passwd` entry** for the uid in the image ([problem 3](findings/03-uid-broker.md)).
- **Hosts with userns-remap**: `--userns host` must be in root's unit, and CI should cover it once.

## Assumptions to prove

Each is a row of [assumptions.md](../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so every row stays `untested` in [assumptions.md](../assumptions.md) until a PoC engineer's verdict decides it (ORC-263).

- **ASM-24**: a marker file's device and inode tell a same-path mount from a missing one (the same-path drift check). Not tested.
