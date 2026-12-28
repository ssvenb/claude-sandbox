"""src/interfaces/plugin/host/api.py and src/interfaces/agent/host/agents.py: what runs a plugin's
and an agent's host stages, and what a later plugin takes from an earlier one."""
import json
import textwrap


def plugins_of(root, plugins: dict):
    """{name: (manifest, start)}: each a plugin.py whose on_start runs `start`'s lines (`run` in scope)."""
    for name, (manifest, start) in plugins.items():
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "plugin.json").write_text(json.dumps(manifest))
        body = textwrap.indent(start, "    ")
        (root / name / "plugin.py").write_text(f"def start(run):\n{body}\n    pass\ndef register(api):\n    api.on_start(start)\n")


def test_a_later_plugin_takes_what_an_earlier_one_handed_the_sandbox(sb):
    """plugin_spec: only what that plugin's host stage added; plugin_siblings: the enabled
    ones whose manifest says "sibling": true, once their host stage ran."""
    root = sb.tmp / "plugins"
    sb.roots(plugins_dir=root)  # the checkout's plugins, for this test (SEC-28)
    plugins_of(root, {
        "proxy": ({"sibling": True}, 'run.pass_feature("net_admin")\nrun.pass_value("P", "1")\n'),
        "plain": ({}, 'run.pass_feature("kvm")\n'),
        "taker": ({}, 'print("took", *run.plugin_spec("proxy"))\nprint("siblings", ",".join(run.plugin_siblings()))\n'),
        "late": ({"sibling": True}, 'run.pass_feature("tun")\n')})
    run = sb.staged(plugins="proxy plain taker late").ok()
    assert "took feature:net_admin env:P=1\nsiblings proxy\n" in run.out
    plugins_of(root, {"taker": ({}, 'run.plugin_spec("late")\n')})
    sb.staged(plugins="proxy taker late").dies(
        "Plugin 'taker' wants what 'late' hands the sandbox, but 'late' is not enabled or comes after it.")


def test_a_plugin_may_hand_a_sibling_other_than_what_it_hands_the_sandbox(sb):
    """sibling_pass: once a plugin calls it, a sibling takes only what that plugin handed through
    it (nothing, if it was called without arguments), and the sandbox never gets that."""
    root = sb.tmp / "plugins"
    sb.roots(plugins_dir=root)  # the checkout's plugins, for this test (SEC-28)
    plugins_of(root, {
        "own": ({"sibling": True}, 'run.pass_value("S", "1")\nrun.sibling_pass(run.pass_value, "D", "2")\n'
                                   'run.sibling_pass(run.pass_feature, "tun")\n'),
        "none": ({"sibling": True}, 'run.pass_value("S", "3")\nrun.sibling_pass()\n'),
        "same": ({"sibling": True}, 'run.pass_value("S", "4")\n'),
        "taker": ({}, 'for p in ("own", "none", "same"):\n    print(f"{p}:" + " ".join(run.plugin_spec(p)))\n')})
    run = sb.staged(plugins="own none same taker").ok()
    assert "own:env:D=2 feature:tun\nnone:\nsame:env:S=4\n" in run.out
    assert run.spec == ["env:S=1", "env:S=3", "env:S=4"]


def test_a_plugin_without_a_plugin_py_has_no_host_stage_but_is_still_a_sibling(sb):
    """Its container side alone (a root-init.sh, an agent-init.sh): the host stage hands the sandbox
    nothing of it, and a sibling container still takes its container stages (plugin_siblings)."""
    root = sb.tmp / "plugins"
    sb.roots(plugins_dir=root)  # the checkout's plugins, for this test (SEC-28)
    plugins_of(root, {"a": ({}, 'run.pass_value("A", "1")\nprint("siblings", *run.plugin_siblings(), *run.plugin_spec("bare"))\n')})
    (root / "bare").mkdir()
    (root / "bare/plugin.json").write_text(json.dumps({"sibling": True}))
    run = sb.staged(plugins="bare a").ok()
    assert run.spec == ["env:A=1"] and "siblings bare\n" in run.out


def agent_of(sb, name: str, source: str):
    """An agent under sb.tmp/agents whose agent.py is `source`: the env that runs it."""
    directory = sb.tmp / "agents" / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "agent.json").write_text("{}")
    (directory / "agent.py").write_text(source)
    sb.roots(agents_dir=sb.tmp / "agents")  # the checkout's agents, for this test (SEC-28)
    return {"AGENT": name}


def test_the_agents_home_spec_is_kept_for_a_sibling(sb):
    """What the agent's home hooks handed the sandbox, and that alone, is what a plugin's
    agent_home_spec gives a container beside it."""
    root = sb.tmp / "plugins"
    sb.roots(plugins_dir=root)  # the checkout's plugins, for this test (SEC-28)
    plugins_of(root, {"taker": ({}, 'run.pass_value("BEFORE", "1")\nprint("home", *run.agent_home_spec())\n')})
    env = agent_of(sb, "a", "def register(api):\n    api.on_home(lambda run: run.pass_volume('home/a/abc123', '/home/node'))\n"
                            "    api.on_start(lambda run: run.pass_value('AFTER', '1'))\n")
    run = sb.stage(plugins="taker", home=True, host=True, **env).ok()
    home = "volume:rw:/home/node:home/a/abc123"
    assert run.out == f"home {home}\n" and run.spec == [home, "env:BEFORE=1", "env:AFTER=1"]
    env = agent_of(sb, "bare", "def register(api):\n    pass\n")
    assert sb.stage(plugins="taker", home=True, host=True, **env).ok().out == "home\n"


def test_an_agent_hands_the_runs_other_containers_nothing_itself(sb):
    """No sibling_pass for an agent, and its credential proxy routes are the sandbox's alone."""
    env = agent_of(sb, "a", "def register(api):\n    api.on_start(lambda run: run.sibling_pass(run.pass_value, 'X', '1'))\n")
    sb.stage(host=True, **env).dies("sibling_pass is for a plugin's host stage")
    env = agent_of(sb, "a", "def register(api):\n    api.on_start(lambda run: run.credential_proxy_serve('a', "
                            "[{'name': 'x', 'upstream': 'http://127.0.0.1:9'}]))\n")
    sb.stage(host=True, **env).dies("only a plugin's routes reach the run's other containers")
