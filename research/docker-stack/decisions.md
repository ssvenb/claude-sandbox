**Feasibility:** no assumptions

# Open decisions for the user

Each needs the user's word before any spec or code changes. Each gives a recommendation.

| # | Decision | Options | Recommendation |
|---|---|---|---|
| **D1** | **Why move at all?** Operational simplicity (fewer host prerequisites, no user systemd or lingering, pinned tools), or isolation of the host side from the user's account? | operational only / isolation too | Be explicit that it is **operational**. A container running as the user with `$HOME` mounted is not a security boundary, and must not be described as one in SECURITY.md |
| **D2** | **Who starts and restarts the container?** | S1 root's system unit (no L1 change) / S2 new broker ops `host.*` (**L1 change**, rule 28) / both | **S1** now. Add S2 later only if image updates without sudo matter |
| **D3** | **What is mounted?** | all of `$HOME` at `$HOME` / a closed list (state, config, data, mirrors, checkout, agent homes, gcloud, `auth.json`'s files) | **All of `$HOME`**: correct by construction, no weaker than today. Revisit with D1 if isolation is wanted |
| **D4** | **ARCHITECTURE.md changes**: rules 15, 17, 31 and 33 reworded (and 28 with S2); diagrams redrawn | accept / amend | Accept the rewording in [affected-ids](affected-ids.md). It only changes when the user explicitly says so (CLAUDE.md) |
| **D5** | **Supervisor** | own Python supervisor / s6-overlay / supervisord | **Own Python**: fits rule 32 and rule 4. s6-overlay as the fallback |
| **D6** | **The CLI** | thin stdlib client on the host (INST-92 changes) / keep run.sh inside, reachable only via the web UI | **Thin client on the host** |
| **D7** | **Keep the systemd deployment as well?** | containers only / both, selectable at install time | **Containers only** after phase 3. Two deployments double the installer and CI work. Phases 1–2 keep the old one working meanwhile |
| **D9** | **Where the services' venv lives** ([lab/019](../../lab/019-update-in-container/README.md), [lab/022](../../lab/022-container-venv/README.md)) | root-owned `/opt/venv` in the image (a `uv.lock` change needs an image rebuild, ending sessions) / user-owned (chowned at build, or under `$HOME`, outside the checkout) | **User-owned, outside the checkout**: dependency changes become session-preserving updates (WEB-36). Either way `UV_PROJECT_ENVIRONMENT` is set and nothing runs `uv` without it |
| **D10** | **A checkout outside `$HOME`** ([lab/008](../../lab/008-session-mount-sources/README.md)) | unsupported (install.sh refuses) / root's unit mounts it at its own path too | **Unsupported**: README already puts it under `$HOME`, and the broker's roots refuse it today anyway. Supporting it would also change the broker's roots |
| **D11** | **Pin apt versions in the host image?** ([lab/021](../../lab/021-host-image/README.md)) | base digest only / snapshot.debian.org pins | **Snapshot pins** if the web UI's "image changed?" check compares digests; else base digest only |
| **D8** | **Option B** (per-service containers) instead | — | **No**, unless per-service limits or images become requirements |

Contradictions found: **none between requirements.** One tension within the spec: SVC-38's
"in a systemd scope of its own" states the mechanism, not just the guarantee. The guarantee
("a restart ends no session") can be kept without systemd, so the rewording is a change of
mechanism, not of behaviour. WEB-36 ("an update cuts no session") is the one behaviour (narrowed by D9 to Node, tool or base-image changes when the venv is user-owned) that A′
cannot fully keep: image updates do cut sessions. That needs the user's choice: accept with a
warning, or keep image changes out of the web UI's update.
