"""A plugin's host side in Python (src/interfaces/plugin/host/api.py, plugins.py): its plugin.py's
register(api), its hooks in the run's real host stage (stage.sh, held by stage.py) beside the
agent's, and the helpers it is handed (PLG-21)."""
import json
import os
import textwrap
from pathlib import Path

import pytest

from common.host import Die
from interfaces.driver.host import runs
from interfaces.plugin.host import api, plugins
from services.sandbox.host import stage


@pytest.fixture
def host(sb, monkeypatch):
    """`host(plugins={name: {"json": manifest, "py": plugin.py}}, agent={file: text},
    config=…, **env)`: the run's host stage over those plugins (all enabled, in priority order), as
    run.sh has it: its Stage, the plugin.py ones loaded and handed it. `host.log` is a file the
    scripts may write to (LOG in their environment)."""
    root, agent = sb.tmp / "plugins", sb.tmp / "agent"
    agent.mkdir()
    log = sb.tmp / "log"
    monkeypatch.setenv("LOG", str(log))  # where a plugin.py's hooks write, as the agent's host.sh (the stage's environment)

    def run(plugins_=None, agent_files=None, config=None, **env):
        for name, files in (plugins_ or {}).items():
            (root / name).mkdir(parents=True, exist_ok=True)
            (root / name / "plugin.json").write_text(json.dumps(files.get("json", {})))
            if "py" in files:
                (root / name / "plugin.py").write_text(textwrap.dedent(files["py"]))
        for file, text in (agent_files or {}).items():
            (agent / file).write_text(text)
        enabled = plugins.discover(root)
        stage_env = runs.environ(sb._env({"PLUGIN_ROOT": root, "LOG": log, **env}),
                                 config=config if config is not None else {"plugins": {}}, agent_dir=agent,
                                 enabled=[p.name for p in enabled], resume="0")
        loaded = {p.name: api.load(p, root) for p in enabled if p.python}
        return stage.Stage(runs.STAGE_SH, "host", env=stage_env, callbacks=api.host_callbacks(loaded, root, stage_env))
    run.root, run.log = root, log
    return run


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


@pytest.mark.parametrize("files", [["plugin.py", "host.sh"], ["plugin.py", "web.sh"], ["host.sh"], ["web.sh"]])
def test_a_plugin_with_a_bash_host_side_is_refused_naming_the_file(sb, files):
    """PLG-38, PLG-39: refused once it would run, with or without a plugin.py; one switched off is
    nobody's concern."""
    root = sb.tmp / "plugins"
    (root / "old").mkdir(parents=True)
    (root / "old/plugin.json").write_text("{}")
    for f in files:
        (root / "old" / f).write_text("def register(api): pass\n" if f == "plugin.py" else "")
    project = type("P", (), {"config_file": "p.json", "config": {}, "plugin_setting": lambda self, p, k: "1" if k == "enabled" else ""})()
    with pytest.raises(Die) as e:
        plugins.resolve(plugins.discover(root), {"PLUGIN_ROOT": str(root)}, project, "claude")
    bash = files[-1]
    assert str(e.value) == (f"Plugin 'old' has a {bash} (plugins/old/{bash}), which the sandbox does not run: "
                            "a plugin's host side is its plugin.py.")
    project.plugin_setting = lambda p, k: ""
    assert plugins.resolve(plugins.discover(root), {"PLUGIN_ROOT": str(root)}, project, "claude") == []


# --- the host stage --------------------------------------------------------------------------------

def test_host_stages_run_by_priority_then_name(host):
    """PLG-18: lower priority first, ties by name; the agent's around them; a plugin without a
    plugin.py has none."""
    py = 'import os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(run.name + "\\n"))\n'
    s = host({"d": {"json": {"priority": 30}, "py": py}, "c": {"json": {"priority": 20}, "py": py},
              "b": {"json": {"priority": 20}, "py": py}, "a": {"json": {"priority": 40}, "py": py},
              "e": {"json": {"priority": 10}, "py": py}, "bare": {"json": {"priority": 10}}},
             agent_files={"home.sh": 'echo home >>"$LOG"\n', "host.sh": 'echo agent >>"$LOG"\n'})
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
    assert s.report.spec == [
        "env:SET=value", "env:COMPUTED=a b\nc", "feature:tun", f"mount:ro:/data:{mounted}", f"mount:rw:/rw:{mounted}",
        "port:3000::127.0.0.1", "port:8080:18080:0.0.0.0"]
    assert s.report.build == ["--build-arg", "EXTRA=x y"]
    assert lines(host.log) == ["a", "env:ONLY_SIBLINGS=1|env:SET=value"]
    s.finish()


@pytest.mark.parametrize("home_sh, spec", [
    ('pass_mount "$HOME_DIR" /home/node/.claude\npass_value AGENT_HOME_SET 1\n', ["mount:rw:/home/node/.claude:{home}", "env:AGENT_HOME_SET=1"]),
    (None, []),  # an agent without a home stage hands a sibling nothing of it
])
def test_a_plugin_pys_agent_home_spec_is_what_the_agents_home_stage_handed_the_sandbox(host, sb, home_sh, spec):
    """PLG-21: the agent service's AGENT_HOME_SPEC, for a container of the run's
    beside the sandbox (dev-server's demo, DEV-66): through the run's context, never the stage."""
    home = sb.tmp / "agent-home"
    home.mkdir()
    py = 'import json, os\ndef register(api):\n    api.on_start(lambda run: open(os.environ["LOG"], "a").write(json.dumps(run.agent_home_spec())))\n'
    s = host({"p": {"py": py}}, agent_files={"home.sh": home_sh} if home_sh else None, HOME_DIR=home)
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
    assert [e for e in s.report.spec if e.startswith("mount:")] == [f"mount:rw:/workspace:{first}"]
    s.finish()
    assert not os.path.exists(first)  # removed with the run


def test_a_plugin_pys_services_are_the_stages_own(host):
    """credential_proxy_serve, delegation_serve and agent_auth_provide are the services' shell
    functions, run in the stage as a shell's call would run them (here: stand-ins the agent's
    home.sh defines, which the stage sources first)."""
    stand_ins = ('credential_proxy_serve() { printf "%s|" proxy "$SPEC_OWNER" "$@" >>"$LOG"; CREDENTIAL_PROXY_DIR=/tmp/p; }\n'
                 'delegation_serve() { printf "%s|" delegation "$SPEC_OWNER" "$@" >>"$LOG"; }\n')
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
    host({"p": {"py": py}}, agent_files={"home.sh": stand_ins,
                                         "host.sh": 'agent_auth_provided && echo provided >>"$LOG"\n'}).finish()
    assert lines(host.log) == [('proxy|p|mine|[{"name": "r", "port": 1}]|delegation|p|--max-sessions|2|--roles|a,b|'
                                '--how-to-start|start it|delegation|p|/tmp/p'), "provided"]


def test_a_plugin_pys_sandbox_docker_is_the_shells(host, sb):
    py = '''
        import os
        def register(api):
            api.on_start(lambda run: open(os.environ["LOG"], "a").write(run.sandbox_docker("spec", ["env:A=x:y=z", "feature:kvm"])))
        '''
    host({"p": {"py": py}}).finish()
    assert json.loads(host.log.read_text()) == {"env": {"A": "x:y=z"}, "features": ["kvm"], "mounts": [], "ports": []}


def test_the_later_hooks_run_in_the_order_they_were_registered_whichever_the_language(host):
    """PLG-19, PLG-20: after_host_stages before the stage is done, on_exit once it is let go; a
    plugin.py's (registered by register(api) in its turn, or by its hooks) among the agent's."""
    py = '''
        import os
        def note(text):
            return lambda *_: open(os.environ["LOG"], "a").write(text + "\\n")
        def register(api):
            api.after_host_stages(note("py-after"))
            api.on_exit(note("py-exit"))
            api.on_start(lambda run: (run.after_host_stages(note("py-after-2")), run.on_exit(note("py-exit-2"))))
        '''
    sh = '{0}_after() {{ echo {0}-after >>"$LOG"; }}\nafter_host_stages {0}_after\non_exit "echo {0}-exit >>\\"\\$LOG\\""\n'
    s = host({"b": {"json": {"priority": 20}, "py": py}}, agent_files={"home.sh": sh.format("home"), "host.sh": sh.format("host")})
    assert lines(host.log) == ["home-after", "py-after", "py-after-2", "host-after"]
    assert s.finish() == 0
    assert lines(host.log)[4:] == ["home-exit", "py-exit", "py-exit-2", "host-exit"]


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
    with pytest.raises(stage.StageFailed) as e:
        host({"p": {"json": {"priority": 20}, "py": py},
              "z": {"json": {"priority": 30}, "py": 'def register(api):\n    api.on_start(lambda run: open(run.env["LOG"], "a").write("z\\n"))\n'}},
             agent_files={"home.sh": 'on_exit "echo sh-exit >>\\"\\$LOG\\""\n'})
    assert e.value.code == 1 and message in capfd.readouterr().err
    assert lines(host.log) == [*ran, "sh-exit", "py-exit"]


def test_an_exit_hook_that_raises_is_said_and_the_others_run(host, capfd):
    py = '''
        import os
        def register(api):
            api.on_exit(lambda run: 1 / 0)
            api.on_exit(lambda run: open(os.environ["LOG"], "a").write("after it\\n"))
        '''
    assert host({"p": {"py": py}}).finish() == 0
    assert lines(host.log) == ["after it"] and "⚠️  Plugin 'p': division by zero" in capfd.readouterr().err


# --- credentials ----------------------------------------------------------------------------------

def test_a_plugin_pys_credentials_are_minted_after_the_host_stages_beside_the_agents(host):
    """register_credential: minted once every host stage ran (a later one's value counts), into the
    run's one directory of credentials, mounted once, removed with the run."""
    py = '''
        state = {"value": "early"}
        def register(api):
            api.on_start(lambda run: run.register_credential("py-token", 60, lambda: "py-" + state["value"]))
            api.after_host_stages(lambda run: state.update(value="late"))
        '''
    sh = 'sh_mint() { echo sh-token; }\nregister_credential sh-token 60 sh_mint\n'
    s = host({"a": {"json": {"priority": 10}, "py": py}}, agent_files={"host.sh": sh})
    [mount] = [e for e in s.report.spec if e.startswith("mount:")]
    directory = mount.rsplit(":", 1)[1]
    assert mount == f"mount:ro:/run/credentials:{directory}"
    assert {f.name: f.read_text() for f in Path(directory).iterdir()} == {
        "py-token": "py-late", "sh-token": "sh-token\n"}
    s.finish()
    assert not os.path.exists(directory)


@pytest.mark.parametrize("call, message", [
    ('run.register_credential("Bad Name", 60, str)', "❌ Plugin 'p': credential name 'Bad Name' must be lowercase letters, digits, '.' and '-'."),
    ('run.register_credential("t", 59, str)', "❌ Plugin 'p': credential 't' needs a refresh interval of at least 60 seconds."),
    ('run.register_credential("t", 60, "mint")', "❌ Plugin 'p': credential 't' names 'mint', which is not a function."),
    ('run.register_credential("t", 60, lambda: "")', "❌ Plugin 'p': Could not mint credential 't':\nit minted nothing"),
    ('run.register_credential("t", 60, lambda: 1 / 0)', "❌ Plugin 'p': Could not mint credential 't':\ndivision by zero"),
])
def test_a_credential_that_cannot_be_registered_or_minted_stops_the_run(host, capfd, call, message):
    with pytest.raises(stage.StageFailed):
        host({"p": {"py": f"def register(api):\n    api.on_start(lambda run: {call})\n"}})
    assert message in capfd.readouterr().err


# The interrupted hook: both processes have the signal (a Ctrl-C, the web UI's SIGHUP to the
# session's process group). The stage is sent it here, and given time to be in its exit hooks
# (asking for the plugin.py's) before this side's KeyboardInterrupt answers the hook it interrupts.
INTERRUPTED = '''
import os, signal, time
def interrupted(run):
    os.kill(int(open(run.env["STAGE_PID_FILE"]).read()), signal.{sig})
    time.sleep(0.5)
    raise KeyboardInterrupt
def register(api):
    api.{hook}(interrupted)
'''


@pytest.mark.parametrize("sig", ["SIGHUP", "SIGINT"])
@pytest.mark.parametrize("hook", ["on_start", "after_host_stages"])
def test_a_signal_during_a_plugin_pys_hook_still_runs_every_exit_hook(host, sb, sig, hook):
    """Regression (PLG-20): the interrupted hook's answer, "failed", was read by the stage as the
    answer to the exit hook it asked for next, and it stopped in its exit hooks: those registered
    after (the mirror's removal, credentials_stop) never ran."""
    pid = sb.tmp / "stage.pid"
    exit_py = 'def register(api):\n    api.on_exit(lambda run: open(run.env["LOG"], "a").write("py-exit-" + run.name + "\\n"))\n'
    with pytest.raises(KeyboardInterrupt):
        host({"b": {"json": {"priority": 20}, "py": exit_py}, "c": {"json": {"priority": 30}, "py": exit_py},
              "d": {"json": {"priority": 40}, "py": INTERRUPTED.replace("{sig}", sig).replace("{hook}", hook)}},
             agent_files={"home.sh": f'echo $$ >"{pid}"\non_exit "echo sh-exit >>\\"\\$LOG\\""\n'},
             STAGE_PID_FILE=pid)
    assert lines(host.log) == ["sh-exit", "py-exit-b", "py-exit-c"]


def test_a_credential_that_cannot_be_minted_names_the_plugin_that_registered_it(host, capfd):
    """Regression: the run's credentials are minted together, and a failure named whichever
    plugin.py registered the run's first one."""
    good = 'def register(api):\n    api.on_start(lambda run: run.register_credential("first", 60, lambda: "ok"))\n'
    bad = 'def register(api):\n    api.on_start(lambda run: run.register_credential("second", 60, lambda: 1 / 0))\n'
    with pytest.raises(stage.StageFailed):
        host({"a-good": {"json": {"priority": 10}, "py": good}, "b-bad": {"json": {"priority": 20}, "py": bad}})
    err = capfd.readouterr().err
    assert "❌ Plugin 'b-bad': Could not mint credential 'second':\ndivision by zero" in err and "a-good" not in err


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


def test_a_killed_stages_plugin_py_exit_hooks_run_and_write_to_no_fd_it_had(host, sb):
    """Regression (PLG-20): with the stage killed, finish() runs the plugin.py exit hooks it never
    got to; each asked the gone stage for the mirror on the pipes finish() had closed, whose fd
    numbers a file opened meanwhile (an earlier exit hook's) may have taken: the request went into
    that file, and the read after it failed, skipping the hook."""
    py = '''
        import os, tempfile
        held = []
        def take_fds(run):
            # Files opened as a credentials refresher's would be: the lowest fd numbers free.
            for _ in range(4):
                held.append(tempfile.TemporaryFile(dir=run.env["FILES"]))
        def record(run):
            open(run.env["LOG"], "a").write(f"exit mirror={run.env['WORKSPACE_MIRROR']}\\n")
            for f in held:
                f.seek(0)
                open(run.env["LOG"], "a").write(f"file={f.read()!r}\\n")
        def register(api):
            api.on_start(lambda run: run.workspace_mirror())
            api.on_exit(take_fds)
            api.on_exit(record)
        '''
    files = sb.tmp / "files"
    files.mkdir()
    s = host({"p": {"py": py}}, FILES=files)
    s.proc.kill()
    s.proc.wait()
    s.finish()
    mirror = sb.home / ".agent-workspaces/repo-20260102-abc123"
    assert lines(host.log) == [f"exit mirror={mirror}"] + ["file=b''"] * 4


# --- the token interface: a run's ------------------------------------------------------------------

PROVIDER = '''
def mint(request):
    if request.config(".off"):
        return None
    return "-".join([request.type, request.which, str(request.without_role), request.config(".k", "none"),
                     request.env["PLUGIN_NAME"], request.repo or "norepo"])
def register(api):
    api.provide_token("x", mint, gives=lambda request: not request.config(".off"), answers=["repo", "all", "granted"])
'''
CONSUMER = '''
import json, os
def register(api):
    api.on_start(start)
def start(run):
    open(os.environ["LOG"], "a").write(json.dumps([run.has_token("x"), run.has_token("y")]) + "\\n")
    if run.has_token("x"):
        for which in ("repo", "all", "granted"):
            run.register_credential(f"x-{which}", 60, lambda which=which: run.token("x", which))
    open(os.environ["LOG"], "a").write(json.dumps(run.token("y")) + "\\n")
'''


def credentials_of(s):
    [mount] = [e for e in s.report.spec if e.startswith("mount:")]
    return {f.name: f.read_text() for f in Path(mount.rsplit(":", 1)[1]).iterdir()}


def test_a_run_asks_the_token_interface_and_an_enabled_provider_answers_naming_neither(host):
    """PLG-33, PLG-34: the consumer names a type, the provider answers with the run's configuration
    (its own section, the core's REPO_URL, a run's: with a role); the token alone reaches the
    credential (TOK-59). A type no plugin provides is none, failing nothing (PLG-35)."""
    s = host({"provider": {"json": {"priority": 10}, "py": PROVIDER}, "consumer": {"json": {"priority": 20}, "py": CONSUMER}},
             config={"plugins": {"provider": {"k": "v"}}}, REPO_URL="https://github.com/o/r")
    assert lines(host.log) == ["[true, false]", "null"]
    assert credentials_of(s) == {f"x-{w}": f"x-{w}-False-v-provider-https://github.com/o/r" for w in ("repo", "all", "granted")}
    s.finish()


def test_a_provider_that_gives_none_in_the_runs_configuration_is_no_provider(host):
    """PLG-35 (GH-11): nothing is registered, and the run goes on."""
    s = host({"provider": {"json": {"priority": 10}, "py": PROVIDER}, "consumer": {"json": {"priority": 20}, "py": CONSUMER}},
             config={"plugins": {"provider": {"off": True}}})
    assert lines(host.log) == ["[false, false]", "null"]
    assert not [e for e in s.report.spec if e.startswith("mount:")]
    s.finish()


@pytest.mark.parametrize("answer, message", [
    ('raise RuntimeError("mint-gh-token: HTTP 401\\nGH_APP_ID must be the App ID")',
     "❌ Plugin 'consumer': Could not mint credential 'x-repo':\nmint-gh-token: HTTP 401\nGH_APP_ID must be the App ID"),
    ('return "a\\nkey"', "Plugin 'provider' answered a x token request with what is not a token."),
    ('return {"token": "t", "key": "k"}', "Plugin 'provider' answered a x token request with what is not a token."),
])
def test_a_provider_that_fails_stops_the_run_with_what_it_said(host, capfd, answer, message):
    """PLG-36, TOK-11: the first mint fails with the provider's complaint; TOK-59: what is not a
    token alone is refused."""
    provider = f"def mint(request):\n    {answer}\ndef register(api):\n    api.provide_token('x', mint)\n"
    with pytest.raises(stage.StageFailed):
        host({"provider": {"json": {"priority": 10}, "py": provider}, "consumer": {"json": {"priority": 20}, "py": CONSUMER}})
    assert message in capfd.readouterr().err
