"""src/interfaces/plugin/container/plugins.sh and src/interfaces/agent/container/agents.sh: what
runs the plugins' and the agent's container stages, sourced by `sh`, and what they hand the agent
service; then the boot's stages (src/interfaces/driver/container), which say in which order."""
import json
import shutil
import subprocess

from support.harness import REPO, container_lib
from support.standins import AGENTS, AN_AGENT, ANOTHER_AGENT

DRIVER = REPO / "src/interfaces/driver/container"


def test_stages_run_in_the_order_the_host_resolved(sb):
    root = sb.tmp / "plugins"
    for name in ("a", "b", "c"):
        (root / name).mkdir(parents=True)
    for name in ("a", "b"):
        (root / name / "agent-init.sh").write_text(
            f'echo "$PLUGIN_NAME:$PLUGIN_DIR" >>"$AGENT_PROMPT_FILE"\nexport FROM_{name}=1\n')
    run = sb.sh('plugin_run_stage agent-init\necho "a=$FROM_a b=$FROM_b after=${PLUGIN_NAME-unset}"',
                PLUGIN_ROOT=root, ENABLED_PLUGINS="b ghost c a").ok()
    assert run.prompt == f"b:{root}/b\na:{root}/a\n"
    assert run.out == "a=1 b=1 after=unset\n"   # sourced: exports reach the rest of the boot
    assert "⚠️  sandbox: unknown plugin 'ghost'" in run.err


def test_PLUGIN_ROOT_and_AGENT_ROOT_in_the_containers_environment_are_ignored(sb):
    """#384: the shipped interfaces look in /opt/plugins and /opt/agents only, whatever these name."""
    other = sb.tmp / "other"
    (other / "p").mkdir(parents=True)
    (other / "p/agent-init.sh").write_text("echo loaded\n")
    (other / "a").mkdir()
    (other / "a/agent.json").write_text("{}")
    env = sb._env({"SANDBOX_LIB": REPO / "src", "PLUGIN_ROOT": other, "AGENT_ROOT": other,
                   "ENABLED_PLUGINS": "p", "CREDENTIAL_PROXY_ROOT": sb.tmp / "absent"})
    plugin = subprocess.run(["sh", "-c", f'. "{REPO}/src/interfaces/plugin/container/plugins.sh"\n'
                             'plugin_run_stage agent-init'], env=env, capture_output=True, text=True)
    assert "loaded" not in plugin.stdout and "⚠️  sandbox: unknown plugin 'p'" in plugin.stderr
    agent = subprocess.run(["sh", "-c", f'. "{REPO}/src/interfaces/agent/container/agents.sh"'],
                           env={**env, "AGENT": "a"}, capture_output=True, text=True)
    assert agent.returncode == 1 and "no manifest at /opt/agents/a/agent.json" in agent.stderr


def with_a_fragment(sb):
    """Three plugins, of which `hooks` alone has a settings fragment."""
    root = sb.tmp / "plugins"
    for name in ("bare", "hooks", "other"):
        (root / name).mkdir(parents=True)
    (root / "hooks/settings.json").write_text("{}")
    return root


def test_settings_fragments_of_enabled_plugins(sb):
    root = with_a_fragment(sb)
    run = sb.sh("plugin_settings_files", ENABLED_PLUGINS="bare hooks other", PLUGIN_ROOT=root).ok()
    assert run.out == f"{root}/hooks/settings.json\n"
    assert sb.sh("plugin_settings_files", ENABLED_PLUGINS="").ok().out == ""


def test_container_agent_framework(sb):
    run = sb.sh('echo "$AGENT $AGENT_DIR"; agent_meta .managedSettings; agent_run_stage no-such-stage; echo ok').ok()
    assert run.out == f"{AN_AGENT} {AGENTS / AN_AGENT}\n/etc/an-agent/managed-settings.json\nok\n"
    sb.sh("true", AGENT=None).dies("❌ sandbox: no agent is named (AGENT)")
    sb.sh("true", AGENT="nope").dies("❌ sandbox: unknown agent 'nope'")


def test_plugins_hand_their_settings_fragments_to_the_agent_service(sb):
    run = sb.sh('plugin_settings_contribute\necho "[$AGENT_SETTINGS_FRAGMENTS]"', ENABLED_PLUGINS="bare hooks", PLUGIN_ROOT=(root := with_a_fragment(sb))).ok()
    assert run.out == f"[ {root}/hooks/settings.json]\n"
    assert sb.sh('plugin_settings_contribute\necho "[$AGENT_SETTINGS_FRAGMENTS]"', ENABLED_PLUGINS="").ok().out == "[]\n"


def test_the_agent_says_who_it_is_for_the_plugins_that_work_in_its_name(sb):
    """What its manifest says, published through the agent service: no plugin reads the manifest."""
    show = 'echo "$(agent_identity name)|$(agent_identity gitName)|$(agent_identity gitEmail)|$(agent_identity branchPrefix)"'
    for agent in (AN_AGENT, ANOTHER_AGENT):
        git = json.loads((AGENTS / agent / "agent.json").read_text()).get("git", {})
        assert sb.sh(show, AGENT=agent).ok().out == f"{agent}|{git.get('name', '')}|{git.get('email', '')}|{git.get('branchPrefix', '')}\n"
    bare = sb.tmp / "agents/bare"
    bare.mkdir(parents=True)
    (bare / "agent.json").write_text("{}")
    assert sb.sh(show, AGENT="bare", AGENT_ROOT=sb.tmp / "agents").ok().out == "bare|||\n"


def test_the_agents_managed_policy_goes_where_its_manifest_says_or_nowhere(sb):
    agents = sb.tmp / "agents"
    for name, manifest in (("reads", {"managedSettings": str(sb.tmp / "etc/policy.json")}), ("none", {})):
        (agents / name).mkdir(parents=True)
        (agents / name / "agent.json").write_text(json.dumps(manifest))
    fragment = sb.tmp / "f.json"
    fragment.write_text('{"env": {"FROM": "plugin"}}')
    sb.sh(f'agent_settings_add "{fragment}"\nagent_settings_install', AGENT="reads", AGENT_ROOT=agents).ok()
    assert json.loads((sb.tmp / "etc/policy.json").read_text())["env"]["FROM"] == "plugin"
    sb.sh("agent_settings_install", AGENT="none", AGENT_ROOT=agents).ok()
    assert not (sb.tmp / "etc/none").exists() and list((sb.tmp / "etc").iterdir()) == [sb.tmp / "etc/policy.json"]


def test_the_agent_stage_opens_with_the_roles_briefing_and_the_proxied_routes(sb, short_tmp):
    """agent_stage_open: a fresh briefing, the role's first, then what the credential proxy says of
    the routes there are (a route of the agent's own, brief 0, has its port but is not told of)."""
    inst = short_tmp / "a-plugin"
    inst.mkdir()
    (inst / "routes").write_text("8081 api 1\n8082 model 0\n")
    forward = sb.tmp / "forward.py"
    forward.write_text(f'#!/bin/sh\necho "$*" >{sb.tmp}/forwarded\n')
    forward.chmod(0o755)
    run = sb.sh('agent_stage_open "Be careful."\ncat "$AGENT_PROMPT_FILE"', CREDENTIAL_PROXY_ROOT=short_tmp, CREDENTIAL_PROXY_FORWARD=forward).ok()
    briefing = run.out[run.out.index("Be careful."):]
    assert briefing.startswith("Be careful.\n\n## Proxied upstreams\n") and "- `api` at http://127.0.0.1:8081\n" in briefing
    assert "model" not in briefing and briefing.endswith("not from the upstream.\n")
    assert (sb.tmp / "forwarded").read_text().split()[2:] == ["8081=a-plugin/api", "8082=a-plugin/model"]
    assert run.prompt == ""  # the briefing it opened, not one that was there
    assert sb.sh('agent_stage_open\ncat "$AGENT_PROMPT_FILE"', CREDENTIAL_PROXY_ROOT=sb.tmp / "absent").ok().out == ""


def test_the_agent_is_launched_with_the_finished_briefing(sb):
    agents = sb.tmp / "agents"
    (agents / "a").mkdir(parents=True)
    (agents / "a/agent.json").write_text("{}")
    (agents / "a/launch.sh").write_text('echo "launched with [$AGENT_PROMPT] by ${AGENT_LAUNCH_CMD:-itself}, file ${AGENT_PROMPT_FILE:-gone}"\n')
    run = sb.sh('agent_briefing_open "role"\nagent_brief "plugin"\nagent_launch_wrap wrapper\nagent_stage_launch', AGENT="a", AGENT_ROOT=agents).ok()
    assert run.out == "launched with [role\nplugin] by wrapper, file gone\n"


# --- src/interfaces/driver/container: the boot's stages, in order ---------------------------------

def boot(sb, stage, **env):
    """A boot stage as layer 2 sources it, over two stand-in plugins and a stand-in agent that log
    what runs; /workspace is a directory of the test's."""
    plugins, agents, log = sb.tmp / "plugins", sb.tmp / "agents", sb.tmp / "log"
    for name in ("one", "two"):
        (plugins / name).mkdir(parents=True, exist_ok=True)
        for script in ("root-init", "agent-init"):
            (plugins / name / f"{script}.sh").write_text(f'echo "{script} $PLUGIN_NAME" >>{log}\nagent_brief "{script} of $PLUGIN_NAME"\n')
    (plugins / "two/settings.json").write_text('{"env": {"FROM": "two"}}')
    (agents / "a").mkdir(parents=True, exist_ok=True)
    (agents / "a/agent.json").write_text(json.dumps({"managedSettings": str(sb.tmp / "policy.json")}))
    (agents / "a/agent-init.sh").write_text(f'echo "agent-init of the agent" >>{log}\n')
    (agents / "a/launch.sh").write_text(f'echo "launch in $PWD, ROLE_BRIEFING ${{ROLE_BRIEFING-unset}}" >>{log}\nprintf "%s" "$AGENT_PROMPT" >{sb.tmp}/briefing\n')
    (sb.tmp / "work").mkdir(exist_ok=True)
    script = (DRIVER / f"{stage}.sh").read_text().replace("/workspace", f"{sb.tmp}/work")
    done = subprocess.run(["sh", "-c", f"set -e\n{script}"], capture_output=True, text=True,
                          env=sb._env({"SANDBOX_LIB": container_lib(sb.tmp, plugins, agents), "AGENT": "a",
                                       "ENABLED_PLUGINS": "two one", "CREDENTIAL_PROXY_ROOT": sb.tmp / "absent", **env}))
    assert done.returncode == 0, done.stderr
    return log.read_text().splitlines()


def test_the_root_stage_runs_the_plugins_then_composes_the_agents_policy(sb):
    assert boot(sb, "root-stage") == ["root-init two", "root-init one"]
    assert json.loads((sb.tmp / "policy.json").read_text())["env"]["FROM"] == "two"


def test_the_agent_stage_runs_the_agent_then_the_plugins_then_launches_it_briefed(sb):
    """The role's briefing, the agent's own stage, the plugins' in the order the host resolved, and
    the launch in /workspace with everything the plugins said."""
    assert boot(sb, "agent-stage", ROLE_BRIEFING="The role.") == [
        "agent-init of the agent", "agent-init two", "agent-init one", f"launch in {sb.tmp}/work, ROLE_BRIEFING unset"]
    assert (sb.tmp / "briefing").read_text() == "The role.\nagent-init of two\nagent-init of one"
    boot(sb, "agent-stage")
    assert (sb.tmp / "briefing").read_text() == "agent-init of two\nagent-init of one"  # no role, no line of its own


def test_the_agent_stage_starts_an_empty_repo_where_no_repo_is_named(sb):
    """CFG-05: the core's, before any plugin; with a repo named, /workspace is left to the plugins."""
    boot(sb, "agent-stage")
    assert subprocess.run(["git", "-C", sb.tmp / "work", "symbolic-ref", "--short", "HEAD"], capture_output=True, text=True).stdout == "main\n"
    assert subprocess.run(["git", "-C", sb.tmp / "work", "remote"], capture_output=True, text=True).stdout == ""
    shutil.rmtree(sb.tmp / "work")
    boot(sb, "agent-stage", REPO_URL="https://github.com/acme/app.git")
    assert not (sb.tmp / "work/.git").exists()
