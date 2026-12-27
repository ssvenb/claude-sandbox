"""Acceptance tests of REQUIREMENTS.md's Authentications › The authentication file and › Authentication
settings, through the command line driver: `run.sh --set` of an authentication setting's variable
(AUTH-08), of a variable an authentication fills (AUTH-26), and what run.sh hands the host stages
(AUTH-24); and that run.sh reads none of the user's files for it (USR-01, USR-02; stage 5, step 5.4).

run.sh runs from a copy of this checkout, with a plugin of the test's own beside the shipped ones
(the sandbox runs plugin code only from the checkout it runs from: SEC-28), from a script: as its
own session's process (`--chat`), its stdin closed. The plugin records the environment of its host
stage; the settings directory (`SANDBOX_SETTINGS_DIR`) is the test's own, `~/.config/claude-sandbox`
a link to it."""
import json
import shutil
import subprocess

import pytest
from support.harness import REPO, FakeDocker

from acceptance.planning import Opened
from acceptance.services import agents_creates, settings_of

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
PARTS = ("src", "plugins", "agents", "drivers/cli", "Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock")
IGNORE = shutil.ignore_patterns("__pycache__", "tests", "node_modules", ".venv", "dist")

RECORDER = '''
import json, os

def register(api):
    api.on_start(start)

def start(run):
    with open(run.env["LOG"], "a") as f:
        found = os.path.join(run.env.get("SANDBOX_SETTINGS_DIR", ""), "auth.json")
        f.write(json.dumps({**run.env, "ENTRIES": sorted(json.load(open(found))) if os.path.isfile(found) else None}) + "\\n")
'''
WIDGET = {"title": "widget", "priority": 50, "scope": "project",
          "authTypes": {"widget-key": {"required": ["key", "keyFile"], "optional": ["host"], "secrets": ["key"]}},
          "settings": [{"key": "auth", "env": "WIDGET_AUTH", "type": "auth", "auth": "widget-key", "label": "Widget",
                        "fills": {"key": "WIDGET_KEY", "host": "WIDGET_HOST", "keyFile": "WIDGET_KEY_FILE"}}]}
ENTRIES = {"tok": {"type": "claude-token", "token": "t"}, "tok2": {"type": "claude-token", "token": "t2"},
           "w1": {"type": "widget-key", "key": "k1"}, "w2": {"type": "widget-key", "key": "k2", "host": "h2"}}
CONFIG = {**BASE, "plugins": {"widget": {"enabled": True, "auth": "w1"}}}


@pytest.fixture
def runsh(sb, short_tmp, credentials_service):
    """`runsh(*args, **env)`: the copy's run.sh, done: (process, the widget's host stage's
    environment or None, whether a sandbox was created)."""
    root = sb.tmp / "checkout"
    for part in PARTS:
        source = REPO / part
        if source.is_dir():
            shutil.copytree(source, root / part, symlinks=True, ignore=IGNORE)
        else:
            (root / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, root / part)
    (root / "run.sh").symlink_to("drivers/cli/run.sh")
    (root / ".venv").symlink_to(REPO / ".venv")
    (root / "plugins/widget").mkdir()
    (root / "plugins/widget/plugin.json").write_text(json.dumps(WIDGET))
    (root / "plugins/widget/plugin.py").write_text(RECORDER)
    if credentials_service is not None:  # the run's job is of the sandbox service's checkout: the copy, as an installed sandbox's is
        credentials_service.root = root
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    (sb.home / ".config").mkdir()
    (sb.home / ".config/claude-sandbox").symlink_to(settings_of(sb))
    settings_of(sb)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps(ENTRIES))
    auth.chmod(0o600)
    sb.config(CONFIG)
    log = sb.tmp / "seen.jsonl"

    def run(*args, **env):
        log.unlink(missing_ok=True)
        (sb.tmp / "fake-docker/calls.jsonl").unlink(missing_ok=True)
        done = subprocess.run([str(root / "run.sh"), "--chat", *args], cwd=sb.cwd, env=sb._env({"LOG": str(log), **env}),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        seen = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        created = bool(agents_creates(FakeDocker(sb.tmp / "fake-docker").calls()))
        return done, (seen[0] if seen else None), created
    run.project = sb.tmp / "project.json"
    return run


def test_AUTH_08_set_of_a_plugins_authentication_setting_takes_that_entry_for_that_run_alone(runsh):
    """AUTH-08: `run.sh --set WIDGET_AUTH=w2`: the run takes w2 for the widget's setting; the next
    run, without it, takes the configured w1 again, and the project's file is as it was."""
    before = runsh.project.read_text()
    done, env, _ = runsh("--set", "WIDGET_AUTH=w2")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (env.get("WIDGET_AUTH"), env.get("WIDGET_KEY"), env.get("WIDGET_HOST")) == ("w2", "k2", "h2")
    done, env, _ = runsh()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (env.get("WIDGET_AUTH"), env.get("WIDGET_KEY"), env.get("WIDGET_HOST")) == ("w1", "k1", None)
    assert runsh.project.read_text() == before


def test_AUTH_08_set_of_the_agents_authentication_setting_takes_that_entry(runsh):
    """AUTH-08: `run.sh --set CLAUDE_AUTH=tok2`: the run's agent's setting names tok2."""
    done, env, _ = runsh("--set", "CLAUDE_AUTH=tok2")
    assert done.returncode == 0, done.stdout + done.stderr
    assert env.get("CLAUDE_AUTH") == "tok2"


@pytest.mark.parametrize("var", ["WIDGET_KEY", "WIDGET_HOST", "WIDGET_KEY_FILE", "GH_HOST", "GH_APP_ID",
                                 "GCP_VM_SERVICE_ACCOUNT"])
def test_AUTH_26_set_of_a_variable_an_authentication_fills_stops_the_run_with_status_1(runsh, var):
    """AUTH-26: `run.sh --set` of a variable an auth setting (the widget's, gcp-vm's) or a kind
    (token-auth's) fills: the run stops before its host stages, naming the variable, exit status 1."""
    done, env, created = runsh("--set", f"{var}=forged")
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"exit {done.returncode}:\n{said}"
    assert env is None, f"a host stage ran with {var}={env.get(var)}"
    assert not created, "a sandbox was created"
    assert var in said, said


def test_AUTH_24_USR_03_run_sh_hands_every_host_stage_a_settings_directory_with_the_runs_entries(sb, runsh):
    """AUTH-24, USR-03: a run run.sh starts hands its host stages SANDBOX_SETTINGS_DIR, the absolute path of a settings directory whose auth.json holds
    the entries the run names, and no other: whether the user's own is the default one or another. It is the plan's: not the user's."""
    for more in ({"SANDBOX_SETTINGS_DIR": None}, {}):
        done, env, _ = runsh(**more)
        assert done.returncode == 0, done.stdout + done.stderr
        handed = env.get("SANDBOX_SETTINGS_DIR") or ""
        assert handed.startswith("/") and "tok" in (env["ENTRIES"] or []) and "w1" in env["ENTRIES"], f"AUTH-24: {handed}: {env['ENTRIES']}"
        assert env["ENTRIES"] == ["tok", "w1"], f"USR-03: entries the run does not name: {env['ENTRIES']}"
        assert handed not in (str(settings_of(sb)), str(sb.home / ".config/claude-sandbox")), f"USR-03: the user's own directory: {handed}"


def test_USR_01_USR_02_run_sh_opens_none_of_the_users_files_for_a_run_it_starts(sb, runsh):
    """USR-01, USR-02: a run that run.sh starts, with a project's file and authentications, goes on as ever, and run.sh's process has opened and listed nothing in the settings directory, nor
    the project's file, which its environment names: the user's executor works the plan out."""
    opened = Opened(sb.tmp / "heard")
    done, env, created = runsh(**opened.env)
    assert done.returncode == 0 and created and env.get("WIDGET_KEY") == "k1", done.stdout + done.stderr
    found = opened.below(settings_of(sb), sb.home / ".config/claude-sandbox", runsh.project)
    assert not found, f"USR-01: run.sh, or the run's process, opened the user's own files: {found}"


def test_USR_24_run_sh_of_another_settings_directory_stops_naming_both_and_starts_nothing(sb, runsh):
    """USR-24: run.sh from a shell whose SANDBOX_SETTINGS_DIR names another directory than the sandbox's: exit status 1 and an error message that names both and ./install.sh; no host stage ran, nothing was started."""
    other = sb.tmp / "other-settings"
    shutil.copytree(settings_of(sb), other)
    done, env, created = runsh(SANDBOX_SETTINGS_DIR=str(other))
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"USR-24: exit {done.returncode}:\n{said}"
    assert str(other) in said and (str(settings_of(sb)) in said or str(sb.home / ".config/claude-sandbox") in said) and "./install.sh" in said, f"USR-24: {said}"
    assert env is None and not created, "USR-24: a run of another settings directory was started"
