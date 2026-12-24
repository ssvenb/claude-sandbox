"""Acceptance tests of the jobs a service has for a job executor (REQUIREMENTS.md › Services › Jobs: SVC-41 to SVC-46 as
the service has them, JOB-05 to JOB-07, JOB-10; › Polling service: POLL-31, POLL-44, POLL-45), the executor played by the
test: acceptance/services.py's Executor, connected as `executor@<run>` or `executor`, which starts nothing and answers
as the test says. What an executor itself does with a job is in test_job_executor.py.

Asked of the credentials service, whose `mint` has a run's job for each timed credential and whose `token` has jobs of the
user's for a plugin without a run; and of the polling service."""
import base64
import json
import os
import re
import threading
import time

import pytest

from acceptance.services import (ADDRESSES, AGENT, CREDPROXY, EXECUTOR_UNIT, POLL, SANDBOX, Daemon, Executor, ask,
                                 close_run, open_run, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"
ENV = {"HOME": "/home/of-the-run", "PATH": "/usr/bin:/bin", "OF_THE_RUN": "a value of its own"}
DECLARED = [{"owner": "plugin:p", "name": "key", "interval": 60, "timeout": 7}]


class Asked(threading.Thread):
    """One request, answered while the test plays the executor: `.answer(within)`."""

    def __init__(self, home, op, args, identity=None, name="credentials"):
        super().__init__(daemon=True)
        self.asked, self.said = (home, op, args, identity, name), None
        self.began, self.took = time.monotonic(), None
        self.start()

    def run(self):
        self.said = ask(*self.asked)
        self.took = time.monotonic() - self.began

    def answer(self, within: float = 30):
        self.join(within)
        assert not self.is_alive(), f"{self.asked[1]}: no answer within {within:g} s"
        return self.said


def opened(home, run=RUN, **more):
    said = open_run(home, run, ENV, credentials=DECLARED, providers=[], **more)
    assert "ok" in said, said
    return said["ok"]


def failed(said, kind, *named) -> str:
    assert said.get("error", {}).get("kind") == kind, f"not the kind {kind}: {said}"
    for n in named:
        assert n in said["error"]["message"], f"the message does not name {n}: {said}"
    return said["error"]["message"]


# --- SVC-41, SVC-44, SVC-45, SVC-32, JOB-05 --------------------------------------------------------------------

@pytest.mark.parametrize("which", [("credentials", "credentials"), CREDPROXY, SANDBOX, AGENT, POLL], ids=lambda w: w[0])
def test_JOB_05_each_service_that_has_jobs_lists_the_executors_stream_and_its_answers(home, which):
    """JOB-05, SVC-27: `jobs`, a stream, and `job` (its id, a part of what it printed on its standard output or error in
    base64, its exit status or why it was ended, whether that was the last), a job executor's alone."""
    d = Daemon(home, name=which[1], folder=which[0])
    try:
        d.start()
        with d.wire(None) as w:
            ops = w.call("hello")["ok"]["ops"]
        assert {"jobs", "job"} <= set(ops), f"JOB-05: the {which[0]} service has no {sorted({'jobs', 'job'} - set(ops))}"
        assert ops["jobs"]["stream"] is True and ops["job"]["stream"] is False
        for op in ("jobs", "job"):
            assert ops[op]["callers"] == ["executor"], (op, ops[op])
        kinds = {n: a["type"] for n, a in ops["job"]["args"].items()}
        assert kinds == {"id": "string", "out": "string", "err": "string", "exit": "integer", "error": "object", "last": "boolean"}, kinds
        assert [n for n, a in ops["job"]["args"].items() if a["required"]] == ["id"], ops["job"]
        assert ops["jobs"]["args"] == {"running": {"type": "array", "required": False}}, ops["jobs"]
    finally:
        d.stop()


def test_SVC_41_SVC_44_SVC_45_JOB_05_a_runs_job_goes_to_its_executor_with_its_environment_token_and_no_command(daemon):
    """SVC-41: a mint is handed to the run's executor as a job named by its kind and its arguments, no command among it;
    SVC-44: with the run's environment as open_run handed it; SVC-45: the token of the plugin that declared it, and no
    other; JOB-05: what the job printed, in parts, and how it ended, come back: the credential minted; SVC-32: the token is
    nowhere in the service's diagnostics."""
    home = daemon.home
    folder = opened(home)["credentials"]
    with Executor(home, "credentials", f"executor@{RUN}") as executor:
        minting = Asked(home, "mint", {"run": RUN})
        job = executor.job()
        assert (job["kind"], job["args"]) == ("mint", ["plugin", "p", "key"]), job
        assert job["env"] == {ADDRESSES: job["env"].get(ADDRESSES), **ENV}, f"SVC-44: {job['env']}"
        mine = token(home, f"plugin:p@{RUN}")
        assert job["tokens"] == {f"plugin:p@{RUN}": mine}, f"SVC-45: {list(job['tokens'])}"
        assert job.get("timeout") == 7 and isinstance(job["id"], str), job
        assert set(job) <= {"id", "kind", "args", "input", "env", "tokens", "timeout"}, f"SVC-41: {sorted(job)}"
        assert "views.py" not in json.dumps(job) and "python" not in json.dumps({k: v for k, v in job.items() if k != "env"}), job
        for part in ('"the-', 'key"'):
            assert "ok" in executor.tell(job, out=base64.b64encode(part.encode()).decode())
        assert "ok" in executor.tell(job, exit=0, last=True)
        said = minting.answer()
        assert "ok" in said, said
        with open(os.path.join(folder, "key")) as f:
            assert f.read() == "the-key"
    assert mine.rpartition(".")[2] not in daemon.said(), "SVC-32: the token is in the service's diagnostics"


@pytest.mark.parametrize("ended, kind, words", [
    ({"exit": 3, "err": "the vault is sealed\nand more\n"}, "failed", "the vault is sealed"),
    ({"exit": 0, "err": "printed nothing\n"}, "failed", "printed nothing"),
    ({"error": {"kind": "timeout", "message": "ran longer than 7 s"}}, "timeout", ""),
    ({"error": {"kind": "too_large", "message": "wrote more than 64 MiB"}}, "too_large", ""),
    ({"error": {"kind": "bad_request", "message": "no job of the kind mint"}}, "bad_request", "mint"),
], ids=["exit-3", "no-answer", "timeout", "too-large", "bad-request"])
def test_SVC_42_SVC_43_SVC_46_JOB_09_a_job_that_failed_or_was_ended_fails_the_call_it_ran_for(daemon, ended, kind, words):
    """SVC-46: a job that exits with another status than 0, or prints no answer: `failed`, with the first line of its
    standard error; SVC-42, SVC-43, JOB-09: one its executor killed at its timeout or past 64 MiB, or did not start: the
    call it ran for is answered with that kind."""
    home = daemon.home
    opened(home)
    with Executor(home, "credentials", f"executor@{RUN}") as executor:
        minting = Asked(home, "mint", {"run": RUN})
        job = executor.job()
        if "err" in ended:
            executor.tell(job, err=base64.b64encode(ended["err"].encode()).decode())
        executor.tell(job, last=True, **{k: v for k, v in ended.items() if k != "err"})
        failed(minting.answer(), kind, *filter(None, [words]))


def test_SVC_44_SVC_45_a_job_without_a_run_goes_to_the_users_executor_with_no_environment(daemon):
    """SVC-44, SVC-45, JOB-01: plugin:asker, without a run, asks for a token of a project's configuration: the user's
    executor is sent the project's catalog and then the provider's job, `view-provide`, as `plugin:vault`: none with an
    environment (the executor's own is the job's), and neither naming a command."""
    home = daemon.home
    catalog = {"agent": "claude", "repo": "", "plugins": [], "sources": [], "files": {}, "notes": [],
               "providers": [{"plugin": "vault", "type": "widget-key", "answers": ["repo"], "gives": False}]}
    with Executor(home, "credentials") as executor:
        asking = Asked(home, "token", {"type": "widget-key", "project": "p"}, "plugin:asker")
        first = executor.job()
        assert (first["kind"], first["args"]) == ("catalog", ["p"]) and first.get("env") is None, first
        executor.answer(first, {"ok": catalog})
        second = executor.job()
        assert (second["kind"], second["args"]) == ("view-provide", ["p", "vault", "widget-key", "repo"]), second
        assert second.get("env") is None, f"SVC-44: {second['env']}"
        assert second["tokens"] == {"plugin:vault": token(home, "plugin:vault")}, f"SVC-45: {list(second['tokens'])}"
        executor.answer(second, "wk-1")
        said = asking.answer()
    assert said.get("ok", {}).get("token") == "wk-1", said


# --- JOB-06, JOB-07, JOB-10 --------------------------------------------------------------------------------------

def test_JOB_06_without_the_executor_for_10_s_the_call_fails_naming_it(daemon):
    """JOB-06, side by side: a run's mint while its executor is not connected, and a token without a run while the user's
    is not: each is answered `failed` after 10 s, naming executor@<run> and claude-sandbox-jobs.service."""
    home = daemon.home
    opened(home)
    asked = [Asked(home, "mint", {"run": RUN}), Asked(home, "token", {"type": "widget-key", "project": "p"}, "plugin:asker")]
    for a, named in zip(asked, (f"executor@{RUN}", EXECUTOR_UNIT)):
        failed(a.answer(60), "failed", named)
        assert a.took >= 9.9, f"JOB-06: answered after {a.took:.1f} s"


def test_JOB_06_an_executor_that_connects_meanwhile_is_sent_the_job(daemon):
    """JOB-06: the executor connected a few seconds after the service had the job (it is still coming up): it is sent it."""
    home = daemon.home
    opened(home)
    minting = Asked(home, "mint", {"run": RUN})
    time.sleep(3)
    with Executor(home, "credentials", f"executor@{RUN}") as executor:
        executor.answer(executor.job(), "late-key")
        assert "ok" in minting.answer(), minting.said


def test_JOB_07_a_job_whose_executor_went_is_answered_failed_and_never_handed_out_again(daemon):
    """JOB-07: the executor's connection ends while the job it took runs: the call is answered `failed`, saying that the
    job may have been carried out; the executor connected again is not sent it, and is sent the next one."""
    home = daemon.home
    opened(home)
    first = Executor(home, "credentials", f"executor@{RUN}").ok()
    minting = Asked(home, "mint", {"run": RUN})
    lost = first.job()
    first.close()
    message = failed(minting.answer(20), "failed")
    assert re.search(r"may (already )?have been (carried out|done)", message), f"JOB-07: {message}"
    again = until(lambda: (e := Executor(home, "credentials", f"executor@{RUN}")) and ("ok" in e.first and e or e.close()), 15, 0.2)
    assert again, "JOB-10: the executor is not taken again once its connection ended"
    try:
        assert again.said(2) is None, "JOB-07: the job was handed out a second time"
        minting = Asked(home, "mint", {"run": RUN})
        job = again.job()
        assert job["id"] != lost["id"]
        again.answer(job, "k")
        assert "ok" in minting.answer()
    finally:
        again.close()


def test_JOB_10_a_second_executor_of_an_identity_is_refused_and_the_first_goes_on(daemon):
    """JOB-10: while executor@<run> is connected, another of that identity is refused with the kind `conflict`, and one of
    another run is not; the first is sent the run's jobs all the same."""
    home = daemon.home
    opened(home)
    opened(home, OTHER)
    with Executor(home, "credentials", f"executor@{RUN}") as first:
        second = Executor(home, "credentials", f"executor@{RUN}")
        assert second.first.get("error", {}).get("kind") == "conflict", f"JOB-10: {second.first}"
        second.close()
        with Executor(home, "credentials", f"executor@{OTHER}") as other:
            minting = Asked(home, "mint", {"run": RUN})
            first.answer(first.job(), "k")
            assert "ok" in minting.answer()
            assert other.said(1) is None, "JOB-05: another run's executor was sent the job"


def test_SVC_31_JOB_05_an_executor_cannot_answer_another_runs_job(daemon):
    """SVC-31, JOB-05: what executor@<other> says of a job of this run's is not taken: the call it runs for is answered by
    its own executor alone."""
    home = daemon.home
    folder = opened(home)["credentials"]
    opened(home, OTHER)
    with Executor(home, "credentials", f"executor@{RUN}") as mine, Executor(home, "credentials", f"executor@{OTHER}") as theirs:
        minting = Asked(home, "mint", {"run": RUN})
        job = mine.job()
        theirs.tell(job, out=base64.b64encode(b'"forged"').decode())
        theirs.tell(job, exit=0, last=True)
        mine.answer(job, "sound")
        assert "ok" in minting.answer()
    with open(os.path.join(folder, "key")) as f:
        assert f.read() == "sound", "SVC-31: another run's executor answered the job"


def test_SVC_35_a_run_that_closes_ends_its_jobs(daemon):
    """SVC-35: the run closed while a job of it runs: its executor is told that the job is no longer wanted (`end`)."""
    home = daemon.home
    opened(home)
    with Executor(home, "credentials", f"executor@{RUN}") as executor:
        minting = Asked(home, "mint", {"run": RUN})
        job = executor.job()
        assert "ok" in close_run(home, RUN)
        ended = executor.said(20)
        assert ended is None and executor.ended.is_set() or ended == {"end": job["id"]}, f"SVC-35: the executor was told {ended}"
        assert "error" in minting.answer(), "SVC-35: a mint of a closed run was answered as done"


# --- POLL-31, POLL-44, POLL-45 -------------------------------------------------------------------------------------

PROJECT = "proj"
CHANGE = {"project": PROJECT, "run_id": "0a1b2c", "session": "0a1b2c3d", "url": "http://127.0.0.1:8787/chat#0a1b2c3d",
          "status": "waiting", "before": "working"}


@pytest.fixture
def polled(home, tmp_path):
    """The polling service with an executor of the test's that has answered its first jobs: `paths`, then (once project
    `proj` is asked for) its catalog, whose plugins `bell` and `lamp` each declare a status command, `mute` none. `.executor`,
    `.ask(op, args)` a request under way."""
    projects = tmp_path / "projects"
    projects.mkdir()
    (projects / f"{PROJECT}.json").write_text("{}")
    d = Daemon(home, name=POLL[1], folder=POLL[0])
    d.start()
    executor = Executor(home, POLL[1]).ok()

    def plugin(name, status):
        return {"name": name, "declarations": {"on_status": [f"/plugins/{name}/status"]} if status else {}, "filters": [],
                "notes": [], "actions": [], "provides": [], "operations": {}}
    first = executor.job()
    assert (first["kind"], first["args"]) == ("paths", []), f"POLL-22: the polling service's first job: {first}"
    executor.answer(first, {"ok": {"projects_dir": str(projects), "settings_dir": str(tmp_path)}})

    class Polled:
        def ask(self, op, args):
            return Asked(home, op, args, None, POLL[1])
    p = Polled()
    p.daemon, p.executor, p.home = d, executor, home
    viewing = p.ask("refresh", {"project": PROJECT})
    second = executor.job()
    assert (second["kind"], second["args"], second["tokens"]) == ("catalog", [PROJECT], {}), second
    executor.answer(second, {"ok": {"agent": "claude", "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": {}, "notes": [],
                                    "providers": [], "plugins": [plugin("bell", True), plugin("mute", False), plugin("lamp", True)]}})
    assert "ok" in viewing.answer(), viewing.said
    yield p
    executor.close()
    d.stop()


def test_POLL_44_a_sessions_change_of_status_runs_each_status_command_of_the_project_once(polled):
    """POLL-44: the driver tells of a session's change of status: a job `status` of the user's executor for each plugin of
    the project's view that declares a status command, as `plugin:<name>`, killed after 60 s, the change as JSON on its
    standard input, no environment; one that fails is in the service's log, with the plugin and why, and the other runs all
    the same."""
    telling = polled.ask("status", CHANGE)
    jobs = [polled.executor.job(), polled.executor.job()]
    assert {j["kind"] for j in jobs} == {"status"}, jobs
    assert sorted(j["args"] for j in jobs) == [[PROJECT, "bell"], [PROJECT, "lamp"]], jobs
    for j in jobs:
        name = j["args"][1]
        assert j["tokens"] == {f"plugin:{name}": token(polled.home, f"plugin:{name}")}, list(j["tokens"])
        assert json.loads(j["input"]) == CHANGE, j
        assert j["timeout"] == 60 and j.get("env") is None, j
        polled.executor.answer(j, "", exit=1, err="no such bell\n") if name == "bell" else polled.executor.tell(j, exit=0, last=True)
    assert "ok" in telling.answer(), telling.said
    assert until(lambda: [ln for ln in polled.daemon.said().splitlines() if "bell" in ln and "no such bell" in ln], 10), \
        f"POLL-44: the failure is not in the log:\n{polled.daemon.said()}"
    assert not [ln for ln in polled.daemon.said().splitlines() if "lamp" in ln and "fail" in ln]
    assert polled.executor.said(1) is None, "POLL-44: a status command run twice, or one of a plugin that declares none"


def test_POLL_44_POLL_25_a_change_of_status_of_no_project_runs_nothing(polled):
    """POLL-25, POLL-44: a project that is none of the service's is refused, and no job is had for it."""
    said = polled.ask("status", {**CHANGE, "project": "../proj"}).answer()
    assert "error" in said, f"POLL-25: {said}"
    assert polled.executor.said(1) is None


def test_POLL_45_a_plugins_suggestion_is_the_json_its_job_prints_or_why_there_is_none(polled):
    """POLL-45: the driver asks for a plugin's suggestion: a job `suggest` with the plugin's name and the project group, as
    `plugin:<name>`, killed after 60 s, the setting's value (JSON text) on its standard input as data; its JSON object is
    the answer, and what kept it from one where it failed, or printed no object, the error."""
    value = json.dumps({"kind": "github-app", "auth": "--not-a-flag; rm -rf /"})
    asking = polled.ask("suggest", {"plugin": "token-auth", "group": "work", "value": value})
    job = polled.executor.job()
    assert (job["kind"], job["args"]) == ("suggest", ["token-auth", "work"]), job
    assert job["input"] == value and job["timeout"] == 60 and job.get("env") is None, job
    assert job["tokens"] == {"plugin:token-auth": token(polled.home, "plugin:token-auth")}, list(job["tokens"])
    polled.executor.answer(job, {"permissions": {"issues": ["read", "write"]}})
    assert asking.answer() == {"ok": {"permissions": {"issues": ["read", "write"]}}}
    for printed, exit_, err, words in (("", 1, "no key for the App\n", "no key for the App"), (["a", "list"], 0, "", "token-auth")):
        asking = polled.ask("suggest", {"plugin": "token-auth", "group": "work", "value": value})
        polled.executor.answer(polled.executor.job(), printed, exit=exit_, err=err)
        failed(asking.answer(), "failed", words)


def test_JOB_06_SVC_16_the_polling_service_answers_before_an_executor_is_there(home):
    """JOB-06, POLL-22: with no executor connected the polling service serves all the same (hello, ping); a request that
    needs a job fails after 10 s, naming the user's executor's unit."""
    d = Daemon(home, name=POLL[1], folder=POLL[0])
    try:
        d.start()
        with d.wire() as w:
            w.call("hello")
            assert w.call("ping") == {"ok": "pong"}
        failed(Asked(home, "suggest", {"plugin": "p", "group": "g", "value": "null"}, None, POLL[1]).answer(60), "failed", EXECUTOR_UNIT)
    finally:
        d.stop()
