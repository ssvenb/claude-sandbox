"""Acceptance tests of a run's plan (REQUIREMENTS.md › Services › A run's plan and the user's own files: USR-02, USR-03, USR-06, USR-07,
USR-10, USR-11; USR-14, USR-15, USR-24; › Polling service: POLL-22; SECURITY.md: SEC-91), for parts 4.2 and 4.3b2 of stage 4 and step 5.4 of stage 5: what the user's executor reads of the user's files for
a run that a driver asks the sandbox service for, and what the run then has. How the three of them settle it: test_run_plan_job.py.

A checkout of the test's own (`own_checkout`) with a plugin `reader`, whose hook logs what it finds: its configuration, its environment,
the settings directory it is handed and what is in it, and at each variable its manifest's `hostFiles` declare. The user's files are HOME's
~/.config/claude-sandbox (conftest.py's `configured`) and files the test makes beside it. A run is started as a driver starts one: a process
of the checkout's driver interface (DRIVE) that asks for a session, which the sandbox service's daemon in HOME holds.

What a driver asks for is seen by a server of the test's in the sandbox service's place (StandIn), which is sent its `start` (`captured`): that very request, whatever
it is made of, may then be sent to the real service. A run's plan itself is seen by a job executor of the test's in the user's one's place (`asking`; acceptance/planning.py), which
is sent the job `plan`, and has it worked out as the real one would (`plan`)."""
import base64
import contextlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from support.harness import FakeDocker, load

from acceptance import google_stub
from acceptance.planning import Asked, plan_in
from acceptance.services import agents_creates, SANDBOX, STATE, Processes, StandIn, ask, holds, needs_services, token, until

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
# A hook of a plugin that goes first: it waits until the test has changed the user's files.
WAITS = '''
import os, time

def register(api):
    api.on_start(start)

def start(run):
    end = time.monotonic() + 120
    while not os.path.exists(os.environ["CHANGED"]):
        assert time.monotonic() < end, "the test changed nothing"
        time.sleep(0.05)
'''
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

    def driver(self, kind="run", run_id=RUN_ID) -> list[str]:
        """The driver's process, its argv."""
        return [sys.executable, "-c", DRIVE.format(src=str(self.copy.root / "src")), kind, run_id]

    def drive(self, kind="run", run_id=RUN_ID, **env):
        return subprocess.run(self.driver(kind, run_id), cwd=self.sb.cwd, env=self.sb._env(env), capture_output=True, text=True, timeout=90)

    @contextlib.contextmanager
    def as_executor(self, kind="run", **env):
        """The driver asking for a run, the test itself the user's executor meanwhile (planning.py's Asked)."""
        self.service.executor.stop()
        try:
            with Asked(self.sb.home, self.driver(kind), self.sb._env(env), self.sb.cwd, self.service.executor.env, self.copy.root) as asked:
                yield asked
        finally:
            self.service.executor.start()

    @contextlib.contextmanager
    def asking(self, kind="run", **env):
        """The same, for a start that is to come to nothing: no session is left of it."""
        with self.as_executor(kind, **env) as asked:
            try:
                yield asked
            finally:
                for s in ask(self.sb.home, "list", name=SANDBOX[1])["ok"]:
                    ask(self.sb.home, "remove", {"id": s["id"]}, name=SANDBOX[1])

    def plan(self, kind="run", **env) -> dict:
        """The plan of the run the driver asks for, as the job `plan` works it out; the start is refused then, so nothing comes of it."""
        with self.asking(kind, **env) as asked:
            job = asked.planning()
            status, printed, complaint = asked.work(job)
            asked.tell(job, 1, err="the test has seen the plan")
            asked.over()
        assert status == 0, f"USR-02: the job `plan` ended with {status}:\n{complaint[-2000:]}"
        return plan_in(printed)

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
        assert len(asked) == 1, f"USR-02: the driver asked for {len(asked)} starts:\n{done.stderr[-2000:]}"
        return asked[0]["args"]

    def created(self) -> list:
        """The creates of the run's agent's container."""
        return [c[2] for c in agents_creates(FakeDocker(self.sb.tmp / "fake-docker").calls())]


@pytest.fixture
def planned(sb, configured, own_checkout, credentials_service):
    needs_services(own_checkout.root)
    return Planned(sb, configured, own_checkout, credentials_service)


def with_plugin(planned, name: str) -> None:
    """The plugin `name`, one the test has added, switched on for the project."""
    more = planned.more

    def and_it() -> None:
        more()
        planned.configured.projects["p"]["plugins"][name] = {"enabled": True}
    planned.more = and_it
    and_it()
    planned.configured.write()


# --- USR-02 --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["run", "resume", "terminal"])
@pytest.mark.parametrize("since", ["changed", "gone"])
def test_USR_02_a_run_takes_its_configuration_from_the_plan_it_was_started_with_alone(planned, kind, since):
    """USR-02: once the sandbox service has answered the start, the project's file, the role, the authentication file with its files and the host files are changed, or
    gone: the run's hook finds the greeting, the entry's key and file and the host files there were, and its container has the role's briefing there was: neither the run's
    process nor its job read them again. The same for a run that is resumed, and for one that run.sh starts in a terminal. (That the run's process and its hooks do begin after the
    change is seen to: the hook waits for it.)"""
    if kind == "resume":
        assert planned.run()["greeting"] == "hello"
        planned.write(greeting="hello again", briefing="Be kinder.")
    changed = planned.sb.tmp / "changed"
    planned.copy.plugin("waits", {"title": "waits", "priority": 1, "scope": "project", "settings": []}, WAITS)
    with_plugin(planned, "waits")
    planned.sb.env["CHANGED"] = str(changed)
    done = planned.drive(kind)
    assert done.returncode == 0, f"the driver could not start the run:\n{done.stderr}"
    if since == "changed":
        planned.write("changed", "changed", "changed", "changed", "changed", "changed")
    else:
        planned.gone()
    planned.log.unlink(missing_ok=True)
    changed.touch()
    found = planned.logged(json.loads(done.stdout.splitlines()[-1])["id"])
    greeting, briefing = ("hello again", "Be kinder.") if kind == "resume" else ("hello", "Be kind.")
    assert found["greeting"] == greeting, f"USR-02: the job's configuration is not the plan's: {found['greeting']!r}"
    assert found["env"].get("WIDGET_KEY") == KEY, "USR-02: the entry's key is not the plan's"
    assert found["at"]["WIDGET_PEM_FILE"] and found["at"]["WIDGET_PEM_FILE"][1] == PEM, f"USR-03: the entry's file: {found['at']['WIDGET_PEM_FILE']}"
    assert found["at"]["READER_FILE"] and found["at"]["READER_FILE"][1] == FILE, f"USR-03: the host file: {found['at'].get('READER_FILE')}"
    env = dict(e.split("=", 1) for e in planned.created()[-1]["Env"])
    assert briefing in env.get("ROLE_BRIEFING", ""), f"USR-02: the run's process took the briefing from elsewhere: {env.get('ROLE_BRIEFING')!r}"


def test_USR_02_USR_03_the_plan_has_the_form_that_the_runs_containers_are_handed_it_in(planned):
    """USR-02, USR-03 (ARCHITECTURE.md, A run's plan): the job `plan` answers a plan with `run`; `files`, each file by its path in the plan's directory, its
    content in base64: the authentication file with the entries the run names, an entry's file, the host file and what the host directory holds; `paths`, each
    variable that names a path there, by that path; `user`, where the user's settings directory is, resolved, and the names of the entries (CPX-09); `follow`, the files to be watched: none here."""
    plan = planned.plan()
    assert set(plan) == {"run", "files", "paths", "user", "follow"}, f"USR-02: the plan is {sorted(plan)}"
    assert all(set(f) == {"path", "data"} for f in plan["files"]), [sorted(f) for f in plan["files"]]
    files = {f["path"]: base64.b64decode(f["data"], validate=True).decode() for f in plan["files"]}
    entries = json.loads(files.pop("settings/auth.json"))
    assert sorted(entries) == ["tok", "w1", "w3"] and entries["w1"]["key"] == KEY, f"USR-03: the plan's entries: {sorted(entries)}"
    assert files == {"settings/auth-files/w1/pem": PEM, "host/READER_FILE": FILE, "host/READER_DIR/top.txt": "top", "host/READER_DIR/a/b/deep.txt": DEEP}, \
        f"USR-03: the plan's files: {sorted(files)}"
    assert plan["paths"] == {"SANDBOX_SETTINGS_DIR": "settings", "WIDGET_PEM_FILE": "settings/auth-files/w1/pem", "READER_FILE": "host/READER_FILE",
                             "READER_DIR": "host/READER_DIR"}, plan["paths"]
    assert plan["user"]["settings_dir"] == str(planned.dir.resolve()), plan["user"]
    assert sorted(plan["user"].get("entries") or []) == ["tok", "w1", "w3"], f"CPX-09: what the credential proxy is to take from the run: {plan['user'].get('entries')}"
    assert plan["follow"] == [], f"USR-13: no file of this plan is ever put anew: {plan['follow']}"


# --- USR-03 --------------------------------------------------------------------------------------------------------------

def test_USR_03_the_plan_holds_only_the_entries_the_run_names_and_the_files_its_manifests_declare(planned):
    """USR-03: of the authentication file the run's job finds, in the settings directory SANDBOX_SETTINGS_DIR names, the entries its
    configuration names alone (the agent's, the plugin's, and one named within a list, as a route's or a VPN service's is), the plugin's with its file; the host file, by default at a place under HOME, and the
    host directory with all it holds, each at a path other than the user's, which its variable names. Neither the plan nor anything the job finds
    holds an entry no setting names, its file, or a host file of a plugin that is off."""
    plan = json.dumps(planned.plan())
    for secret, what in ((OTHER, "an entry nobody names"), (OTHER_PEM, "that entry's file"), (UNUSED, "a host file of a plugin that is off")):
        assert not holds(plan, secret), f"USR-03: the plan carries {what}"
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
    message that names the largest file and its size (400 KiB, 409600 bytes); a run without a session, its own driver (runs.command()), exits with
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
    with the content they had as the run was started. What they hold is on no command line, in no process's environment, and in nothing the services or the session say."""
    login, env = with_google(planned), {}
    if where == "its-variable":
        login.write_text("not this one")
        login = planned.file(planned.sb.tmp / "elsewhere/adc.json", LOGIN)
        env[GOOGLE] = str(login)
    planned.sb.env.update(env)
    plan = planned.plan()
    assert plan["paths"].get(GOOGLE) == f"host/{GOOGLE}", f"USR-11: the variable names {plan['paths'].get(GOOGLE)} in the plan"
    assert plan["user"].get("host_files") == {GOOGLE: str(login)}, f"USR-04: where the user has it: {plan['user']}"
    with Processes() as seen:
        done = planned.drive()
        assert done.returncode == 0, done.stderr
        session = json.loads(done.stdout.splitlines()[-1])["id"]
        found = planned.logged(session)
    assert found["at"].get(GOOGLE) and found["at"][GOOGLE][1] == LOGIN, f"USR-11: the hook finds {found['at'].get(GOOGLE)}"
    assert found["env"][GOOGLE] != str(login) and found["at"][GOOGLE][0] & 0o077 == 0, "USR-11: the user's own file, or one that others may read"
    said = planned.printed(session) + "".join(p.said() for p in planned.service.processes)
    assert not holds("\n".join([*seen.lines, *seen.environs, said]), LOGIN), "USR-11: the login is on a command line, in an environment or in a log"


@pytest.mark.parametrize("variable", ["unset", "names-a-file"])
def test_USR_11_the_default_place_is_in_the_directory_CLOUDSDK_CONFIG_names(planned, variable):
    """USR-11: gcloud's directory moved by CLOUDSDK_CONFIG: the user's application default credentials are looked for there, not in ~/.config/gcloud, where others lie; what GOOGLE_APPLICATION_CREDENTIALS names goes before both."""
    with_google(planned).write_text("of ~/.config/gcloud")
    moved = planned.file(planned.sb.tmp / "moved/application_default_credentials.json", LOGIN)
    env = {"CLOUDSDK_CONFIG": str(moved.parent)}
    if variable == "names-a-file":
        moved.write_text("of the moved directory")
        env[GOOGLE] = str(planned.file(planned.sb.tmp / "elsewhere/adc.json", LOGIN))
    found = planned.run(**env)
    assert found["at"].get(GOOGLE) and found["at"][GOOGLE][1] == LOGIN, f"USR-11: the hook finds {found['at'].get(GOOGLE)}"


@pytest.mark.parametrize("why", ["no-entry-named", "a-credential-file-in-place"])
def test_USR_11_a_run_that_does_not_need_the_users_google_login_has_none_of_it(planned, why):
    """USR-11: the authentication file has a `gcp-service-account` entry the run does not name, or one it names whose credentialFile is in place: neither the plan nor
    anything the hook finds holds the user's application default credentials; the credentialFile of the entry it names is there."""
    with_google(planned, named=why != "no-entry-named", uploaded=True)
    plan = json.dumps(planned.plan())
    assert not holds(plan, LOGIN), "USR-11: the plan carries the user's Google login"
    assert holds(plan, UPLOADED) == (why != "no-entry-named"), "USR-03: the entry's credentialFile"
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


# --- USR-12, USR-13, USR-14: a federated Google credential ----------------------------------------------------------------------

# A hook that mints by whatever Google credential the plan has, with Google's own library, as token-auth's and gcp-vm's do: once, or again and again until $UNTIL is there. It says each token, and each place it found the credential to name.
MINTS = '''
import json, os, time

def places(found):
    if isinstance(found, dict):
        for key, value in found.items():
            if key in ("file", "certificate_config_location", "trust_chain_path", "cert_path", "key_path"):
                yield value
                if key == "certificate_config_location":
                    yield from places(json.load(open(value)))
            yield from places(value)

def register(api):
    api.on_start(start)

def start(run):
    import google.auth
    import google.auth.transport.requests
    own = os.path.join(run.env["SANDBOX_SETTINGS_DIR"], "auth-files/g/credential")
    file = own if os.path.exists(own) else run.env.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    said = None
    while True:
        try:
            credential = google.auth.load_credentials_from_file(file, scopes=["https://www.googleapis.com/auth/cloud-platform"])[0]
            credential.refresh(google.auth.transport.requests.Request())
            token = credential.token
        except Exception as e:
            token = f"{type(e).__name__}: {e}"
        now = {"token": token, "places": sorted(set(places(json.load(open(file))))), "one": open(run.env["READER_FILE"]).read()}
        if now != said:
            said = now
            with open(os.environ["MINTED"], "a") as f:
                f.write(json.dumps({**now, "time": time.time()}) + "\\n")
        if not os.environ.get("UNTIL") or os.path.exists(os.environ["UNTIL"]):
            return
        time.sleep(0.5)
'''


@pytest.fixture
def federal():
    g = google_stub.Google()
    yield g
    g.close()


class Federated:
    """The run names an entry `g` whose credential, its credentialFile or the user's Google login (`held`), is a federated one of `kind`, its further files in gcloud's directory; its hook mints by it: `.minted()` what it said."""

    def __init__(self, planned, federal, kind: str, held: str = "its-credential-file"):
        self.planned, self.log = planned, planned.sb.tmp / "minted.jsonl"
        login = with_google(planned)
        login.unlink()
        self.folder = login.parent
        self.fed = google_stub.Federated(kind, self.folder, federal)
        self.credential = planned.dir / "auth-files/g/credential" if held == "its-credential-file" else login
        self.write(self.fed.credential)
        planned.copy.plugin("minter", {"title": "minter", "priority": 70, "scope": "project", "settings": []}, MINTS)
        more = planned.more

        def with_minter():
            more()
            planned.configured.projects["p"]["plugins"]["minter"] = {"enabled": True}
        planned.more = with_minter
        planned.write()
        planned.sb.env["MINTED"] = str(self.log)

    def write(self, credential: str) -> None:
        self.planned.file(self.credential, credential)

    def in_the_plan(self) -> None:
        """What was minted by lay in the run's plan each time, and was none of the user's own files."""
        users = [p for said in self.minted() for p in said["places"] if p.startswith(str(self.folder))]
        assert not users, f"USR-12, USR-13: the hook was led to the user's own files: {users}"

    def minted(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []


@pytest.mark.parametrize("kind, held", [*((kind, "its-credential-file") for kind in google_stub.KINDS), ("a-token-file", "the-users-google-login")])
def test_USR_12_a_runs_hook_mints_with_a_federated_google_credential(planned, federal, kind, held):
    """USR-12, USR-03: the run's plan has, with a federated Google credential, each further file it names (its subject token's; its certificate configuration, named or gcloud's default one, with the certificate, the key and the trust chain), and the credential names each at its place in the plan: Google's own library mints by it in the run's hook, by the user's current files, and opens none of the user's own. `follow` names each
    for the sandbox service to have watched (USR-13), by its path on the host and its entry."""
    run = Federated(planned, federal, kind, held)
    plan = planned.plan()
    texts = [base64.b64decode(f["data"]).decode() for f in plan["files"]]
    keys = [text for path, text in run.fed.files.items() if path != str(run.fed.config)]
    assert all(text in texts for text in keys), f"USR-12: not every further file is in the plan: {[f['path'] for f in plan['files']]}"
    assert sorted((f["entry"], f["path"]) for f in plan["follow"]) == sorted(("g", path) for path in run.fed.files), f"USR-13: `follow` is {plan['follow']}"
    assert all(set(f) == {"entry", "path", "version"} and f["version"] is not None for f in plan["follow"]), plan["follow"]
    found = planned.run()
    [said] = run.minted()
    assert said["token"] == google_stub.token_of(run.fed.subject()), f"USR-12: the hook's mint: {said['token']}"
    assert said["places"] and all(p.startswith(found["settings"].removesuffix("settings")) for p in said["places"]), f"USR-12: the credential names places out of the plan: {said['places']}"


@pytest.mark.parametrize("kind", ["a-token-file", "a-named-certificate"])
def test_USR_13_what_is_renewed_while_the_run_is_open_is_used_within_12_s_and_nothing_else_changes(planned, federal, kind):
    """USR-13: while the run is open the user's subject token, or its certificate and key, are renewed, twice: within 12 s the run's hook mints by the new ones, and never by a half of them once it did; another file of the plan, changed at the same time, stays as it was at
    the run's start."""
    run = Federated(planned, federal, kind)
    until_ = planned.sb.tmp / "until"
    planned.sb.env["UNTIL"] = str(until_)
    done = planned.drive()
    try:
        assert done.returncode == 0, done.stderr
        session = json.loads(done.stdout.splitlines()[-1])["id"]
        first = google_stub.token_of(run.fed.subject())
        assert until(lambda: run.minted(), 60) and run.minted()[0]["token"] == first, f"USR-12: {run.minted() or planned.printed(session)[-2000:]}"
        for _ in range(2):
            run.fed.renew()
            planned.file(planned.one, "changed since the start")
            renewed, new = time.time(), google_stub.token_of(run.fed.subject())
            assert until(lambda: run.minted()[-1]["token"] == new, 40, 0.1), f"USR-13: the hook goes on with {run.minted()[-1]['token']}"
            took = run.minted()[-1]["time"] - renewed
            assert took <= 12 + 1.5, f"USR-13: used after {took:.1f} s"  # the hook looks each half second, and has its mint to do
        assert {said["one"] for said in run.minted()} == {FILE}, "USR-13: another file of the plan was put anew"
        run.in_the_plan()
    finally:
        until_.touch()
    assert planned.ended(session)["exit"] == 0, planned.printed(session)[-2000:]


def test_USR_13_what_was_renewed_before_the_service_had_it_watched_or_while_it_was_away_counts_too(planned, federal):
    """USR-13, USR-09: the subject token is renewed once the plan has been worked out and before the service was told it, so before the run is open, and again while the sandbox service's daemon is down: the run mints by the file's content as it is, within 12 s of the
    service's being there."""
    run = Federated(planned, federal, "a-token-file")
    until_ = planned.sb.tmp / "until"
    planned.sb.env["UNTIL"] = str(until_)
    try:
        with planned.as_executor() as asked:
            job = asked.planning()
            status, printed, complaint = asked.work(job)
            run.fed.renew()
            asked.tell(job, status, printed, complaint)
            status, said = asked.over()
        assert status == 0, said
        session = json.loads(said.splitlines()[-1])["id"]
        assert until(lambda: run.minted() and run.minted()[-1]["token"] == google_stub.token_of(run.fed.subject()), 40, 0.1), f"USR-09: renewed before its watch, and never used: {run.minted()}"
        planned.service.sandbox.kill()
        run.fed.renew()
        time.sleep(1)
        planned.service.sandbox.start()
        assert until(lambda: run.minted()[-1]["token"] == google_stub.token_of(run.fed.subject()), 40, 0.1), f"USR-13: renewed while the service was away, and never used: {run.minted()}"
        run.in_the_plan()
    finally:
        until_.touch()
    planned.ended(session)


WRONG = {"a-program": "/opt/idp/print-token", "no-such-file": "subject-token", "an-unreadable-file": "subject-token", "no-such-key": "leaf.key", "no-certificate-configuration": "certificate"}


@pytest.mark.parametrize("wrong, held", [*((wrong, "its-credential-file") for wrong in WRONG), ("a-program", "the-users-google-login"), ("no-such-file", "the-users-google-login")])
def test_USR_14_a_credential_that_cannot_work_in_a_run_stops_its_start_naming_whose_and_what(planned, federal, wrong, held):
    """USR-14: the credential takes its subject token from a program, or names a further file that is not there or that the user cannot read: the start is refused with a message that names the authentication, or the application default
    credentials, and the program or the file; a run without a session ends with exit status 1; the program is not run, no hook runs, no session is left and no container started."""
    run = Federated(planned, federal, "a-token-file" if "file" in wrong or wrong == "a-program" else "the-default-certificate" if wrong == "no-certificate-configuration" else "a-named-certificate", held)
    ran = planned.sb.tmp / "the-program-ran"
    named = WRONG[wrong]
    if wrong == "a-program":
        program = planned.sb.stub("print-token", f"touch {ran}\necho '{{}}'\n") or "/opt/idp/print-token"
        found = json.loads(run.fed.credential)
        named = str(program) if isinstance(program, (str, Path)) else named
        found["credential_source"] = {"executable": {"command": f"{named} --audience x", "timeout_millis": 5000}}
        run.write(json.dumps(found))
    elif wrong == "an-unreadable-file":
        run.fed.token.chmod(0)
    else:
        {"no-such-file": run.fed.token, "no-such-key": run.fed.key, "no-certificate-configuration": run.fed.config}[wrong].unlink()
    whose = "g" if held == "its-credential-file" else "application default credentials"
    env = planned.sb._env({"GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES": "1"})
    own = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd, env=env, capture_output=True, text=True, timeout=120)
    asked = planned.drive()
    for done in (own, asked):
        said = done.stdout + done.stderr
        assert done.returncode == 1 if done is own else done.returncode != 0, f"USR-14: exit status {done.returncode}\n{said[-2000:]}"
        assert re.search(rf"\b{whose}\b", said, re.I) and named in said, f"USR-14: not named: {whose}, {named}:\n{said[-2000:]}"
    assert not run.minted() and not planned.log.exists() and not planned.created() and not ran.exists(), "USR-14: something of the run was started"
    assert not [s for s in ask(planned.sb.home, "list", name=SANDBOX[1])["ok"] if s["exit"] is None], "USR-14: a session runs"


@pytest.mark.parametrize("field, address, held", [("token_url", "http://127.0.0.1:8080/v1/token", "its-credential-file"), ("service_account_impersonation_url", "http://localhost:8080/v1/projects/-/serviceAccounts/x:generateAccessToken", "its-credential-file"),
                                                  ("token_url", "http://[::1]:8080/v1/token", "its-credential-file"), ("token_url", "http://127.0.0.1:8080/v1/token", "the-users-google-login")],
                         ids=["the token service", "the impersonation", "over IPv6", "in the user's login"])
def test_USR_14_USR_15_a_credential_that_names_the_hosts_loopback_stops_the_runs_start(planned, federal, field, address, held):
    """USR-14: the credential a run's plan is to hold names an address on the host's loopback, which no container reaches: the start is refused with a message that names the authentication, or the application default credentials, and the address; exit status 1; no hook runs, no session is left and no container
    is started."""
    run = Federated(planned, federal, "a-token-file", held)
    run.write(json.dumps({**json.loads(run.fed.credential), field: address}))
    whose = "g" if held == "its-credential-file" else "application default credentials"
    own = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=120)
    for done in (own, planned.drive()):
        said = done.stdout + done.stderr
        assert done.returncode == 1 if done is own else done.returncode != 0, f"USR-14: exit status {done.returncode}\n{said[-2000:]}"
        assert re.search(rf"\b{whose}\b", said, re.I) and address.split("/")[2] in said, f"USR-14: not named: {whose}, {address}:\n{said[-2000:]}"
    assert not run.minted() and not planned.log.exists() and not planned.created(), "USR-14: something of the run was started"
    assert not [s for s in ask(planned.sb.home, "list", name=SANDBOX[1])["ok"] if s["exit"] is None], "USR-14: a session runs"


@pytest.mark.parametrize("name, where, refused", [
    *(("HTTPS_PROXY", where, True) for where in ("127.0.0.1:3128", "127.9.8.7:3128", "localhost:3128", "proxy.localhost:3128", "[::1]:3128")),
    ("http_proxy", "127.0.0.1:3128", True), ("ALL_PROXY", "127.0.0.1:3128", True), ("HTTPS_PROXY", "192.0.2.1:3128", False), ("HTTPS_PROXY", "localhost.example.com:3128", False)])
def test_USR_15_a_proxy_on_the_hosts_loopback_stops_the_runs_start_and_one_elsewhere_does_not(planned, name, where, refused):
    """USR-15: the environment a run is started with names a proxy on the host's loopback, by address or by name: the start is refused, a run without a session with exit status 1, with a message that names the variable and the address and says to have the proxy listen on an address of Docker's bridge too and to name it as `host.docker.internal`,
    and no password there may be; no session is left. One at another address, also of a name that only begins like it, is none of its business."""
    planned.sb.env[name] = f"http://me:hunter2-of-mine@{where}"
    if not refused:
        plan = planned.plan()
        assert plan["run"]["env"].get(name) == planned.sb.env[name], f"USR-15: {plan['run']['env'].get(name)}"
        return
    own = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=120)
    for done in (own, planned.drive()):
        said = done.stdout + done.stderr
        assert done.returncode == 1 if done is own else done.returncode != 0, f"USR-15: exit status {done.returncode}\n{said[-2000:]}"
        assert name in said and where.rpartition(":")[0].strip("[]") in said and "host.docker.internal" in said and "bridge" in said, f"USR-15: {said[-2000:]}"
        assert "hunter2-of-mine" not in said, "USR-15: the proxy's password is said"
    assert not planned.log.exists() and not planned.created(), "USR-15: something of the run was started"
    assert not [s for s in ask(planned.sb.home, "list", name=SANDBOX[1])["ok"] if s["exit"] is None], "USR-15: a session runs"


# --- USR-17: what the agent's code may have of the user's own agent's files ------------------------------------------------------------

def agents_open_run(planned, kind="run", **env) -> tuple[dict, dict]:
    """(the plan of the run the driver asks for, the args the run's process then opens the run with on the agent service)."""
    plan = planned.plan(kind)
    with planned.service.agent.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    planned.service.agent.stop()
    with StandIn(planned.sb.home, "agent", ops, answer=lambda r: [{"ok": {}}] if r["op"] == "hold_run" else {"ok": {}}) as agent:
        done = planned.drive(kind, **env)
        assert done.returncode == 0, done.stderr
        assert until(lambda: agent.asked("open_run"), 60), "the run was not opened on the agent service"
        return plan, agent.asked("open_run")[0]["args"]


@pytest.mark.parametrize("where", ["by-default", "configured", "a-link"])
def test_USR_17_the_agent_service_is_handed_the_paths_of_the_agents_userFiles_and_the_plan_has_nothing_of_them(planned, where):
    """USR-17: the plan has where the files and directories of the user's own agent are that the run's agent declares in `userFiles`: at their default place under HOME, or where its setting has them, as written: a ~/.claude that is a link is named, not
    where it leads; with the kind and what may be written. The run's process hands them to the agent service with the run (`agent_files`); neither the start nor anything the hook finds holds what they hold."""
    home, login, config = planned.sb.home, f"secret-{os.urandom(12).hex()}", f"secret-{os.urandom(12).hex()}"
    folder = home / ".claude"
    if where == "a-link":
        (home / "dotfiles/claude").mkdir(parents=True)
        folder.symlink_to(home / "dotfiles/claude")
    elif where == "configured":
        folder = planned.sb.tmp / "claude-elsewhere"
        planned.configured.system["agents"]["claude"]["homeDir"] = str(folder)
        planned.write()
    planned.file(folder / ".credentials.json", json.dumps({"claudeAiOauth": {"accessToken": login}}))
    planned.file(home / ".claude.json", json.dumps({"mcpServers": {"x": {"env": {"KEY": config}}}}))
    plan, opened = agents_open_run(planned)
    wanted = [{"path": str(folder), "kind": "directory", "writes": [".credentials.json"]}, {"path": str(home / ".claude.json"), "kind": "file", "writes": []}]
    assert plan["user"].get("agent_files") == wanted, f"USR-17: the plan's `user` has {plan['user'].get('agent_files')}"
    assert opened.get("agent_files") == wanted, f"USR-17: the agent service is handed {opened.get('agent_files')}"
    for secret in (login, config):
        assert not holds(json.dumps(plan), secret) and not holds(json.dumps(opened), secret), "USR-17: the plan holds what the user's agent's files do"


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


# --- USR-24 ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["run", "resume", "terminal"])
def test_USR_24_a_run_of_another_settings_directory_than_the_sandboxs_is_refused_naming_both(planned, kind):
    """USR-24: the environment a run is started with names in SANDBOX_SETTINGS_DIR another directory, with the same content, than the sandbox's (the user's executor's, from the environment file: INST-88): the start is refused with a message that names
    both and ./install.sh; there is no session of it, no hook ran and no container was started."""
    if kind == "resume":
        planned.run()
        planned.log.unlink()
    before, there = len(planned.created()), {s["id"] for s in ask(planned.sb.home, "list", name=SANDBOX[1])["ok"]}
    other = planned.sb.tmp / "other-settings"
    shutil.copytree(planned.dir, other)
    done = planned.drive(kind, SANDBOX_SETTINGS_DIR=str(other))
    said = done.stdout + done.stderr
    assert done.returncode != 0, f"USR-24: a run of another settings directory was started: {done.stdout}"
    assert str(other) in said and str(planned.dir) in said and "./install.sh" in said, f"USR-24: not both settings directories and ./install.sh are named:\n{said[-3000:]}"
    listed = ask(planned.sb.home, "list", name=SANDBOX[1])["ok"]
    assert {s["id"] for s in listed} == there, f"USR-24: a session of it is there: {listed}"
    assert not planned.log.exists() and len(planned.created()) == before, "USR-24: something of the run was started"


@pytest.mark.parametrize("named", ["not-named", "as-it-is", "by-a-link"])
def test_USR_24_a_run_that_names_the_sandboxs_settings_directory_or_none_goes_by_it(planned, named):
    """USR-24 (its other side), USR-02: an environment that names no settings directory, or the sandbox's own, by its path or by a link to it, names no other: the run is started, on the sandbox's settings."""
    link = planned.sb.tmp / "a-link"
    link.symlink_to(planned.dir)
    found = planned.run(SANDBOX_SETTINGS_DIR={"not-named": None, "as-it-is": str(planned.dir), "by-a-link": str(link)}[named])
    assert found["greeting"] == "hello" and found["env"].get("WIDGET_KEY") == KEY, f"USR-24: the run has {found['greeting']!r}"
