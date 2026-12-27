"""Acceptance tests of where the web UI server has the settings from (REQUIREMENTS.md › Services › A run's plan and the user's own files: USR-01, USR-19; SECURITY.md: SEC-126), step 5.5 of stage 5: it asks the
sandbox service for all of them, which has the user's executor read and save them, and opens none of the user's own files itself.

The server is a process of its own, as are the services and the user's executor, in a HOME of the test's (test_sessions_revive.py's `machine`: a stand-in for the runs and for docker); it is asked over HTTP. What the
sandbox service is asked for and answers, no secret among it: src/services' test_settings.py. What the server refuses to save, and with what: the tests of each setting, beside this one."""
import json
import subprocess
import sys
import urllib.error
import urllib.request

import pytest
from support.harness import REPO, load

from acceptance.planning import Opened, runs_as
from acceptance.services import AGENT, POLL, SANDBOX, executors_of, holds, service_daemon, until
from interfaces.driver.host import sessions

of_a_machine = load("drivers/web/tests/acceptance/test_sessions_revive.py")
machine, pytestmark = of_a_machine.machine, of_a_machine.pytestmark
ERRORS = {400, 404, 405, 409, 500}  # ARCHITECTURE.md, The web server
KIB = 1 << 10
KEY = "ak-5ecret-of-key"
PEM = b"-----BEGIN RSA PRIVATE KEY-----\nMIIEsecretbytes\n-----END RSA PRIVATE KEY-----\n"


class Web:
    """`.start(**env)` the server; `.ask(path, body, method)` its answer: (the status, the JSON); `.ok(…)` that of one that is to succeed; `.settings` the settings directory."""

    def __init__(self, home, env):
        self.home, self.env, self.settings, self.proc, self.base = home, env, home / ".config/claude-sandbox", None, ""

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
    (it.settings / "groups").mkdir()
    (it.settings / "groups/work.json").write_text(json.dumps({"branchPrefix": "team"}))
    (it.settings / "roles.json").write_text(json.dumps({"coder": {"label": "Coder"}}))
    (it.settings / "auth-files/app").mkdir(parents=True)
    (it.settings / "auth-files/app/privateKey").write_bytes(PEM)
    (it.settings / "auth.json").write_text(json.dumps({"key": {"type": "api-key", "key": KEY}, "app": {"type": "github-app", "appId": "1"}}))
    for path in (it.settings / "auth.json", it.settings / "auth-files/app/privateKey"):
        path.chmod(0o600)
    daemons = [service_daemon(home, which, env) for which in (SANDBOX, POLL, AGENT)]
    runs_as([home / "stub/run.sh"])
    yield it
    it.stop()
    held = sessions.connect(env=env)
    for s in held.list():
        held.remove(s["id"])
    for daemon in reversed(daemons):
        if daemon is not None:
            daemon.stop()


def test_USR_01_USR_19_the_web_ui_server_opens_none_of_the_users_files_for_what_it_shows_and_saves(web):
    """USR-01, USR-19: the server starts, shows the dashboard and every sheet of settings, saves each of them (this machine's, a project group's, a project's, a role, the authentications and a file of one), adds and
    removes a project, a group and a role, and starts a session as a role: each is done, as the files then say; and the server's own process opened, listed, made, renamed and removed nothing in the settings directory but the
    environment file, which it starts from (INST-90)."""
    opened = Opened(web.home / "heard")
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
    found = [path for path in opened.below(web.settings, web.home / ".claude", web.home / ".claude.json", web.home / ".copilot") if path != str(web.settings / "environment")]
    assert not found, f"USR-01: the web UI server itself opened the user's own files: {[path.removeprefix(str(web.home)) for path in found]}"


def test_USR_19_JOB_06_without_the_users_executor_the_server_says_so_saves_nothing_and_goes_on_once_it_is_back(web):
    """USR-19, JOB-06: with the user's executor away the settings are neither shown nor saved, by nobody else either: each request is answered an error that names where it says more, and the file is as it was; once one
    is connected again the same server shows and saves them."""
    web.start()
    path, place, other = "/api/projects/proj/config", web.settings / "projects/proj.json", {"group": "work", "repo": "https://github.com/o/other.git"}
    before = place.read_bytes()
    assert web.ok(path)["config"] == json.loads(before)
    [executor] = executors_of(web.home)
    executor.stop()
    for body in (None, other):
        said = web.refused(path, body)
        assert "claude-sandbox-" in said or "may have been carried out" in said, f"JOB-06, JOB-07: {said}"
        assert place.read_bytes() == before, "USR-19: it is saved, though the user's executor is away"
    executor.start()
    assert until(lambda: web.ask(path)[0] == 200, 60), f"USR-19: {web.ask(path)}"
    web.ok(path, other)
    assert json.loads(place.read_text()) == other


@pytest.mark.parametrize("size", [700 * KIB, 2048 * KIB], ids=["700-kib", "2-mib"])
def test_USR_19_a_save_of_more_than_640_kib_is_refused_saying_so_and_the_file_is_as_it_was(web, size):
    """USR-19: a role with a briefing of 700 KiB, or of 2 MiB (more than a request to a service may hold, SVC-22), and an authentication's file of that size: an error that says why, the files as they were; and the next save is done."""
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
