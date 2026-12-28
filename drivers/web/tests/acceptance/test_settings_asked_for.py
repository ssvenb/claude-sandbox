"""Acceptance tests of where the web UI server has the settings from (REQUIREMENTS.md: USR-01, USR-19, WEB-06, CFG-29, SET-31; SECURITY.md: SEC-126): it asks the sandbox service for the settings and the credentials service for the
authentications, which keep them, and opens nothing of the user's home itself.

The server is a process of its own, as are the services and the stack's executor, in a HOME of the test's (test_sessions_revive.py's `machine`: a stand-in for the runs and for docker); it is asked over HTTP. What the
sandbox service is asked for and answers, no secret among it: src/interfaces/driver's test_settings.py. What the server refuses to save, and with what: the tests of each setting, beside this one."""
import json
import subprocess
import sys
import urllib.error
import urllib.request

import pytest
from support.harness import REPO, load

from acceptance.entered import Kept, served
from acceptance.planning import Opened, runs_as
from acceptance.services import AGENT, POLL, SANDBOX, StandIn, executors_of, holds, service_daemon, until
from interfaces.driver.host import sessions

of_a_machine = load("drivers/web/tests/acceptance/test_sessions_revive.py")
machine, pytestmark = of_a_machine.machine, of_a_machine.pytestmark
ERRORS = {400, 404, 405, 409, 500}  # ARCHITECTURE.md, The web server
KIB = 1 << 10
KEY = "ak-5ecret-of-key"
PEM = b"-----BEGIN RSA PRIVATE KEY-----\nMIIEsecretbytes\n-----END RSA PRIVATE KEY-----\n"


class Web:
    """`.start(**env)` the server; `.ask(path, body, method)` its answer: (the status, the JSON); `.ok(…)` that of one that is to succeed; `.settings` what the services keep (acceptance/entered.py's Kept)."""

    def __init__(self, home, env):
        self.home, self.env, self.settings, self.proc, self.base = home, env, Kept(home), None, ""

    def start(self, **env) -> "Web":
        self.proc = subprocess.Popen([sys.executable, str(REPO / "drivers/web/main.py"), "--port", "0"], stdout=subprocess.PIPE, text=True, env={**self.env, **env}, cwd=self.home)
        line = self.proc.stdout.readline()
        assert line, f"the check itself: the server did not start: {self.proc.wait(30)}"
        self.base = line.split()[1].rstrip("/")
        return self

    def ask(self, path: str, body=None, method: str | None = None):
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}, method=method or ("GET" if body is None else "PUT"))
        try:
            with urllib.request.urlopen(request, timeout=120) as said:
                return said.status, json.load(said)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def ok(self, path: str, body=None, method: str | None = None):
        status, said = self.ask(path, body, method)
        assert status < 300, f"the check itself: {method or ''} {path} is answered {status}: {str(said)[:1500]}"
        return said

    def refused(self, path: str, body=None, method: str | None = None) -> str:
        status, said = self.ask(path, body, method)
        assert status in ERRORS and isinstance(said.get("error"), str) and said["error"].strip(), f"USR-19: {method or ''} {path} is answered {status}: {str(said)[:800]}, and not why it could not be done"
        return said["error"]

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(20)
            self.proc.stdout.close()


@pytest.fixture
def web(own_services, machine):
    home, env = machine
    it = Web(home, env)
    daemons = [service_daemon(home, which, env) for which in (SANDBOX, POLL, AGENT)]
    daemons.append(served(home, env, REPO))
    it.polling = daemons[1]
    (it.settings / "auth.json").write_text(json.dumps({"key": {"type": "api-key", "key": KEY}, "app": {"type": "github-app", "appId": "1"}}))
    (it.settings / "auth-files/app/privateKey").write_bytes(PEM)
    (it.settings / "groups/work.json").write_text(json.dumps({"branchPrefix": "team"}))
    (it.settings / "roles.json").write_text(json.dumps({"coder": {"label": "Coder"}}))
    runs_as([home / "stub/run.sh"])
    yield it
    it.stop()
    held = sessions.connect(env=env)
    for s in held.list():
        held.remove(s["id"])
    for daemon in reversed(daemons):
        if daemon is not None:
            daemon.stop()


@pytest.mark.parametrize("path, value, key", [("/api/groups/work", {"branchPrefix": 7}, "branchPrefix"), ("/api/settings", {"groups": "work"}, "groups"), ("/api/projects/proj/config", {"group": "work", "repo": 5}, "repo"),
                                              ("/api/roles/coder", {"label": ["Coder"]}, "label")], ids=["a group's", "this machine's", "a project's", "a role's"])
def test_WEB_55_a_declared_value_of_another_type_is_refused_naming_it_and_nothing_is_saved(web, path, value, key):
    """WEB-55: a declared value that is not of its type, in each of the settings: the save is refused, naming the key, and what is kept is as it was."""
    web.start()
    before = [web.ok(p) for p in ("/api/groups/work", "/api/settings", "/api/projects/proj/config", "/api/roles")]
    assert key in web.refused(path, value)
    assert [web.ok(p) for p in ("/api/groups/work", "/api/settings", "/api/projects/proj/config", "/api/roles")] == before, "WEB-55: something was saved"


def test_WEB_232_the_server_wants_every_project_from_the_polling_service_and_names_no_interval(web):
    """WEB-232: with no page open, the server that runs wants each project there is from the polling service, one that is added later too, and names no interval."""
    with web.polling.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    executor, web.polling.beside = web.polling.beside, None  # the stack's, which the server's settings are read by, stays
    web.polling.stop()
    web.polling.beside = executor  # and goes with the service at the test's end
    with StandIn(web.home, POLL[1], ops, answer=lambda request: [{"ok": {}}] if ops[request["op"]]["stream"] else {"ok": {}}) as polling:
        web.start()
        wanted = lambda: {r["args"].get("project") for r in polling.asked("want")}  # noqa: E731
        assert until(lambda: "proj" in wanted(), 30), f"WEB-232: wanted are {wanted()}"
        web.ok("/api/projects", {"name": "later", "group": "work", "repo": ""}, "POST")
        assert until(lambda: "later" in wanted(), 60), f"WEB-232: a project that was added is not wanted: {wanted()}"
        assert not [r for r in polling.asked("want") if r["args"].get("seconds") or r["args"].get("interval")], f"WEB-232: an interval is named: {polling.asked('want')}"


def test_USR_01_USR_19_the_web_ui_server_opens_none_of_the_users_files_for_what_it_shows_and_saves(web):
    """USR-01, USR-19: the server starts, shows the dashboard and every sheet of settings, saves each of them (this machine's, a project group's, a project's, a role, the authentications and a file of one), adds and
    removes a project, a group and a role, and starts a session as a role: each is done, as the services then keep it; and the server's own process opened, listed, made, renamed and removed nothing in the settings directory of the user's home but the
    environment file, which it starts from (INST-90), and nothing of the user's own agents' directories."""
    opened = Opened(web.home / "heard")
    own = web.home / ".config/claude-sandbox"
    web.start(**opened.env)
    state = web.ok("/api/state")
    assert state["projects"] == ["proj"] and state["project_groups"] == {"proj": "work"} and [r["name"] for r in state["roles"]] == ["coder"], state
    assert web.ok("/api/projects")["projects"] == ["proj"] and [g["name"] for g in web.ok("/api/groups")["groups"]] == ["work"]
    machines, group, project, auth = (web.ok(path)["config"] for path in ("/api/settings", "/api/groups/work", "/api/projects/proj/config", "/api/auth"))
    assert (group, project) == ({"branchPrefix": "team"}, {"group": "work"}) and not holds(json.dumps(auth), KEY)
    web.ok("/api/settings", {**machines, "defaultRole": "coder"})
    web.ok("/api/groups/work", {"branchPrefix": "others"})
    web.ok("/api/projects/proj/config", {"group": "work", "repo": "https://github.com/o/proj.git"})
    web.ok("/api/roles/reviewer", {"label": "Reviewer"})
    web.ok("/api/roles/gone", {"label": "Gone"})
    web.ok("/api/roles/gone", method="DELETE")
    web.ok("/api/auth", {**auth, "app": {"type": "github-app", "appId": "2"}})
    web.ok("/api/auth/app/files/privateKeyFile", PEM * 2)
    web.ok("/api/groups", {"name": "home"}, "POST")
    web.ok("/api/groups/home", {"branchPrefix": "h"})
    web.ok("/api/projects", {"name": "added", "group": "home", "repo": ""}, "POST")
    web.ok("/api/projects/added", method="DELETE")
    web.ok("/api/groups/home", method="DELETE")
    held = {name: json.loads((web.settings / f"{name}.json").read_text()) for name in ("settings", "roles", "groups/work", "projects/proj", "auth")}
    assert held == {"settings": {"groups": ["work"], "defaultRole": "coder"}, "roles": {"coder": {"label": "Coder"}, "reviewer": {"label": "Reviewer"}}, "groups/work": {"branchPrefix": "others"},
                    "projects/proj": {"group": "work", "repo": "https://github.com/o/proj.git"}, "auth": {"key": {"type": "api-key", "key": KEY}, "app": {"type": "github-app", "appId": "2"}}}, f"USR-19: {held}"
    assert (web.settings / "auth-files/app/privateKey").read_bytes() == PEM * 2 and not (web.settings / "projects/added.json").exists() and not (web.settings / "groups/home.json").exists()
    web.ok("/api/auth/app/files/privateKeyFile", method="DELETE")
    assert not (web.settings / "auth-files/app/privateKey").exists()
    web.ok("/api/sessions", {"project": "proj", "kind": "run", "role": "reviewer"}, "POST")
    assert web.ok("/api/state")["default_role"] == "coder"
    found = [path for path in opened.below(own, web.home / ".an-agent", web.home / ".an-agent.json") if path != str(own / "environment")]
    assert not found, f"USR-01: the web UI server itself opened the user's own files: {[path.removeprefix(str(web.home)) for path in found]}"


def test_WEB_06_CFG_29_SET_31_the_projects_are_those_the_sandbox_service_keeps_and_no_directory_of_the_homes(web):
    """WEB-06, CFG-29: each project file that the sandbox service keeps is a project of the web UI's, one saved meanwhile among them; one of the user's `~/.config/claude-sandbox/projects`, where the version before had them, is none. SET-31: nor is
    one of a directory that a variable of the server's names."""
    folder = web.home / ".config/claude-sandbox/projects"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "of-the-home.json").write_text(json.dumps({"group": "work"}))
    other = web.home / "elsewhere"
    (other / "projects").mkdir(parents=True)
    (other / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (other / "projects/of-a-variable.json").write_text(json.dumps({"group": "work"}))
    web.start(SANDBOX_SETTINGS_DIR=str(other), SANDBOX_PROJECTS_DIR=str(other / "projects"))
    assert web.ok("/api/projects")["projects"] == ["proj"], "WEB-06, CFG-29: a project of the user's home is one of the web UI's"
    web.ok("/api/projects", {"name": "added", "group": "work", "repo": ""}, "POST")
    assert sorted(web.ok("/api/projects")["projects"]) == ["added", "proj"]
    assert not (folder / "added.json").exists(), "CFG-29: a project that was added lies in the user's home"


def test_USR_19_JOB_06_without_the_stacks_executor_nothing_is_saved_and_the_server_goes_on_once_it_is_back(web):
    """USR-19, JOB-06: the stack's executor, which checks what is to be saved, is away: a save is answered an error that names where it says more, and what is kept is as it was; once one is connected again the same server saves it."""
    web.start()
    path, place, other = "/api/projects/proj/config", web.settings / "projects/proj.json", {"group": "work", "repo": "https://github.com/o/other.git"}
    before = place.read_bytes()
    assert web.ok(path)["config"] == json.loads(before)
    [executor] = executors_of(web.home)
    executor.stop()
    said = web.refused(path, other)
    assert "claude-sandbox-jobs" in said or "may have been carried out" in said, f"JOB-06, JOB-07: {said}"
    executor.start()
    assert until(lambda: web.ask(path)[0] == 200, 60), f"USR-19: {web.ask(path)}"
    assert place.read_bytes() == before, "USR-19: it was saved, though the stack's executor was away"
    assert until(lambda: web.ask(path, other)[0] == 200, 60), f"USR-19: {web.ask(path, other)}"
    assert json.loads(place.read_text()) == other


@pytest.mark.parametrize("size", [700 * KIB, 2048 * KIB], ids=["700-kib", "2-mib"])
def test_USR_19_a_save_of_more_than_640_kib_is_refused_saying_so_and_the_file_is_as_it_was(web, size):
    """USR-19: a role with a briefing of 700 KiB, or of 2 MiB (more than a request to a service may hold, SVC-22), and an authentication's file of that size: an error that says why, what is kept as it was; and the next save is done."""
    web.start()
    roles, key = web.settings / "roles.json", web.settings / "auth-files/app/privateKey"
    before = roles.read_bytes()
    web.refused("/api/roles/coder", {"label": "Coder", "briefing": "b" * size})
    assert roles.read_bytes() == before, "USR-19: the roles are others after a save that was refused"
    web.refused("/api/auth/app/files/privateKeyFile", PEM + b"x" * size)
    assert key.read_bytes() == PEM, "USR-19: the authentication's file is another after a save that was refused"
    web.ok("/api/roles/coder", {"label": "Coder", "briefing": "Be brief."})
    assert json.loads(roles.read_text())["coder"]["briefing"] == "Be brief."


def test_USR_01_the_server_takes_no_directory_of_projects(web):
    """USR-01 (WEB-04 and WEB-235, whose flag it was, are gone): the server, which opens no directory of the user's, offers no `--projects` to name one."""
    said = subprocess.run([sys.executable, str(REPO / "drivers/web/main.py"), "--help"], env=web.env, cwd=web.home, capture_output=True, text=True, timeout=60)
    assert said.returncode == 0 and "--allow-host" in said.stdout, f"the check itself: {said.stdout}{said.stderr}"
    assert "--projects" not in said.stdout, f"USR-01: {said.stdout}"
