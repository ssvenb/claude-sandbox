"""Acceptance tests: REQUIREMENTS.md › Agents and › Agents › The agent interface (AGT-01, AGT-05, AGT-80,
AGT-81), through the sandbox's run (the run process every driver starts: runs.command(), here or of a
checkout of the test's own, with agents of its own beside the shipped ones), `docker` stood in for, and
the driver interface's hooks outside a run (agents.after_sign_in, agents.forget_run: what a driver calls
once a sign-in succeeded or a run is deleted for good), run from that checkout.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from acceptance.test_agent_settings import Machine

HERE = Path(__file__).resolve().parent
IMAGE_DOCKER = HERE.parents[2].parent / "tests/acceptance/image_docker.py"
ROUTES = {"claude": {"anthropic"}, "copilot": {"github", "copilot-api"}, "deepseek": {"deepseek"}}
HOMES = {"claude": "/home/node/.claude", "copilot": "/home/node/.copilot", "deepseek": "/home/node/.dsh"}
AUTH = {"claude": "tok", "copilot": "ctok", "deepseek": "dkey"}


@pytest.fixture
def machine(sb, short_tmp):
    """This machine's settings and a run on them (tests/acceptance/test_agent_settings.py's Machine)."""
    yield Machine(sb, short_tmp)
    for pid_file in Path(sb.env["TMPDIR"]).glob("credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(pid_file.read_text()), 9)
        except (OSError, ValueError):
            pass


def on(machine, agent):
    """The work group's runs on `agent`, its profile p on its token or key."""
    machine.settings["agents"] = {"claude": {"homeMount": False}, "copilot": {"homeMount": False}, "deepseek": {}}
    for name, auth in AUTH.items():
        machine.profiles(name, {"name": "p", "auth": auth, "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agent": agent, "agentProfile": "p"}


# --- AGT-01: one agent per container ----------------------------------------------------------------

@pytest.mark.parametrize("agent", ["claude", "copilot", "deepseek"])
def test_agt01_the_runs_container_runs_the_runs_agent_alone(machine, agent):
    """AGT-01: the run's agent (its group's) is the one agent of its container: built for it alone,
    handed to the stages as AGENT, and nothing of another agent's (routes, homes) set up."""
    on(machine, agent)
    done = machine.run("--chat").ok()
    assert done.build_args["AGENT"] == agent and done.env["AGENT"] == agent
    others = set().union(*(r for a, r in ROUTES.items() if a != agent))
    assert set(done.routes) & ROUTES[agent] and not set(done.routes) & others, done.routes
    targets = {b.split(":")[1] for b in done.binds}
    assert not {h for a, h in HOMES.items() if a != agent} & targets, done.binds


# --- AGT-05: an image per agent ------------------------------------------------------------------------

def image_of(done) -> str:
    return done.creates[-1]["Image"]


@pytest.mark.parametrize("own_run", [False, True], ids=["a project's session", "a project group's session"])
def test_agt05_two_agents_sessions_have_their_own_images_and_neither_rebuilds_the_other(machine, sb, own_run):
    """AGT-05: a claude session and a copilot session of the same project (or project group) run images
    of different tags; switching back to claude neither rebuilds nor replaces claude's image."""
    machine.fresh_docker = False  # image_docker.py: images stay from one run to the next
    sb.stub("docker", f'exec "{sys.executable}" "{IMAGE_DOCKER}" "$@"\n')
    args = ["--group", "work"] if own_run else []
    on(machine, "claude")
    first = machine.run(*args).ok()
    on(machine, "copilot")
    second = machine.run(*args).ok()
    claude_tag, copilot_tag = first.builds[-1][3], second.builds[-1][3]
    assert claude_tag != copilot_tag
    on(machine, "claude")
    third = machine.run(*args).ok()
    assert not third.builds, f"claude's image was rebuilt after a copilot session: {third.builds}"
    assert image_of(third) == image_of(first)


# --- AGT-80: an agent.py that fails --------------------------------------------------------------------

MANIFEST = {"name": "odd", "title": "Odd", "scope": "project", "section": "agents",
            "git": {"branchPrefix": "odd", "userName": "Odd"}}
BROKEN = {
    "no register": ("def setup(api):\n    pass\n", "register"),
    "register raises": ("def register(api):\n    raise RuntimeError('the register broke')\n", "the register broke"),
    "a home hook raises": ("def register(api):\n    api.on_home(home)\n\n"
                           "def home(run):\n    raise ValueError('the home broke')\n", "the home broke"),
    "a host hook raises": ("def register(api):\n    api.on_start(start)\n\n"
                           "def start(run):\n    raise OSError('the start broke')\n", "the start broke"),
    "a host hook dies": ("def register(api):\n    api.on_start(start)\n\n"
                         "def start(run):\n    run.die('no way in')\n", "no way in"),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_agt80_a_failing_agent_py_stops_the_run_before_its_container_naming_the_agent_and_why(machine, case):
    """AGT-80: agent.py has no register(api), or it or a home or host hook raises or calls die: the run
    stops before its container starts, naming the agent and the exception's message (or the missing
    register(api))."""
    code, said = BROKEN[case]
    machine.own().agent("odd", MANIFEST, code)
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "odd"}
    done = machine.run().refused()
    assert "odd" in done.refusal, done.out
    assert said in done.out, done.out


# --- AGT-81: a hook outside a run that fails --------------------------------------------------------------

HOOKS = ("def register(api):\n    api.after_sign_in(signed_in)\n    api.forget_run(forget)\n\n"
         "def signed_in():\n    raise RuntimeError('the sign-in hook broke')\n\n"
         "def forget(run_id):\n    raise RuntimeError('the forget hook broke')\n")


def outside_a_run(machine, call: str) -> dict:
    """`call` (an expression of the checkout's driver interface's `agents` and `env`) run as a driver
    runs it: {"returned": what it returned, or "raised": what it raised, "said": what it wrote to
    stderr (the driver's log)}."""
    root = machine.checkout.root
    script = (f"import json, os, sys\nsys.path.insert(0, {str(root / 'src')!r})\n"
              "from interfaces.driver.host import agents\nenv = dict(os.environ)\n"
              f"try:\n    print(json.dumps({{'returned': {call}}}, default=str))\n"
              "except Exception as e:\n    print(json.dumps({'raised': f'{type(e).__name__}: {e}'}))\n")
    machine.write()
    done = subprocess.run([sys.executable, "-c", script], env=machine.sb._env({}), capture_output=True, text=True,
                          timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return {**json.loads(done.stdout.strip().splitlines()[-1]), "said": done.stderr}


def test_agt81_a_failing_forget_run_hook_is_reported_naming_the_agent_and_the_run_deleted(machine):
    """AGT-81: the agent's forget-run hook raises: the driver interface reports it failed, naming the
    agent and the exception's message; the run is deleted all the same (what it kept for its
    resumption is gone)."""
    machine.own().agent("odd", MANIFEST, HOOKS)
    machine.login("claude")  # the claude run keeps a copy of ~/.claude
    machine.run("--run-id", "0a1b2c").ok()
    kept = list((machine.sb.home / ".local/state/claude-sandbox").rglob("*0a1b2c*"))
    assert kept, "the run kept nothing to delete"
    told = outside_a_run(machine, "agents.forget_run('0a1b2c', env)")
    report = json.dumps(told)
    assert "odd" in report and "the forget hook broke" in report, told
    assert "raised" not in told, told  # reported, not a failure of the deletion itself
    assert "odd" in json.dumps(told["returned"]) and "the forget hook broke" in json.dumps(told["returned"]), told
    assert not [k for k in kept if k.exists()], f"the run was not deleted: {kept}"


def test_agt81_a_failing_after_sign_in_hook_is_reported_naming_the_agent_and_the_message(machine):
    """AGT-81: the agent's after-sign-in hook raises: the driver interface reports it failed, naming the
    agent and the exception's message (not a bare failure)."""
    machine.own().agent("odd", MANIFEST, HOOKS)
    machine.settings["agents"] = {}
    told = outside_a_run(machine, "agents.after_sign_in('odd', env)")
    report = json.dumps(told)
    assert "odd" in report and "the sign-in hook broke" in report, \
        f"the failed after-sign-in hook was reported as {told}, without the agent and the exception's message"
