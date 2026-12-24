"""src/interfaces/driver/host/jobs.py: the job commands, `views.py job KIND ARG…`: which there are, and how each answers
(SVC-46): one JSON value on its standard output and status 0, or its complaint on its standard error. What each does is
its module's (test_run_jobs.py, test_view_jobs.py, test_agent_jobs.py, test_stages.py)."""
import json
import os
import subprocess

import pytest

from common.host import Die
from interfaces.driver.host import executor, jobs, views
from interfaces.service.host.client import Error


def noisy():
    print("chatter")
    os.system("echo from what it starts")
    return {"token": "t", "name": "é"}


def test_a_jobs_answer_is_one_json_value_and_what_its_code_prints_its_complaint(capfd):
    """SVC-46: what the plugin's code prints, or a process it starts, goes to standard error; the answer alone to standard
    output, which the job has again once it is done."""
    assert jobs.answer_job(noisy) == 0
    out, err = capfd.readouterr()
    assert out == '{"token":"t","name":"é"}\n' and err.split() == ["chatter", "from", "what", "it", "starts"]
    os.write(1, b"again\n")
    assert capfd.readouterr().out == "again\n"
    assert jobs.answer_job(lambda: "a lone \udcff") == 0
    assert json.loads(capfd.readouterr().out) == "a lone \udcff"


@pytest.mark.parametrize("fails, why", [
    (Die("no key\nset one"), "no key\nset one"), (Error("refused", "no such run"), "no such run"), (ValueError(), "ValueError"),
    (SystemExit("the plugin gave up"), "the plugin gave up"), (KeyboardInterrupt(), "KeyboardInterrupt")])
def test_a_job_whose_code_raises_says_why_on_standard_error_with_status_1(capfd, fails, why):
    def failing():
        raise fails
    assert jobs.answer_job(failing) == 1
    assert capfd.readouterr() == ("", why + "\n")


def test_a_value_that_is_no_json_fails_the_job(capfd):
    assert jobs.answer_job(lambda: {1, 2}) == 1
    out, err = capfd.readouterr()
    assert out == "" and "answered what is not JSON" in err


def test_a_verdict_says_in_its_answer_how_the_job_failed(capfd):
    """paths, catalog and action: {"ok": value} or {"error": why}, status 0 either way, one line."""
    def said(fn):
        assert jobs.verdict_job(fn) == 0
        [line] = capfd.readouterr().out.splitlines()
        return json.loads(line)
    assert said(noisy) == {"ok": {"token": "t", "name": "é"}}
    assert said(lambda: 1 / 0) == {"error": "division by zero"}

    def ended():
        raise SystemExit
    assert said(ended) == {"error": "SystemExit"}
    assert "returned what is not JSON" in said(lambda: {1, 2})["error"]


def test_the_kinds_the_executor_takes_are_the_job_commands_there_are():
    """JOB-09: each kind the executor starts is one of the driver interface's; the one it does not is the container
    program's own question, which is no service's job."""
    assert set(jobs.JOBS) - set(executor.KINDS) == {"still-there"} and set(executor.KINDS) <= set(jobs.JOBS)


@pytest.mark.parametrize("argv", [[], ["job"], ["job", "no-such-kind"], ["catalog", "p"]])
def test_a_command_line_that_names_no_job_is_said_and_runs_nothing(argv):
    done = subprocess.run([*views.JOB[:-1], *argv], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout) == (2, "") and done.stderr.startswith("usage: views.py job KIND ARG…")


def test_a_job_that_has_its_streams_to_itself_says_why_it_failed(monkeypatch, capfd):
    """Its own status, 0 where it returns none; a refusal its complaint, status 1. It runs in the sandbox's checkout."""
    where = os.getcwd()

    def failing(*args):
        raise Die(f"no {args}")
    monkeypatch.setattr(jobs, "as_job", lambda: None)
    monkeypatch.setitem(jobs.JOBS, "worker", (None, failing, False))
    monkeypatch.setitem(jobs.JOBS, "stage", (None, lambda run: 7, False))
    monkeypatch.setitem(jobs.JOBS, "status", (None, lambda *_: None, False))
    try:
        assert jobs.main(["job", "worker", "p", "q", "s"]) == 1
        assert capfd.readouterr() == ("", "no ('p', 'q', 's')\n")
        assert jobs.main(["job", "stage", "r"]) == 7 and jobs.main(["job", "status", "p", "q"]) == 0
        assert os.getcwd() == str(jobs.SANDBOX)
    finally:
        os.chdir(where)


def test_the_jobs_of_a_view_have_no_setting_of_the_sandboxs_in_their_environment(monkeypatch):
    """POLL-21: a plugin's code reads os.environ too; what is no setting stays."""
    monkeypatch.setenv("TARGET_BRANCH", "elsewhere")
    monkeypatch.setenv("SOMETHING_OF_YOURS", "kept")
    before = dict(os.environ)
    try:
        jobs.bare()
        assert "TARGET_BRANCH" not in os.environ and os.environ["SOMETHING_OF_YOURS"] == "kept"
    finally:
        os.environ.clear()
        os.environ.update(before)
    assert {kind for kind, (_, _, is_bare) in jobs.JOBS.items() if is_bare} == {"catalog", "action", "worker", "status", "view-provide"}
