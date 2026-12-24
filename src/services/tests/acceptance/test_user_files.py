"""Acceptance tests of what the services do with the user's own files after a run's start (REQUIREMENTS.md › Services › A run's plan and the user's
own files: USR-04, USR-05; POLL-05, CRED-12, CPX-03; the plugin upstream-proxy's UPX-29, UPX-34; SECURITY.md: UPX-07), for part 4.2 of stage 4: they
have the user's executor look at them, and look at none themselves.

Seen for the polling service and the credentials service with files that are nowhere: the paths a catalog's job names are of a directory there is not, so
a service that looks at them itself finds the same (nothing) whatever happens, and the test, which plays the user's executor (services.py's Executor, whose
`.files` is its worker `user-files`), says what changed. What was read before a file was watched may have changed in between, which no watch tells: a
service may read it once more when the watch is on, and the tests leave it that. Seen for the credential proxy with the real executor, whose settings directory is another
than the one in the run's environment. The agent service's part is in test_agent_service.py; the jobs themselves in test_user_files_jobs.py."""
import json
import os
import time
from pathlib import Path

import pytest

from support.harness import load

from acceptance.credproxy import Upstream, open_run, request, served
from acceptance.services import (CREDPROXY, POLL, Daemon, Executor, Processes, RunsExecutor, UsersExecutor, holds, state_dir, until)

jobs_tests = load("src/services/tests/acceptance/test_jobs.py")
Asked = jobs_tests.Asked
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

NOWHERE = "/nonexistent-settings"
FILES = {f"{NOWHERE}/projects/proj.json": [1, 2, 3], f"{NOWHERE}/settings.json": [4, 5, 6]}
RUN = "0a1b2c-1a2b3c4d"


# --- the polling service ------------------------------------------------------------------------------------------------

class Polled:
    """The polling service in `home`, whose executor the test is, its directories NOWHERE: `.ask(op)` a request about the project `proj` under way;
    `.catalog(plugins)` its next job, a catalog, answered; `.none(within)` whether no job comes for so long."""

    def __init__(self, home):
        self.home = home
        self.daemon = Daemon(home, name=POLL[1], folder=POLL[0]).start()
        self.connect()
        self.executor.answer(self.job("paths"), {"ok": {"projects_dir": f"{NOWHERE}/projects", "settings_dir": NOWHERE}})

    def connect(self) -> None:
        self.executor = Executor(self.home, POLL[1]).ok()

    def job(self, kind: str) -> dict:
        said = self.executor.said(10)
        assert said is not None and "start" in said, f"USR-01, USR-04: the polling service has no job {kind} for the project: did it look for its file itself? {said}"
        job = said["start"]
        assert job["kind"] == kind, f"the polling service wants a job {job['kind']} {job['args']}, not {kind}"
        return job

    def ask(self, op="refresh") -> Asked:
        return Asked(self.home, op, {"project": "proj"}, None, POLL[1])

    def catalog(self, agent: str, files=FILES) -> None:
        self.executor.answer(self.job("catalog"), {"ok": {"agent": agent, "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": files, "notes": [],
                                                          "providers": [], "plugins": []}})

    def settled(self, agent: str) -> None:
        """The files watched, and the service at rest: a catalog it makes once more, now that they are, answered."""
        self.executor.files.watching(*FILES)
        said = self.executor.said(1.5)
        if said is not None:
            assert said["start"]["kind"] == "catalog", said
            self.executor.answer(said["start"], {"ok": {"agent": agent, "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": FILES, "notes": [],
                                                        "providers": [], "plugins": []}})

    def none(self, within: float) -> bool:
        said = self.executor.said(within)
        assert said is None, f"USR-04: a job though nothing changed: {said}"
        return True

    def close(self) -> None:
        self.executor.close()
        self.daemon.stop()


@pytest.fixture
def polled(home):
    p = Polled(home)
    yield p
    p.close()


def viewed(asked: Asked) -> str:
    said = asked.answer(40)
    assert "ok" in said, said
    return said["ok"]["agent"]


def test_USR_04_USR_05_POLL_05_the_polling_service_has_a_catalogs_files_watched_and_reuses_it_until_one_changes(polled):
    """USR-04: of the files a project's catalog was read from (its job names them) the polling service has the user's executor watch each, by a worker
    `user-files` with no token; none has changed: later requests are answered from that catalog, no other made. USR-05, POLL-05: told that one changed, the
    service answers a request that comes later from a catalog made anew, not from the earlier one; and again with the next change."""
    first = polled.ask()
    polled.catalog("claude")
    assert viewed(first) == "claude"
    files = polled.executor.files
    polled.settled("claude")
    assert [s["args"] for s in files.starts] == [[]] and files.starts[0]["tokens"] == {} and files.starts[0].get("env") is None, files.starts
    assert polled.none(1.5) and viewed(polled.ask()) == "claude" and polled.none(1.5)
    for path, agent in zip(FILES, ("copilot", "deepseek")):
        files.changed(path)
        time.sleep(0.5)  # it is the service's by now
        later = polled.ask()
        polled.catalog(agent)
        assert viewed(later) == agent, f"USR-05: answered from the catalog of before {path} changed"
        assert polled.none(1), "USR-05: more than one catalog for one change"


def test_USR_05_a_change_while_a_catalog_is_made_has_it_made_again(polled):
    """USR-05: a watched file changes again while the catalog it changed for is being made: what that job read may be the earlier content, so a request that
    comes later is not answered from it."""
    first = polled.ask()
    polled.catalog("claude")
    assert viewed(first) == "claude"
    files = polled.executor.files
    polled.settled("claude")
    path = next(iter(FILES))
    files.changed(path)
    asking = polled.ask()
    job = polled.job("catalog")
    files.changed(path)
    time.sleep(0.5)
    polled.executor.answer(job, {"ok": {"agent": "of-the-earlier-content", "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": FILES, "notes": [],
                                        "providers": [], "plugins": []}})
    polled.catalog("copilot")
    viewed(asking)
    assert viewed(polled.ask()) == "copilot", "USR-05: answered from a catalog of the file's earlier content"


def test_USR_05_after_the_executor_was_away_the_files_are_watched_again(polled):
    """USR-05, JOB-08: the user's executor goes and comes back (it is started again): the service has the files watched anew, by a worker of that one, and
    a change told by it counts."""
    first = polled.ask()
    polled.catalog("claude")
    assert viewed(first) == "claude"
    polled.executor.files.watching(*FILES)
    polled.executor.close()
    back = until(lambda: (e := Executor(polled.home, POLL[1])) and ("ok" in e.first and e or e.close()), 15, 0.2)
    assert back, "JOB-10: the executor is not taken again"
    polled.executor = back
    asking = polled.ask()
    # Nobody watched meanwhile: whether the service makes the catalog anew at once is its own to say. One that does is given it.
    while asking.is_alive() and (said := back.said(1)) is not None:
        assert said["start"]["kind"] == "catalog", said
        back.answer(said["start"], {"ok": {"agent": "claude", "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": FILES, "notes": [], "providers": [],
                                           "plugins": []}})
    viewed(asking)
    polled.settled("claude")
    back.files.changed(next(iter(FILES)))
    time.sleep(0.5)
    later = polled.ask()
    polled.catalog("copilot")
    assert viewed(later) == "copilot"


# --- the credentials service ----------------------------------------------------------------------------------------------

def test_USR_04_USR_05_CRED_12_a_token_of_a_views_configuration_is_reused_until_a_file_of_it_changes(daemon):
    """USR-04, USR-05: a polling job's token (CRED-12: its provider's answer may be reused for half an hour) is minted for the configuration that files of the
    user's give: the credentials service has the user's executor watch them; asked again it reuses the token; told that one changed, it mints anew for
    a request that comes later."""
    home = daemon.home
    catalog = {"agent": "claude", "repo": "", "plugins": [], "sources": [], "files": FILES, "notes": [],
               "providers": [{"plugin": "vault", "type": "widget-key", "answers": ["repo"], "gives": False}]}
    with Executor(home, "credentials") as executor:
        minted = []

        def asked() -> str:
            """The token, the test answering the jobs it takes: a catalog's, and a provider's."""
            asking = Asked(home, "token", {"type": "widget-key", "project": "proj"}, "plugin:asker")
            while asking.is_alive():
                said = executor.said(0.1)
                if said is None or "start" not in said:
                    continue
                job = said["start"]
                if job["kind"] == "catalog":
                    executor.answer(job, {"ok": catalog})
                else:
                    assert job["kind"] == "view-provide", job
                    minted.append(f"wk-{len(minted)}")
                    executor.answer(job, {"token": minted[-1], "reuse": 1800})
            said = asking.answer()
            assert "ok" in said, said
            return said["ok"]["token"]
        assert asked() == "wk-0"
        executor.files.watching(*FILES)
        before = asked()
        for path in FILES:
            assert asked() == before == minted[-1], f"CRED-12: not reused though nothing changed: {minted}"
            executor.files.changed(path)
            time.sleep(0.5)
            after = asked()
            assert after != before, f"USR-05: a token of before {path} changed is reused"
            before = after
        assert asked() == before == minted[-1], "CRED-12: not reused though nothing changed since"


# --- the credential proxy ---------------------------------------------------------------------------------------------------

@pytest.fixture
def proxyd(home):
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    yield d
    d.stop()


@pytest.fixture
def upstream():
    u = Upstream(b"{}")
    yield u
    u.close()


def auth_file(folder: Path, entries: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "auth.json"
    file.write_text(json.dumps(entries))
    file.chmod(0o600)
    return file


class Routed:
    """A run open on the credential proxy whose route `api` names the entry `k`; in the run's environment a settings directory whose auth.json has another key
    for it than the user's: what the run's plan had. `.ask()` a request over the route: its status, and the key it reached the upstream with."""

    def __init__(self, home, upstream, tmp: Path, stale: str):
        self.home, self.upstream = home, upstream
        auth_file(tmp / "plan", {"k": {"type": "api-key", "key": stale}})
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(tmp / "plan")}
        open_run(home, RUN, env)
        self.sock = served(home, f"plugin:p@{RUN}", "upstream-proxy", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox",
                                                                      "auth": {"credential": "k"}}], env)["api"]

    def ask(self):
        before = len(self.upstream.seen)
        got = request(self.sock, "GET", "/v1", timeout=60)
        seen = self.upstream.seen[before:]
        return got.status, seen[0]["headers"].get("authorization", "").removeprefix("Bearer ") if seen else None, got.body.decode()


def test_UPX_29_USR_04_a_route_goes_with_the_entry_the_users_executor_finds_now_and_never_the_plans(home, proxyd, upstream, tmp_path):
    """UPX-29, USR-04: a route's credential is the entry of the user's authentication file as it is then, taken through the user's executor: not that of the
    run's plan, which was made as the run started; changed, it goes with the very next request, each time. UPX-34: the entry gone, or the file one that
    others may read: 502, nothing relayed."""
    settings = home / ".config/claude-sandbox"
    file = auth_file(settings, {"k": {"type": "api-key", "key": "the-users-key-0"}})
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}).start()
    try:
        route = Routed(home, upstream, tmp_path, "the-plans-key")
        for n in range(4):
            auth_file(settings, {"k": {"type": "api-key", "key": f"the-users-key-{n}"}})
            status, key, _ = route.ask()
            assert (status, key) == (200, f"the-users-key-{n}"), f"UPX-29: request {n} went with {key} ({status})"
        file.chmod(0o644)
        assert route.ask()[:2] == (502, None), "UPX-34, AUTH-05: relayed though others may read the authentication file"
        auth_file(settings, {})
        assert route.ask()[:2] == (502, None), "UPX-34: relayed though the entry is gone"
        auth_file(settings, {"k": {"type": "api-key", "key": "back-again"}})
        assert route.ask()[:2] == (200, "back-again")
    finally:
        executor.stop()


def test_UPX_34_USR_04_without_the_users_executor_a_route_answers_502_and_reads_no_file_itself(home, proxyd, upstream, tmp_path):
    """USR-04, UPX-34, JOB-06: the user's executor is not there: the proxy, which could read both files as its user, relays nothing: 502; the executor
    back, the next request goes on."""
    auth_file(home / ".config/claude-sandbox", {"k": {"type": "api-key", "key": "the-users-key"}})
    route = Routed(home, upstream, tmp_path, "the-plans-key")
    status, key, _ = route.ask()
    assert (status, key) == (502, None), f"USR-04: relayed with {key}, which no executor gave"
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}).start()
    try:
        assert until(lambda: route.ask()[:2] == (200, "the-users-key"), 30, 0.5), "JOB-06: not answered once the executor is there"
    finally:
        executor.stop()


def test_UPX_07_a_routes_credential_is_in_the_proxys_memory_alone(home, proxyd, upstream, tmp_path):
    """UPX-07: the entry's key, which a request went with, and an oauth2-client's secret, with the token minted from it: on no command line and in no environment
    of any process (the user's executor's worker among them), in no file the proxy keeps, in nothing it or the executor says, nor in a 502's body."""
    key, secret = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    entries = {"k": {"type": "api-key", "key": key}, "o": {"type": "oauth2-client", "tokenUrl": "http://127.0.0.1:9/token", "clientId": "c", "clientSecret": secret}}
    settings = home / ".config/claude-sandbox"
    auth_file(settings, entries)
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}).start()
    try:
        with Processes() as seen:
            route = Routed(home, upstream, tmp_path, "the-plans-key")
            assert until(lambda: route.ask()[:2] == (200, key), 30, 0.5), f"UPX-29: {route.ask()}"
            auth_file(settings, {**entries, "k": entries["o"]})
            status, went, body = route.ask()
            assert (status, went) == (502, None), "UPX-34: relayed though no token can be had"
    finally:
        executor.stop()
    kept = [p for p in state_dir(home, CREDPROXY[1]).rglob("*") if p.is_file()]
    everywhere = "\n".join([*seen.lines, *seen.environs, proxyd.said(), executor.said(), body, *(p.read_text(errors="replace") for p in kept)])
    for what, held in (("key", key), ("client's secret", secret)):
        assert not holds(everywhere, held), f"UPX-07: an entry's {what} is on a command line, in an environment, a file, a log or an answer"


PROVIDER = '''
import json, os

def provider(options, core):
    class Provided:
        def headers(self):
            with open(options["log"], "a") as f:
                f.write("asked\\n")
            return {"Authorization": "Bearer " + open(options["token"]).read()}

        def reuse(self):
            return {"seconds": 3000, "files": [options["login"]]}
    return Provided()
'''


def test_USR_05_CPX_03_a_providers_credential_is_reused_until_the_login_file_it_names_changes(home, proxyd, upstream, tmp_path):
    """CPX-03, USR-04, USR-05: a provider's answer names the user's login file and says that its credential holds for 50 minutes: the credential proxy has the
    user's executor watch that file (it is nowhere, which it cannot tell by itself), and reuses the credential; told that the file changed, it asks
    the provider anew for a request that comes later."""
    from acceptance.checkout import checkout
    copy = checkout(tmp_path / "checkout")
    mine = copy.agents / "mine"
    mine.mkdir()
    (mine / "provider.py").write_text(PROVIDER)
    proxyd.stop()
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0], root=copy.root).start()
    login, log, given = f"{NOWHERE}/.credentials.json", tmp_path / "log", tmp_path / "token"
    given.write_text("first")
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    runs_own = RunsExecutor(home, RUN, env, root=copy.root)
    try:
        open_run(home, RUN, env)
        runs_own.start()
        with Executor(home, CREDPROXY[1]) as users:
            sock = served(home, f"agent:mine@{RUN}", "mine", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox", "auth": {
                "provider": str(mine / "provider.py"), "options": {"log": str(log), "token": str(given), "login": login}}}], env)["api"]

            def went() -> str:
                assert request(sock, "GET", "/v1").status == 200
                return upstream.seen[-1]["headers"]["authorization"]
            assert went() == "Bearer first"
            users.files.watching(login)
            assert went() == "Bearer first"
            times = len(log.read_text().splitlines())
            given.write_text("second")
            assert went() == "Bearer first" and len(log.read_text().splitlines()) == times, "CPX-03: the provider is asked again though nothing changed"
            users.files.changed(login)
            time.sleep(0.5)
            assert went() == "Bearer second", "USR-05: the credential of before the login changed is reused"
            assert went() == "Bearer second" and len(log.read_text().splitlines()) == times + 1
    finally:
        runs_own.stop()
        d.stop()
