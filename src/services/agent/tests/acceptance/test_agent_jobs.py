"""Acceptance tests of what the driver asks of the agents through the agent service (REQUIREMENTS.md › Services › The agent
service, AGS-11, AGS-12, AGS-16, AGS-17; › The user's own files: USR-23; WEB-72, WEB-339, AGT-19, AGT-78, AGT-79, AGT-81): its daemon and the user's job executor in HOME, of a checkout
of the test's own with an agent `mine`. Its `suggest` and `models` are a program on the executor's PATH; its `signIn` and `signedIn` run nowhere there: the job asks the sandbox service for a container, whose place
is taken by one that is played (acceptance/sign_ins.py). The container itself, on a real Docker: tests/acceptance/test_stack_sign_in.py; what the sandbox service does before there is one: test_agent_command.py.

    signed_in {"agent"}            true or false
    sign_in {"agent"}              a stream: {"building": <text>} while its image is built, last {"link": <text>}
    sign_in_code {"agent", "code"}    once signed in: what failed of the after-sign-in hooks, a text ("": nothing)
    suggest {"agent"}              the JSON object it prints
    models {"agent", "group"}      {"agent", "models": [{"id", "name"}]}, or {"agent", "error"}
    forget_run {"run"}             [] or what failed, a text `<agent>: why` each"""
import base64
import fcntl
import json
import os
import signal
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance.services import (ADDRESSES, AGENT, ENVIRONMENT, EXECUTOR, EXECUTORS_LINES, STATE, Daemon, UsersExecutor,
                                 address_of, ask, close_run, greeted, has_executor, open_run, token, until)
from acceptance.sign_ins import CODE, LOGIN, Alone, Container

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
RUN = f"{RUN_ID}-1a2b3c4d"
LINK = "https://sign.in.example/oauth?state=x1"
MANIFEST = {"name": "mine", "title": "Mine", "takes": ["model"], "signedIn": ["mine-cli", "status"], "signIn": ["mine-cli", "login"],
            "suggest": ["mine-cli", "suggest"], "models": ["mine-cli", "models"],
            "settings": [{"key": "homeDir", "env": "MINE_HOME_DIR", "type": "path", "scope": "system", "label": "Config directory", "description": "where the CLI keeps its files"}],
            "userFiles": [{"env": "MINE_HOME_DIR", "default": "~/.mine", "kind": "directory", "writes": ["login.json"]}, {"default": "~/.mine.json", "kind": "file"}],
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

what = sys.argv[1]
if what in ("login", "status"):  # nowhere but in a container of the agent's image (AGS-16)
    log()
    sys.exit(0)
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
    """`.container`, the sign-in's, played, in the sandbox service's place; `.login` the user's login file, below `.folder`."""

    def __init__(self, home: Path, tmp: Path, **environment):
        self.home, self.log_file = home, tmp / "agents.log"
        self.copy = checkout(tmp / "checkout")
        assert has_executor(self.copy.root), f"JOB-01: no job executor ({EXECUTOR})"
        self.copy.agent("mine", MANIFEST, AGENT_PY % {"log": str(self.log_file)})
        (bin_ := home / "bin").mkdir()
        (bin_ / "mine-cli").write_text(CLI % {"python": sys.executable, "log": str(self.log_file)})
        (bin_ / "mine-cli").chmod(0o755)
        (home / ENVIRONMENT).write_text("".join(f"{k}={v}\n" for k, v in environment.items()) + f"{ADDRESSES}={os.environ[ADDRESSES]}\n")
        self.settings = home / ".config/claude-sandbox"
        (self.settings / "groups").mkdir()
        self.configured()
        (self.settings / "groups/work.json").write_text(json.dumps({"agent": "mine", "agentProfile": "p"}))
        (self.settings / "auth.json").write_text("{}")
        (self.settings / "auth.json").chmod(0o600)
        self.folder = home / ".mine"
        self.folder.mkdir(mode=0o700)
        (self.folder / "notes.md").write_text("the user's own")
        (home / ".mine.json").write_text('{"servers": "the user\'s own"}')
        self.container = Container(LINK)
        self.sandbox = Alone(home, self.container).__enter__()
        env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(home)}  # what its container's image has (INST-90)
        self.daemon = Daemon(home, env, name=AGENT[1], folder=AGENT[0], root=self.copy.root).start()
        self.executor = UsersExecutor(home, env, root=self.copy.root).start()

    def configured(self, **mine) -> None:
        """This machine's settings, `mine` the agent's."""
        (self.settings / "settings.json").write_text(json.dumps({"groups": ["work"], "agents": {"mine": {"profiles": [{"name": "p"}], **mine}}}))

    @property
    def login(self) -> Path:
        return self.folder / "login.json"

    def signed(self, text: str = '{"good": true}') -> None:
        self.login.write_text(text)
        self.login.chmod(0o600)

    def files(self) -> dict:
        """Every file of the user's in HOME but the login and what the services keep: its content and mode."""
        return {str(p): (p.read_bytes(), p.stat().st_mode) for p in self.home.rglob("*") if p.is_file() and p != self.login and not p.is_relative_to(self.home / ".local/state")}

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

    def sign_in(self, seen=lambda event: None) -> list[dict]:
        """Every event of the stream `sign_in`, or its error last ({"error": …}); `seen` is told of each as it comes."""
        found = []
        with greeted(address_of(self.home, AGENT[1]), token(self.home, "driver"), timeout=90) as w:
            said = w.call("sign_in", {"agent": "mine"})
            while said is not None and "end" not in said:
                assert "ok" not in said or not isinstance(said["ok"], str), f"ARCHITECTURE.md, The agent interface: `sign_in` answers {said}, no stream"
                if "event" in said or "error" in said:
                    found.append(said.get("event") or said)
                    seen(found[-1])
                if "error" in said:
                    break
                said = w.recv()
        return found

    def link(self) -> str:
        found = self.sign_in()
        assert found and set(found[-1]) == {"link"}, f"AGS-11: a sign-in gave {found}\n{self.daemon.said()[-1500:]}\n{self.executor.said()[-1500:]}"
        return found[-1]["link"]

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

    def nowhere_else(self) -> None:
        """AGS-16: the agent's program was started for no sign-in and no check where the executor runs."""
        assert self.log("login") == self.log("status") == [], f"AGS-16: run beside the user's own files: {self.log('login') + self.log('status')}"

    def close(self) -> None:
        self.executor.stop()
        self.daemon.stop()
        self.sandbox.__exit__()
        for e in self.log():
            try:
                if b"mine-cli" in Path(f"/proc/{e['pid']}/cmdline").read_bytes():
                    os.kill(e["pid"], signal.SIGKILL)
            except OSError:
                pass


PROXIES = {"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": "intern.example"}


@pytest.fixture
def agents(home, tmp_path):
    a = Agents(home, tmp_path, **PROXIES, OF_THE_USERS="a secret that --env names")
    yield a
    a.close()


# --- AGS-11 ---------------------------------------------------------------------------------------------------------

def test_AGS_11_AGS_16_WEB_72_AGT_78_a_sign_in_gives_its_link_takes_its_code_and_runs_the_hooks(agents):
    """AGS-11, AGS-16, AGS-17, WEB-72: not signed in; the sign-in's command, run in a container the job asks the sandbox service for, prints a link, which is the answer; handed the code its page
    ended on, it signs in, and the agent's after-sign-in hooks run (AGT-78), as agent:mine under the user's executor;
    signed in then. The agent's program runs nowhere else."""
    assert agents.ok("signed_in", agent="mine") is False
    assert agents.link() == LINK
    assert agents.log("after-sign-in") == [], "AGT-78: the hooks ran before the code"
    assert agents.ok("sign_in_code", agent="mine", code=f"  {CODE} \n") == ""
    [asked] = agents.container.of("login")
    assert asked["said"].strip() == CODE.encode(), f"AGS-11: the command was sent {asked['said']!r}"
    assert len(agents.log("after-sign-in")) == 1
    agents.of_the_executor(agents.log("after-sign-in"))
    assert agents.ok("signed_in", agent="mine") is True
    agents.nowhere_else()


def test_AGS_16_SBX_57_SEC_132_what_the_job_asks_the_sandbox_service_for(agents):
    """AGS-16, SBX-57, SBX-58, SBX-59: asked as agent:mine, the command the manifest declares; the login file's place below the container's home is the manifest's default; for the check with what the file holds, and no image is to be built for it;
    for the sign-in with nothing of the user's (SEC-132), and one may be. With the proxy variables of the environment file (INST-88) and no other variable of it."""
    agents.signed(was := '{"good": true, "whose": "the user\'s"}')
    assert agents.ok("signed_in", agent="mine") is True and agents.link() == LINK
    [check], [login] = agents.container.of("status"), agents.container.of("login")
    for one, command in ((check, MANIFEST["signedIn"]), (login, MANIFEST["signIn"])):
        assert one["who"] == "agent:mine" and one["args"]["command"] == command, f"AGS-16: {one}"
        assert one["args"]["login"]["path"].removeprefix("~/") == ".mine/login.json", f"AGS-16: {one['args']['login']}"
        env = one["args"].get("env") or {}
        assert {k: env.get(k) for k in PROXIES} == PROXIES, f"SBX-57: the proxies: {env}"
        others = {k for k in env if k.upper() not in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY")}
        assert not others, f"SBX-57, SEC-132: handed the variables {others}"
    assert base64.b64decode(check["args"]["login"]["data"]) == was.encode() and not check["args"].get("build"), f"AGS-16, SBX-59: {check['args']}"
    assert login["args"]["login"].get("data") is None and login["args"].get("build") is True, f"SEC-132, SBX-58: {login['args']}"
    assert "the user's" not in json.dumps(login["args"]) and "a secret" not in json.dumps([login["args"], check["args"]]), "SEC-132"


def test_AGS_17_without_a_login_file_no_container_is_asked_for(agents):
    """AGS-17: the agent's login file is not there: signed out, and the sandbox service is asked for nothing."""
    assert agents.ok("signed_in", agent="mine") is False
    assert agents.container.asked == [], f"AGS-17: {agents.container.asked}"
    agents.nowhere_else()


def test_AGS_16_a_login_the_agents_program_does_not_take_is_signed_out(agents):
    """AGS-16: the login file is there and the check ends with another exit status than 0: signed out; the file is as it was."""
    agents.signed('{"lapsed": true}')
    assert agents.ok("signed_in", agent="mine") is False
    assert len(agents.container.of("status")) == 1 and agents.login.read_text() == '{"lapsed": true}'


def test_SBX_59_WEB_250_without_an_image_the_check_cannot_tell(agents):
    """SBX-59, WEB-250: there is a login file and no image of the agent's: the check fails, saying why; it is not answered as signed out."""
    agents.signed()
    agents.container.build = ["Step 1"]
    assert "image" in agents.error("signed_in", agent="mine")
    assert not agents.container.of("status")[0]["args"].get("build")
    agents.nowhere_else()


def test_USR_23_AGS_08_the_login_the_container_left_is_in_the_users_file_and_no_other_file_is_another(agents):
    """USR-23, AGS-08: the login file has what the container left, its own other keys kept, for the user alone; no other file of the user's is another; a sign-in where there was no file makes it."""
    new = json.loads(LOGIN)
    for before in (None, {"claudeAiOauth": {"accessToken": "of-before"}, "mcpOAuth": {"of": "the user's"}}):
        agents.login.unlink(missing_ok=True)
        if before is not None:
            agents.signed(json.dumps(before))
        files = agents.files()
        agents.link()
        assert (json.loads(agents.login.read_text()) if agents.login.exists() else None) == before, "USR-23: written before the sign-in has succeeded"
        assert agents.ok("sign_in_code", agent="mine", code=CODE) == ""
        assert json.loads(agents.login.read_text()) == {**(before or {}), **new}, f"USR-23: {agents.login.read_text()}"
        assert stat.S_IMODE(agents.login.stat().st_mode) == 0o600, "USR-23: a login that others may read"
        assert agents.files() == files, f"USR-23: another file is another: {set(files) ^ set(agents.files())}"


def test_USR_23_AGS_08_the_login_is_written_under_the_lock_on_its_directory(agents):
    """USR-23, AGS-08, AGS-13: the user's own CLI has the lock on the directory (`flock`) as the sign-in succeeds: the file is as it was for as long as it is held, and the sign-in is not over; let go, the login is there."""
    agents.signed('{"mcpOAuth": 1}')
    agents.link()
    fd, answered = os.open(agents.folder, os.O_RDONLY), []
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        code = threading.Thread(target=lambda: answered.append(agents.ask("sign_in_code", agent="mine", code=CODE)))
        code.start()
        assert until(lambda: agents.container.of("login")[0]["over"] or answered, 60), "the check itself: the container is not told of the code"
        inode = f":{os.fstat(fd).st_ino} "
        until(lambda: answered or [ln for ln in Path("/proc/locks").read_text().splitlines() if "->" in ln and inode in ln], 10)  # waits for it by now
        assert not answered and agents.login.read_text() == '{"mcpOAuth": 1}', f"AGS-08: written beside whoever has the lock: {answered}, {agents.login.read_text()}"
    finally:
        os.close(fd)
    code.join(60)
    assert answered == [{"ok": ""}] and json.loads(agents.login.read_text()) == {"mcpOAuth": 1, **json.loads(LOGIN)}, f"USR-23: {answered}, {agents.login.read_text()}"


@pytest.mark.parametrize("how", ["it left no login", "it failed though it left one"])
def test_USR_23_a_sign_in_that_left_no_login_has_failed_and_the_file_is_as_it_was(agents, how):
    """USR-23, AGS-16: the command ended with exit status 0 and left no login file; or left one and ended with another status: the sign-in has failed, no hook runs, and the login file is as it was."""
    agents.signed('{"of": "before"}')
    agents.container.login, agents.container.status = (None, 0) if how == "it left no login" else (LOGIN, 3)
    agents.link()
    agents.error("sign_in_code", agent="mine", code=CODE)
    assert agents.login.read_text() == '{"of": "before"}' and agents.log("after-sign-in") == []


def test_AGS_16_USR_17_the_login_file_is_in_the_directory_this_machines_settings_give(agents):
    """AGS-16: this machine's settings name another config directory for the agent: the check takes the login file there, the sign-in writes it there, and neither one in the default's place; its place in the container stays the manifest's default."""
    default = agents.login
    other = agents.home / "elsewhere"
    other.mkdir(mode=0o700)
    agents.signed('{"of": "the default"}')
    agents.configured(homeDir=str(other))
    assert agents.ok("signed_in", agent="mine") is False and agents.container.asked == [], "AGS-17: the check goes by the default's file"
    agents.link()
    assert agents.ok("sign_in_code", agent="mine", code=CODE) == ""
    assert json.loads((other / "login.json").read_text()) == json.loads(LOGIN) and default.read_text() == '{"of": "the default"}'
    assert agents.container.of("login")[0]["args"]["login"]["path"].removeprefix("~/") == ".mine/login.json"
    assert agents.ok("signed_in", agent="mine") is True


def test_WEB_339_SBX_58_while_the_image_is_built_the_stream_has_what_the_build_prints(agents):
    """WEB-339, SBX-58: no image yet: `sign_in` hands on what the build prints while the build goes on, and the link last, once there is one; the code then signs in."""
    agents.container.build = ["Step 1/3 : FROM debian\n", "Step 2/3 : RUN install the agent\n"]
    agents.container.go.clear()
    text, early = [], []

    def seen(event):
        text.append(event.get("building", ""))
        if "install the agent" in "".join(text) and not agents.container.go.is_set():
            early.append(True)  # told of while the build waits for this
            agents.container.go.set()
    release = threading.Timer(60, agents.container.go.set)  # a stream that keeps it all to its end: the test fails, and does not hang
    release.start()
    try:
        found = agents.sign_in(seen)
    finally:
        release.cancel()
        agents.container.go.set()
    assert found[-1] == {"link": LINK} and all(set(e) == {"building"} for e in found[:-1]), f"ARCHITECTURE.md, An agent's sign-in: {found}"
    assert early and "".join(text).index("Step 1/3") < "".join(text).index("Step 2/3"), f"WEB-339: what the build prints came only once it was over: {found}"
    assert agents.ok("sign_in_code", agent="mine", code=CODE) == ""


def test_WEB_339_SBX_58_a_build_that_fails_ends_the_sign_in_with_its_last_lines(agents):
    """SBX-58, WEB-339: the image's build fails: the sign-in ends with an error, the build's last lines in what the stream had (a failed job's own message is one line, SVC-46), and no code is waited for."""
    last = "npm error network\nexit code: 1"
    agents.container.build, agents.container.fails = ["Step 1\n", last + "\n"], f"the image was not built:\n{last}"
    found = agents.sign_in()
    assert "error" in found[-1] and found[-1]["error"]["kind"] not in ("unknown_op", "bad_request"), f"SBX-58: {found}"
    said = "".join(e.get("building", "") for e in found) + found[-1]["error"]["message"]
    assert "npm error network" in said and "exit code: 1" in said and "gave no link" not in said, f"SBX-58: {said}"
    assert "no sign-in" in agents.error("sign_in_code", agent="mine", code=CODE)


def test_AGS_11_a_wrong_code_says_what_the_agent_said_and_a_code_for_no_sign_in_says_so(agents):
    """AGS-11: the code refused: an error with what the command said, no hook run, no login written, and the sign-in over; a code then, with
    none under way: another error."""
    agents.link()
    assert "That code is not valid" in agents.error("sign_in_code", agent="mine", code="wrong")
    assert agents.log("after-sign-in") == [] and not agents.login.exists() and agents.ok("signed_in", agent="mine") is False
    assert "no sign-in" in agents.error("sign_in_code", agent="mine", code=CODE)


def test_AGS_11_SBX_57_a_second_sign_in_ends_the_one_under_way(agents):
    """AGS-11, SBX-57: signed in from two browsers, say: the first one's connection to the sandbox service ends, by which that removes its container, and the code goes to the second."""
    agents.link()
    assert not agents.container.ended("login")
    assert agents.link() == LINK
    assert until(lambda: agents.container.ended("login"), 30), "AGS-11: the first sign-in still waits for its code"
    assert not agents.container.ended("login", 1)
    assert agents.ok("sign_in_code", agent="mine", code=CODE) == ""
    assert agents.container.of("login")[0]["said"] == b"" and agents.container.of("login")[1]["said"].strip() == CODE.encode()


def test_AGS_11_AGT_81_a_hook_that_fails_leaves_the_sign_in_and_is_named(agents):
    """AGS-11, AGT-81, WEB-277: the after-sign-in hook raises: signed in all the same, and the answer says why, naming the
    agent."""
    Path(f"{agents.log_file}.broken").touch()
    agents.link()
    said = agents.ok("sign_in_code", agent="mine", code=CODE)
    assert "mine" in said and "the login did not reach the runs" in said, f"AGT-81: {said!r}"
    assert json.loads(agents.login.read_text()) == json.loads(LOGIN) and agents.ok("signed_in", agent="mine") is True


def test_SEC_132_no_log_has_the_login(agents):
    """SEC-132, SEC-91: with debug lines on, neither the agent service nor the executor writes the login that is checked, or the one a sign-in left, to its diagnostics, and no file but the user's own login file has it."""
    for one in (agents.executor, agents.daemon):
        one.start(CLAUDE_SANDBOX_LOG="debug")
    agents.signed('{"good": "of-the-checked-login"}')
    assert until(lambda: "ok" in agents.ask("signed_in", agent="mine"), 30, 0.5)
    agents.link()
    assert agents.ok("sign_in_code", agent="mine", code=CODE) == ""
    secrets = (b"of-the-checked-login", b"of-the-new-login")
    said = (agents.daemon.said() + agents.executor.said()).encode()
    held = [str(p) for p in agents.home.rglob("*") if p.is_file() and p != agents.login and any(s in p.read_bytes() for s in secrets)]
    assert not any(s in said for s in secrets) and not held, f"SEC-132: the login is in {held or 'a log'}"


def test_AGS_11_AGT_19_WEB_187_suggestions_and_a_groups_models_are_what_the_agents_commands_print(agents):
    """AGS-11: `suggest` answers the JSON its command prints, `models` the ids and names of the project group's agent's; each
    run as agent:mine under the user's executor."""
    assert agents.ok("suggest", agent="mine") == {"connectors": ["Notion"], "servers": "none are configured"}
    assert agents.ok("models", agent="mine", group="work") == {
        "agent": "mine", "models": [{"id": "mine-1", "name": "Mine One"}, {"id": "mine-2", "name": "mine-2"}]}
    agents.of_the_executor(agents.log())


def test_AGS_11_what_cannot_be_asked_says_why(agents):
    """AGS-11: a command whose program is not there, and an agent there is not: errors that name them."""
    (agents.home / "bin/mine-cli").unlink()
    assert "mine-cli" in agents.error("suggest", agent="mine")
    assert "no-such" in agents.error("suggest", agent="no-such")


def test_AGS_11_JOB_06_without_the_users_executor_the_answer_names_it_and_where_to_look(agents):
    """JOB-06: no user's executor connected: `failed` after 10 s, naming the command that shows its container's lines."""
    agents.signed()
    agents.executor.stop()

    def asked():
        """(the message, how long it took), or None where the service had not noticed yet that the executor is gone and handed it the job (JOB-07)."""
        began = time.monotonic()
        message = agents.error("signed_in", agent="mine")
        return None if "may have been carried out" in message else (message, time.monotonic() - began)
    message, took = until(asked, 10)
    assert EXECUTORS_LINES in message, message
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
