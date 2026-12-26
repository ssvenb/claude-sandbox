"""Acceptance tests of what the driver asks of the agents through the agent service (REQUIREMENTS.md › Services › The agent
service, AGS-11, AGS-12; WEB-72, AGT-19, AGT-78, AGT-79, AGT-81): its daemon and the user's job executor in HOME, of a checkout
of the test's own with an agent `mine`, whose commands are a program on the environment file's PATH.

    signed_in {"agent"}            true or false
    sign_in {"agent"}              the link it prints, a text
    sign_in_code {"agent", "code"}    once signed in: what failed of the after-sign-in hooks, a text ("": nothing)
    suggest {"agent"}              the JSON object it prints
    models {"agent", "group"}      {"agent", "models": [{"id", "name"}]}, or {"agent", "error"}
    forget_run {"run"}             [] or what failed, a text `<agent>: why` each"""
import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance.services import (ADDRESSES, AGENT, ENVIRONMENT, EXECUTOR, EXECUTOR_UNIT, STATE, Daemon, UsersExecutor,
                                 alive, ask, close_run, has_executor, open_run, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
RUN = f"{RUN_ID}-1a2b3c4d"
LINK = "https://sign.in.example/oauth?state=x1"
MANIFEST = {"name": "mine", "title": "Mine", "takes": ["model"], "signedIn": ["mine-cli", "status"], "signIn": ["mine-cli", "login"],
            "suggest": ["mine-cli", "suggest"], "models": ["mine-cli", "models"], "settings": [],
            "authTypes": {"mine-token": {"required": ["token"], "optional": [], "secrets": ["token"]}}}
CLI = '''#!%(python)s
import json, os, sys, time

def chain():
    found, pid = [], os.getpid()
    while pid > 1:
        found.append(pid)
        pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    return found

def log(**more):
    with open(%(log)r, "a") as f:
        f.write(json.dumps({"what": sys.argv[1], "pid": os.getpid(), "chain": chain(), "who": os.environ.get("SANDBOX_SERVICE_TOKEN"),
                            "driver": os.environ.get("OF_THE_DRIVER"), **more}) + "\\n")

signed = %(log)r + ".signed"
what = sys.argv[1]
if what == "login":
    log()
    print("Open \\x1b]8;;%(link)s\\x07%(link)s\\x1b]8;;\\x07 and paste the code it shows", flush=True)
    code = sys.stdin.readline().strip()
    log(code=code)
    if code != "the-code":
        print("> That code is not valid", flush=True)
        sys.exit(1)
    open(signed, "w").close()
elif what == "status":
    log()
    sys.exit(0 if os.path.exists(signed) else 1)
elif what == "suggest":
    log()
    print(json.dumps({"connectors": ["Notion"], "servers": "none are configured"}))
elif what == "models":
    log()
    print(json.dumps({"models": [{"id": "mine-1", "name": "Mine One", "cost": 3}, {"id": "mine-2"}]}))
'''
AGENT_PY = '''
import json, os

def log(what, **more):
    with open(%(log)r, "a") as f:
        f.write(json.dumps({"what": what, "pid": os.getpid(), "who": os.environ.get("SANDBOX_SERVICE_TOKEN"), **more}) + "\\n")

def signed_in():
    log("after-sign-in")
    if os.path.exists(%(log)r + ".broken"):
        raise RuntimeError("the login did not reach the runs")

def forget(run_id):
    log("forget", run_id=run_id)
    if os.path.exists(%(log)r + ".broken"):
        raise RuntimeError("its shelf is locked")

def register(api):
    api.after_sign_in(signed_in)
    api.forget_run(forget)
'''


class Agents:
    def __init__(self, home: Path, tmp: Path):
        self.home, self.log_file = home, tmp / "agents.log"
        self.copy = checkout(tmp / "checkout")
        assert has_executor(self.copy.root), f"JOB-01: no job executor ({EXECUTOR})"
        self.copy.agent("mine", MANIFEST, AGENT_PY % {"log": str(self.log_file)})
        (bin_ := home / "bin").mkdir()
        (bin_ / "mine-cli").write_text(CLI % {"python": sys.executable, "log": str(self.log_file), "link": LINK})
        (bin_ / "mine-cli").chmod(0o755)
        (home / ENVIRONMENT).write_text(f"PATH={bin_}:{os.environ['PATH']}\n{ADDRESSES}={os.environ[ADDRESSES]}\n")
        settings = home / ".config/claude-sandbox"
        (settings / "groups").mkdir()
        (settings / "settings.json").write_text(json.dumps({"groups": ["work"], "agents": {"mine": {"profiles": [{"name": "p"}]}}}))
        (settings / "groups/work.json").write_text(json.dumps({"agent": "mine", "agentProfile": "p"}))
        (settings / "auth.json").write_text("{}")
        (settings / "auth.json").chmod(0o600)
        env = {"PATH": os.environ["PATH"], "HOME": str(home)}
        self.daemon = Daemon(home, env, name=AGENT[1], folder=AGENT[0], root=self.copy.root).start()
        self.executor = UsersExecutor(home, env, root=self.copy.root).start()

    def ask(self, op, **args):
        return ask(self.home, op, args, None, AGENT[1])

    def ok(self, op, **args):
        said = self.ask(op, **args)
        assert isinstance(said, dict) and set(said) == {"ok"}, f"AGS-11: {op} {args} answered {said}\n{self.daemon.said()[-2000:]}"
        return said["ok"]

    def error(self, op, **args) -> str:
        said = self.ask(op, **args)
        assert said.get("error", {}).get("kind") not in (None, "unknown_op", "bad_request"), f"{op} {args} answered {said}"
        return said["error"]["message"]

    def log(self, what=None) -> list[dict]:
        found = [json.loads(line) for line in self.log_file.read_text().splitlines()] if self.log_file.exists() else []
        return [e for e in found if what in (None, e["what"])]

    def of_the_executor(self, entries) -> None:
        """AGS-11, JOB-01, SEC-81: each ran under the user's executor, as agent:mine, never under the service."""
        assert entries
        for e in entries:
            assert e["who"] == token(self.home, "agent:mine"), f"AGS-11: run as {(e['who'] or 'nobody').rpartition('.')[0]}"
            if "chain" in e:
                assert self.executor.proc.pid in e["chain"] and self.daemon.proc.pid not in e["chain"], f"SEC-81, JOB-01: {e['chain']}"

    def close(self) -> None:
        self.executor.stop()
        self.daemon.stop()
        for e in self.log():
            try:
                if b"mine-cli" in Path(f"/proc/{e['pid']}/cmdline").read_bytes():
                    os.kill(e["pid"], signal.SIGKILL)
            except OSError:
                pass


@pytest.fixture
def agents(home, tmp_path):
    a = Agents(home, tmp_path)
    yield a
    a.close()


# --- AGS-11 ---------------------------------------------------------------------------------------------------------

def test_AGS_11_WEB_72_AGT_78_a_sign_in_gives_its_link_takes_its_code_and_runs_the_hooks(agents):
    """AGS-11, WEB-72: not signed in; the sign-in's command prints a link, which is the answer; handed the code its page
    ended on, it signs in, and the agent's after-sign-in hooks run (AGT-78), as agent:mine under the user's executor;
    signed in then."""
    assert agents.ok("signed_in", agent="mine") is False
    assert agents.ok("sign_in", agent="mine") == LINK
    assert agents.ok("sign_in_code", agent="mine", code="  the-code \n") == ""
    assert [e.get("code") for e in agents.log("login")] == [None, "the-code"], agents.log("login")
    assert len(agents.log("after-sign-in")) == 1
    assert agents.ok("signed_in", agent="mine") is True
    agents.of_the_executor(agents.log())


def test_AGS_11_a_wrong_code_says_what_the_agent_said_and_a_code_for_no_sign_in_says_so(agents):
    """AGS-11: the code refused: an error with what the command said, no hook run, and the sign-in over; a code then, with
    none under way: another error."""
    agents.ok("sign_in", agent="mine")
    assert "That code is not valid" in agents.error("sign_in_code", agent="mine", code="wrong")
    assert agents.log("after-sign-in") == [] and agents.ok("signed_in", agent="mine") is False
    assert "no sign-in" in agents.error("sign_in_code", agent="mine", code="the-code")


def test_AGS_11_a_second_sign_in_ends_the_one_under_way(agents):
    """AGS-11: signed in from two browsers, say: the first command is ended, and the code goes to the second."""
    agents.ok("sign_in", agent="mine")
    [first] = agents.log("login")
    assert agents.ok("sign_in", agent="mine") == LINK
    assert until(lambda: not alive(first["pid"]), 15), "AGS-11: the first sign-in still waits for its code"
    assert agents.ok("sign_in_code", agent="mine", code="the-code") == ""


def test_AGS_11_AGT_81_a_hook_that_fails_leaves_the_sign_in_and_is_named(agents):
    """AGS-11, AGT-81, WEB-277: the after-sign-in hook raises: signed in all the same, and the answer says why, naming the
    agent."""
    Path(f"{agents.log_file}.broken").touch()
    agents.ok("sign_in", agent="mine")
    said = agents.ok("sign_in_code", agent="mine", code="the-code")
    assert "mine" in said and "the login did not reach the runs" in said, f"AGT-81: {said!r}"
    assert agents.ok("signed_in", agent="mine") is True


def test_AGS_11_AGT_19_WEB_187_suggestions_and_a_groups_models_are_what_the_agents_commands_print(agents):
    """AGS-11: `suggest` answers the JSON its command prints, `models` the ids and names of the project group's agent's; each
    run as agent:mine under the user's executor."""
    assert agents.ok("suggest", agent="mine") == {"connectors": ["Notion"], "servers": "none are configured"}
    assert agents.ok("models", agent="mine", group="work") == {
        "agent": "mine", "models": [{"id": "mine-1", "name": "Mine One"}, {"id": "mine-2", "name": "mine-2"}]}
    agents.of_the_executor(agents.log())


def test_AGS_11_what_cannot_be_asked_says_why(agents):
    """AGS-11: a command whose program is not on this machine, and an agent there is not: errors that name them."""
    (agents.home / "bin/mine-cli").unlink()
    assert "mine-cli" in agents.error("signed_in", agent="mine")
    assert "mine-cli" in agents.error("sign_in", agent="mine")
    assert "no-such" in agents.error("suggest", agent="no-such")


def test_AGS_11_JOB_06_without_the_users_executor_the_answer_names_its_unit(agents):
    """JOB-06: no user's executor connected: `failed` after 10 s, naming claude-sandbox-jobs.service."""
    agents.executor.stop()

    def asked():
        """(the message, how long it took), or None where the service had not noticed yet that the executor is gone and handed it the job (JOB-07)."""
        began = time.monotonic()
        message = agents.error("signed_in", agent="mine")
        return None if "may have been carried out" in message else (message, time.monotonic() - began)
    message, took = until(asked, 10)
    assert EXECUTOR_UNIT in message, message
    assert took >= 9, f"JOB-06: failed after {took:.1f} s"


# --- AGS-12 ---------------------------------------------------------------------------------------------------------

def test_AGS_12_AGT_79_a_run_deleted_for_good_has_every_agents_forget_run_hooks_run(agents):
    """AGS-12, AGT-79, AGS-05: forget_run: the hooks of every agent that registers any run with the run's RUN_ID, as
    agent:<name>; the run's home copy is gone; nothing failed, nothing answered. AGT-81: a hook that raises is answered,
    naming the agent and why, and the copy is gone all the same."""
    for broken in (False, True):
        if broken:
            Path(f"{agents.log_file}.broken").touch()
        assert "ok" in open_run(agents.home, RUN, {"HOME": str(agents.home), "RUN_ID": RUN_ID, "AGENT": "mine"}, AGENT[1])
        assert ask(agents.home, "agent_home", {}, f"agent:mine@{RUN}", AGENT[1]) == {"ok": f"home/mine/{RUN_ID}"}, "AGS-02"
        copy = agents.home / STATE / "agent/homes/mine" / RUN_ID  # RTM-13
        assert copy.is_dir()
        assert "ok" in close_run(agents.home, RUN, AGENT[1])
        failed = agents.ok("forget_run", run=RUN)
        assert not copy.exists(), "AGS-05: the run's home copy is still there"
        if broken:
            assert len(failed) == 1 and failed[0].startswith("mine: ") and "its shelf is locked" in failed[0], f"AGT-81: {failed}"
        else:
            assert failed == [], f"AGS-12: {failed}"
    ran = agents.log("forget")
    assert [e["run_id"] for e in ran] == [RUN_ID] * 2, ran
    agents.of_the_executor(ran)
