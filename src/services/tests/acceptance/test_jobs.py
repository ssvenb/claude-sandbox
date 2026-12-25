"""Acceptance tests of the jobs a service has for a job executor (REQUIREMENTS.md › Services › Jobs: SVC-41 to SVC-46 as
the service has them, JOB-05 to JOB-07, JOB-10, JOB-14; › The sandbox service: SBX-04; › Polling service: POLL-31, POLL-44
to POLL-47; SECURITY.md: SVC-31 of a run that has closed), the executor played by the
test: acceptance/services.py's Executor, connected as `executor@<run>` or `executor`, which starts nothing and answers
as the test says. What an executor itself does with a job is in test_job_executor.py.

Asked of the credentials service, whose `mint` has a run's job for each timed credential and whose `token` has jobs of the
user's for a plugin without a run; of the sandbox service, whose job is the run's own; and of the polling service."""
import base64
import json
import os
import re
import stat
import threading
import time

import pytest

from acceptance.services import (ADDRESSES, AGENT, CREDPROXY, EXECUTOR_UNIT, POLL, SANDBOX, STATE, Daemon, Executor, ask,
                                 close_run, holds, let_go, open_run, token, until)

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
        try:
            self.said = ask(*self.asked)
        except OSError as e:  # the service killed meanwhile
            self.said = {"lost": str(e)}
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
        with d.wire() as w:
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


# --- SVC-31, SBX-04, JOB-14: the run's own job, on the sandbox service ----------------------------------------------

IDLE = ["/bin/sleep", "60"]  # what the sandbox service starts as the run's executor (`executor`): the test is it
AGENT_OF_RUN = f"agent:claude@{RUN}"
SAMPLE = {"string": "a", "integer": 10, "number": 1, "boolean": False, "object": {}, "array": []}


def with_its_job(home):
    """The run open on the sandbox service, the test its executor, sent the run's job: (the executor, the job)."""
    said = open_run(home, RUN, {**ENV, "HOME": str(home), "RUN_ID": RUN[:6], "RUN_DATE": "20261224", "AGENT": "claude", "ENABLED_PLUGINS": ""},
                    SANDBOX[1], agent="claude", plugins=[], executor=IDLE)
    assert "ok" in said, said
    executor = Executor(home, SANDBOX[1], f"executor@{RUN}").ok()
    job = executor.job()
    assert (job["kind"], job["args"]) == ("stage", [RUN]), f"SBX-01: {job}"
    return executor, job


def closing_run(home) -> Asked:
    """close_run, which is answered once the run's job has ended (SBX-04)."""
    return Asked(home, "close_run", {"run": RUN}, None, SANDBOX[1])


def test_USR_03_SEC_91_the_plans_files_lie_in_a_directory_of_the_users_alone_until_the_runs_job_has_ended(sandbox):
    """USR-03, SEC-91 (ARCHITECTURE.md, A run's plan: until part 4.3): `open_run` takes the plan's `files` and `paths`, writes the files under `sessions/runs/<run>/plan`, each directory
    0700 and each file 0600, and answers that directory as `plan`; the run's job gets each variable of `paths` with the path there, in place of what the run's
    environment held for it; the files are there while the job runs, its exit hooks among it, and gone once it has ended. What is in them the service says nothing of."""
    home, secret = sandbox.home, f"secret-{os.urandom(12).hex()}"
    files = {"settings/auth.json": json.dumps({"k": secret}), "settings/auth-files/k/key": secret, "host/DIR/a/b": "deep", "host/FILE": bytes(range(256)).decode("latin-1")}
    plan = {"files": [{"path": path, "data": base64.b64encode(text.encode("latin-1")).decode()} for path, text in files.items()],
            "paths": {"SANDBOX_SETTINGS_DIR": "settings", "KEY_FILE": "settings/auth-files/k/key", "DIR": "host/DIR"}}
    said = open_run(home, RUN, {**ENV, "HOME": str(home), "RUN_ID": RUN[:6], "RUN_DATE": "20261225", "AGENT": "claude", "ENABLED_PLUGINS": "",
                                "SANDBOX_SETTINGS_DIR": "/the/users/own"}, SANDBOX[1], agent="claude", plugins=[], executor=IDLE, plan=plan)
    assert "ok" in said, said
    folder = home / STATE / "sessions/runs" / RUN / "plan"
    assert said["ok"].get("plan") == str(folder), f"USR-03: open_run answers {said['ok']}"

    def found() -> dict:
        return {str(p.relative_to(folder)): p for p in folder.rglob("*")} if folder.exists() else {}
    assert {n: p.read_bytes().decode("latin-1") for n, p in found().items() if p.is_file()} == files
    modes = {n: oct(stat.S_IMODE(p.stat().st_mode)) for n, p in {".": folder, **found()}.items()}
    assert modes == {n: "0o600" if n in files else "0o700" for n in modes}, f"SEC-91: {modes}"
    with Executor(home, SANDBOX[1], f"executor@{RUN}") as executor:
        job = executor.job()
        assert job["kind"] == "stage" and {n: job["env"].get(n) for n in plan["paths"]} == {n: str(folder / path) for n, path in plan["paths"].items()}, \
            f"USR-03: the job's variables: { {n: job['env'].get(n) for n in plan['paths']} }"
        assert not [n for n, v in job["env"].items() if secret in v] and secret not in json.dumps([job["args"], job["tokens"]]), "SEC-91"
        closing = closing_run(home)
        time.sleep(1)
        assert closing.said is None and set(files) <= set(found()), "USR-03: the plan's files went before the run's job had ended"
        executor.tell(job, exit=0, last=True)
        assert "ok" in closing.answer(), closing.said
    assert until(lambda: not folder.exists(), 10, 0.05), f"SEC-91: the run over, its plan is still there: {sorted(found())}"
    assert not holds(sandbox.said(), secret), "SEC-91: what the plan's files hold is in the service's log"


def test_USR_03_SEC_91_a_plan_a_crash_left_goes_as_the_service_starts(sandbox):
    """SEC-91: the service was killed once a run was over and before its plan's directory was gone: started again, it removes it."""
    left = sandbox.home / STATE / "sessions/runs" / OTHER / "plan"
    sandbox.kill()
    (left / "settings").mkdir(parents=True)
    (left / "settings/auth.json").write_text("{}")
    sandbox.start()
    assert until(lambda: not left.exists(), 15, 0.1), "SEC-91: a plan that a crash left stays"


def back_with(home, *jobs) -> Executor:
    """The run's executor connected again, its earlier connection just ended, with `jobs` still running: until the service has
    heard of that end it may be told `conflict` (JOB-10), and nothing else."""
    def taken():
        e = Executor(home, SANDBOX[1], f"executor@{RUN}", running=[j["id"] for j in jobs])
        if e.first.get("error", {}).get("kind") == "conflict":
            return e.close()
        return e
    found = until(taken, 9, 0.2)  # within the 10 s after which its job would be taken as ended (JOB-12)
    assert found, "JOB-10: the executor's connection that ended still counts"
    return found.ok()


@pytest.mark.parametrize("restarted", [False, True], ids=["", "the-daemon-restarted"])
def test_SVC_31_SBX_04_a_closed_runs_executor_and_job_are_answered_until_the_job_has_ended_and_nothing_else_is(sandbox, restarted):
    """SVC-31, SBX-04: the run closed while its job still runs its on_exit hooks: the executor's `jobs` (connecting again) and
    `job`, and the job's `exit_wait` and `runtime`, are not refused as those of a run that is not open; `register_container`
    (SBX-16) and every other op (`pass_env`) are; the driver finds no run to hold (`not_found`); close_run is answered once
    the job has ended; from then on `jobs` and `exit_wait` are refused too. The same where the daemon is killed and
    started again during the hooks."""
    home = sandbox.home
    with sandbox.wire() as w:
        ops = w.call("hello")["ok"]["ops"]

    def agents(name, /, **args):
        given = {n: SAMPLE[a["type"]] for n, a in ops[name]["args"].items() if a["required"]}
        return ask(home, name, {**given, **args}, AGENT_OF_RUN, SANDBOX[1])
    executor, job = with_its_job(home)
    assert "ok" in agents("pass_env"), "SBX-08: refused while the run is open"
    closing = closing_run(home)
    assert until(lambda: agents("pass_env").get("error", {}).get("kind") == "refused", 20), "SVC-31: pass_env taken of a closed run"
    executor.close()
    if restarted:
        sandbox.kill()
        sandbox.start()
    executor = back_with(home, job)
    try:
        assert "ok" in executor.tell(job, out=base64.b64encode(b"tidying\n").decode()), "SVC-31: `job` refused while the job runs"
        said = agents("exit_wait")
        assert "ok" in said, f"SVC-31, SBX-04: exit_wait of a run whose job runs its on_exit hooks: {said}"
        said = agents("runtime", op="workload.list", args={})
        assert said.get("error", {}).get("kind") != "refused", f"SVC-31, MIR-04: runtime: {said}"
        failed(agents("pass_env"), "refused", AGENT_OF_RUN, "pass_env")
        failed(agents("register_container", spec={"name": "sandbox-demo-late", "image": "img"}), "refused")
        failed(ask(home, "hold_run", {"run": RUN}, name=SANDBOX[1]), "not_found", RUN)
        assert restarted or closing.said is None, f"SBX-04: close_run answered while the job runs: {closing.said}"
        assert "ok" in executor.tell(job, exit=0, last=True)
        assert restarted or "ok" in closing.answer(), closing.said
    finally:
        executor.close()

    def over():
        e = Executor(home, SANDBOX[1], f"executor@{RUN}")
        e.close()
        return e.first.get("error", {}).get("kind") == "refused"
    assert until(over, 20, 0.2), "SVC-31: the executor of a run whose job has ended is still taken"
    failed(agents("exit_wait"), "refused", AGENT_OF_RUN, "exit_wait")


@pytest.mark.parametrize("connected", [True, False], ids=["its-new-executor-connected", "not-yet"])
def test_JOB_14_an_executor_with_a_job_the_service_does_not_keep_is_refused_and_the_new_one_undisturbed(sandbox, connected):
    """JOB-14: the run is over and opened anew (a resume); the executor of before comes back with the run's job of before
    (`running`): `refused`, not `conflict`, naming the run and saying that its job has been taken as ended, whether or not
    the new executor is connected; the new one is sent the new job, once, and goes on to its end."""
    home = sandbox.home
    executor, old = with_its_job(home)
    closing = closing_run(home)
    executor.tell(old, exit=0, last=True)
    assert "ok" in closing.answer(), closing.said
    executor.close()
    let_go(home, RUN, SANDBOX[1])
    said = open_run(home, RUN, {**ENV, "HOME": str(home), "RUN_ID": RUN[:6], "RUN_DATE": "20261224", "AGENT": "claude", "ENABLED_PLUGINS": ""},
                    SANDBOX[1], agent="claude", plugins=[], executor=IDLE)
    assert "ok" in said, said
    new = Executor(home, SANDBOX[1], f"executor@{RUN}").ok() if connected else None
    job = new.job() if connected else None
    late = Executor(home, SANDBOX[1], f"executor@{RUN}", running=[old["id"]])
    late.close()
    message = failed(late.first, "refused", RUN)
    assert "ended" in message, f"JOB-14: not said that its job has been taken as ended: {message}"
    if not connected:
        new = Executor(home, SANDBOX[1], f"executor@{RUN}").ok()
        job = new.job()
    try:
        assert job["kind"] == "stage" and job["id"] != old["id"], f"JOB-14: the job of before again: {job}"
        assert new.said(1) is None and not new.ended.is_set(), "JOB-14: the new executor was disturbed"
        closing = closing_run(home)
        assert "ok" in new.tell(job, exit=0, last=True), "JOB-14: the new executor's job is not taken"
        assert "ok" in closing.answer(), closing.said
    finally:
        new.close()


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


# --- POLL-46, POLL-47: before the polling service knows its directories ----------------------------------------------

NO_CATALOG = {"agent": "claude", "repo": "", "checkout": "/m/*-{run_id}", "sources": [], "files": {}, "notes": [], "providers": [], "plugins": []}


class Unasked:
    """The polling service, not started yet, no executor connected; `.paths` what the job `paths` is to answer: a settings
    directory (`.settings`) and its projects, `proj` among them. `.get(args)` a `get` of it under way."""

    def __init__(self, home, tmp_path):
        self.home, self.settings, self.other = home, tmp_path / "settings", tmp_path / "other-settings"
        for folder in (self.settings / "projects", self.other):
            folder.mkdir(parents=True)
        (self.settings / f"projects/{PROJECT}.json").write_text("{}")
        self.paths = {"ok": {"projects_dir": str(self.settings / "projects"), "settings_dir": str(self.settings)}}
        self.daemon = Daemon(home, name=POLL[1], folder=POLL[0])

    def get(self) -> Asked:
        return Asked(self.home, "get", {"project": PROJECT}, None, POLL[1])

    def executor(self) -> Executor:
        return Executor(self.home, POLL[1]).ok()

    def answered(self, executor, asked, within: float = 30):
        """What `asked` is answered, the executor giving each catalog it is sent meanwhile."""
        end = time.monotonic() + within
        while asked.is_alive() and time.monotonic() < end:
            said = executor.said(0.1)
            if isinstance(said, dict) and "start" in said:
                assert said["start"]["kind"] == "catalog", f"POLL-46: another job than the catalog's: {said}"
                executor.answer(said["start"], {"ok": NO_CATALOG})
        return asked.answer(1)

    def serves(self) -> None:
        """POLL-46: `hello` and `ping` are answered."""
        with self.daemon.wire() as w:
            assert "ok" in w.call("hello") and w.call("ping") == {"ok": "pong"}, "POLL-46"


def paths_job(executor) -> dict:
    job = executor.job()
    assert (job["kind"], job["args"], job["tokens"]) == ("paths", [], {}), f"POLL-46: not the job `paths`: {job}"
    return job


@pytest.fixture
def unasked(home, tmp_path):
    u = Unasked(home, tmp_path.resolve())
    yield u
    u.daemon.stop()


def test_POLL_46_a_get_that_comes_before_the_executor_is_held_and_answered_once_the_paths_are_known(unasked):
    """POLL-46: started with no executor connected, the polling service answers hello and ping and holds a `get`; the user's
    executor connects, is sent `paths` (as nobody: no token) and answers it: the `get` is answered with the project's view."""
    unasked.daemon.start()
    asking = unasked.get()
    unasked.serves()
    asking.join(1)
    assert asking.said is None, f"POLL-46: answered before the service knows its projects: {asking.said}"
    with unasked.executor() as executor:
        executor.answer(paths_job(executor), unasked.paths)
        said = unasked.answered(executor, asking)
    assert isinstance(said.get("ok"), dict), f"POLL-46: {said}"


def test_POLL_47_with_no_executor_a_get_fails_after_10_s_and_one_that_connects_later_is_asked_at_once(unasked):
    """POLL-47, JOB-06: no executor for 10 s: the `get` held is answered `failed`, naming the executor's unit, and the
    service goes on; the executor connected then is sent `paths` though nothing is asked meanwhile, and the next `get` is
    answered with the view."""
    began = time.monotonic()  # before the service can have asked for its paths
    unasked.daemon.start()
    failed(unasked.get().answer(60), "failed", EXECUTOR_UNIT)
    assert time.monotonic() - began >= 9.9, f"JOB-06: no executor waited for: failed after {time.monotonic() - began:.1f} s"
    unasked.serves()
    with unasked.executor() as executor:
        executor.answer(paths_job(executor), unasked.paths)
        said = unasked.answered(executor, unasked.get())
    assert isinstance(said.get("ok"), dict), f"POLL-47: {said}"


def test_POLL_47_a_paths_job_that_fails_fails_what_was_held_and_is_run_again_with_the_next_request(unasked):
    """POLL-47: the executor connected, `paths` fails: the `get` held is answered `failed` with why, the service goes on and asks
    for nothing by itself; the next `get` has `paths` run again, and is answered with the view."""
    unasked.daemon.start()
    asking = unasked.get()
    with unasked.executor() as executor:
        while asking.is_alive():  # once, or again where the `get` came only after the first had failed
            said = executor.said(0.2)
            if isinstance(said, dict) and "start" in said:
                assert said["start"]["kind"] == "paths", said
                executor.answer(said["start"], "", exit=1, err="the settings directory is torn\n")
            assert time.monotonic() - asking.began < 40, "POLL-47: the get held is not answered though `paths` failed"
        failed(asking.said, "failed", "the settings directory is torn")
        unasked.serves()
        assert executor.said(1) is None, "POLL-47: `paths` run again with nobody asking"
        asking = unasked.get()
        executor.answer(paths_job(executor), unasked.paths)
        said = unasked.answered(executor, asking)
    assert isinstance(said.get("ok"), dict), f"POLL-47: {said}"


def test_POLL_46_POLL_22_a_client_of_another_settings_directory_is_refused_once_the_service_knows_its_own(unasked):
    """POLL-46, POLL-22: two clients say hello before the service knows its settings directory, one naming that directory and one
    another: both hellos are answered; once it knows, the `get` of the first is answered and that of the other refused,
    naming both directories, and its connection ended."""
    unasked.daemon.start()
    with unasked.daemon.wire() as mine, unasked.daemon.wire() as theirs:
        for w, settings in ((mine, unasked.settings), (theirs, unasked.other)):
            said = w.call("hello", {"settings_dir": str(settings), "projects_dir": str(settings / "projects")})
            assert "ok" in said, f"POLL-46: hello, before the service knows its directories: {said}"
            w.send(w.request("get", {"project": PROJECT}))
        with unasked.executor() as executor:
            executor.answer(paths_job(executor), unasked.paths)
            failed(theirs.recv(), "refused", str(unasked.settings), str(unasked.other))
            try:
                assert theirs.recv_raw() == b"", "POLL-22: the connection goes on"
            except ConnectionResetError:
                pass
            said = mine.recv()
    assert isinstance(said.get("ok"), dict), f"POLL-22: a client of the service's own settings directory: {said}"
