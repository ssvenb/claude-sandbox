"""Acceptance tests of REQUIREMENTS.md › Workspace mirror, a run's part (MIR-01, MIR-03, MIR-04, MIR-05,
MIR-08, MIR-10, MIR-11), and › Plugins › The plugin interface, a run's part (PLG-16, PLG-22, PLG-24,
PLG-26, PLG-32, PLG-39, PLG-57).

Through a run end to end as a driver starts one (the driver interface's run, with --run-id or
--resume), against the stand-in docker, with plugin.py plugins of the test's own in a checkout of
its own (the `sandbox` fixture's: SEC-28), the run started from that checkout. What a plugin's hook saw, it prints on the run's output as `SAW <what> <value>`."""
import datetime
import json
import os
import re
import subprocess
import sys

import pytest
from support.harness import REPO, FakeDocker
from acceptance.services import agents_creates, host_environment


BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}

# Asks for the mirror in its turn, and says what it and its later hooks saw: the volume it is answered (MIR-08), where that is on this
# machine (`at()`: MIR-01's place, which no hook is told: the test's own knowledge), and whether its environment names that place.
AT = '''
import glob, os
def at(run):
    [found] = glob.glob(os.path.expanduser("~/.agent-workspaces/*-" + run.env["RUN_ID"]))
    return found
def told(run):
    return str([k for env in (run.env, os.environ) for k, v in env.items() if "/.agent-workspaces/" in str(v)])
'''
ASKER = AT + '''
def start(run):
    print("SAW volume " + str(run.workspace_mirror()), flush=True)
    print("SAW mirror " + at(run), flush=True)
    run.after_host_stages(lambda: print("SAW after " + str(run.workspace_mirror()), flush=True))
    run.on_exit(lambda: print("SAW exit-asker " + told(run), flush=True))
def register(api):
    api.on_start(start)
'''

# A plugin after the asker: what it is handed.
LATER = AT + '''
def start(run):
    print("SAW later " + str(run.workspace_mirror()), flush=True)
    print("SAW told " + told(run), flush=True)
    run.on_exit(lambda: print("SAW exit-later " + told(run), flush=True))
def register(api):
    api.on_start(start)
'''


@pytest.fixture
def run(sandbox, sb):
    """`run(config, *args)`: a run with those arguments, done: its output, exit status and docker
    calls; `.mirrors` the folder of the mirrors (~/.agent-workspaces)."""
    def go(config, *args, **env):
        sb.config({**BASE, **config})
        e = sb._env(env)
        for name in ("RUN_ID", "RUN_DATE", "RESUME"):
            e.pop(name, None)  # the driver interface's to give: --run-id, --resume, the day
        done = subprocess.run([*sandbox.command, *args], cwd=sb.cwd, env=e, capture_output=True, text=True, timeout=180, check=False)
        done.saw = {}
        for line in done.stdout.splitlines():
            if line.startswith("SAW "):
                _, what, value = line.split(" ", 2)
                done.saw[what] = value
        done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
        return done
    go.mirrors = sb.home / ".agent-workspaces"
    go.sandbox, go.sb = sandbox, sb
    return go


def enabled(*names, **more):
    return {"plugins": {n: {"enabled": True} for n in names}, **more}


WIDGET = {"repo": "https://github.com/o/widget", "plugins": {"asker": {"enabled": True}}}  # its repo the project file's (CFG-04)


def utc_today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")


# --- MIR-01, MIR-08 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("url, repo", [("https://github.com/o/widget.git", "widget"), ("https://github.com/o/widget", "widget"),
                                       ("git@github.com:o/gadget.git", "gadget"), (None, "repo")])
def test_MIR_01_the_mirror_is_named_after_the_repo_the_day_and_the_run(run, url, repo):
    """MIR-01: ~/.agent-workspaces/<repo>-<date>-<RUN_ID>, <repo> the last part of the repo URL
    without .git (`repo` where there is none), <date> the run's start day (UTC), mounted at
    /workspace."""
    run.sandbox.plugin("asker", ASKER)
    config = enabled("asker")
    if url:
        config["repo"] = url  # the project file's own (CFG-04)
    done = run(config, "--run-id", "a1b2c3")
    expected = run.mirrors / f"{repo}-{utc_today()}-a1b2c3"
    assert done.saw.get("mirror") == str(expected), done.stdout + done.stderr
    binds = [b for body in FakeDocker(run.sb.tmp / "fake-docker").created() for b in body.get("HostConfig", {}).get("Binds") or []]
    assert any(b.startswith(f"{expected}:/workspace") for b in binds), binds


def test_MIR_08_the_mirror_is_handed_as_a_volume_and_its_path_to_nobody(run):
    """MIR-08: `run.workspace_mirror()` answers the plugin that asked, and every later hook that asks, the run's
    mirror, one volume, `workspace/<RUN_ID>`; its path on this machine is in no hook's environment (there is no
    WORKSPACE_MIRROR), nor in the container's."""
    run.sandbox.plugin("asker", ASKER, priority=40)
    run.sandbox.plugin("later", LATER, priority=60)
    done = run(enabled("asker", "later"), "--run-id", "a1b2c4")
    assert done.saw.get("volume") == "workspace/a1b2c4", done.stdout + done.stderr
    assert done.saw.get("after") == done.saw.get("later") == "workspace/a1b2c4", (done.saw, done.stderr[-2000:])
    for what in ("told", "exit-asker", "exit-later"):
        assert done.saw.get(what) == "[]", f"MIR-08: {what}: the path is in {done.saw.get(what)}"
    [body] = [b for b in FakeDocker(run.sb.tmp / "fake-docker").created() if b["name"] == "sandbox-a1b2c4"]
    assert not [e for e in body["Env"] if ".agent-workspaces" in e or e.startswith("WORKSPACE_MIRROR")], "MIR-08: the container is told its path"


# --- MIR-04, MIR-05 ---------------------------------------------------------------------------------

def test_MIR_04_the_mirror_is_removed_once_the_container_is_gone(run):
    """MIR-04: after the run, its mirror is gone, with what was written into it."""
    run.sandbox.plugin("asker", ASKER.replace(
        'print("SAW mirror " + at(run), flush=True)',
        'm = at(run); print("SAW mirror " + m, flush=True)\n'
        '    import pathlib; (pathlib.Path(m) / "sub").mkdir(); (pathlib.Path(m) / "sub/file").write_text("x")'))
    done = run(enabled("asker"), "--run-id", "a1b2c5")
    mirror = done.saw.get("mirror")
    assert mirror, done.stdout + done.stderr
    assert not os.path.lexists(mirror), f"{mirror} is left after the run"


def test_MIR_04_MIR_05_a_mirror_that_cannot_be_removed_is_named_with_how_to_remove_it(run, sb):
    """MIR-04, MIR-05: what is left in the mirror cannot be removed (a folder without write
    permission, and no image of the sandbox's to remove it as root): the run names the directory on
    its standard error and says how to remove it as root: in the stack's volume, `claude-sandbox-<uid>`, in whose `workspaces/`
    it lies (STK-21); not at the path that the sandbox calls it by, at which there is nothing on the host. That the command does it: tests/acceptance/test_stack_volume.py."""
    run.sandbox.plugin("asker", ASKER.replace(
        'print("SAW mirror " + at(run), flush=True)',
        'm = at(run); print("SAW mirror " + m, flush=True)\n'
        '    import pathlib; d = pathlib.Path(m) / "locked"; d.mkdir(); (d / "f").write_text("x"); d.chmod(0o500)'))
    done = run(enabled("asker"), "--run-id", "a1b2c6")
    mirror = done.saw.get("mirror")
    try:
        assert mirror and os.path.isdir(mirror), done.stdout + done.stderr
        command = done.stderr.rpartition(mirror)[2].partition("sudo ")[2].partition("\n")[0]  # after the last word on the directory
        assert f"claude-sandbox-{os.getuid()}" in command and f"workspaces/{os.path.basename(mirror)}" in command and mirror not in command, f"MIR-05: {command!r}\n{done.stderr[-2000:]}"
    finally:
        if mirror and os.path.isdir(f"{mirror}/locked"):
            os.chmod(f"{mirror}/locked", 0o700)


# --- MIR-03, MIR-10 ---------------------------------------------------------------------------------

def test_MIR_03_a_resumed_run_reuses_the_directory_of_its_run_id_emptied(run):
    """MIR-03: --resume of run a1b2c7 (created before, SET-81), whose directory (of another day) holds
    a file: the mirror is that directory, emptied, not a new one."""
    run.sandbox.plugin("asker", AT + '''
import json
def start(run):
    run.workspace_mirror()
    m = at(run)
    print("SAW mirror " + m, flush=True)
    print("SAW content " + json.dumps(sorted(os.listdir(m))), flush=True)
def register(api):
    api.on_start(start)
''')
    run(WIDGET, "--run-id", "a1b2c7").check_returncode()  # created first: what it keeps lets it be resumed (SET-81)
    old = run.mirrors / "widget-20200101-a1b2c7"
    old.mkdir(parents=True)
    (old / "left.txt").write_text("from before")
    (old / ".hidden").mkdir()
    done = run(WIDGET, "--resume", "a1b2c7")
    assert done.saw.get("mirror") == str(old), done.stdout + done.stderr
    assert done.saw.get("content") == "[]", done.saw
    assert not (run.mirrors / f"widget-{utc_today()}-a1b2c7").exists() or utc_today() == "20200101"


def test_MIR_10_a_resumed_runs_directory_that_cannot_be_emptied_stops_the_run_naming_it(run):
    """MIR-10 (MIR-05): what is in the directory cannot be removed: the run stops with an error
    naming the directory."""
    run.sandbox.plugin("asker", ASKER)
    run(WIDGET, "--run-id", "a1b2c8").check_returncode()  # created first: what it keeps lets it be resumed (SET-81)
    old = run.mirrors / "widget-20200101-a1b2c8"
    (old / "locked").mkdir(parents=True)
    (old / "locked/f").write_text("x")
    (old / "locked").chmod(0o500)
    try:
        done = run(WIDGET,
                   "--resume", "a1b2c8")
        assert done.returncode != 0, done.stdout + done.stderr
        assert str(old) in done.stderr, done.stderr[-2000:]
        assert "SAW mirror" not in done.stdout
    finally:
        (old / "locked").chmod(0o700)


# --- MIR-11 -------------------------------------------------------------------------------------------

def test_MIR_11_a_runs_host_stages_remove_the_mirrors_of_runs_with_no_running_session(run):
    """MIR-11: mirrors left by runs whose process was killed before their on_exit hooks (no session
    of theirs runs in the session daemon) are removed when a run's host stages start, before the
    first of their hooks; the run's own plugin, which asks for no mirror, sees them gone."""
    run.sandbox.plugin("looker", '''
import os
def start(run):
    print("SAW left " + str(sorted(os.listdir(os.path.expanduser("~/.agent-workspaces")))
                             if os.path.isdir(os.path.expanduser("~/.agent-workspaces")) else []), flush=True)
def register(api):
    api.on_start(start)
''')
    orphans = [run.mirrors / "widget-20200101-0f0f0f", run.mirrors / "repo-20200102-1e1e1e"]
    for o in orphans:
        (o / "src").mkdir(parents=True)
        (o / "src/file").write_text("x")
    done = run(enabled("looker"), "--run-id", "a1b2c9")
    assert done.saw.get("left") == "[]", (done.saw, done.stderr[-2000:])
    assert not any(os.path.lexists(o) for o in orphans)


# A process of the user's that asks the driver interface for its session daemon (as the web UI server
# does): `start CWD RUN_ID` a chat session of that run that runs on; `stop` its sessions
# removed.
HELD = r"""
import inspect, json, sys
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import sessions
if sys.argv[2] == "start":
    cwd, run_id = sys.argv[3], sys.argv[4]
    held = sessions.connect()
    where = {"cwd": cwd} if "cwd" in inspect.signature(held.start).parameters else {}
    s = held.start(argv=[sys.executable, "-c", "import time; time.sleep(300)"], **where, ui="chat",
                                 run_id=run_id, key=f"{cwd}/{run_id}", meta={"project": "", "role": "coder"})["session"]
    print(json.dumps(s))
else:
    held = sessions.connect()
    [held.remove(s["id"]) for s in held.list()]
"""


@pytest.mark.parametrize("theirs", ["xdg-a", None], ids=["started-with-another-XDG_STATE_HOME", "started-without-XDG_STATE_HOME"])
def test_MIR_11_a_mirror_of_a_run_live_in_the_same_HOMEs_session_daemon_is_kept_whatever_XDG_STATE_HOME_says(run, theirs):
    """MIR-11 (INST-141): a run that runs in the session daemon of the same HOME, started by a process
    whose XDG_STATE_HOME is another folder (or unset), keeps its mirror when another run's host
    stages start with XDG_STATE_HOME set to a folder of their own; a mirror of a run with no running
    session is removed all the same."""
    sb = run.sb
    if not (sb.home / ".config/claude-sandbox/environment").exists():
        host_environment(sb.home, sb.env)  # what the session daemon reads before it starts
    held_env = sb._env({"SANDBOX_SESSIONS_IDLE": "60", "XDG_STATE_HOME": sb.tmp / theirs if theirs else None})
    live, orphan = run.mirrors / "widget-20200101-0d0d0d", run.mirrors / "repo-20200102-1e1e1e"
    for m in (live, orphan):
        (m / "src").mkdir(parents=True)
        (m / "src/file").write_text("x")
    try:
        started = subprocess.run([sys.executable, "-c", HELD, str(REPO / "src"), "start", str(sb.cwd), "0d0d0d"],
                                 env=held_env, cwd=sb.cwd, capture_output=True, text=True, timeout=90)
        assert started.returncode == 0, started.stderr[-3000:]
        done = run(enabled(), "--run-id", "a1b2c9", XDG_STATE_HOME=sb.tmp / "xdg-run")
        assert not os.path.lexists(orphan), done.stderr[-2000:]  # the sweep ran
        assert (live / "src/file").exists(), ("the mirror of run 0d0d0d, live in HOME's session daemon, was removed",
                                              done.stderr[-2000:])
    finally:
        subprocess.run([sys.executable, "-c", HELD, str(REPO / "src"), "stop"], env=held_env, capture_output=True, timeout=60,
                       check=False)


# --- PLG-16, PLG-22, PLG-24, PLG-26, PLG-39 -------------------------------------------------------------

def stopped(done):
    """The run stopped: an exit status not 0, nothing started of the agent's container."""
    return done.returncode != 0 and not agents_creates(done.calls)


def test_PLG_16_a_register_that_raises_stops_the_run_naming_the_plugin_and_the_message(run):
    """PLG-16: the error message names the plugin and the exception's message."""
    run.sandbox.plugin("broken", "def register(api):\n    raise RuntimeError('cannot register here')\n")
    done = run(enabled("broken"), "--run-id", "b1b2c3")
    assert stopped(done), done.stdout + done.stderr
    assert re.search(r"broken.*cannot register here", done.stderr), done.stderr[-2000:]


@pytest.mark.parametrize("operation", ["forge.delete-repo", "forge.merge"])
def test_PLG_57_providing_an_operation_its_manifest_does_not_declare_stops_the_run_naming_it(run, operation):
    """PLG-57 (PLG-16): odd's register provides an operation its manifest does not declare (the sandbox
    declaring none itself, PLG-55: forge.merge no more than forge.delete-repo): register raises, and the
    run stops naming odd and the operation; fine, whose manifest declares forge.merge (PLG-68), provides
    it the same way and stops nothing."""
    run.sandbox.plugin("odd", f"def register(api):\n    api.provide({operation!r}, lambda view, arg: {{}})\n")
    done = run(enabled("odd"), "--run-id", "b1b2c8")
    assert stopped(done), done.stdout + done.stderr
    assert re.search(rf"odd.*{re.escape(operation)}", done.stderr), done.stderr[-2000:]
    run.sandbox.plugin("fine", "def register(api):\n    api.provide('forge.merge', lambda view, arg: {})\n")
    manifest = run.sandbox.plugins / "fine" / "plugin.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "operations": {"forge.merge": {
        "takes": {"number": "integer", "base": "string"}, "answers": {"merge_commit": "string", "message": "string"}}}}))
    assert run(enabled("fine"), "--run-id", "b1b2c9").returncode == 0


@pytest.mark.parametrize("seconds, timeout", [(1, 30), (3601, 30), (2.5, 30), (60, 0), (60, 121), (60, 1.5)],
                         ids=["interval-1", "interval-3601", "interval-2.5", "timeout-0", "timeout-121", "timeout-1.5"])
def test_PLG_24_PLG_26_a_source_out_of_bounds_stops_the_run_naming_the_plugin_and_the_source(run, seconds, timeout):
    """PLG-24, PLG-26 (PLG-16): register raises, naming the plugin and the source: the run stops so."""
    run.sandbox.plugin("odd", f"def register(api):\n    api.source('weird', {seconds!r}, lambda view: None, timeout={timeout!r})\n")
    done = run(enabled("odd"), "--run-id", "b1b2c4")
    assert stopped(done), done.stdout + done.stderr
    assert "odd" in done.stderr and "weird" in done.stderr, done.stderr[-2000:]


@pytest.mark.parametrize("how, message", [("raise RuntimeError('hook went wrong')", "hook went wrong"),
                                          ("run.die('refusing to go on')", "refusing to go on")], ids=["raises", "die"])
def test_PLG_22_a_host_hook_that_raises_or_dies_stops_the_run_naming_the_plugin_and_why(run, how, message):
    """PLG-22: the error message names the plugin and the exception's message, or what die was given."""
    run.sandbox.plugin("hooky", f"def start(run):\n    {how}\ndef register(api):\n    api.on_start(start)\n")
    done = run(enabled("hooky"), "--run-id", "b1b2c5")
    assert stopped(done), done.stdout + done.stderr
    assert re.search(rf"hooky.*{message}", done.stderr), done.stderr[-2000:]


@pytest.mark.parametrize("bash", ["host.sh", "web.sh"])
def test_PLG_39_a_plugin_enabled_for_a_run_with_a_bash_host_side_stops_it_naming_the_file(run, sb, bash):
    """PLG-39: the run stops with an error message naming the file and saying a plugin's host side
    is its plugin.py; the file never runs."""
    run.sandbox.plugin("old", "def register(api):\n    pass\n")
    ran = sb.tmp / "bash-ran"
    script = run.sandbox.plugins / "old" / bash
    script.write_text(f"#!/bin/sh\ntouch {ran}\n")
    script.chmod(0o755)
    done = run(enabled("old"), "--run-id", "b1b2c6")
    assert stopped(done), done.stdout + done.stderr
    assert bash in done.stderr and "plugin.py" in done.stderr, done.stderr[-2000:]
    assert not ran.exists()


def test_PLG_32_a_runs_host_stage_runs_no_page_command_server_or_status_command(run, sb):
    """PLG-32: a plugin declaring a page command, a server and a status command (each marking that it
    ran) is run: the run's host stage runs none of them."""
    ran = sb.tmp / "declared-ran"
    run.sandbox.plugin("decl", '''
def register(api):
    api.command("files", ["./tool.sh"])
    api.server(["./tool.sh"])
    api.on_status(["./tool.sh"])
''')
    tool = run.sandbox.plugins / "decl/tool.sh"
    tool.write_text(f"#!/bin/sh\necho ran >> {ran}\necho '{{}}'\n")
    tool.chmod(0o755)
    done = run(enabled("decl"), "--run-id", "b1b2c7")
    assert done.returncode == 0 or "decl" not in done.stderr, done.stderr[-2000:]
    assert not ran.exists()
