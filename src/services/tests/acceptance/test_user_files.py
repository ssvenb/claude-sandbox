"""Acceptance tests of what the services do with the user's own files after a run's start (REQUIREMENTS.md › Services › A run's plan and the user's
own files: USR-04, USR-05, USR-09, USR-11; › Polling service: POLL-05, POLL-27, POLL-48; CRED-12, CPX-03; the plugin upstream-proxy's UPX-29, UPX-34; SECURITY.md: UPX-07), for part 4.2 of stage 4: they
have the user's executor look at them, and look at none themselves.

Seen for the polling service and the credentials service with files that are nowhere: the paths a catalog's job names are of a directory there is not, so
a service that looks at them itself finds the same (nothing) whatever happens, and the test, which plays the user's executor (services.py's Executor, whose
`.files` is its worker `user-files`, with a version for each file), says which there are and what changed. Seen for the credential proxy with the real executor, whose settings directory is another
than the one in the run's environment. The agent service's part is in test_agent_service.py; the jobs themselves in test_user_files_jobs.py."""
import base64
import http.server
import json
import os
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from support.harness import load

from acceptance import google_stub, services
from acceptance.checkout import checkout
from acceptance.credproxy import Upstream, ok, open_run, request, served
from acceptance.services import (CREDPROXY, EXECUTORS_LINES, POLL, Daemon, Executor, Processes, RunsExecutor, UsersExecutor, address_of, greeted, holds, state_dir,
                                 token, until)

jobs_tests = load("src/services/tests/acceptance/test_jobs.py")
Asked, failed = jobs_tests.Asked, jobs_tests.failed
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

NOWHERE = "/nonexistent-settings"
PROJECT, SETTINGS = f"{NOWHERE}/projects/proj.json", f"{NOWHERE}/settings.json"
FILES = {PROJECT: [1, 2, 3], SETTINGS: [4, 5, 6]}  # the versions they have as a test begins
RUN = "0a1b2c-1a2b3c4d"


# --- the polling service ------------------------------------------------------------------------------------------------

def catalog_of(agent: str, files: dict) -> dict:
    return {"agent": agent, "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": files, "notes": [], "providers": [], "plugins": []}


def back(home, name: str, versions: dict) -> Executor:
    """The user's executor started again, once the service has noticed that the one before is gone."""
    found = until(lambda: (e := Executor(home, name, versions=versions)) and ("ok" in e.first and e or e.close()), 15, 0.2)
    assert found, "JOB-10: the executor is not taken again"
    return found


class Polled:
    """The polling service in `home`, whose executor the test is, its directories NOWHERE: `.ask(op, **more)` a request about the project `proj` under way;
    `.catalog(agent)` its next job, a catalog, answered with the files as the worker has them; `.none(within)` whether no job comes for so long;
    `.subscribed()` a client's stream of the project."""

    def __init__(self, home):
        self.home, self.streams = home, []
        self.daemon = Daemon(home, name=POLL[1], folder=POLL[0]).start()
        self.executor = Executor(home, POLL[1], versions=FILES).ok()
        self.executor.answer(self.job("paths"), {"ok": {"projects_dir": f"{NOWHERE}/projects", "settings_dir": NOWHERE}})

    @property
    def files(self):
        return self.executor.files

    def job(self, kind: str) -> dict:
        said = self.executor.said(10)
        assert said is not None and "start" in said, f"USR-01, USR-04: the polling service has no job {kind} for the project: did it look for its file itself? {said}"
        job = said["start"]
        assert job["kind"] == kind, f"the polling service wants a job {job['kind']} {job['args']}, not {kind}"
        return job

    def ask(self, op="refresh", project="proj", **more) -> Asked:
        return Asked(self.home, op, {"project": project, **more}, None, POLL[1])

    def versions(self) -> dict:
        return {path: self.files.version(path) for path in FILES}

    def catalog(self, agent: str, files: dict | None = None) -> None:
        job = self.job("catalog")
        self.executor.answer(job, {"ok": catalog_of(agent, self.versions() if files is None else files)})

    def taken(self, agent: str = "claude") -> None:
        """The project polled, its catalog made and its files watched."""
        first = self.ask()
        self.catalog(agent)
        assert viewed(first) == agent
        self.files.watching(*FILES)

    def none(self, within: float) -> bool:
        said = self.executor.said(within)
        assert said is None, f"USR-04: a job though nothing changed: {said}"
        return True

    def subscribed(self) -> list:
        """The events that come of the project to a client subscribed to it, added to as they come."""
        wire = greeted(address_of(self.home, POLL[1]), token(self.home, "driver"))
        self.streams.append(wire)
        first = wire.call("subscribe", {"project": "proj"})
        assert "ok" in first, first
        wire.sock.settimeout(None)
        events: list = []

        def read():
            try:
                while (said := wire.recv()) is not None:
                    events.append(said.get("event", said))
            except (OSError, ValueError, AssertionError):
                pass
        threading.Thread(target=read, daemon=True).start()
        return events

    def close(self) -> None:
        for wire in self.streams:
            wire.close()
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
    """USR-04: of the files a project's catalog was read from (its job names them, with their versions) the polling service has the user's executor watch each, by
    a worker `user-files` with no token, handing on the versions (USR-09); none has changed: later requests are answered from that catalog, no other made.
    USR-05, POLL-05: told that one changed, the service answers a request that comes later from a catalog made anew, not from the earlier one; and again
    with the next change. The settings file gone is a change like any other."""
    polled.taken()
    files = polled.files
    assert [s["args"] for s in files.starts] == [[]] and files.starts[0]["tokens"] == {} and files.starts[0].get("env") is None, files.starts
    assert files.seen == FILES, f"USR-09: watched without the versions the catalog was read at: {files.asked}"
    assert polled.none(1.5) and viewed(polled.ask()) == "claude" and polled.none(1.5)
    for path, agent, how in ((PROJECT, "copilot", {}), (SETTINGS, "deepseek", {}), (SETTINGS, "claude", {"version": None})):
        files.changed(path, **how)
        time.sleep(0.5)  # it is the service's by now
        later = polled.ask()
        polled.catalog(agent)
        assert viewed(later) == agent, f"USR-05: answered from the catalog of before {path} changed"
        assert polled.none(1), "USR-05: more than one catalog for one change"


def test_USR_05_a_change_while_a_catalog_is_made_has_it_made_again(polled):
    """USR-05: a watched file changes again while the catalog it changed for is being made: what that job read may be the earlier content, so a request that
    comes later is not answered from it."""
    polled.taken()
    polled.files.changed(PROJECT)
    asking = polled.ask()
    job, read = polled.job("catalog"), polled.versions()
    polled.files.changed(PROJECT)
    time.sleep(0.5)
    polled.executor.answer(job, {"ok": catalog_of("of-the-earlier-content", read)})
    polled.catalog("copilot")
    viewed(asking)
    assert viewed(polled.ask()) == "copilot", "USR-05: answered from a catalog of the file's earlier content"
    assert polled.none(1)


def test_USR_09_a_file_that_changes_between_the_catalog_and_its_watch_has_the_catalog_made_again(polled):
    """USR-09: a file changes after a project's first catalog read it and before the service has it watched: told so as the watch begins, by the version it hands
    on, the service makes the catalog anew, and answers a later request from that one."""
    first = polled.ask()
    job, read = polled.job("catalog"), polled.versions()
    polled.files.becomes(PROJECT)
    polled.executor.answer(job, {"ok": catalog_of("of-the-earlier-content", read)})
    polled.catalog("copilot")
    viewed(first)
    assert until(lambda: viewed(polled.ask("get")) == "copilot", 15, 0.2), "USR-09: answered from a catalog of the file's earlier content"
    assert polled.none(1.5), "USR-09: more than one catalog for one change"


@pytest.mark.parametrize("meanwhile", ["nothing", "a-change", "the-project-gone"])
def test_USR_09_with_its_executor_away_the_service_goes_on_with_what_it_has_and_catches_up_as_one_is_back(polled, meanwhile):
    """USR-09, USR-05: the user's executor goes: the service answers from the catalog it has. An executor connects: the files are watched again, by a worker of that
    one, with the versions the service had last: where nothing changed meanwhile, no catalog is made anew; where a file did, one is, and a later request
    answered from it; where the project's file is gone, so is the project (POLL-27). A change that worker tells of later counts as ever."""
    polled.taken()
    versions = dict(polled.files.versions)
    events = polled.subscribed()
    polled.executor.close()
    for op in ("get", "refresh"):
        assert viewed(polled.ask(op)) == "claude", f"USR-09: {op} with no executor connected"
    if meanwhile != "nothing":
        versions[PROJECT] = "changed-meanwhile" if meanwhile == "a-change" else None
    polled.executor = back(polled.home, POLL[1], versions)
    polled.files.watching(*FILES)
    assert polled.files.seen == FILES, f"USR-09: watched again without the versions it had last: {polled.files.asked}"
    if meanwhile == "the-project-gone":
        assert until(lambda: {"project": "proj", "gone": True} in events, 15, 0.05), f"POLL-27: the subscriber is not told: {events}"
        return
    if meanwhile == "a-change":
        polled.catalog("copilot")
        assert until(lambda: viewed(polled.ask("get")) == "copilot", 15, 0.2), "USR-09: answered from the catalog of before the change"
    assert polled.none(1.5)
    polled.files.changed(SETTINGS)
    time.sleep(0.5)
    later = polled.ask()
    polled.catalog("deepseek")
    assert viewed(later) == "deepseek"


# --- POLL-48: whether a project's file is there ---------------------------------------------------------------------------

CHANGE = {"run_id": "0a1b2c", "session": "0a1b2c3d", "url": "http://127.0.0.1:8787/chat#0a1b2c3d", "status": "waiting"}
OPS = {"get": {}, "subscribe": {}, "want": {}, "refresh": {}, "action": {"plugin": "p", "name": "n"}, "status": CHANGE}


@pytest.mark.parametrize("op", OPS)
def test_POLL_48_POLL_03_a_project_that_is_not_polled_is_looked_for_before_anything_is_done_for_it(polled, op):
    """POLL-48, POLL-03: the first request that names a project, whichever, has the user's executor look at its file (the projects directory's `<name>.json`), and nothing
    else happens until that is answered: no job, no answer. It is there: its catalog is made."""
    polled.files.held = True
    asking = polled.ask(op, **OPS[op])
    assert until(lambda: polled.files.looks, 15, 0.05), f"POLL-48: the user's executor is not asked whether the file is there: {polled.executor.said(0.1)} {asking.said}"
    assert polled.none(1) and asking.said is None, f"POLL-48: answered before it is known whether the project is there: {asking.said}"
    assert polled.files.looks == [PROJECT], f"POLL-48: looked at {polled.files.looks}"
    polled.files.go_on()
    polled.catalog("claude")


@pytest.mark.parametrize("op", OPS)
def test_POLL_48_POLL_25_a_project_whose_file_is_not_there_is_refused_and_asked_for_anew_each_time(polled, op):
    """POLL-48, POLL-25: the executor says that the file is not there (its version null): the request is refused, naming the project, and nothing runs for it; the
    file made since, the next request finds it."""
    polled.files.becomes(PROJECT, None)
    for times in (1, 2):
        said = polled.ask(op, **OPS[op]).answer()
        assert "error" in said and "proj" in said["error"]["message"], f"POLL-25: {op} of a project that is not there: {said}"
        assert polled.files.looks == [PROJECT] * times, f"POLL-48: looked at {polled.files.looks}"
    assert polled.none(1)
    polled.files.becomes(PROJECT)
    asking = polled.ask()
    polled.catalog("claude")
    assert viewed(asking) == "claude", "POLL-03: the project is refused though its file is there now"


def test_POLL_48_of_a_project_that_is_polled_the_executor_is_asked_nothing(polled):
    """POLL-48, POLL-14: the project polled, further requests of each kind that name it have the executor look at nothing: also with no executor there, `get` is answered
    from memory."""
    polled.taken()
    looked = len(polled.files.looks)
    assert looked == 1, f"POLL-48: looked {looked} times for a project's first request"
    for op, more in OPS.items():
        if op != "subscribe":
            polled.ask(op, **more).answer()
    polled.subscribed()
    assert len(polled.files.looks) == 1, f"POLL-48: looked again for a project it polls: {polled.files.looks}"
    polled.executor.close()
    began = time.monotonic()
    assert viewed(polled.ask("get")) == "claude"
    assert time.monotonic() - began < 5, "POLL-14: not answered from memory"


@pytest.mark.parametrize("name", ["../proj", "a/b", ".hidden", "", "/etc/passwd", "x\0y"])
def test_POLL_48_POLL_25_a_name_that_is_none_is_refused_with_nothing_looked_at(polled, name):
    """POLL-48, POLL-25: a name that is no project's (one that would lead out of the projects directory among them) is refused at once: no file is looked at for
    it, and nothing runs."""
    said = polled.ask("get", project=name).answer()
    assert "error" in said, f"POLL-25: {said}"
    assert polled.none(0.5) and polled.files.looks == [], f"POLL-25: looked at {polled.files.looks}"


def test_POLL_48_JOB_06_with_no_executor_a_project_that_is_not_polled_is_neither_taken_nor_refused(polled):
    """POLL-48, JOB-06: the executor gone, a request that names a project the service does not poll is answered `failed`, naming the executor's unit, after the 10 s
    one has to connect; with one there again, the next request has it look."""
    polled.executor.close()
    time.sleep(1)  # noticed by now
    asking = polled.ask()
    failed(asking.answer(40), "failed", EXECUTORS_LINES)
    assert asking.took >= 8, f"JOB-06: failed after {asking.took:.1f} s"  # 10 s from when the service had something for it
    polled.executor = back(polled.home, POLL[1], FILES)
    asking = polled.ask()
    polled.catalog("claude")
    assert viewed(asking) == "claude" and polled.files.looks


# --- POLL-27: a project's file gone ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("by", ["the-worker", "a-catalog", "a-catalog-that-fails"])
def test_POLL_27_a_project_whose_file_is_gone_is_dropped_and_its_subscribers_told(polled, by):
    """POLL-27: the user's executor says that the project's file is gone, by itself (`changed` with the version null) or in the answer of a catalog, made since
    another file changed, that found it so or failed for it: every client subscribed is told that the project is gone, its view is dropped, nothing more runs for
    it, and the next request that names it is refused once the executor has looked."""
    polled.taken()
    clients = [polled.subscribed(), polled.subscribed()]
    if by == "the-worker":
        polled.files.changed(PROJECT, None)
    else:
        polled.files.becomes(PROJECT, None)
        polled.files.changed(SETTINGS)
        job, files = polled.job("catalog"), polled.versions()
        polled.executor.answer(job, {"ok": catalog_of("claude", files)} if by == "a-catalog" else {"error": "no such project", "files": files})
    for events in clients:
        assert until(lambda: {"project": "proj", "gone": True} in events, 15, 0.05), f"POLL-27: a subscriber is not told that the project is gone: {events}"
    looked = len(polled.files.looks)
    said = polled.ask("get").answer()
    assert "error" in said, f"POLL-27: the view is not dropped: {said}"
    assert len(polled.files.looks) == looked + 1, "POLL-48: refused without a look"
    assert polled.none(1.5), "POLL-27: something runs for a project that is gone"


def test_POLL_30_POLL_27_a_catalog_that_fails_with_the_project_there_keeps_it_and_is_made_again_once_a_file_changes(polled):
    """POLL-30, POLL-27, USR-09: a project's catalog fails, its file there: the project is kept, its view with a note that says why; the files the failed job read are
    watched, with their versions, and one changed, the catalog is made again at once, not a minute later."""
    polled.ask("get").answer()
    job = polled.job("catalog")
    polled.executor.answer(job, {"error": "the group g is torn", "files": polled.versions()})

    def noted() -> bool:
        said = polled.ask("get").answer()
        return "ok" in said and any("proj" in n and "the group g is torn" in n for n in said["ok"].get("notes", []))
    assert until(noted, 15, 0.2), f"POLL-30: {polled.ask('get').answer()}"
    polled.files.watching(*FILES)
    assert polled.files.seen == FILES, polled.files.asked
    assert polled.none(1)
    polled.files.changed(SETTINGS)
    polled.catalog("copilot")
    assert until(lambda: viewed(polled.ask("get")) == "copilot", 15, 0.2)


# --- the credentials service ----------------------------------------------------------------------------------------------

class Minted:
    """The credentials service's `home`, asked for a token of project `proj` whose provider's answer may be reused for half an hour (CRED-12), the user's executor the
    test: `.asked()` the token, each job it takes answered; `.tokens` every one minted."""

    def __init__(self, home):
        self.home, self.tokens = home, []
        self.executor = Executor(home, "credentials", versions=FILES).ok()

    def asked(self) -> str:
        asking = Asked(self.home, "token", {"type": "widget-key", "project": "proj"}, "plugin:asker")
        while asking.is_alive():
            said = self.executor.said(0.1)
            if said is None or "start" not in said:
                continue
            job, files = said["start"], self.executor.files
            if job["kind"] == "catalog":
                self.executor.answer(job, {"ok": {"agent": "claude", "repo": "", "plugins": [], "sources": [], "notes": [],
                                                  "files": {path: files.version(path) for path in FILES},
                                                  "providers": [{"plugin": "vault", "type": "widget-key", "answers": ["repo"], "gives": False}]}})
                self.read()
            else:
                assert job["kind"] == "view-provide", job
                self.tokens.append(f"wk-{len(self.tokens)}")
                self.executor.answer(job, {"token": self.tokens[-1], "reuse": 1800})
        said = asking.answer()
        assert "ok" in said, said
        return said["ok"]["token"]

    def read(self) -> None:
        """A catalog has just been answered: what a test has happen then."""


@pytest.fixture
def minted(daemon):
    m = Minted(daemon.home)
    yield m
    m.executor.close()


def test_USR_04_USR_05_CRED_12_a_token_of_a_views_configuration_is_reused_until_a_file_of_it_changes(minted):
    """USR-04, USR-05: a polling job's token (CRED-12: its provider's answer may be reused for half an hour) is minted for the configuration that files of the
    user's give: the credentials service has the user's executor watch them, with the versions they were read at (USR-09); asked again it reuses the token;
    told that one changed, it mints anew for a request that comes later."""
    before, files = minted.asked(), minted.executor.files
    files.watching(*FILES)
    assert files.seen == FILES, f"USR-09: watched without the versions the catalog was read at: {files.asked}"
    for path in FILES:
        assert minted.asked() == before == minted.tokens[-1], f"CRED-12: not reused though nothing changed: {minted.tokens}"
        files.changed(path)
        time.sleep(0.5)
        after = minted.asked()
        assert after != before, f"USR-05: a token of before {path} changed is reused"
        before = after
    assert minted.asked() == before == minted.tokens[-1], "CRED-12: not reused though nothing changed since"


def test_USR_09_a_token_whose_configuration_changed_before_it_was_watched_is_not_reused(minted):
    """USR-09: a file changes once the catalog a token was minted by has read it, before the service has it watched: told so as the watch begins, the service mints
    anew for a later request."""
    minted.read = lambda: minted.tokens or minted.executor.files.becomes(PROJECT)  # the first time alone
    first = minted.asked()
    minted.executor.files.watching(*FILES)
    time.sleep(0.5)
    second = minted.asked()
    assert second != first, "USR-09: a token of the file's earlier content is reused"
    assert minted.asked() == second


@pytest.mark.parametrize("changes", [False, True], ids=["nothing-changed", "a-change"])
def test_USR_09_a_change_while_the_credentials_service_had_no_executor_counts_once_one_is_back(minted, changes):
    """USR-09: the user's executor goes: the token there is is reused. One connects, and is handed the versions the service had last: where a file changed meanwhile a
    later request has a token minted anew; else the earlier one is reused on."""
    before = minted.asked()
    minted.executor.files.watching(*FILES)
    minted.executor.close()
    assert minted.asked() == before, "USR-09: with no executor connected the token there is is not reused"
    minted.executor = back(minted.home, "credentials", {**FILES, **({SETTINGS: "changed-meanwhile"} if changes else {})})
    minted.executor.files.watching(*FILES)
    assert minted.executor.files.seen == FILES, minted.executor.files.asked
    time.sleep(0.5)
    assert (minted.asked() != before) == changes, f"USR-09: {minted.tokens}"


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
        open_run(home, RUN, env, entries=["k"])
        self.door = served(home, f"plugin:p@{RUN}", "upstream-proxy", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox",
                                                                      "auth": {"credential": "k"}}], env)["api"]

    def ask(self):
        before = len(self.upstream.seen)
        got = request(self.door, "GET", "/v1", timeout=60)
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
import os

def provider(options, core):
    class Provided:
        def headers(self):
            with open(options["log"], "a") as f:
                f.write("asked\\n")
            if options.get("credential"):
                held = core.credential(options["credential"], ("claude-token",), {"claude-token": ["token"]})["token"]
            else:
                held = open(options["token"]).read()
            return {"Authorization": "Bearer " + held}

        def reuse(self):
            login = options.get("login")
            return {"seconds": 3000, "files": [] if not login else {login: options["version"]} if "version" in options else [login]}
    return Provided()
'''


@pytest.fixture
def mine(home, upstream, tmp_path):
    """`mine(**options)`: a route of an agent `mine` of a checkout of the test's own, whose provider is PROVIDER, open on a credential proxy of that checkout with the
    run's real executor beside it: `.went()` the credential a request of the container's goes with, `.asked` how often the provider was asked, `.given` the
    file it takes its credential from; `run=False`: no executor of the run's, for the test to be it."""
    copy = checkout(tmp_path / "checkout")
    folder = copy.agents / "mine"
    folder.mkdir()
    (folder / "provider.py").write_text(PROVIDER)
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0], root=copy.root).start()
    runs_own = RunsExecutor(home, RUN, env, root=copy.root)

    class Mine:
        log, given, root, daemon = tmp_path / "log", tmp_path / "token", copy.root, d

        def __call__(self, run=True, **options) -> "Mine":
            self.given.write_text("first")
            open_run(home, RUN, env, entries=[options["credential"]] if "credential" in options else [])
            if run:
                runs_own.start()
            self.door = served(home, f"agent:mine@{RUN}", "mine", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox", "auth": {
                "provider": str(folder / "provider.py"), "options": {"log": str(self.log), "token": str(self.given), **options}}}], env)["api"]
            assert "ok" in (said := self.door.ask()), f"CPX-07: {said}"  # before a request of a thread of its own, whose failure would be told as a job that never came
            return self

        def request(self, timeout: float = 60) -> tuple:
            """(status, the credential it reached the upstream with, or None)."""
            before = len(upstream.seen)
            status = request(self.door, "GET", "/v1", timeout=timeout).status
            seen = upstream.seen[before:]
            return status, seen[0]["headers"].get("authorization", "").removeprefix("Bearer ") if seen else None

        def went(self) -> str:
            status, key = self.request()
            assert status == 200, f"CPX-03: answered {status}: {d.said()[-1500:]}"
            return key

        @property
        def asked(self) -> int:
            return len(self.log.read_text().splitlines()) if self.log.exists() else 0
    yield Mine()
    runs_own.stop()
    d.stop()


LOGIN = f"{NOWHERE}/.credentials.json"


@pytest.mark.parametrize("answers", ["versions", "paths"])
def test_USR_05_CPX_03_a_providers_credential_is_reused_until_the_login_file_it_names_changes(home, mine, answers):
    """CPX-03, USR-04, USR-05: a provider's answer names the user's login file and says that its credential holds for 50 minutes: the credential proxy has the
    user's executor watch that file (it is nowhere, which it cannot tell by itself), and reuses the credential; told that the file changed, it asks
    the provider anew for a request that comes later. USR-09: with the version it read it at (`files`: {path: version}) that is handed on with the watch;
    of a list of paths, whose versions nobody knows, the provider is asked once more as they are first watched, and no more than that."""
    with Executor(home, CREDPROXY[1], versions={LOGIN: "v1"}) as users:
        route = mine(login=LOGIN, **({"version": "v1"} if answers == "versions" else {}))
        assert route.went() == "first"
        users.files.watching(LOGIN)
        if answers == "versions":
            assert users.files.seen == {LOGIN: "v1"}, f"USR-09: watched without the version it was read at: {users.files.asked}"
        time.sleep(0.5)
        assert route.went() == "first" and route.went() == "first"
        times = route.asked
        assert times <= (1 if answers == "versions" else 2), f"CPX-03: the provider was asked {times} times though nothing changed"
        route.given.write_text("second")
        assert route.went() == "first" and route.asked == times, "CPX-03: the provider is asked again though nothing changed"
        users.files.changed(LOGIN)
        time.sleep(0.5)
        assert route.went() == "second", "USR-05: the credential of before the login changed is reused"
        assert route.went() == "second"


def test_USR_09_a_login_that_changed_before_its_watch_or_with_no_executor_there_is_asked_for_anew(home, mine):
    """USR-09, CPX-03: the login file changes after the provider read it and before it is watched: told so as the watch begins, the credential proxy asks the provider
    anew for a later request. The user's executor goes: the credential there is goes on; the file changes; the executor back, it is watched again with the version
    it was last known by, and a later request goes with the new login."""
    with Executor(home, CREDPROXY[1], versions={LOGIN: "v2"}) as users:
        route = mine(login=LOGIN, version="v1")
        assert route.went() == "first"
        users.files.watching(LOGIN)
        route.given.write_text("second")
        assert until(lambda: route.went() == "second", 15, 0.2), "USR-09: the credential read before the change is reused"
    route.given.write_text("third")
    assert route.went() == "second", "USR-09: with no executor connected the credential there is is not reused"
    users = back(home, CREDPROXY[1], {LOGIN: "v3"})
    try:
        users.files.watching(LOGIN)
        assert until(lambda: route.went() == "third", 15, 0.2), "USR-09: a login changed with no executor connected is not told once one is back"
    finally:
        users.close()


def entry_of(tokens: dict):
    """What the user's executor answers a `get` with, by `tokens` as it is then: {entry: its token}."""
    return lambda name: {"get": name, "entry": {"type": "claude-token", "token": tokens[name]}, "files": {}, "host_files": {}} if name in tokens \
        else {"get": name, "error": f"No authentication '{name}'"}


def test_CPX_03_UPX_29_a_provider_is_handed_the_entry_its_options_name_and_asked_again_once_that_is_another(home, mine):
    """CPX-03, UPX-29: a route's provider whose options name an authentication (`credential`): for each request the proxy asks the user's executor for the entry;
    the provider's job finds what was answered on its standard input, and nothing of it is on its command line; its credential is reused only while the entry is
    the same: changed, the very next request has a job anew; gone, it is answered 502, nothing relayed. A provider whose options name none is handed
    nothing."""
    first, second = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    tokens = {"tok": first}
    with Executor(home, CREDPROXY[1]) as users:
        users.files.gives = entry_of(tokens)
        route = mine(run=False, credential="tok")
        with Executor(home, CREDPROXY[1], f"executor@{RUN}") as run:

            def goes(held: str, job: bool) -> None:
                """One request goes with `held`, by a job of the run's (`job`), handed the entry, or by none."""
                got, gets = [], len(users.files.gets)
                asking = threading.Thread(target=lambda: got.append(route.request()), daemon=True)
                asking.start()
                if job:
                    start = run.job()
                    assert start["kind"] == "credential-provider" and not holds(json.dumps(start["args"]), held), start["kind"]
                    handed = json.loads(start.get("input") or "null")
                    assert isinstance(handed, dict) and handed.get("entry") == {"type": "claude-token", "token": held}, "CPX-03: the job is not handed the entry"
                    run.answer(start, {"headers": {"Authorization": f"Bearer {held}"}, "reuse": 3000, "files": {}})
                asking.join(30)
                assert got == [(200, held)], f"CPX-03: {[status for status, _ in got]}"
                assert len(users.files.gets) > gets, "UPX-29: a request for which the entry was not asked for"
                assert run.said(0.3) is None, "CPX-03: a job though the entry is the same"
            goes(first, job=True)
            goes(first, job=False)
            tokens["tok"] = second
            goes(second, job=True)
            goes(second, job=False)
            del tokens["tok"]
            assert route.request() == (502, None), "UPX-34: relayed though the entry is gone"
            assert run.said(0.3) is None


def test_CPX_03_a_provider_whose_options_name_no_authentication_is_handed_none(home, mine):
    """CPX-03: the provider's options name none: its job has no input, and the user's executor is asked for no entry."""
    with Executor(home, CREDPROXY[1]) as users:
        route = mine(run=False)
        with Executor(home, CREDPROXY[1], f"executor@{RUN}") as run:
            asking = threading.Thread(target=route.request, daemon=True)
            asking.start()
            start = run.job()
            assert start["kind"] == "credential-provider" and not start.get("input"), start
            run.answer(start, {"headers": {"Authorization": "Bearer x"}})
            asking.join(30)
            assert users.files.gets == []


def test_CPX_03_a_changed_token_of_a_running_run_goes_with_the_very_next_request(home, mine):
    """CPX-03, UPX-29: the run's agent is on a `claude-token`, both executors the real ones: the entry changed in the user's authentication file, the very next request
    goes with the new token, each time; unchanged, the provider is not asked again. UPX-07: the token is on no command line, in no environment and in nothing the
    proxy or the executor says."""
    settings = home / ".config/claude-sandbox"
    tokens = [f"secret-{os.urandom(12).hex()}" for _ in range(3)]
    auth_file(settings, {"tok": {"type": "claude-token", "token": tokens[0]}})
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=mine.root).start()
    try:
        with Processes() as seen:
            route = mine(credential="tok")
            assert until(lambda: route.request()[0] == 200, 30, 0.5), f"CPX-03: {route.request()}"
            for n, held in enumerate(tokens):
                auth_file(settings, {"tok": {"type": "claude-token", "token": held}, "other": {"type": "api-key", "key": f"k{n}"}})
                assert route.went() == held, f"CPX-03: the request after the entry changed (the {n}. time) goes with the token of before"
                times = route.asked
                assert route.went() == held and route.asked == times, "CPX-03: the provider is asked again though its entry is the same"
        everywhere = "\n".join([*seen.lines, *seen.environs, mine.daemon.said(), executor.said()])
    finally:
        executor.stop()
    for held in tokens:
        assert not holds(everywhere, held), "UPX-07: the token is on a command line, in an environment or in a log"


# --- which files a run's routes go by (USR-04, USR-11) ----------------------------------------------------------------------------

ADC = "GOOGLE_APPLICATION_CREDENTIALS"


def test_USR_04_the_proxy_asks_for_an_entry_where_the_runs_driver_had_it(home, proxyd, upstream, tmp_path):
    """USR-04, USR-03: the run was opened with where its driver had the user's files (`user`: the settings directory, and USR-11's file by its variable): the proxy hands
    both on with each `get`, so that a run of another settings directory keeps to its own authentications; it opens neither itself. A run opened without has the
    executor's own."""
    user = {"settings_dir": f"{NOWHERE}/of-the-driver", "host_files": {ADC: f"{NOWHERE}/adc.json"}}
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    with Executor(home, CREDPROXY[1]) as users:
        users.files.gives = lambda name: {"get": name, "entry": {"type": "api-key", "key": "the-drivers"}, "files": {}, "host_files": {}}
        for run, theirs in ((RUN, user), ("0d1e2f-5e6f7a8b", {})):
            ok(services.open_run(home, run, env, CREDPROXY[1], user={**theirs, "entries": ["k"]}), "open_run")
            door = served(home, f"plugin:p@{run}", "upstream-proxy", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox",
                                                                      "auth": {"credential": "k"}}], env)["api"]
            before = len(users.files.asked)
            assert request(door, "GET", "/v1").status == 200 and upstream.seen[-1]["headers"].get("authorization") == "Bearer the-drivers"
            asked = [said for said in users.files.asked[before:] if "get" in said]
            assert asked and all(said == {"get": "k", **theirs} for said in asked), f"USR-04: asked for with {asked}"


class Google(http.server.ThreadingHTTPServer):
    """A token server of the test's, for a service account's key that names it: `.asked` how often it gave a token."""
    daemon_threads = True

    def __init__(self):
        self.asked = 0
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def key(self) -> str:
        """A service account's key file whose tokens are had here."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        return json.dumps({"type": "service_account", "project_id": "p", "private_key_id": "1", "private_key": pem, "client_email": "me@p.iam.gserviceaccount.com",
                           "client_id": "1", "token_uri": f"http://127.0.0.1:{self.server_address[1]}/token"})

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            self.server.asked += 1
            data = json.dumps({"access_token": "ya29.of-the-login", "expires_in": 3600, "token_type": "Bearer"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)


@pytest.mark.parametrize("given", [True, False], ids=["with-the-users-login", "with-none"])
def test_USR_11_USR_01_a_google_routes_login_is_what_the_users_executor_gave_and_no_file_the_proxy_finds(home, upstream, tmp_path, given):
    """USR-11, USR-01, UPX-13: a route on a `gcp-service-account` entry without its own credentialFile mints with the user's application default credentials as the user's
    executor gave them with the entry (`host_files`); where it gave none, the proxy looks for no file: not at their place in its HOME, nor at the variable in the run's
    environment, where one lies that would do; the request is answered 502 (no metadata server answers here), nothing relayed."""
    google = Google()
    key = google.key()
    lying = home / ".config/gcloud/application_default_credentials.json"
    lying.parent.mkdir(parents=True)
    lying.write_text(key)
    nowhere = {"GCE_METADATA_HOST": "127.0.0.1:9", "GCE_METADATA_IP": "127.0.0.1:9", "GCE_METADATA_ROOT": "127.0.0.1:9"}
    entry = {"type": "gcp-service-account"}
    auth_file(tmp_path / "plan", {"g": entry})
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(tmp_path / "plan"), **nowhere, **({} if given else {ADC: str(lying)})}
    path = f"{Path(sys.executable).parent}:{os.environ['PATH']}"  # a python with google-auth, as install.sh's
    d = Daemon(home, {"PATH": path, **nowhere}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    try:
        with Executor(home, CREDPROXY[1]) as users:
            users.files.gives = lambda name: {"get": name, "entry": entry, "files": {},
                                              "host_files": {ADC: base64.b64encode(key.encode()).decode()} if given else {}}
            open_run(home, RUN, env, entries=["g"])
            door = served(home, f"plugin:p@{RUN}", "upstream-proxy", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox",
                                                                      "auth": {"credential": "g"}}], env)["api"]
            if given:
                lying.unlink()
                assert request(door, "GET", "/v1").status == 200, d.said()[-1500:]
                assert upstream.seen[-1]["headers"].get("authorization") == "Bearer ya29.of-the-login" and google.asked >= 1
            else:
                status = request(door, "GET", "/v1", timeout=120).status
                assert google.asked == 0, "USR-01: the proxy found the user's Google login by itself"
                assert status == 502 and not upstream.seen, f"UPX-34: answered {status}"
            assert users.files.gets, "USR-04: the entry was not asked of the user's executor"
            assert not holds(d.said(), json.loads(key)["private_key"][100:160]), "USR-11: the login is in the proxy's log"
    finally:
        d.stop()
        google.shutdown()
        google.server_close()


# --- a federated Google credential in the credential proxy (USR-12; part 4.3a) -----------------------------------------------------

@pytest.fixture
def federal():
    """Google, whose tokens last less than the proxy keeps one for: each request has one minted anew."""
    g = google_stub.Google(lifetime=60)
    yield g
    g.close()


def on_google(home, upstream, **env) -> Path:
    """A run whose route is on the entry `g`: the route, as its agent's container has it."""
    env = {"HOME": str(home), "PATH": os.environ["PATH"], **env}
    open_run(home, RUN, env, entries=["g"])
    return served(home, f"plugin:p@{RUN}", "upstream-proxy", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox", "auth": {"credential": "g"}}], env)["api"]


@pytest.mark.parametrize("held", ["its-credential-file", "the-users-google-login"])
@pytest.mark.parametrize("kind", google_stub.KINDS)
def test_USR_12_UPX_13_the_proxy_mints_with_a_federated_credential_by_the_further_files_as_they_are_now(home, upstream, federal, tmp_path, kind, held):
    """USR-12, USR-04, UPX-13: a route on an entry whose credential is a federated one, both the user's: the credential proxy, handed the further files with the entry, mints by them, whichever they are: the token goes upstream; renewed, the next mint
    goes by the new ones. gcloud's directory is where the user's executor has it (CLOUDSDK_CONFIG), which the proxy knows nothing of. UPX-07: the token or the key lies in no file of the proxy's after the mint and in no log."""
    fed = google_stub.Federated(kind, tmp_path / "gcloud", federal)
    settings = home / ".config/claude-sandbox"
    auth_file(settings, {"g": {"type": "gcp-service-account"}})
    file = settings / "auth-files/g/credential" if held == "its-credential-file" else tmp_path / "gcloud/application_default_credentials.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(fed.credential)
    file.chmod(0o600)
    env = {"HOME": str(home), "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"}
    own = tmp_path / "of-the-proxy"
    own.mkdir()
    d = Daemon(home, {**env, "TMPDIR": str(own)}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    executor = UsersExecutor(home, {**env, "CLOUDSDK_CONFIG": str(tmp_path / "gcloud")}).start()
    try:
        door, secrets = on_google(home, upstream), []
        for times in ("first", "renewed"):
            assert until(lambda: request(door, "GET", "/v1", timeout=60).status == 200, 30, 0.5), f"USR-12: no token, the {times} time: {d.said()[-1500:]}"
            went = upstream.seen[-1]["headers"].get("authorization")
            assert went == f"Bearer {google_stub.token_of(fed.subject())}", f"USR-12: the {times} time minted by another subject than the files hold: {federal.subjects[-1][:80]}"
            secrets.append(fed.secret)
            fed.renew()
        left = [p for place in (own, state_dir(home, CREDPROXY[1])) for p in place.rglob("*") if p.is_file()]
        kept = "\n".join([d.said(), executor.said(), *(p.read_text(errors="replace") for p in left)])
        assert not [x for x in secrets if holds(kept, x)], f"UPX-07: a further file's secret is in a log or a file of the proxy's: {left}"
    finally:
        executor.stop()
        d.stop()


def test_USR_12_USR_01_the_proxy_opens_none_of_the_further_files_itself(home, upstream, federal, tmp_path):
    """USR-12, USR-01: the further file is nowhere on this machine: what the user's executor gave of it (`more`, by the path the credential names) is what the proxy mints by; and where it gives none, though a file lies there that would do, no
    token is minted: 502, nothing relayed."""
    fed = google_stub.Federated("a-token-file", tmp_path / "of-the-user", federal)
    nowhere = json.loads(fed.credential)
    nowhere["credential_source"]["file"] = "/nonexistent-of-the-user/subject-token"
    given = {"nowhere": (json.dumps(nowhere), {"/nonexistent-of-the-user/subject-token": google_stub.b64("subject-given")}), "there": (fed.credential, {})}
    now = "nowhere"
    path = f"{Path(sys.executable).parent}:{os.environ['PATH']}"
    d = Daemon(home, {"PATH": path}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    try:
        with Executor(home, CREDPROXY[1]) as users:
            users.files.gives = lambda name: {"get": name, "entry": {"type": "gcp-service-account"}, "files": {"credential": google_stub.b64(given[now][0])}, "host_files": {},
                                              **({"more": given[now][1]} if given[now][1] else {})}
            door = on_google(home, upstream)
            assert request(door, "GET", "/v1").status == 200, f"USR-12: {d.said()[-1500:]}"
            assert upstream.seen[-1]["headers"]["authorization"] == f"Bearer {google_stub.token_of('subject-given')}"
            now = "there"
            before = len(upstream.seen)
            assert request(door, "GET", "/v1").status == 502 and len(upstream.seen) == before, "USR-01: the proxy read the user's own file"
            assert fed.subject() not in federal.subjects
    finally:
        d.stop()
