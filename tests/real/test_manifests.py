"""What the manifests of the plugins and the agents there are say beside one another."""
import json

from support.harness import REPO

from interfaces.driver.host import installer


def test_the_plugins_run_by_their_settings_are_those_with_settings_to_say_so():
    """The authentication methods run once a project group or a role sets them up; permissions, Docker
    and KVM, project setup, the proxy and the VPNs once one of their settings is set (a switch on, a
    route, a service): none of them has a switch of its own. Git workspace has one (GW-01, PLG-05)."""
    by = {p.parent.name for p in REPO.glob("plugins/*/plugin.json") if json.loads(p.read_text()).get("enabledBy") == "settings"}
    assert by == {"token-auth", "permissions", "virtualization", "project-setup", "upstream-proxy", "vpn"}
    for name in by:
        assert json.loads((REPO / f"plugins/{name}/plugin.json").read_text())["settings"], name


def test_which_agent_takes_a_model_and_an_effort():
    """SET-57, SET-77: what of these the sandbox lets a role set for a project group whose agent it is."""
    takes = {p.parent.name: json.loads(p.read_text()).get("takes", []) for p in (REPO / "agents").glob("*/agent.json")}
    assert takes == {"claude": ["model", "effort"], "copilot": [], "deepseek": ["model"]}


def test_the_drivers_here_declare_what_they_want_installed():
    """INST-76, INST-57, WEB-336, WEB-16: the manifests as the installers read them."""
    drivers = {d.name: d for d in installer.load(REPO)}
    assert sorted(drivers) == ["cli", "orchestrator", "web"]
    cli, orchestrator, web = drivers["cli"], drivers["orchestrator"], drivers["web"]
    assert [(it["name"], f"{REPO}/drivers/cli/{it['command']}") for it in cli.get("launchers")] == [
        ("claude-sandbox", f"{REPO}/drivers/cli/../../run.sh")]
    assert cli.get("flags") == orchestrator.get("flags") == orchestrator.get("launchers") == web.get("launchers") == []
    its = {f["name"]: f for f in web.get("flags")}
    assert {name for name, f in its.items() if f["repeat"]} == {"--allow-host", "--sign-in-flag"} and all(f["option"].startswith("web.") and f["help"] for f in its.values())
    assert its["--bind"]["excludes"] == ["--sign-in"] and its["--sign-in"]["excludes"] == ["--bind"]
    assert not list(REPO.glob("drivers/*/setup.sh")), "a hook, which no driver needs any more"
