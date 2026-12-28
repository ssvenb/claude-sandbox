"""Which of the shipped plugins their settings enable and which a switch (PLG-05), all of them beside one another in a run as a session starts it; how either works: src/interfaces/plugin."""
import json

import pytest
from support.harness import REPO


def ran(done) -> list[str]:
    done.ok()
    return done.plugins


SETTINGS_ENABLED = {"token-auth", "permissions", "virtualization", "project-setup", "upstream-proxy", "vpn"}


def test_PLG_05_these_six_are_enabled_by_their_settings_every_other_plugin_by_its_switch(configured):
    """PLG-05: a run with a setting of every other shipped plugin set (its first) but no switch runs
    none of them (git-workspace and orchestrator among them); each of the six (vpn by a service,
    VPN-01), given only `enabled: true`, is refused for having no switch."""
    shipped = sorted(p.parent.name for p in (REPO / "plugins").glob("*/plugin.json"))
    others = [name for name in shipped if name not in SETTINGS_ENABLED]
    assert others, shipped
    sections = {}
    for name in others:
        settings = json.loads((REPO / f"plugins/{name}/plugin.json").read_text()).get("settings") or []
        project_scoped = [s for s in settings if s.get("scope") in (None, "project") and s.get("type") == "string"]
        if project_scoped:
            sections[name] = {project_scoped[0]["key"]: "set"}
    configured.projects["p"]["plugins"] = sections
    done = configured.run("--project", "p")
    assert "git-workspace" in others and "orchestrator" in others, others
    assert not set(ran(done)) & set(others), done.plugins
    for name in sorted(SETTINGS_ENABLED):
        configured.projects["p"]["plugins"] = {name: {"enabled": True}}
        done = configured.run("--project", "p")
        assert done.returncode != 0 and "no switch" in done.stderr, f"{name}: {done.said}"


@pytest.mark.parametrize("settings", [{"baseBranch": "dev"}, {"branchGuard": False, "userName": "Bot"}])
def test_PLG_05_GW_01_git_workspace_runs_by_its_switch_alone_not_by_its_settings(configured, settings):
    """PLG-05, GW-01: git-workspace's settings set (the project's baseBranch, the group's branchGuard
    and userName) and a repo (CFG-04) but no switch: it does not run; switched on in the project file
    (`enabled: true`), it does, its settings refusing nothing."""
    configured.projects["p"]["repo"] = "https://example.com/r.git"
    for k, v in settings.items():
        where = configured.groups["g"] if k in ("branchGuard", "userName") else configured.projects["p"]
        where.setdefault("plugins", {}).setdefault("git-workspace", {})[k] = v
    assert "git-workspace" not in ran(configured.run("--project", "p"))
    configured.projects["p"].setdefault("plugins", {}).setdefault("git-workspace", {})["enabled"] = True
    assert "git-workspace" in ran(configured.run("--project", "p"))
