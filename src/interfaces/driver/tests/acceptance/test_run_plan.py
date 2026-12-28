"""Acceptance tests of a run's plan (REQUIREMENTS.md › Services › A run's plan and what the user has entered: USR-02, USR-03, USR-06,
USR-10, USR-15; AUTH-24; PLG-58; SECURITY.md: SEC-91): what the stack's executor reads of what the services keep for
a run that a driver asks the sandbox service for, and what the run then has. How the three of them settle it: test_run_plan_job.py. What it has of the sandbox's own identity at Google: test_own_identity_plan.py.

A checkout of the test's own (`own_checkout`) with a plugin `reader`, whose hook logs what it finds: its configuration, its environment,
the settings directory it is handed and what is in it. What the user has entered is written as conftest.py's `configured` has it, and entered. A run is started as a driver starts one: a process
of the checkout's driver interface (DRIVE) that asks for a session, which the sandbox service's daemon in HOME holds.

What a driver asks for is seen by a server of the test's in the sandbox service's place (StandIn), which is sent its `start` (`captured`): that very request, whatever
it is made of, may then be sent to the real service. A run's plan itself is seen by a job executor of the test's in the stack's one's place (`asking`; acceptance/planning.py), which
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
from pathlib import Path

import pytest

from support.standins import AN_AGENT

from support.harness import FakeDocker

from acceptance.planning import Asked, plan_in
from acceptance.services import agents_creates, SANDBOX, STATE, Processes, StandIn, ask, holds, needs_services, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
# Secrets of the user's, each a word of its own that is looked for wherever it must not be: made anew in each process of the tests', so that nothing
# else on this machine (an editor, a shell that shows this file) has them.
AGENTS, KEY, PEM, OTHER, OTHER_PEM, DEEP = (f"secret-{os.urandom(12).hex()}" for _ in range(6))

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
    names = [n for n in run.env if n.startswith(("READER_", "UNUSED_", "WIDGET_")) or n == "SANDBOX_HOST_NAME"]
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
                           {"key": "name", "type": "string"}, {"key": "auth", "type": "auth", "auth": "widget-key"}]}}]}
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
if kind == "terminal":  # as run.sh in a terminal starts one
    said = held.terminal(["--project", "p", "--role", "r", "--run-id", run_id], project="p", run_id=run_id, role="r", size=[24, 80])
elif kind == "group":  # a project group's run on a project
    said = held.run("p", "run", run_id, role="r", group="g")
else:  # as the web UI and the orchestrator do
    said = held.run("p", kind, run_id, role="r")
print(json.dumps(said["session"]))
'''


class Planned:
    """What the user has entered, and the checkout: `.write(greeting, key, …)` enters it, `.drive(kind)` the driver's process, `.run(kind)` a session of the run
    to its end: what the hook logged; `.captured(kind)` the `start` it asks for."""

    def __init__(self, sb, configured, copy, service):
        self.sb, self.configured, self.copy, self.service = sb, configured, copy, service
        self.log, self.dir = sb.tmp / "log.jsonl", configured.dir
        copy.plugin("reader", READER, HOOK)
        sb.env.update(LOG=str(self.log))
        self.write()
        sb.docker()

    def write(self, greeting="hello", key=KEY, pem=PEM, briefing="Be kind.", deep=DEEP):
        """The settings and the authentications as a run is to find them: entered from then on."""
        c = self.configured
        c.projects = {"p": {"group": "g", "plugins": {"reader": {"enabled": True, "auth": "w1", "greeting": greeting,
                                                                      "vaults": [{"name": "deep", "auth": "w3"}]}}}}
        c.roles = {"r": {"briefing": briefing}}
        c.auth = {"tok": {"type": "an-agent-token", "token": AGENTS}, "w1": {"type": "widget-key", "key": key},
                  "w3": {"type": "widget-key", "key": "of-a-vault"}, "nobodys": {"type": "widget-key", "key": OTHER}}
        self.more()
        c.write()
        for entry, text in (("w1", pem), ("w3", deep), ("nobodys", OTHER_PEM)):
            self.file(c.dir / "auth-files" / entry / "pem", text)
        self.service.enter()

    def more(self) -> None:
        """What a test has in the configuration besides, each time it is written."""

    @staticmethod
    def file(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o600)
        return path

    def gone(self) -> None:
        """All of it taken out again: the project, the roles and the authentications, but for the one that the group's profile names, which no save takes out (USR-19)."""
        for path in self.dir.iterdir():
            if path.name != "environment":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        (self.dir / "settings.json").write_text(json.dumps(self.configured.system))  # the project group stays
        (self.dir / "auth.json").write_text(json.dumps({"tok": self.configured.auth["tok"]}))
        self.service.enter()

    def driver(self, kind="run", run_id=RUN_ID) -> list[str]:
        """The driver's process, its argv."""
        return [sys.executable, "-c", DRIVE.format(src=str(self.copy.root / "src")), kind, run_id]

    def drive(self, kind="run", run_id=RUN_ID, **env):
        return subprocess.run(self.driver(kind, run_id), cwd=self.sb.cwd, env=self.sb._env(env), capture_output=True, text=True, timeout=90)

    @contextlib.contextmanager
    def as_executor(self, kind="run", **env):
        """The driver asking for a run, the test itself the stack's executor meanwhile (planning.py's Asked)."""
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
    """USR-02: once the sandbox service has answered the start, the project's file, the role and the authentication file with its files are changed, or
    gone: the run's hook finds the greeting, the entry's key and file there were, and its container has the role's briefing there was: neither the run's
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
        planned.write("changed", "changed", "changed", "changed", "changed")
    else:
        planned.gone()
    planned.log.unlink(missing_ok=True)
    changed.touch()
    found = planned.logged(json.loads(done.stdout.splitlines()[-1])["id"])
    greeting, briefing = ("hello again", "Be kinder.") if kind == "resume" else ("hello", "Be kind.")
    assert found["greeting"] == greeting, f"USR-02: the job's configuration is not the plan's: {found['greeting']!r}"
    assert found["env"].get("WIDGET_KEY") == KEY, "USR-02: the entry's key is not the plan's"
    assert found["at"]["WIDGET_PEM_FILE"] and found["at"]["WIDGET_PEM_FILE"][1] == PEM, f"USR-03: the entry's file: {found['at']['WIDGET_PEM_FILE']}"
    env = dict(e.split("=", 1) for e in planned.created()[-1]["Env"])
    assert briefing in env.get("ROLE_BRIEFING", ""), f"USR-02: the run's process took the briefing from elsewhere: {env.get('ROLE_BRIEFING')!r}"


def test_USR_02_USR_03_the_plan_has_the_form_that_the_runs_containers_are_handed_it_in(planned):
    """USR-02, USR-03 (ARCHITECTURE.md, A run's plan): the job `plan` answers a plan with `run`; `files`, each file by its path in the plan's directory, its
    content in base64: the authentication file with the entries the run names, and an entry's file; `paths`, each
    variable that names a path there, by that path; `user`, the names of the entries (CPX-09) and no path of the user's; `follow`, the entries whose signed token is put anew: none here."""
    plan = planned.plan()
    assert set(plan) == {"run", "files", "paths", "user", "follow"}, f"USR-02: the plan is {sorted(plan)}"
    assert all(set(f) == {"path", "data"} for f in plan["files"]), [sorted(f) for f in plan["files"]]
    files = {f["path"]: base64.b64decode(f["data"], validate=True).decode() for f in plan["files"]}
    entries = json.loads(files.pop("settings/auth.json"))
    assert sorted(entries) == ["tok", "w1", "w3"] and entries["w1"]["key"] == KEY, f"USR-03: the plan's entries: {sorted(entries)}"
    assert files == {"settings/auth-files/w1/pem": PEM, "settings/auth-files/w3/pem": DEEP}, \
        f"USR-03: the plan's files: {sorted(files)}"
    assert plan["paths"] == {"SANDBOX_SETTINGS_DIR": "settings", "WIDGET_PEM_FILE": "settings/auth-files/w1/pem"}, plan["paths"]
    assert str(planned.sb.home) not in json.dumps(plan["user"]) and str(planned.dir) not in json.dumps(plan["user"]), f"USR-01: a path of the user's: {plan['user']}"
    assert sorted(plan["user"].get("entries") or []) == ["tok", "w1", "w3"], f"CPX-09: what the credential proxy is to take from the run: {plan['user'].get('entries')}"
    assert plan["follow"] == [], f"USR-13: no file of this plan is ever put anew: {plan['follow']}"


# --- USR-03 --------------------------------------------------------------------------------------------------------------

def test_USR_03_AUTH_24_the_plan_holds_only_the_entries_the_run_names_with_their_files(planned):
    """USR-03: of the authentication file the run's job finds, in the settings directory SANDBOX_SETTINGS_DIR names, the entries its
    configuration names alone (the agent's, the plugin's, and one named within a list, as a route's or a VPN service's is), each with its file at `auth-files/<entry>/<field without File>`. Neither the plan nor anything the job finds
    holds an entry no setting names, or its file."""
    plan = json.dumps(planned.plan())
    for secret, what in ((OTHER, "an entry nobody names"), (OTHER_PEM, "that entry's file")):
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
    assert inside["auth-files/w3/pem"][1] == DEEP, f"AUTH-24: {sorted(inside)}"


# --- USR-06 --------------------------------------------------------------------------------------------------------------

def test_USR_06_a_plan_of_just_under_640_kib_is_handed_over_whole(planned):
    """USR-06 (its other side): 400 KiB in one entry's file and 238 KiB in another's, with the entries under 640 KiB together: the run starts, and its hook
    finds both whole at the plan's paths."""
    planned.write(pem="d" * (400 << 10), deep="o" * (238 << 10))
    inside = planned.run()["in_settings"]
    assert len(inside["auth-files/w1/pem"][1]) == 400 << 10 and len(inside["auth-files/w3/pem"][1]) == 238 << 10


@pytest.mark.parametrize("way", ["a-session", "a-process-of-its-own"])
def test_USR_06_a_plan_of_more_than_640_kib_stops_the_start_naming_its_largest_file_and_starts_nothing(planned, way):
    """USR-06: 400 KiB in one entry's file and 241 KiB in another's, neither too much alone: the start stops with an error
    message that names the largest file and its size (400 KiB, 409600 bytes); a run without a session, its own driver (runs.command()), exits with
    status 1; no hook ran, no container was started, and no session is left."""
    planned.write(pem="d" * (400 << 10), deep="o" * (241 << 10))
    if way == "a-session":
        done = planned.drive()
        assert done.returncode != 0, f"USR-06: the driver started the run: {done.stdout}"
    else:
        done = subprocess.run([*planned.copy.command, "--project", "p", "--role", "r", "--run-id", RUN_ID], cwd=planned.sb.cwd,
                              env=planned.sb._env({}), capture_output=True, text=True, timeout=120)
        assert done.returncode == 1, f"USR-06: exit {done.returncode}\n{done.stdout}\n{done.stderr}"
    said = done.stdout + done.stderr
    assert "w1" in said and "w3" not in said, f"USR-06: the largest file, that of the authentication w1, is not named:\n{said[-3000:]}"
    assert re.search(r"\b400(\.0+)? ?(KiB|K\b)|\b409[ ,.]?600\b", said), f"USR-06: its size is not given:\n{said[-3000:]}"
    assert not planned.log.exists(), "USR-06: a hook ran"
    assert not planned.created(), "USR-06: a container was started"
    listed = ask(planned.sb.home, "list", name=SANDBOX[1])["ok"]
    assert not [s for s in listed if s["exit"] is None], f"USR-06: a session runs: {listed}"


# --- SEC-91 --------------------------------------------------------------------------------------------------------------

def test_SEC_91_the_plan_its_tokens_and_its_environment_are_on_no_command_line_and_its_files_the_users_alone(planned):
    """SEC-91, USR-03: from the driver's ask to the run's end, no process of the user's has on its command line, nor was docker given on its, what the plan
    holds (an entry's key, its file, the agent's token) or a token of a caller of the run's; what is in the plan's files alone (the
    agent's token, the files) is in no process's environment either, nor in a line the services or the session say. What the job finds is a settings
    directory only the user can enter, its files the user's alone to read."""
    with Processes() as seen:
        done = planned.drive()
        assert done.returncode == 0, done.stderr
        session = json.loads(done.stdout.splitlines()[-1])["id"]
        found = planned.logged(session)
    home = planned.sb.home
    [run] = {p.name for p in (home / STATE / "plugin-data/runs").glob(f"{RUN_ID}-*")} or {None}
    identities = ["driver", "executor", f"holder@{session}", *([f"executor@{run}", f"agent:{AN_AGENT}@{run}", f"plugin:reader@{run}"] if run else [])]
    in_files = {"the agent's token": AGENTS, "the entry's file": PEM, "the other entry's file": DEEP}
    secrets = {**in_files, "the entry's key": KEY, **{f"the token of {i}": token(home, i).rpartition(".")[2] for i in identities}}
    calls = "\n".join(json.dumps(c) for c in FakeDocker(planned.sb.tmp / "fake-docker").calls() if c[0] != "create")
    for what, secret in secrets.items():
        assert not [line for line in seen.lines if holds(line, secret)], f"SEC-91: {what} was on a command line"
        assert not holds(calls, secret), f"SEC-91: {what} is on a command line of docker's"
    said = planned.printed(session) + "".join(p.said() for p in planned.service.processes)
    for what, secret in in_files.items():
        assert not [e for e in seen.environs if holds(e, secret)], f"SEC-91: {what} was in a process's environment"
        assert not holds(said, secret), f"SEC-91: {what} is in what the services or the session said"
    assert found["settings_mode"] == stat.S_IRWXU, f"SEC-91: the plan's settings directory has the mode {oct(found['settings_mode'])}"
    assert found["in_settings"]["auth.json"][0] & 0o077 == 0, oct(found["in_settings"]["auth.json"][0])
    assert found["in_settings"]["auth-files/w1/pem"][0] & 0o077 == 0, oct(found["in_settings"]["auth-files/w1/pem"][0])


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


# --- USR-15 --------------------------------------------------------------------------------------------------------------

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


# --- PLG-58 ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def leading(planned):
    """A project group's run on project p, its role orchestrating the group, whose branch a forge provider of the test's makes, which the run's process asks the polling
    service for: the calls it had, `leading()`."""
    from acceptance import forger as groups
    calls = planned.sb.tmp / "forge-calls.jsonl"
    planned.copy.plugin("forger", {"scope": "project", "priority": 90, "operations": groups.OPERATIONS}, groups.FORGER.format(
        calls=str(calls), answer=str(planned.sb.tmp / "none.json"), docker=str(planned.sb.tmp / "fake-docker/calls.jsonl")))

    def more():
        c = planned.configured
        c.roles["r"]["groupSettings"] = {"g": {"orchestrates": True}}
        c.projects["p"]["repo"] = "https://example.com/o/p.git"
        c.projects["p"]["plugins"]["forger"] = {"enabled": True}
    planned.more = more
    planned.write()
    return lambda: [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def test_PLG_58_a_groups_run_on_a_project_has_its_branch_made_by_the_polling_service(planned, leading):
    """PLG-58: a session of a group's run on a project: its process asks the polling service, which serves it, and the run's branch is made on the forge, before the container."""
    planned.run("group")
    asked = leading()
    [created] = planned.created()
    branch = dict(e.split("=", 1) for e in created["Env"])["RUN_BRANCH"]
    assert [c["arg"].get("name") for c in asked] == [branch] and asked[0]["containers_before"] == 0, f"asked to make {asked}, for {branch}"


