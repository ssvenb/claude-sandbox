"""A plugin's host side in Python (src/interfaces/plugin/host/api.py, plugins.py): its plugin.py's
register(api), its hooks in the run's real host stage (the driver interface's stages.py, in the
sandbox service's Stage: this process) beside the agent's agent.py, and the helpers it is handed
(PLG-21)."""
import json
import os
import signal
import sys
import textwrap

import pytest

from common.host import Die
from interfaces.agent.host import agents
from interfaces.driver.host import runs, stages
from interfaces.plugin.host import api, plugins
from services.sandbox.host.stage import Stage
from support import stages as support_stages


@pytest.fixture
def host(sb, monkeypatch):
    """`host(plugins={name: {"json": manifest, "py": plugin.py}}, agent_py=text, config=…, **env)`:
    the run's host stages over those plugins (all enabled, in priority order) and an agent "a" whose
    agent.py is `agent_py` (none: no agent.py), as run.sh has them (stages.host_stages): its Stage,
    not finished yet. Where they refuse, the refusal is said as run.sh says it, the stage finished
    and the Die raised; anything else raised finishes it too. `host.log` is a file the hooks may
    write to (LOG in their environment)."""
    root, agent = sb.tmp / "plugins", sb.tmp / "agents/a"
    agent.mkdir(parents=True)
    (agent / "agent.json").write_text("{}")
    log = sb.tmp / "log"
    monkeypatch.setenv("LOG", str(log))  # where the hooks write (the stage's environment has it too)
    sb.roots(plugins_dir=root, agents_dir=sb.tmp / "agents")  # the checkout's, for this test (SEC-28)

    def run(plugins_=None, agent_py=None, config=None, **env):
        for name, files in (plugins_ or {}).items():
            (root / name).mkdir(parents=True, exist_ok=True)
            (root / name / "plugin.json").write_text(json.dumps(files.get("json", {})))
            if "py" in files:
                (root / name / "plugin.py").write_text(textwrap.dedent(files["py"]))
        if agent_py is not None:
            (agent / "agent.py").write_text(textwrap.dedent(agent_py))
        enabled = plugins.discover(root) if root.is_dir() else []
        stage_env = runs.environ(sb._env({"LOG": log, "AGENT": "a", **env}),
                                 config=config if config is not None else {"plugins": {}}, agent_dir=agent,
                                 enabled=[p.name for p in enabled], resume="0")
        the_agent = agents.resolve_agent(stage_env)
        agent_api = agents.load(the_agent)
        loaded = {p.name: api.load(p, root) for p in enabled if p.python}
        s = Stage(stage_env)
        # The run on the services, as runs.py opens it (a daemon of each started in sb's HOME where a hook needs it).
        made.append((s, support_stages.on_the_service(s, agent_api, loaded)))
        try:
            stages.host_stages(s, the_agent, agent_api, enabled, loaded, root)
        except Die as e:
            print(f"❌ {e}", file=sys.stderr, flush=True)
            s.finish()
            raise
        except BaseException:
            s.finish()
            raise
        return s
    made = []
    run.root, run.log = root, log
    yield run
    for s, services in made:  # its services' daemons stopped, the run closed on them
        try:
            support_stages.finished(s, services)
        except BaseException:  # noqa: BLE001 - finished by the test already, or as it refused
            pass


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


# --- register(api) --------------------------------------------------------------------------------

def test_register_is_handed_the_api_and_what_it_registers_is_kept_in_order(sb):
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text("{}")
    (root / "p/plugin.py").write_text("def a(run): pass\ndef b(run): pass\ndef c(run): pass\n"
                                      "def register(api):\n    api.on_start(a)\n    api.on_start(b)\n"
                                      "    api.after_host_stages(c)\n    api.on_exit(a)\n")
    [p] = plugins.discover(root)
    loaded = api.load(p, root)
    assert p.python and loaded.name == "p"
    assert [f.__name__ for f in loaded.starts] == ["a", "b"]
    assert [f.__name__ for f in loaded.afters] == ["c"] and [f.__name__ for f in loaded.exits] == ["a"]


@pytest.mark.parametrize("source, message", [
    ("def register(api):\n    raise RuntimeError('no App key')\n", "Plugin 'p': register(api) failed: no App key"),
    ("def register(api):\n    api.provide_token('x', 'mint')\n", "Plugin 'p': provide_token 'x' takes a function, not 'mint'."),
    ("def register(api):\n    api.provide_token('a b', print)\n", "Plugin 'p': a token's type is letters, digits"),
    ("def register(api):\n    api.provide_token('x', print)\n    api.provide_token('x', print)\n", "Plugin 'p': provides x tokens twice."),
    ("def register(api):\n    api.provide_token('x', print, gives=1)\n", "Plugin 'p': provide_token 'x' gives takes a function, not 1."),
    ("def register(api):\n    api.provide_token('x', print, answers='host')\n",
     "Plugin 'p': provide_token 'x' answers some of repo, all, granted, host, not 'host'."),
    ("def register(api):\n    api.provide_token('x', print, answers=['repo', 'key'])\n", "Plugin 'p': provide_token 'x' answers some of"),
    ("def register(api):\n    api.on_start('start')\n", "Plugin 'p': on_start takes a function, not 'start'."),
    ("def register(api):\n    api.provide('forge.delete-repo', print)\n",
     "Plugin 'p': provides the operation 'forge.delete-repo', which its manifest's `operations` does not declare"),  # PLG-57
    ("def register(api):\n    api.provide('forge.merge', print)\n",  # PLG-55: the core declares none
     "Plugin 'p': provides the operation 'forge.merge', which its manifest's `operations` does not declare"),
    ("def register(api):\n    api.source('s', 60, print)\n    api.events('s', print)\n",  # PLG-57
     "Plugin 'p': attaches an events function to the source 's', for which its manifest's `events` declares no events."),
    ("def register(api) oops\n", "Plugin 'p': register(api) failed: "),
    ("raise KeyError('x')\n", "Plugin 'p': register(api) failed: 'x'"),
    ("x = 1\n", "Plugin 'p': its plugin.py has no register(api)."),
])
def test_a_register_that_fails_stops_the_run_naming_the_plugin_and_why(sb, source, message):
    """PLG-16."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text("{}")
    (root / "p/plugin.py").write_text(source)
    with pytest.raises(Die) as e:
        api.load(plugins.discover(root)[0], root)
    assert str(e.value).startswith(message)


def test_a_provided_operation_is_an_action_of_its_name_and_listed_as_provided(sb):
    """PLG-55, PLG-56: api.provide registers the function as the plugin's action of the operation's name."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    declared = {"takes": {"name": "string"}, "answers": {"created": "boolean"}}
    (root / "p/plugin.json").write_text(json.dumps({"operations": {"forge.create-branch": declared, "forge.merge": declared}}))
    (root / "p/plugin.py").write_text("def make(view, arg):\n    return arg\n"
                                      "def register(api):\n    api.provide('forge.create-branch', make)\n    api.provide('forge.merge', make)\n")
    loaded = api.load(plugins.discover(root)[0], root)
    assert loaded.provides == ["forge.create-branch", "forge.merge"]
    assert sorted(loaded.actions) == ["forge.create-branch", "forge.merge"] and loaded.actions["forge.merge"](None, 1) == 1
    assert loaded.operations == {"forge.create-branch": declared, "forge.merge": declared}
    (root / "p/plugin.py").write_text("def register(api):\n    api.provide('forge.merge', 'merge')\n")
    with pytest.raises(Die, match="Plugin 'p': action 'forge.merge' takes a function"):
        api.load(plugins.discover(root)[0], root)


def test_an_events_function_is_attached_to_a_source_its_manifest_declares_events_for(sb):
    """PLG-69, PLG-57: api.events on a declared source it registers; one it does not register is refused
    (in either order), as is a second one on the same source, or one that is no function."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text(json.dumps({"events": {"s": ["p.x"], "ghost": ["p.y"]}}))
    found = "def found(previous, current):\n    return []\n"
    (root / "p/plugin.py").write_text(found + "def register(api):\n    api.events('s', found)\n    api.source('s', 60, print)\n")
    loaded = api.load(plugins.discover(root)[0], root)
    assert list(loaded.event_fns) == ["s"] and loaded.declared_events == {"s": ["p.x"], "ghost": ["p.y"]}
    for body, why in (("api.source('s', 60, print)\n    api.events('ghost', found)",
                       "Plugin 'p': attaches an events function to the source 'ghost', which it does not register."),
                      ("api.source('s', 60, print)\n    api.events('s', found)\n    api.events('s', found)",
                       "Plugin 'p': attaches an events function to the source 's' twice."),
                      ("api.source('s', 60, print)\n    api.events('s', 'found')",
                       "Plugin 'p': events of source 's' takes a function")):
        (root / "p/plugin.py").write_text(found + f"def register(api):\n    {body}\n")
        with pytest.raises(Die) as e:
            api.load(plugins.discover(root)[0], root)
        assert str(e.value).startswith(why), str(e.value)


@pytest.mark.parametrize("manifest", [
    {"operations": []}, {"operations": {"o": {"takes": {"x": "str"}}}}, {"operations": {"o": {"gives": {}}}},
    {"operations": {"o": "x"}}, {"events": ["p.x"]}, {"events": {"s": "p.x"}}, {"events": {"s": [""]}},
])
def test_a_manifests_operations_or_events_not_of_their_shape_is_a_malformed_manifest(sb, manifest):
    """PLG-68: {name: {takes, answers}} of JSON types; {source: [event name, …]}."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text(json.dumps(manifest))
    with pytest.raises(Die, match="Malformed manifest"):
        plugins.discover(root)


@pytest.mark.parametrize("files", [["plugin.py", "host.sh"], ["plugin.py", "web.sh"], ["host.sh"], ["web.sh"]])
def test_a_plugin_with_a_bash_host_side_is_refused_naming_the_file(sb, files):
    """PLG-39: refused once it would run, with or without a plugin.py; one switched off is
    nobody's concern."""
    root = sb.tmp / "plugins"
    (root / "old").mkdir(parents=True)
    (root / "old/plugin.json").write_text("{}")
    for f in files:
        (root / "old" / f).write_text("def register(api): pass\n" if f == "plugin.py" else "")
    sb.roots(plugins_dir=root)
    project = type("P", (), {"config_file": "p.json", "config": {}, "plugin_setting": lambda self, p, k: "1" if k == "enabled" else ""})()
    with pytest.raises(Die) as e:
        plugins.resolve(plugins.discover(root), {}, project, "claude")
    bash = files[-1]
    assert str(e.value) == (f"Plugin 'old' has a {bash} (plugins/old/{bash}), which the sandbox does not run: "
                            "a plugin's host side is its plugin.py.")
    project.plugin_setting = lambda p, k: ""
    assert plugins.resolve(plugins.discover(root), {}, project, "claude") == []


# --- the host stage --------------------------------------------------------------------------------

AGENT_LOGS = """
import os
def note(text):
    return lambda run: open(os.environ["LOG"], "a").write(text + "\\n")
def register(api):
    api.on_home(note("home"))
    api.on_start(note("agent"))
"""


def test_host_stages_run_by_priority_then_name(host):
    """PLG-18: lower priority first, ties by name; the agent's around them; a plugin without a
    plugin.py has none."""
    py = 'import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(run.name + "\\n"))\n'
    s = host({"d": {"json": {"priority": 30}, "py": py}, "c": {"json": {"priority": 20}, "py": py},
              "b": {"json": {"priority": 20}, "py": py}, "a": {"json": {"priority": 40}, "py": py},
              "e": {"json": {"priority": 10}, "py": py}, "bare": {"json": {"priority": 10}}},
             agent_py=AGENT_LOGS)
    assert lines(host.log) == ["home", "e", "b", "c", "d", "a", "agent"]
    s.finish()


def test_every_plugin_py_of_a_run_runs_in_the_runs_own_process(host):
    """SEC-29: the run's plugins together, in the process that holds its stage (this one here)."""
    py = 'import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(f"{os.getpid()}\\n"))\n'
    host({"a": {"py": py}, "b": {"py": py}}).finish()
    assert lines(host.log) == [str(os.getpid())] * 2


PY_HELPERS = '''
def register(api):
    api.on_start(start)
def start(run):
    run.pass_env("SET", "EMPTY", "UNSET")
    run.pass_value("COMPUTED", "a b\\nc")
    run.pass_feature("tun")
    run.pass_mount(run.env["MOUNTED"], "/data", "ro")
    run.pass_mount(run.env["MOUNTED"], "/rw")
    run.pass_port(3000)
    run.pass_port(8080, 18080, "0.0.0.0")
    run.pass_build_arg("EXTRA", "x y")
    run.sibling_pass(run.pass_value, "ONLY_SIBLINGS", "1")
    run.sibling_pass("pass_env", "SET")
'''
def test_a_plugin_pys_helpers_hand_the_sandbox_and_a_sibling_what_they_say(host, sb):
    """PLG-21: one spec, whose entries are their owner's as a sibling takes them (plugin_spec,
    plugin_siblings)."""
    take = ('import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(\n'
            '        " ".join(run.plugin_siblings()) + "\\n" + "|".join(run.plugin_spec("a")) + "\\n"))\n')
    mounted = sb.tmp / "data"
    mounted.mkdir()
    s = host({"a": {"json": {"priority": 10, "sibling": True}, "py": PY_HELPERS},
              "b-take": {"json": {"priority": 30}, "py": take}},
             SET="value", EMPTY="", MOUNTED=mounted)
    assert s.spec.entries == [
        "env:SET=value", "env:COMPUTED=a b\nc", "feature:tun", f"mount:ro:/data:{mounted}", f"mount:rw:/rw:{mounted}",
        "port:3000::127.0.0.1", "port:8080:18080:0.0.0.0"]
    assert s.spec.build == ["--build-arg", "EXTRA=x y"]
    assert lines(host.log) == ["a", "env:ONLY_SIBLINGS=1|env:SET=value"]
    s.finish()


HOME_PY = """
def home(run):
    run.pass_mount(run.env["HOME_DIR"], "/home/node/.claude")
    run.pass_value("AGENT_HOME_SET", 1)
def register(api):
    api.on_home(home)
    api.on_start(lambda run: run.pass_value("NOT_HOME", 1))
"""


@pytest.mark.parametrize("home_py, spec", [
    (HOME_PY, ["mount:rw:/home/node/.claude:{home}", "env:AGENT_HOME_SET=1"]),
    (None, []),  # an agent without a home stage hands a sibling nothing of it
])
def test_a_plugin_pys_agent_home_spec_is_what_the_agents_home_stage_handed_the_sandbox(host, sb, home_py, spec):
    """PLG-21: the agent service's home spec, for a container of the run's beside the sandbox
    (dev-server's demo, DEV-66): through the run's context; the agent's host stage's is not its home."""
    home = sb.tmp / "agent-home"
    home.mkdir()
    py = 'import json, os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(json.dumps(run.agent_home_spec())))\n'
    s = host({"p": {"py": py}}, agent_py=home_py, HOME_DIR=home)
    assert json.loads(host.log.read_text()) == [e.replace("{home}", str(home)) for e in spec]
    s.finish()


def test_a_plugin_pys_config_is_its_own_section_any_json_value_or_the_default(host):
    """CFG-14: plugin_config, a jq filter relative to .plugins["<plugin>"]."""
    py = '''
        import json, os
        def register(api):
            api.on_start(start)
        def start(run):
            got = [run.config(".host", "github.com"), run.config(".routes"), run.config(".n"), run.config(".off", True),
                   run.plugin_config(".missing"), run.config(".routes | length"), run.config()]
            open(os.environ["LOG"], "a").write(json.dumps(got) + "\\n")
        '''
    config = {"plugins": {"p": {"routes": [{"name": "a"}], "n": 3, "off": False}, "other": {"host": "theirs"}}}
    host({"p": {"py": py}}, config=config).finish()
    assert json.loads(host.log.read_text()) == ["github.com", [{"name": "a"}], 3, False, None, 1,
                                                {"routes": [{"name": "a"}], "n": 3, "off": False}]


def test_a_plugin_pys_run_has_the_stages_environment_and_its_own_name(host, sb):
    py = '''
        import json, os
        def register(api):
            api.on_start(lambda run: open(os.environ["LOG"], "a").write(json.dumps(
                [run.name, str(run.dir), run.env["PLUGIN_NAME"], run.env["PLUGIN_DIR"], run.env["RUN_ID"],
                 run.env["WORKSPACE_MIRRORS"], run.env["WORKSPACE_MIRROR"], run.env["MINE"]]) + "\\n"))
        '''
    host({"p": {"py": py}}, MINE="x").finish()
    root = str(host.root / "p")
    assert json.loads(host.log.read_text()) == ["p", root, "p", root, "abc123", str(sb.home / ".agent-workspaces"), "", "x"]


def test_a_plugin_pys_workspace_mirror_is_the_runs_one_whoever_asked_first(host, sb):
    py = 'import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(run.workspace_mirror() + "\\n"))\n'
    s = host({"a": {"json": {"priority": 10}, "py": py}, "b": {"json": {"priority": 20}, "py": py}})
    first, second = lines(host.log)
    assert first == second == str(sb.home / ".agent-workspaces/repo-20260102-abc123")
    assert [e for e in s.spec.entries if e.startswith("mount:")] == [f"mount:rw:/workspace:{first}"]
    s.finish()
    assert not os.path.exists(first)  # removed with the run


def test_a_plugin_pys_services_are_the_services_own(host, monkeypatch):
    """credential_proxy_serve and delegation_serve are the services' (here: stand-ins of them),
    handed the plugin's run (its helpers, who it is) and what it asked for; agent_auth_provide is
    what the agent's host hooks then hear (agent_auth_provided)."""
    asked = []
    monkeypatch.setattr(api.credproxy, "credential_proxy_serve",
                        lambda helpers, *a: asked.append(("proxy", helpers.who, *a)) or "/tmp/p")
    monkeypatch.setattr(api.delegation, "delegation_serve", lambda helpers, *a: asked.append(("delegation", helpers.who, *a)))
    py = '''
        import os
        def register(api):
            api.on_start(start)
        def start(run):
            d = run.credential_proxy_serve("mine", [{"name": "r", "port": 1}])
            run.delegation_serve(max_sessions=2, roles=["a", "b"], how_to_start="start it")
            run.delegation_serve()
            run.agent_auth_provide()
            open(os.environ["LOG"], "a").write(d + "\\n")
        '''
    agent_py = 'import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(str(run.agent_auth_provided())))\n'
    host({"p": {"py": py}}, agent_py=agent_py).finish()
    assert lines(host.log) == ["/tmp/p", "True"]
    assert asked == [("proxy", "Plugin 'p'", "mine", [{"name": "r", "port": 1}]),
                     ("delegation", "Plugin 'p'", 2, ["a", "b"], "start it"), ("delegation", "Plugin 'p'", None, None, None)]


def test_a_plugin_pys_sandbox_docker_is_the_services(host, sb):
    py = '''
        import os
        def register(api):
            api.on_start(lambda run: open(os.environ["LOG"], "a").write(run.sandbox_docker("spec", ["env:A=x:y=z", "feature:kvm"])))
        '''
    host({"p": {"py": py}}).finish()
    assert json.loads(host.log.read_text()) == {"env": {"A": "x:y=z"}, "features": ["kvm"], "mounts": [], "ports": []}


def test_the_later_hooks_run_in_the_order_they_were_registered_the_agents_among_the_plugins(host):
    """PLG-19, PLG-20: after_host_stages before the stage is done, on_exit once it is finished; a
    plugin.py's (registered by register(api) in its turn, or by its hooks) among the agent's
    (registered in its home turn, or by its hooks)."""
    py = '''
        import os
        def note(text):
            return lambda *_: open(os.environ["LOG"], "a").write(text + "\\n")
        def register(api):
            api.after_host_stages(note("py-after"))
            api.on_exit(note("py-exit"))
            api.on_start(lambda run: (run.after_host_stages(note("py-after-2")), run.on_exit(note("py-exit-2"))))
        '''
    agent_py = '''
        import os
        def note(text):
            return lambda *_: open(os.environ["LOG"], "a").write(text + "\\n")
        def register(api):
            api.after_host_stages(note("home-after"))
            api.on_exit(note("home-exit"))
            api.on_start(lambda run: (run.after_host_stages(note("host-after")), run.on_exit(note("host-exit"))))
        '''
    s = host({"b": {"json": {"priority": 20}, "py": py}}, agent_py=agent_py)
    assert lines(host.log) == ["home-after", "py-after", "py-after-2", "host-after"]
    s.finish()
    assert lines(host.log)[4:] == ["home-exit", "py-exit", "py-exit-2", "host-exit"]


AGENT_EXIT = 'import os\ndef register(api):\n    api.on_exit(lambda run: open(os.environ["LOG"], "a").write("agent-exit\\n"))\n'


@pytest.mark.parametrize("hook, message, ran", [
    ("api.on_start(lambda run: run.die('no key for x'))", "❌ Plugin 'p': no key for x", []),
    ("api.on_start(lambda run: {}['missing'])", "❌ Plugin 'p': 'missing'", []),
    ("api.on_start(lambda run: run.pass_feature('privileged'))", "❌ Plugin 'p' wants the feature 'privileged'", []),
    ("api.after_host_stages(lambda run: 1 / 0)", "❌ Plugin 'p': division by zero", ["z"]),
    ("api.on_start(lambda run: run.after_host_stages(lambda: run.die('late')))", "❌ Plugin 'p': late", ["z"]),
])
def test_a_hook_that_raises_or_dies_stops_the_run_naming_the_plugin_and_the_exit_hooks_run(host, capfd, hook, message, ran):
    """PLG-22, PLG-20: an on_start hook's failure ends the host stage there (z never runs), an
    after_host_stages hook's once every stage ran."""
    py = f'import os\ndef register(api):\n    api.on_exit(lambda run: open(os.environ["LOG"], "a").write("py-exit\\n"))\n    {hook}\n'
    with pytest.raises(Die):
        host({"p": {"json": {"priority": 20}, "py": py},
              "z": {"json": {"priority": 30}, "py": 'def register(api):\n    api.on_start(lambda run: open(run.env["LOG"], "a").write("z\\n"))\n'}},
             agent_py=AGENT_EXIT)
    assert message in capfd.readouterr().err
    assert lines(host.log) == [*ran, "agent-exit", "py-exit"]


def test_an_exit_hook_that_raises_is_said_and_the_others_run(host, capfd):
    py = '''
        import os
        def register(api):
            api.on_exit(lambda run: 1 / 0)
            api.on_exit(lambda run: open(os.environ["LOG"], "a").write("after it\\n"))
        '''
    host({"p": {"py": py}}).finish()
    assert lines(host.log) == ["after it"] and "⚠️  p: its exit hook failed: division by zero" in capfd.readouterr().err


# The interrupted hook: the run's process gets the signal while one of its hooks runs (a Ctrl-C, the
# web UI's SIGHUP to the session's process group), which raises there (run.sh's handler: SystemExit;
# Python's for SIGINT: KeyboardInterrupt).
INTERRUPTED = '''
import os, signal, time
def interrupted(run):
    os.kill(os.getpid(), signal.{sig})
    time.sleep(30)
def register(api):
    api.{hook}(interrupted)
'''


@pytest.mark.parametrize("sig", ["SIGHUP", "SIGINT", "SIGTERM"])
@pytest.mark.parametrize("hook", ["on_start", "after_host_stages"])
def test_a_signal_during_a_plugin_pys_hook_still_runs_every_exit_hook(host, sb, sig, hook):
    """PLG-20, PLG-41: the hook is cut short at once, and every exit hook runs, the agent's too."""
    before = {each: signal.getsignal(each) for each in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
    runs.take_signals()  # as runs.main has them
    try:
        exit_py = 'def register(api):\n    api.on_exit(lambda run: open(run.env["LOG"], "a").write("py-exit-" + run.name + "\\n"))\n'
        with pytest.raises((KeyboardInterrupt, SystemExit)):
            host({"b": {"json": {"priority": 20}, "py": exit_py}, "c": {"json": {"priority": 30}, "py": exit_py},
                  "d": {"json": {"priority": 40}, "py": INTERRUPTED.replace("{sig}", sig).replace("{hook}", hook)}},
                 agent_py=AGENT_EXIT)
        assert lines(host.log) == ["agent-exit", "py-exit-b", "py-exit-c"]
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)


def test_a_plugin_pys_later_hooks_see_the_workspace_mirror_as_it_is_then(host, sb):
    """Regression: run.env was the plugin's turn's, so a mirror a later plugin asked for was ""
    in its after_host_stages and on_exit hooks (registered by register(api), or by a hook)."""
    py = '''
        def register(api):
            api.after_host_stages(lambda run: note(run, "after"))
            api.on_exit(lambda run: note(run, "exit"))
            api.on_start(lambda run: (note(run, "start"), run.on_exit(lambda: note(run, "exit-2"))))
        def note(run, when):
            open(run.env["LOG"], "a").write(f"{when}={run.env['WORKSPACE_MIRROR']}\\n")
        '''
    mirror = 'def register(api):\n    api.on_start(lambda run: run.workspace_mirror())\n'
    s = host({"a": {"json": {"priority": 10}, "py": py}, "b": {"json": {"priority": 20}, "py": mirror}})
    s.finish()
    mirror = sb.home / ".agent-workspaces/repo-20260102-abc123"
    assert lines(host.log) == ["start=", f"after={mirror}", f"exit={mirror}", f"exit-2={mirror}"]


# --- the credentials service, as the plugin of the run (PLG-21, CRED-02, CRED-03, CRED-11) -----------

class FakeService:
    """The credentials service as a run's hooks reach it: who asked what ([identity, op, args…])."""
    asked: list = []

    def __init__(self, token, env):
        self.identity = token.rsplit(".", 1)[0]
        self.client = type("C", (), {"token": token})()

    def put(self, name, data):
        FakeService.asked.append([self.identity, "put", name, data])

    def remove(self, name):
        FakeService.asked.append([self.identity, "remove", name])

    def token(self, kind, which="repo"):
        FakeService.asked.append([self.identity, "token", kind, which])
        return None if kind == "none" else f"{kind}-{which}"

    def has_token(self, kind):
        FakeService.asked.append([self.identity, "has_token", kind])
        return kind == "x"


def test_a_hooks_credentials_and_tokens_are_the_credentials_services_as_its_plugin_or_agent(host, monkeypatch):
    """PLG-21: put_credential, remove_credential, token, has_token ask the credentials service as
    `plugin:<name>@<run>` (the agent's hooks as `agent:<name>@<run>`), the run opened there first
    (api.OPEN); token_fd hands the plugin's token on a descriptor (SVC-32)."""
    FakeService.asked = []
    monkeypatch.setattr(api, "Credentials", FakeService)
    monkeypatch.setattr(api, "sign", lambda identity, env=None: identity + ".mac")
    py = """
        import json, os
        def register(api):
            api.on_start(start)
        def start(run):
            run.put_credential("k", "v")
            run.remove_credential("k")
            fd = run.token_fd()
            open(os.environ["LOG"], "a").write(json.dumps([run.token("x"), run.token("none"), run.token("x", "all"),
                                                           run.has_token("x"), os.read(fd, 100).decode()]) + "\\n")
            os.close(fd)
        """
    agent_py = 'def register(api):\n    api.on_start(lambda run: run.put_credential("a", "b"))\n'
    opened = []
    orig = stages.host_stages

    def with_opener(stage, *a, **k):
        stage.spec.state[api.OPEN] = lambda: opened.append(1)
        runs.append(stage.spec.state[api.SERVICE_RUN])
        return orig(stage, *a, **k)
    runs = []
    monkeypatch.setattr(stages, "host_stages", with_opener)
    host({"p": {"py": py}}, agent_py=agent_py).finish()
    [run] = runs  # its id on the services: its RUN_ID and its key's digest
    assert run.startswith("abc123-")
    assert lines(host.log) == [json.dumps(["x-repo", None, "x-all", True, f"plugin:p@{run}.mac"])]
    assert FakeService.asked == [[f"plugin:p@{run}", "put", "k", "v"], [f"plugin:p@{run}", "remove", "k"],
                                 [f"plugin:p@{run}", "token", "x", "repo"], [f"plugin:p@{run}", "token", "none", "repo"],
                                 [f"plugin:p@{run}", "token", "x", "all"], [f"plugin:p@{run}", "has_token", "x"],
                                 [f"agent:a@{run}", "put", "a", "b"]]
    assert len(opened) == len(FakeService.asked) + 1  # before each call, token_fd's too


# --- the plugin data service, as the plugin of the run or its polling job (PLG-53) --------------------

class FakeData:
    """The plugin data service as a plugin's code reaches it: who asked what ([identity, op, args…])."""
    asked: list = []

    def __init__(self, token, env):
        self.identity = token.rsplit(".", 1)[0]

    def __getattr__(self, op):
        def call(*args):
            FakeData.asked.append([self.identity, op, *args])
            return f"{op}-said"
        return call


def test_a_hooks_run_data_is_the_plugin_data_service_as_its_plugin_the_run_opened_there_first(host, monkeypatch):
    """PLG-53: run.data's put, get, list, remove, append and path ask the plugin data service as
    `plugin:<name>@<run>`, the run opened there first (api.DATA_OPEN); token_fd opens it too, for
    the process it starts (the gcp-vm broker's items)."""
    FakeData.asked = []
    monkeypatch.setattr(api, "PluginData", FakeData)
    monkeypatch.setattr(api, "Credentials", FakeService)
    monkeypatch.setattr(api, "sign", lambda identity, env=None: identity + ".mac")
    py = """
        import json, os
        def register(api):
            api.on_start(start)
        def start(run):
            d = run.data
            said = [d.put("run", "k", "v"), d.get("plugin", "k"), d.list("run", "p/"), d.remove("run", "k"),
                    d.append("run", "log", "l"), d.path("run", "k"), d.get("run", "k", run="other")]
            os.close(run.token_fd())
            open(os.environ["LOG"], "a").write(json.dumps(said) + "\\n")
        """
    opened = []
    orig = stages.host_stages

    def with_opener(stage, *a, **k):
        stage.spec.state[api.DATA_OPEN] = lambda: opened.append(1)
        runs.append(stage.spec.state[api.SERVICE_RUN])
        return orig(stage, *a, **k)
    runs = []
    monkeypatch.setattr(stages, "host_stages", with_opener)
    host({"p": {"py": py}}).finish()
    me = f"plugin:p@{runs[0]}"
    assert lines(host.log) == [json.dumps([None, "get-said", "list-said", None, None, "path-said", "get-said"])]
    assert FakeData.asked == [[me, "put", "run", "k", "v", None], [me, "get", "plugin", "k", None],
                              [me, "list", "run", "p/", None], [me, "remove", "run", "k", None],
                              [me, "append", "run", "log", "l", None], [me, "path", "run", "k", None],
                              [me, "get", "run", "k", "other"]]
    assert len(opened) == len(FakeData.asked) + 1  # before each call, token_fd's too


def test_a_views_data_is_the_plugin_data_service_as_the_plugins_polling_job(monkeypatch, tmp_path):
    """PLG-53, DATA-05: view.data asks as `plugin:<name>`, naming a run where it is given."""
    FakeData.asked = []
    monkeypatch.setattr(api, "PluginData", FakeData)
    monkeypatch.setattr(api, "sign", lambda identity, env=None: identity + ".mac")
    view = api.View("p", tmp_path, {"HOME": str(tmp_path)}, "project")
    assert view.data.list("run") == "list-said"
    assert view.data.get("run", "items", run="0a1b2c-00000000") == "get-said"
    assert FakeData.asked == [["plugin:p", "list", "run", None, None], ["plugin:p", "get", "run", "items", "0a1b2c-00000000"]]


@pytest.mark.parametrize("declared, message", [
    ('"Bad Name", 60, m', "Plugin 'p': timed credential 'Bad Name': its name is"),
    ('"t", 59, m', "Plugin 'p': timed credential 't': its interval is 59"),
    ('"t", 60, m, timeout=121', "Plugin 'p': timed credential 't': its timeout is 121"),
    ('"t", 60, "m"', "Plugin 'p': timed credential 't' takes a function"),
    ('"t", 60, m); api.credential("t", 60, m', "Plugin 'p': declares the timed credential 't' twice"),
])
def test_a_timed_credential_out_of_bounds_fails_register_naming_plugin_and_credential(sb, declared, message):
    """PLG-52, CRED-07, PLG-16."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text("{}")
    (root / "p/plugin.py").write_text(f"def m(run):\n    return 'x'\ndef register(api):\n    api.credential({declared})\n")
    [p] = plugins.discover(root)
    with pytest.raises(Die, match=message.replace("(", r"\(").replace(")", r"\)")):
        api.load(p, root)


def test_timed_credentials_are_declared_by_plugins_and_the_agent_and_handed_the_service(sb):
    """PLG-52, CRED-13: what register(api) declares, as open_run hands it (credentials.declarations),
    its providers too (providers_of); two declaring one name stop the run (CRED-08)."""
    from interfaces.driver.host import credentials
    a, b = api.Api("a"), api.Api("b")
    a.credential("x", 60, lambda run: "1")
    a.provide_token("t", lambda r: "t", gives=lambda r: True, answers=("repo", "all"))
    b.credential("y", 3600, lambda run: "2", timeout=5)
    agent = agents.AgentApi("claude", sb.tmp)
    agent.credential("z", 120, lambda run: "3")
    assert credentials.declarations(agent, {"a": a, "b": b}) == [
        {"owner": "plugin:a", "name": "x", "interval": 60, "timeout": 30},
        {"owner": "plugin:b", "name": "y", "interval": 3600, "timeout": 5},
        {"owner": "agent:claude", "name": "z", "interval": 120, "timeout": 30}]
    assert api.providers_of({"a": a, "b": b}) == [{"plugin": "a", "type": "t", "answers": ["repo", "all"], "gives": True}]
    b.credential("x", 60, lambda run: "dup")
    with pytest.raises(Die, match="Plugin 'a' and Plugin 'b' both declare the timed credential 'x'"):
        credentials.check_declarations(credentials.declarations(None, {"a": a, "b": b}))


# --- the jobs the credentials service runs plugin code in (credentials.py) -----------------------------

PROVIDER = """
def mint(request):
    if request.config(".off"):
        return None
    return "-".join([request.type, request.which, str(request.without_role), request.config(".k", "none"),
                     request.env["PLUGIN_NAME"], request.repo or "norepo"])
def minted(run):
    return run.env["PLUGIN_NAME"] + "-" + str(run.config(".k"))
def register(api):
    api.provide_token("x", mint, gives=lambda request: not request.config(".off"), answers=["repo", "all", "granted"])
    api.credential("c", 60, minted)
"""


@pytest.fixture
def job_env(sb, monkeypatch):
    """Plugin "provider" in this checkout (sb.roots), and this process's environment the run's, as a
    job of the credentials service's has it."""
    root = sb.tmp / "plugins"
    (root / "provider").mkdir(parents=True)
    (root / "provider/plugin.json").write_text("{}")
    (root / "provider/plugin.py").write_text(PROVIDER)
    sb.roots(plugins_dir=root)

    def make(config):
        for k, v in {"PROJECT_CONFIG_JSON": json.dumps(config), "REPO_URL": "https://github.com/o/r", "RUN_ID": "abc123"}.items():
            monkeypatch.setenv(k, v)
    return make


def test_the_provide_gives_and_mint_jobs_run_the_plugins_code_in_the_runs_configuration(job_env):
    """CRED-11, CRED-06: a provider's mint handed the run's request (its own section, the core's
    REPO_URL, with a role); its gives; a timed credential's mint handed a JobRun."""
    from interfaces.driver.host import credentials
    job_env({"plugins": {"provider": {"k": "v"}}})
    assert credentials.provide("provider", "x", "all") == {"token": "x-all-False-v-provider-https://github.com/o/r"}
    assert credentials.gives("provider", "x") is True
    assert credentials.mint("plugin", "provider", "c") == "provider-v"
    job_env({"plugins": {"provider": {"off": True}}})
    assert credentials.provide("provider", "x", "repo") is None and credentials.gives("provider", "x") is False
    with pytest.raises(Die, match="provides no y tokens"):
        credentials.provide("provider", "y", "repo")
    with pytest.raises(Die, match="declares no timed credential 'nope'"):
        credentials.mint("plugin", "provider", "nope")


def test_a_jobs_answer_is_one_json_value_and_a_failure_its_complaint_and_status_1(capfd):
    """SVC-46: what the plugin's code prints goes to stderr; the answer alone to stdout."""
    from interfaces.driver.host import credentials

    def noisy():
        print("chatter")
        return {"token": "t"}
    assert credentials.answer_job(noisy) == 0
    out, err = capfd.readouterr()
    assert out == '{"token": "t"}\n' and "chatter" in err
    assert credentials.answer_job(lambda: 1 / 0) == 1
    out, err = capfd.readouterr()
    assert out == "" and err == "division by zero\n"
    assert credentials.run_job(["nope"]) == 2
