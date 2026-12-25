"""Acceptance tests of a run's plan (REQUIREMENTS.md › Services › A run's plan and the user's own files: USR-02, USR-03, USR-06, USR-07,
USR-10, USR-11; › Polling service: POLL-22; SECURITY.md: SEC-91), for part 4.2 of stage 4: what the driver that starts a run reads of the user's files and hands the sandbox
service with the start, and what the run then has.

A checkout of the test's own (`own_checkout`) with a plugin `reader`, whose hook logs what it finds: its configuration, its environment,
the settings directory it is handed and what is in it, and at each variable its manifest's `hostFiles` declare. The user's files are HOME's
~/.config/claude-sandbox (conftest.py's `configured`) and files the test makes beside it. A run is started as a driver starts one: a process
of the checkout's driver interface (DRIVE) that asks for a session, which the sandbox service's daemon in HOME holds.

That the plan is handed with the start, and that a run takes nothing else, is seen thus: a server of the test's in the sandbox service's place
(StandIn) is sent the driver's `start`; then the user's files are changed, or gone; and that very request, whatever it is made of, is sent to the
real service, whose run finds what there was as the driver asked."""
import base64
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from support.harness import FakeDocker, load

from acceptance.services import SANDBOX, STATE, Processes, StandIn, ask, holds, needs_services, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
# Secrets of the user's, each a word of its own that is looked for wherever it must not be: made anew in each process of the tests', so that nothing
# else on this machine (an editor, a shell that shows this file) has them.
AGENTS, KEY, PEM, OTHER, OTHER_PEM, FILE, DEEP, UNUSED = (f"secret-{os.urandom(12).hex()}" for _ in range(8))

HOOK = '''
import json, os, stat

def tree(path):
    """What is at a path: {relative name: [mode, text]} of a directory's files, or [mode, text] of a file, or None."""
    def one(p):
        try:
            return [stat.S_IMODE(os.stat(p).st_mode), open(p).read()]
        except OSError as e:
            return [None, type(e).__name__]
    if os.path.isdir(path):
        return {os.path.relpath(os.path.join(at, f), path): one(os.path.join(at, f)) for at, _, files in os.walk(path) for f in sorted(files)}
    return one(path) if os.path.lexists(path) else None

def register(api):
    api.on_start(start)

def start(run):
    names = [n for n in run.env if n.startswith(("READER_", "UNUSED_", "WIDGET_")) or n in ("GOOGLE_APPLICATION_CREDENTIALS", "SANDBOX_HOST_NAME")]
    settings = run.env.get("SANDBOX_SETTINGS_DIR") or "/nowhere"
    found = {"greeting": run.config(".greeting", ""), "env": {n: run.env[n] for n in names}, "at": {n: tree(run.env[n]) for n in names},
             "settings": settings, "in_settings": tree(settings),
             "settings_mode": stat.S_IMODE(os.stat(settings).st_mode) if os.path.isdir(settings) else None}
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps(found) + "\\n")
    run.pass_value("READ", "yes")
'''
READER = {"title": "reader", "priority": 50, "scope": "project",
          "authTypes": {"widget-key": {"required": ["key", "pemFile"], "optional": [], "secrets": ["key"]}},
          "settings": [{"key": "auth", "env": "WIDGET_AUTH", "type": "auth", "auth": "widget-key", "label": "Widget",
                        "fills": {"key": "WIDGET_KEY", "pemFile": "WIDGET_PEM_FILE"}},
                       {"key": "greeting", "env": "GREETING", "type": "string", "label": "Greeting"},
                       {"key": "vaults", "env": "VAULTS", "type": "list", "label": "Vaults", "items": {"type": "object", "fields": [
                           {"key": "name", "type": "string"}, {"key": "auth", "type": "auth", "auth": "widget-key"}]}},
                       {"key": "routes", "env": "READER_ROUTES", "type": "list", "label": "Routes", "items": {"type": "object", "fields": [
                           {"key": "auth", "type": "auth", "auth": "gcp-service-account"}]}}],
          "hostFiles": [{"env": "READER_FILE", "default": "~/.config/reader/one.txt", "kind": "file"},
                        {"env": "READER_DIR", "default": "/nonexistent/reader", "kind": "directory"}]}
# A driver's process: the session it asks for, printed.
DRIVE = '''
import json, sys
sys.path.insert(0, {src!r})
from interfaces.driver.host import sessions
kind, run_id = sys.argv[1:]
held = sessions.connect()
if kind == "terminal":  # as run.sh in a terminal starts one (INST-01)
    said = held.terminal(["--project", "p", "--role", "r", "--run-id", run_id], project="p", run_id=run_id, role="r", size=[24, 80])
elif kind == "group":  # a project group's run on a project (ORC-231)
    said = held.run("p", "run", run_id, role="r", group="g")
else:  # as the web UI and the orchestrator do
    said = held.run("p", kind, run_id, role="r")
print(json.dumps(said["session"]))
'''


class Planned:
    """The user's files and the checkout: `.write(greeting, key, …)` them, `.drive(kind)` the driver's process, `.run(kind)` a session of the run
    to its end: what the hook logged; `.captured(kind)` the `start` it asks for."""

    def __init__(self, sb, configured, copy, service):
        self.sb, self.configured, self.copy, self.service = sb, configured, copy, service
        self.log, self.dir = sb.tmp / "log.jsonl", configured.dir
        self.one, self.folder = sb.home / ".config/reader/one.txt", sb.tmp / "reader-dir"
        copy.plugin("reader", READER, HOOK)
        copy.plugin("unused", {"title": "unused", "priority": 60, "scope": "project", "settings": [],
                               "hostFiles": [{"env": "UNUSED_FILE", "default": str(sb.tmp / "unused.txt"), "kind": "file"}]}, "def register(api):\n    pass\n")
        (sb.tmp / "unused.txt").write_text(UNUSED)
        sb.env.update(LOG=str(self.log), READER_DIR=str(self.folder))
        self.write()
        sb.docker()

    def write(self, greeting="hello", key=KEY, pem=PEM, briefing="Be kind.", one=FILE, deep=DEEP):
        """The user's files as a run is to find them."""
        c = self.configured
        c.projects = {"p": {"group": "g", "plugins": {"reader": {"enabled": True, "auth": "w1", "greeting": greeting,
                                                                      "vaults": [{"name": "deep", "auth": "w3"}]}}}}
        c.roles = {"r": {"briefing": briefing}}
        c.auth = {"tok": {"type": "claude-token", "token": AGENTS}, "w1": {"type": "widget-key", "key": key},
                  "w3": {"type": "widget-key", "key": "of-a-vault"}, "nobodys": {"type": "widget-key", "key": OTHER}}
        self.more()
        c.write()
        for entry, text in (("w1", pem), ("nobodys", OTHER_PEM)):
            self.file(c.dir / "auth-files" / entry / "pem", text)
        self.file(self.one, one)
        self.file(self.folder / "top.txt", "top")
        self.file(self.folder / "a/b/deep.txt", deep)

    def more(self) -> None:
        """What a test has in the configuration besides, each time it is written."""

    @staticmethod
    def file(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o600)
        return path

    def gone(self) -> None:
        """The user's files away, but the services' environment file."""
        for path in self.dir.iterdir():
            if path.name != "environment":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        shutil.rmtree(self.one.parent)
        shutil.rmtree(self.folder)

    def drive(self, kind="run", run_id=RUN_ID, **env):
        script = DRIVE.format(src=str(self.copy.root / "src"))
        return subprocess.run([sys.executable, "-c", script, kind, run_id], cwd=self.sb.cwd, env=self.sb._env(env), capture_output=True,
                              text=True, timeout=90)

    def ended(self, session: str) -> dict:
        """The session once it is over: its summary; what it printed is in `.printed(id)`."""
        def over():
            said = ask(self.sb.home, "get", {"id": session}, name=SANDBOX[1])
            return said if said.get("ok", {}).get("exit") is not None else None
        said = until(over, 90, 0.2)
        assert said, f"the session goes on:\n{self.printed(session)}"
        return said["ok"]

    def printed(self, session: str) -> str:
        file = self.sb.home / STATE / "sessions" / session / "out"
        return file.read_text(errors="replace") if file.exists() else "(nothing)"

    def logged(self, session: str) -> dict:
        """What the hook logged in the session's run, which went well."""
        summary = self.ended(session)
        assert summary["exit"] == 0 and self.log.exists(), f"the run ended with {summary['exit']}:\n{self.printed(session)}"
        return json.loads(self.log.read_text().splitlines()[-1])

    def run(self, kind="run", **env) -> dict:
        self.log.unlink(missing_ok=True)
        done = self.drive(kind, **env)
        assert done.returncode == 0, f"the driver could not start the run:\n{done.stdout}\n{done.stderr}"
        return self.logged(json.loads(done.stdout.splitlines()[-1])["id"])

    def captured(self, kind="run") -> dict:
        """The args of the `start` the driver sends, asked of a server of the test's; the real service is stopped meanwhile."""
        with self.service.sandbox.wire() as w:
            ops = w.call("hello")["ok"]["ops"]
        kept = self.sb.home / STATE / "runs" / f"{RUN_ID}.json"
        record = json.loads(kept.read_text()) if kept.exists() else None
        self.service.sandbox.stop()

        def answer(request):
            if request["op"] == "records":  # what the driver interface keeps of the run (SBX-17), as it is
                return {"ok": {"record.get": record and {"value": record, "version": "1"}, "record.list": []}.get(request["args"]["op"], "2")}
            return {"ok": None}
        with StandIn(self.sb.home, SANDBOX[1], ops, answer=answer) as service:
            done = self.drive(kind)
            asked = service.asked("start")
        self.service.sandbox.start()
        assert len(asked) == 1, f"USR-02: the driver asked for {len(asked)} starts:\n{done.stderr}"
        return asked[0]["args"]

    def created(self) -> list:
        return FakeDocker(self.sb.tmp / "fake-docker").created()


@pytest.fixture
def planned(sb, configured, own_checkout, credentials_service):
    needs_services(own_checkout.root)
    return Planned(sb, configured, own_checkout, credentials_service)


# --- USR-02 --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["run", "resume", "terminal"])
@pytest.mark.parametrize("since", ["changed", "gone"])
def test_USR_02_a_run_takes_its_configuration_from_the_plan_handed_with_the_start_alone(planned, kind, since):
    """USR-02: the driver works the run's configuration out itself and hands it over with the start: once it has asked, the project's
    file, the role, the authentication file with its files and the host files are changed, or gone. The start as it was asked for gives a run whose
    hook finds the greeting, the entry's key and file and the host files there were, and whose container has the role's briefing there was: neither the run's
    process nor its job read them again. The same for a run that is resumed, and for one that run.sh starts in a terminal."""
    if kind == "resume":
        assert planned.run()["greeting"] == "hello"
        planned.write(greeting="hello again", briefing="Be kinder.")
    asked = planned.captured(kind)
    if since == "changed":
        planned.write("changed", "changed", "changed", "changed", "changed", "changed")
    else:
        planned.gone()
    planned.log.unlink(missing_ok=True)
    said = ask(planned.sb.home, "start", asked, name=SANDBOX[1])
    assert "ok" in said, f"USR-02: the start as the driver asked for it: {said}"
    found = planned.logged(said["ok"]["session"]["id"])
    greeting, briefing = ("hello again", "Be kinder.") if kind == "resume" else ("hello", "Be kind.")
    assert found["greeting"] == greeting, f"USR-02: the job's configuration is not the plan's: {found['greeting']!r}"
    assert found["env"].get("WIDGET_KEY") == KEY, "USR-02: the entry's key is not the plan's"
    assert found["at"]["WIDGET_PEM_FILE"] and found["at"]["WIDGET_PEM_FILE"][1] == PEM, f"USR-03: the entry's file: {found['at']['WIDGET_PEM_FILE']}"
    assert found["at"]["READER_FILE"] and found["at"]["READER_FILE"][1] == FILE, f"USR-03: the host file: {found['at'].get('READER_FILE')}"
    env = dict(e.split("=", 1) for e in planned.created()[-1]["Env"])
    assert briefing in env.get("ROLE_BRIEFING", ""), f"USR-02: the run's process took the briefing from elsewhere: {env.get('ROLE_BRIEFING')!r}"


def test_USR_02_USR_03_the_start_has_the_plan_as_an_argument_of_its_own(planned):
    """USR-02, USR-03, SEC-91: the driver's `start` has the plan in `plan` (ARCHITECTURE.md, A run's plan): `run`; `files`, each file by its path in the plan's directory, its
    content in base64: the authentication file with the entries the run names, an entry's file, the host file and what the host directory holds; `paths`, each
    variable that names a path there, by that path; `user`, where the user's settings directory is, resolved. `argv` says that there is one (`--planned`), and has nothing of it."""
    asked = planned.captured()
    plan = asked.get("plan")
    assert isinstance(plan, dict) and set(plan) == {"run", "files", "paths", "user"}, f"USR-02: the start's plan is {plan and sorted(plan)}"
    assert "--planned" in asked["argv"], asked["argv"]
    assert all(set(f) == {"path", "data"} for f in plan["files"]), [sorted(f) for f in plan["files"]]
    files = {f["path"]: base64.b64decode(f["data"], validate=True).decode() for f in plan["files"]}
    entries = json.loads(files.pop("settings/auth.json"))
    assert sorted(entries) == ["tok", "w1", "w3"] and entries["w1"]["key"] == KEY, f"USR-03: the plan's entries: {sorted(entries)}"
    assert files == {"settings/auth-files/w1/pem": PEM, "host/READER_FILE": FILE, "host/READER_DIR/top.txt": "top", "host/READER_DIR/a/b/deep.txt": DEEP}, \
        f"USR-03: the plan's files: {sorted(files)}"
    assert plan["paths"] == {"SANDBOX_SETTINGS_DIR": "settings", "WIDGET_PEM_FILE": "settings/auth-files/w1/pem", "READER_FILE": "host/READER_FILE",
                             "READER_DIR": "host/READER_DIR"}, plan["paths"]
    assert plan["user"]["settings_dir"] == str(planned.dir.resolve()), plan["user"]
    argv = json.dumps(asked["argv"])
    for secret in (KEY, PEM, FILE, DEEP, AGENTS):
        assert not holds(argv, secret), "SEC-91: something of the plan is in the run's argv"


# --- USR-03 --------------------------------------------------------------------------------------------------------------

def test_USR_03_the_plan_holds_only_the_entries_the_run_names_and_the_files_its_manifests_declare(planned):
    """USR-03: of the authentication file the run's job finds, in the settings directory SANDBOX_SETTINGS_DIR names, the entries its
    configuration names alone (the agent's, the plugin's, and one named within a list, as a route's or a VPN service's is), the plugin's with its file; the host file, by default at a place under HOME, and the
    host directory with all it holds, each at a path other than the user's, which its variable names. Neither the start nor anything the job finds
    holds an entry no setting names, its file, or a host file of a plugin that is off."""
    asked = json.dumps(planned.captured())
    for secret, what in ((OTHER, "an entry nobody names"), (OTHER_PEM, "that entry's file"), (UNUSED, "a host file of a plugin that is off")):
        assert not holds(asked, secret), f"USR-03: the start carries {what}"
    found = planned.run()
    assert Path(found["settings"]).is_absolute() and found["settings"] != str(planned.dir), \
        f"USR-03: the job is handed the user's settings directory, {found['settings']}"
    inside = found["in_settings"]
    assert "auth.json" in inside, f"USR-03: no authentication file in the plan's settings directory: {sorted(inside)}"
    entries = json.loads(inside["auth.json"][1])
    assert sorted(entries) == ["tok", "w1", "w3"], f"USR-03: the entries of the run's authentication file: {sorted(entries)}"
    assert entries["w1"]["key"] == KEY and entries["tok"]["token"] == AGENTS
    assert not holds(json.dumps(found), OTHER) and not holds(json.dumps(found), OTHER_PEM)
    assert found["at"]["WIDGET_PEM_FILE"][1] == PEM and not found["env"]["WIDGET_PEM_FILE"].startswith(f"{planned.dir}/")
    assert found["env"]["READER_FILE"] != str(planned.one) and found["at"]["READER_FILE"][1] == FILE, \
        f"USR-03: READER_FILE is {found['env'].get('READER_FILE')}, with {found['at'].get('READER_FILE')}"
    assert found["env"]["READER_DIR"] != str(planned.folder), "USR-03: READER_DIR is the user's own directory"
    assert {n: text for n, (_, text) in found["at"]["READER_DIR"].items()} == {"top.txt": "top", "a/b/deep.txt": DEEP}, found["at"]["READER_DIR"]


def test_USR_03_a_host_file_of_the_runs_agent_is_in_the_plan_too(planned):
    """USR-03: the manifest of the run's agent declares a host file: its hook finds it at the plan's path."""
    file = planned.copy.agents / "claude/agent.json"
    manifest = json.loads(file.read_text())
    mine = planned.file(planned.sb.tmp / "agents-own.txt", "of-the-agent")
    file.write_text(json.dumps({**manifest, "hostFiles": [*manifest.get("hostFiles", []),
                                                          {"env": "READER_OF_THE_AGENT", "default": str(mine), "kind": "file"}]}))
    found = planned.run()
    assert found["at"].get("READER_OF_THE_AGENT") and found["at"]["READER_OF_THE_AGENT"][1] == "of-the-agent", found["env"]
    assert found["env"]["READER_OF_THE_AGENT"] != str(mine), "USR-03: the user's own path"


# --- USR-07 --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("wrong", ["no-file", "no-directory", "unreadable-file", "unreadable-directory", "no-default"])
def test_USR_07_a_host_file_that_cannot_be_had_is_left_out_with_its_variable_as_configured(planned, wrong):
    """USR-07: a declared file or directory that is not there, or that the user cannot read, is left out of the plan and stops nothing: its
    variable names the path as configured (in the environment, or the manifest's default), so that its plugin can say what is missing; the other one of the
    manifest is in the plan all the same."""
    env, locked = {}, None
    if wrong in ("no-file", "unreadable-file"):
        env["READER_FILE"] = str(planned.file(planned.sb.tmp / "chosen.txt", "chosen"))
        locked = planned.sb.tmp / "chosen.txt"
    elif wrong in ("no-directory", "unreadable-directory"):
        locked = planned.folder
    if wrong.startswith("no-") and locked is not None:
        shutil.rmtree(locked) if locked.is_dir() else locked.unlink()
    elif locked is not None:
        locked.chmod(0)
    if wrong == "no-default":
        env["READER_DIR"] = None
    try:
        found = planned.run(**env)
    finally:
        if locked is not None and locked.exists():
            locked.chmod(0o700)
    missing, there = ("READER_FILE", "READER_DIR") if "file" in wrong else ("READER_DIR", "READER_FILE")
    configured = "/nonexistent/reader" if wrong == "no-default" else str(locked)
    assert found["env"].get(missing) == configured, f"USR-07: {missing} is {found['env'].get(missing)}, not the path as configured, {configured}"
    user = {"READER_FILE": str(planned.one), "READER_DIR": str(planned.folder)}[there]
    assert found["env"].get(there) not in (None, user) and found["at"][there], f"USR-03: {there} is not in the plan: {found['env'].get(there)}"


# --- USR-06 --------------------------------------------------------------------------------------------------------------

def test_USR_06_a_plan_of_just_under_640_kib_is_handed_over_whole(planned):
    """USR-06 (its other side): 400 KiB in one file and 239 KiB in another, with the entries under 640 KiB together: the run starts, and its hook
    finds both whole at the plan's paths."""
    planned.file(planned.folder / "a/b/deep.txt", "d" * (400 << 10))
    planned.file(planned.one, "o" * (238 << 10))
    found = planned.run()
    assert found["env"].get("READER_FILE") not in (None, str(planned.one)), "USR-03: the host file is not at a path of the plan's"
    assert len(found["at"]["READER_FILE"][1]) == 238 << 10 and len(found["at"]["READER_DIR"]["a/b/deep.txt"][1]) == 400 << 10


@pytest.mark.parametrize("way", ["a-session", "a-process-of-its-own"])
def test_USR_06_a_plan_of_more_than_640_kib_stops_the_start_naming_its_largest_file_and_starts_nothing(planned, way):
    """USR-06: 400 KiB in a file of the host directory and 241 KiB in the host file, neither too much alone: the start stops with an error
    message that names the largest file and its size (400 KiB, 409600 bytes); the run's driver, a process of its own (runs.command()), exits with
    status 1; no hook ran, no container was started, and no session is left."""
    largest = planned.file(planned.folder / "a/b/deep.txt", "d" * (400 << 10))
    planned.file(planned.one, "o" * (241 << 10))
    if way == "a-session":
        done = planned.drive()
        assert done.returncode != 0, f"USR-06: the driver started the run: {done.stdout}"
    else:
        done = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd,
                              env=planned.sb._env({}), capture_output=True, text=True, timeout=120)
        assert done.returncode == 1, f"USR-06: exit {done.returncode}\n{done.stdout}\n{done.stderr}"
    said = done.stdout + done.stderr
    assert str(largest) in said, f"USR-06: the largest file, {largest}, is not named:\n{said[-3000:]}"
    assert re.search(r"\b400(\.0+)? ?(KiB|K\b)|\b409[ ,.]?600\b", said), f"USR-06: its size is not given:\n{said[-3000:]}"
    assert not planned.log.exists(), "USR-06: a hook ran"
    assert not planned.created(), "USR-06: a container was started"
    listed = ask(planned.sb.home, "list", name=SANDBOX[1])["ok"]
    assert not [s for s in listed if s["exit"] is None], f"USR-06: a session runs: {listed}"


# --- SEC-91 --------------------------------------------------------------------------------------------------------------

def test_SEC_91_the_plan_its_tokens_and_its_environment_are_on_no_command_line_and_its_files_the_users_alone(planned):
    """SEC-91, USR-03: from the driver's ask to the run's end, no process of the user's has on its command line, nor was docker given on its, what the plan
    holds (an entry's key, its file, the agent's token, the host files) or a token of a caller of the run's; what is in the plan's files alone (the
    agent's token, the files) is in no process's environment either, nor in a line the services or the session say. What the job finds is a settings
    directory only the user can enter, its files the user's alone to read."""
    with Processes() as seen:
        done = planned.drive()
        assert done.returncode == 0, done.stderr
        session = json.loads(done.stdout.splitlines()[-1])["id"]
        found = planned.logged(session)
    home = planned.sb.home
    [run] = {p.name for p in (home / STATE / "plugin-data/runs").glob(f"{RUN_ID}-*")} or {None}
    identities = ["driver", "executor", f"holder@{session}", *([f"executor@{run}", f"agent:claude@{run}", f"plugin:reader@{run}"] if run else [])]
    in_files = {"the agent's token": AGENTS, "the entry's file": PEM, "the host file": FILE, "the host directory's file": DEEP}
    secrets = {**in_files, "the entry's key": KEY, **{f"the token of {i}": token(home, i).rpartition(".")[2] for i in identities}}
    calls = "\n".join(json.dumps(c) for c in FakeDocker(planned.sb.tmp / "fake-docker").calls() if c[0] != "create")
    for what, secret in secrets.items():
        assert not [line for line in seen.lines if holds(line, secret)], f"SEC-91: {what} was on a command line"
        assert not holds(calls, secret), f"SEC-91: {what} is on a command line of docker's"
    said = planned.printed(session) + "".join(p.said() for p in planned.service.processes)
    for what, secret in in_files.items():
        assert not [e for e in seen.environs if holds(e, secret)], f"SEC-91: {what} was in a process's environment"
        assert not holds(said, secret), f"SEC-91: {what} is in what the services or the session said"
    assert found["settings"] != str(planned.dir), "USR-03: the job is handed the user's settings directory"
    assert found["settings_mode"] == stat.S_IRWXU, f"SEC-91: the plan's settings directory has the mode {oct(found['settings_mode'])}"
    assert found["in_settings"]["auth.json"][0] & 0o077 == 0, oct(found["in_settings"]["auth.json"][0])
    assert found["at"]["READER_FILE"][0] & 0o077 == 0, oct(found["at"]["READER_FILE"][0])


# --- USR-10 --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["run", "resume", "terminal", "a-process-of-its-own"])
def test_USR_10_a_run_is_told_the_name_the_host_has_for_its_driver(planned, kind):
    """USR-10: SANDBOX_HOST_NAME in the environment of the run's hooks is the name the host has for the driver's process, whichever way the run is started, though the
    environment of its starter holds another for it."""
    forged = {"SANDBOX_HOST_NAME": "a-forged-name"}
    if kind == "a-process-of-its-own":
        done = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd,
                              env=planned.sb._env(forged), capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        found = json.loads(planned.log.read_text().splitlines()[-1])
    else:
        if kind == "resume":
            planned.run()
        found = planned.run(kind, **forged)
    assert found["env"].get("SANDBOX_HOST_NAME") == socket.gethostname(), f"USR-10: it is told {found['env'].get('SANDBOX_HOST_NAME')}"


# --- USR-11 --------------------------------------------------------------------------------------------------------------

GOOGLE = "GOOGLE_APPLICATION_CREDENTIALS"
LOGIN, UPLOADED = (f"secret-{os.urandom(12).hex()}" for _ in range(2))


def with_google(planned, named: bool = True, uploaded: bool = False) -> Path:
    """The user's Google login at its default place, and an entry `g` of the type gcp-service-account, which the run names within a list (as a route's is) where
    `named`, its credentialFile in place where `uploaded`: the login's path."""
    def more():
        c = planned.configured
        c.auth["g"] = {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"}
        if named:
            c.projects["p"]["plugins"]["reader"]["routes"] = [{"auth": "g"}]
    planned.more = more
    planned.write()
    if uploaded:
        planned.file(planned.dir / "auth-files/g/credential", UPLOADED)
    return planned.file(planned.sb.home / ".config/gcloud/application_default_credentials.json", LOGIN)


@pytest.mark.parametrize("where", ["its-default-place", "its-variable"])
def test_USR_11_a_run_that_names_a_google_entry_has_the_users_google_login_in_its_plan(planned, where):
    """USR-11: the run's configuration names, in a list, a `gcp-service-account` entry whose credentialFile is not in place: the plan holds the user's application default
    credentials, from their variable in the driver's environment, else their place under HOME; the hook finds them at a path of the plan's, which the variable names,
    with the content they had as the driver asked. What they hold is on no command line, in no process's environment, and in nothing the services or the session say."""
    login, env = with_google(planned), {}
    if where == "its-variable":
        login.write_text("not this one")
        login = planned.file(planned.sb.tmp / "elsewhere/adc.json", LOGIN)
        env[GOOGLE] = str(login)
    planned.sb.env.update(env)
    plan = planned.captured().get("plan") or {}
    assert (plan.get("paths") or {}).get(GOOGLE) == f"host/{GOOGLE}", f"USR-11: the variable names {(plan.get('paths') or {}).get(GOOGLE)} in the plan"
    assert plan["user"].get("host_files") == {GOOGLE: str(login)}, f"USR-04: where the driver had it: {plan['user']}"
    with Processes() as seen:
        done = planned.drive()
        assert done.returncode == 0, done.stderr
        session = json.loads(done.stdout.splitlines()[-1])["id"]
        found = planned.logged(session)
    assert found["at"].get(GOOGLE) and found["at"][GOOGLE][1] == LOGIN, f"USR-11: the hook finds {found['at'].get(GOOGLE)}"
    assert found["env"][GOOGLE] != str(login) and found["at"][GOOGLE][0] & 0o077 == 0, "USR-11: the user's own file, or one that others may read"
    said = planned.printed(session) + "".join(p.said() for p in planned.service.processes)
    assert not holds("\n".join([*seen.lines, *seen.environs, said]), LOGIN), "USR-11: the login is on a command line, in an environment or in a log"


@pytest.mark.parametrize("why", ["no-entry-named", "a-credential-file-in-place"])
def test_USR_11_a_run_that_does_not_need_the_users_google_login_has_none_of_it(planned, why):
    """USR-11: the authentication file has a `gcp-service-account` entry the run does not name, or one it names whose credentialFile is in place: neither the start nor
    anything the hook finds holds the user's application default credentials; the credentialFile of the entry it names is there."""
    with_google(planned, named=why != "no-entry-named", uploaded=True)
    asked = planned.captured()
    assert not holds(json.dumps(asked), LOGIN), "USR-11: the start carries the user's Google login"
    assert holds(json.dumps(asked), UPLOADED) == (why != "no-entry-named"), "USR-03: the entry's credentialFile"
    found = planned.run()
    assert LOGIN not in json.dumps(found), "USR-11: the run's hook finds the user's Google login"
    if why != "no-entry-named":
        assert found["in_settings"]["auth-files/g/credential"][1] == UPLOADED


@pytest.mark.parametrize("configured_as", [None, "/nonexistent/adc.json"], ids=["unset", "set"])
def test_USR_11_where_the_file_is_not_there_the_variable_stays_as_the_users_environment_has_it(planned, configured_as):
    """USR-11: the run names such an entry, and there is no such file: the run starts; the variable is unset where the user's environment sets none, so that Google's
    library goes on to the metadata server, and what it names there where it sets one."""
    with_google(planned).unlink()
    found = planned.run(**{GOOGLE: configured_as})
    assert found["env"].get(GOOGLE) == configured_as, f"USR-11: {GOOGLE} is {found['env'].get(GOOGLE)}"


# --- POLL-22 ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def leading(planned):
    """A project group's run on project p, its role orchestrating the group, whose branch a forge provider of the test's makes, which the run's process asks the polling
    service for (ORC-236): the calls it had, `leading()`."""
    groups = load("src/interfaces/tests/acceptance/test_group_run_on_project.py")
    calls = planned.sb.tmp / "forge-calls.jsonl"
    planned.copy.plugin("forger", {"scope": "project", "priority": 90, "operations": groups.OPERATIONS}, groups.FORGER.format(
        calls=str(calls), answer=str(planned.sb.tmp / "none.json"), docker=str(planned.sb.tmp / "fake-docker/calls.jsonl")))

    def more():
        c = planned.configured
        c.roles["r"]["groupSettings"] = {"g": {"orchestrates": True}}
        c.projects["p"]["repo"] = groups.REPO_P
        c.projects["p"]["plugins"]["forger"] = {"enabled": True}
    planned.more = more
    planned.write()
    return lambda: [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def test_POLL_22_ORC_236_a_groups_run_on_a_project_has_its_branch_made_by_the_polling_service(planned, leading):
    """POLL-22, ORC-236: a session of a group's run on a project: its process, whose settings directory is the plan's, names to the polling service the one its driver read
    the plan from: it is served, and the run's branch is made on the forge, before the container."""
    found = planned.run("group")
    assert found["settings"] != str(planned.dir), "USR-03: the job is handed the user's settings directory"
    asked = leading()
    [created] = planned.created()
    branch = dict(e.split("=", 1) for e in created["Env"])["RUN_BRANCH"]
    assert [c["arg"].get("name") for c in asked] == [branch] and asked[0]["containers_before"] == 0, f"ORC-236: asked to make {asked}, for {branch}"


def test_POLL_22_a_run_of_another_settings_directory_is_refused_naming_both_and_never_the_plans(planned, leading):
    """POLL-22: the driver goes by another settings directory (the same content, SANDBOX_SETTINGS_DIR) than the polling service: the group's run on a project stops before
    its container, saying both paths, the driver's and the service's, and nothing of the plan's own; no branch is made."""
    other = planned.sb.tmp / "other-settings"
    shutil.copytree(planned.dir, other)
    done = planned.drive("group", SANDBOX_SETTINGS_DIR=str(other))
    assert done.returncode == 0, done.stderr
    session = json.loads(done.stdout.splitlines()[-1])["id"]
    summary, said = planned.ended(session), planned.printed(session)
    assert summary["exit"] not in (0, None), f"POLL-22: the run went on:\n{said}"
    assert str(other) in said and str(planned.dir) in said, f"POLL-22: not both settings directories are named:\n{said[-3000:]}"
    assert f"{STATE}/sessions" not in said, f"POLL-22: the plan's own directory is named:\n{said[-3000:]}"
    assert not leading() and not planned.created(), "POLL-22: a branch was made, or a container started"
