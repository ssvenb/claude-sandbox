"""drivers/cli/main.py: the command line driver, a run in this terminal and `--list`, what is held
on this machine: its lines, and run.sh itself against a session daemon of this test's own."""
import os
import subprocess
import sys
import time

import pytest
from acceptance.entered import of_the_project
from acceptance.services import settings_of
from acceptance.token_broker import TokenBroker
from support import plans
from support.harness import REPO, host_environment, load
from support.standins import AGENTS, AN_AGENT, PLUGINS

from interfaces.driver.host import sessions

cli = load("drivers/cli/main.py")


@pytest.fixture(autouse=True)
def _no_broker_here(monkeypatch):
    """In this process nobody is asked for a token (drivers/cli/tests/unit); a run.sh of its own asks `state`'s broker."""
    monkeypatch.setattr(cli, "prove", lambda prog: None)


def summary(sid, **more):
    return {"id": sid, "run_id": "0a1b2c", "meta": {"project": "app", "role": "coder"}, "started": 1_800_000_000.0,
            "exit": None, "status": "working", "title": "Fix the board", **more}


def test_no_sessions_is_said_in_a_line():
    assert cli.listing([]) == ["No sessions."]


def test_the_sessions_are_rows_under_their_columns_the_running_ones_first(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    lines = cli.listing([
        summary("ended000", exit=3, status=None, started=1_800_000_000.0, title=""),
        summary("later000", started=1_800_000_600.0, status="question", meta={"project": "a-longer-project"}, title="x " * 50),
        summary("first000", started=1_800_000_060.0),
        summary("clean000", exit=0, status=None, started=1_800_000_900.0, run_id="", meta={}),
        summary("boots000", started=1_800_000_700.0, status=None, title="two\n lines"),
        summary("child000", started=1_800_000_800.0, meta={"project": "app", "role": "coder", "parent": "ffffff"}),
        summary("lead0000", started=1_800_000_850.0, run_id="ffffff", meta={"project": "", "group": "work", "role": "lead"}),
    ])
    assert lines[0].split() == list(cli.COLUMNS)
    assert [line.split()[0] for line in lines[1:]] == ["first000", "later000", "boots000", "child000", "lead0000", "ended000", "clean000"]
    assert lines[1] == "first000  app               0a1b2c  coder  -       working    2027-01-15 08:01  Fix the board"
    assert lines[2].startswith("later000  a-longer-project  0a1b2c  -      -       question   2027-01-15 08:10  x x x") and lines[2].endswith("x …")
    assert lines[3].split()[5] == "starting" and lines[3].endswith("two lines")  # one line each, whatever its name
    # What an orchestrator started says whose it is; an orchestrator, a project group's run, its group.
    assert lines[4].split()[1:6] == ["app", "0a1b2c", "coder", "ffffff", "working"]
    assert lines[5].split()[1:6] == ["@work", "ffffff", "lead", "-", "working"]
    assert lines[6] == "ended000  app               0a1b2c  coder  -       ended (3)  2027-01-15 08:00"  # nothing trails a row
    assert lines[7].split()[1:6] == ["-", "-", "-", "-", "ended"]
    assert len({line.index("STATUS") if "STATUS" in line else lines[0].index("STATUS") for line in lines}) == 1


def test_list_asks_the_session_daemon_and_everything_else_is_a_run(monkeypatch, capsys):
    held = [summary("first000")]
    monkeypatch.setattr(sessions, "connect", lambda: type("Held", (), {"list": lambda self: held})())
    ran = []
    monkeypatch.setattr(cli.runs, "main", lambda argv, prog: ran.append((argv, prog)) or 7)
    assert cli.main(["--list"]) == 0 and ran == []
    assert capsys.readouterr().out.splitlines()[1].startswith("first000  app")
    monkeypatch.setattr(cli, "in_a_terminal", lambda: False)
    assert cli.main(["--project", "app", "--task", "--list"], prog="claude-sandbox") == 1  # a task's text, not ours: a run
    assert "claude-sandbox needs a terminal" in capsys.readouterr().err and ran == []


def test_a_daemon_that_cannot_be_reached_is_a_refusal(monkeypatch, capsys):
    def unreachable():
        raise sessions.Failed("the session daemon did not start: see /x/daemon.log")
    monkeypatch.setattr(sessions, "connect", lambda: type("Held", (), {"list": lambda self: unreachable()})())
    assert cli.main(["--list"]) == 1
    assert capsys.readouterr().err == "❌ run.sh: the session daemon did not start: see /x/daemon.log\n"


@pytest.fixture
def checkout(sb, credentials_service):
    """The root of a checkout with the stand-in plugins and agents and WITH_A_DEMO; HOME's services run from it, whose jobs work out a run's plan (SEC-28)."""
    root = sb.tmp / "plugins"
    (root / "shown").mkdir(parents=True)
    (root / "shown/plugin.json").write_text(json.dumps(WITH_A_DEMO))
    for plugin in PLUGINS.iterdir():
        (root / plugin.name).symlink_to(plugin)
    credentials_service.root = sb.own_checkout(root, AGENTS).root
    return credentials_service.root


@pytest.fixture
def state(sb, monkeypatch):
    """The session daemon of this test's own (HOME's sandbox service, the test's as every service: conftest.py): its
    client in this process, and its sessions gone again afterwards; and what gives run.sh its token (SEC-125)."""
    monkeypatch.setenv("HOME", str(sb.home))
    broker = TokenBroker(sb.home)
    sb.env.update(broker.env)
    for name, value in broker.env.items():
        monkeypatch.setenv(name, value)
    sb.docker()  # whose containers the sessions' processes are in (SBX-32)
    held = sessions.connect()
    yield held
    for s in held.list():
        held.remove(s["id"])
    broker.close()


def test_run_sh_lists_what_another_driver_started(state):
    """The whole of it: run.sh, the session daemon it starts or finds, a session held under it."""
    env = dict(os.environ)  # HOME the test's own (state)
    empty = subprocess.run([REPO / "run.sh", "--list"], env=env, capture_output=True, text=True, timeout=60)
    assert (empty.returncode, empty.stdout, empty.stderr) == (0, "No sessions.\n", "")
    started = state.start(argv=[sys.executable, "-c", "import time; print('booting', flush=True); time.sleep(30)"],
                          run_id="0a1b2c", key="app/0a1b2c", meta={"project": "app", "role": "reviewer"},
                          prompt={"text": "Review pull request #12"})["session"]
    listed = subprocess.run([REPO / "run.sh", "--list"], env=env, capture_output=True, text=True, timeout=60)
    assert listed.returncode == 0 and listed.stderr == ""
    head, row = listed.stdout.splitlines()
    assert head.split() == list(cli.COLUMNS)
    assert row.split()[:6] == [started["id"], "app", "0a1b2c", "reviewer", "-", "starting"] and row.endswith("Review pull request #12")


def test_the_usage_names_what_the_command_line_adds():
    asked = subprocess.run([REPO / "run.sh", "--help"], capture_output=True, text=True, timeout=60)
    usage, *ours = asked.stderr.splitlines()
    assert asked.returncode == 0 and usage.startswith(f"Usage: {REPO / 'run.sh'} [--project NAME | --group NAME]")
    assert [line.split()[:2] for line in ours if line.lstrip().startswith(str(REPO))] == [[str(REPO / "run.sh"), flag] for flag in ("--list", "--attach", "--stop", "--log", "--sweep-runs", "--export", "--import")]
    wrong = subprocess.run([REPO / "run.sh", "--nope"], capture_output=True, text=True, timeout=60)
    assert wrong.returncode == 1 and wrong.stderr.splitlines()[0] == "Unknown argument: --nope" and "--import" in wrong.stderr.splitlines()[-1]


# ---- in a terminal: a run is a session, with the terminal attached to it ----------------------------

import fcntl  # noqa: E402
import json  # noqa: E402
import pty  # noqa: E402
import select  # noqa: E402
import termios  # noqa: E402

# The agent in its container, stood in for (fake docker's attached start): it says it is up, says
# back what it is told, and leaves with status 5 when told "bye". The size of its terminal reaches it once it is attached to.
AGENT = 'until [ "$(stty size)" != "0 0" ]; do sleep 0.02; done; echo "agent up in $(stty size)"; while read -r line; do echo "you said: $line"; [ "$line" != bye ] || exit 5; done'
BASE = {"agent": AN_AGENT, "agentVersion": "1.2.3", "agents": {AN_AGENT: {"auth": "tok"}}}
WITH_A_DEMO = {"name": "shown", "title": "Shown", "demo": ["port"], "settings": [{"key": "port", "type": "integer", "label": "Port"}]}  # a plugin whose `port`, set, gives a run its demo


class Terminal:
    """A terminal of this test's own with `argv` running in it: what it shows, what is typed, its end."""

    def __init__(self, argv, env, cwd, rows=30, cols=100):
        self.ours, theirs = pty.openpty()
        fcntl.ioctl(self.ours, termios.TIOCSWINSZ, __import__("struct").pack("HHHH", rows, cols, 0, 0))
        self.proc = subprocess.Popen([str(a) for a in argv], stdin=theirs, stdout=theirs, stderr=theirs, env=env, cwd=cwd,
                                     start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(theirs)
        self.shown = ""

    def until(self, text, within=30):
        end = time.monotonic() + within
        while text not in self.shown:
            ready, _, _ = select.select([self.ours], [], [], max(0, end - time.monotonic()))
            if not ready:
                raise AssertionError(f"no {text!r} in what the terminal shows:\n{self.shown}")
            try:
                data = os.read(self.ours, 65536)
            except OSError:
                data = b""
            if not data:
                raise AssertionError(f"it ended without {text!r}:\n{self.shown}")
            self.shown += data.decode(errors="replace")
        return self.shown

    def type(self, data):
        os.write(self.ours, data)

    def ended(self, within=30):
        """Its exit status, with all it showed read."""
        end = time.monotonic() + within
        while self.proc.poll() is None and time.monotonic() < end:
            if select.select([self.ours], [], [], 0.05)[0]:
                try:
                    self.shown += os.read(self.ours, 65536).decode(errors="replace")
                except OSError:
                    pass
        return self.proc.wait(1)

    def close(self):
        """The window is closed: whatever runs in it is hung up on."""
        os.close(self.ours)
        self.ours = None
        return self.proc.wait(30)


@pytest.fixture
def terminals(sb, checkout, state):
    """run.sh of a checkout whose plugins and agents are the stand-ins, in terminals of this test's own, against a stand-in docker whose container is AGENT
    and a session daemon of this test's own: `terminals(*args)` opens one, `.listed()` is what
    `run.sh --list` says from a script, `.held` the daemon's client."""
    fake = sb.docker(on_start=AGENT)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": f"{AN_AGENT}-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env.update(TERM="xterm")
    host_environment(sb.home, sb.env)
    sb.config(BASE)
    opened = []

    def open_(*args, **size):
        its = args if "--attach" in args else of_the_project(args)
        opened.append(Terminal([checkout / "run.sh", *its], sb._env({}), sb.cwd, **size))
        return opened[-1]

    def listed():
        done = subprocess.run([checkout / "run.sh", "--list"], env=sb._env({}), cwd=sb.cwd, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return [line.split() for line in done.stdout.splitlines()[1:]]
    open_.listed, open_.fake, open_.held = listed, fake, state
    open_.run = lambda *args: subprocess.run([checkout / "run.sh", *args], env=sb._env({}), cwd=sb.cwd, capture_output=True, text=True, timeout=60)
    yield open_
    for t in opened:
        if t.proc.poll() is None:
            t.proc.kill()
        if t.ours is not None:
            os.close(t.ours)


def test_a_run_in_a_terminal_is_a_session_with_the_terminal_attached_and_ends_with_its_status(terminals):
    t = terminals("--task", "say hi", rows=30, cols=100)
    shown = t.until("agent up in 30 100")  # the session's terminal is the size of this one
    assert f"🤖 Agent: {AN_AGENT}" in shown and "🎭 Role:" in shown  # all the run says, from its start
    [[sid, project, run_id, role, _parent, status, *rest]] = terminals.listed()  # as the web UI's server sees it too
    assert (status, " ".join(rest[2:])) == ("working", "say hi") and len(run_id) == 6
    assert terminals.held.get(sid)["ui"] == "terminal"
    t.type(b"hello\n")
    t.until("you said: hello")
    t.type(b"bye\n")
    assert t.ended() == 5  # the container's status is run.sh's
    assert terminals.listed() == []  # its end was seen here: nothing left to list


def test_DEV_86_DEV_90_a_run_with_a_demo_on_a_branch_whose_demo_another_run_holds_is_refused_naming_it_with_status_1(terminals, sb):
    """Said, and nothing of it started; once the holder has ended, the branch is free."""
    sb.config({**BASE, "demo": True, "plugins": {"shown": {"enabled": True, "port": 3000}}})
    t = terminals("--run-id", "0a1b2c", "--branch", "fix/x", "--task", "build it")
    t.until("agent up")
    refused = terminals("--branch", "fix/x", "--task", "me too")
    assert refused.ended() == 1
    assert "❌ run.sh: The demo of branch fix/x of project is held by another session: run 0a1b2c, role test, “build it”" in refused.shown
    assert [row[2] for row in terminals.listed()] == ["0a1b2c"]
    t.type(b"bye\n")
    assert t.ended() == 5
    again = terminals("--branch", "fix/x")
    again.until("agent up")
    again.type(b"bye\n")
    assert again.ended() == 5


def test_closing_the_terminal_leaves_the_run_running_to_attach_to_again(terminals):
    t = terminals("--run-id", "0a1b2c")
    t.until("agent up")
    t.type(b"before\n")
    t.until("you said: before")
    t.close()  # the window goes
    assert [row[:6] for row in terminals.listed()] == [[terminals.held.find("0a1b2c")["id"], "project", "0a1b2c", "-", "-", "working"]]
    back = terminals("--attach", "0a1b2c", rows=20, cols=60)  # by its run's id, from another terminal
    back.until("you said: before")  # what it printed meanwhile
    back.type(b"stty size\n")  # typed there, read here by the stand-in agent's `read`
    back.until("you said: stty size")
    back.type(b"\x10\x11")  # Ctrl-P Ctrl-Q
    assert back.ended() == 0 and "Detached: session" in back.shown and "--attach" in back.shown
    assert len(terminals.listed()) == 1  # it runs on
    again = terminals("--resume", "0a1b2c")  # the same run, asked for again: its live session, not a second container
    again.until("is running already")
    again.type(b"bye\n")
    assert again.ended() == 5 and terminals.listed() == []
    calls = terminals.fake.calls()
    assert calls.count(["start", plans.agents_id(calls)]) == 1


def test_a_session_is_stopped_and_forgotten_from_anywhere(terminals):
    t = terminals("--run-id", "0a1b2c")
    t.until("agent up")
    t.close()
    stopped = terminals.run("--stop", "0a1b2c")
    assert (stopped.returncode, stopped.stderr) == (0, "") and stopped.stdout.startswith("Stopped ")
    assert terminals.listed() == []
    calls = terminals.fake.calls()  # its container goes with it
    assert "sandbox-0a1b2c" in [c[1] for c in calls if c[0] == "create"] and ["rm", "--force", plans.agents_id(calls)] in calls
    missing = terminals.run("--stop", "0a1b2c")
    assert missing.returncode == 1 and "no session '0a1b2c'" in missing.stderr


def test_without_a_terminal_a_run_is_refused_and_no_session(terminals, state):
    done = terminals.run("--task", "from a script")
    assert done.returncode == 1 and "needs a terminal" in done.stderr and "agent up" not in done.stdout
    assert sessions.connect().list() == []  # nobody was asked to hold it (the session daemon is its unit's: INST-142)
    refused = terminals.run("--attach", "0a1b2c")
    assert refused.returncode == 1  # nothing to attach: no session, and no terminal either


# ---- which way a command line goes ------------------------------------------------------------------

class Held:
    """The session daemon's client, stood in for: what it was asked."""
    NotFound, Conflict, Failed = sessions.NotFound, sessions.Conflict, sessions.Failed

    def __init__(self, listed=()):
        self.asked, self.listed, self.new = [], list(listed), True

    def terminal(self, args, **how):
        self.asked.append(("terminal", args, how))
        return {"session": {"id": "sess0000", "run_id": how["run_id"], "exit": None}, "new": self.new}

    def chat(self, args, **how):
        self.asked.append(("chat", args, how))
        return {"session": {"id": "sess0000", "run_id": how["run_id"], "exit": None}, "new": self.new}

    def wait(self, sid):
        self.asked.append(("wait", sid))
        return 4

    def snapshot(self, sid):
        return {"events": []}

    def find(self, name):
        return sessions.Sessions.find(self, name)

    def list(self):
        return self.listed

    def get(self, sid):
        self.asked.append(("get", sid))
        return {"id": sid, "exit": 0 if sum(a[0] == "get" for a in self.asked) > 1 else None}

    def stop(self, sid):
        self.asked.append(("stop", sid))

    def remove(self, sid):
        self.asked.append(("remove", sid))


@pytest.fixture
def at_a_terminal(monkeypatch):
    """main() as in a terminal, the daemon and the attaching stood in for: `.held`, `.attached`
    (how each attach was asked for), `.how` (what the next one answers), `.ran` (runs in this process)."""
    held = Held()
    at = type("At", (), {"held": held, "attached": [], "how": ("ended", 0), "ran": []})()
    monkeypatch.setattr(sessions, "connect", lambda: held)
    monkeypatch.setattr(cli, "in_a_terminal", lambda: at.tty)
    monkeypatch.setattr(cli.terminal, "attach", lambda held, sid, **how: at.attached.append((sid, how)) or at.how)
    monkeypatch.setattr(cli.terminal, "size_of", lambda fd: [30, 100])
    monkeypatch.setattr(cli.runs, "main", lambda argv, prog: at.ran.append(argv) or 7)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    at.tty = True
    return at


def test_a_run_in_a_terminal_is_started_as_a_session_under_an_id_of_its_own_and_attached_to(at_a_terminal, monkeypatch, capsys):
    monkeypatch.setattr(cli.secrets, "token_hex", lambda n: "0a1b2c")
    at_a_terminal.how = ("ended", 3)
    assert cli.main(["--project", "app", "--role", "coder", "--task", "fix it"], prog="claude-sandbox") == 3
    [(_, args, how)] = [a for a in at_a_terminal.held.asked if a[0] == "terminal"]
    assert args == ["--project", "app", "--role", "coder", "--task", "fix it", "--run-id", "0a1b2c"]  # the id it is found by later
    assert how == {"project": "app", "run_id": "0a1b2c", "group": "", "title": "fix it", "size": [30, 100]}  # what makes it that run: the rest its arguments say
    assert at_a_terminal.attached == [("sess0000", {"redraw": False})] and at_a_terminal.ran == []
    assert at_a_terminal.held.asked[-1] == ("remove", "sess0000")  # its end was seen here
    assert capsys.readouterr().err == ""


def test_a_resumed_run_keeps_its_id_and_one_that_runs_already_is_attached_to(at_a_terminal, capsys):
    at_a_terminal.held.new = False
    at_a_terminal.how = ("detached", None)
    assert cli.main(["--resume", "ffffff", "--branch", "fix/x"], prog="run.sh") == 0
    [(_, args, how)] = [a for a in at_a_terminal.held.asked if a[0] == "terminal"]
    assert args == ["--resume", "ffffff", "--branch", "fix/x"] and (how["project"], how["run_id"]) == ("", "ffffff")
    assert at_a_terminal.attached == [("sess0000", {"redraw": True})]  # mid-screen: what runs there draws itself again
    said = capsys.readouterr().err
    assert "Run ffffff is running already" in said and "Detached: session sess0000 runs on.  run.sh --attach sess0000   run.sh --stop sess0000" in said
    assert ("remove", "sess0000") not in at_a_terminal.held.asked  # it runs on


def test_without_a_terminal_a_run_is_refused(at_a_terminal, capsys):
    at_a_terminal.tty = False
    assert cli.main(["--project", "app"]) == 1 and at_a_terminal.ran == [] and at_a_terminal.held.asked == []
    assert "run.sh needs a terminal" in capsys.readouterr().err


@pytest.mark.parametrize("tty", [True, False])
def test_INST_111_a_chat_is_a_session_nothing_is_attached_to(at_a_terminal, capsys, tty):
    """In a terminal or not: its id printed, then waited for."""
    at_a_terminal.tty = tty
    assert cli.main(["--project", "app", "--run-id", "0a1b2c", "--chat"]) == 4
    assert [a[0] for a in at_a_terminal.held.asked] == ["chat", "wait"] and at_a_terminal.attached == [] and at_a_terminal.ran == []
    assert capsys.readouterr().out == "sess0000\n"


def test_a_killed_runs_status_is_128_more_than_its_signal(at_a_terminal):
    at_a_terminal.how = ("ended", -9)
    assert cli.main(["--project", "app"]) == 137


def test_attach_finds_the_session_by_either_id_and_needs_a_terminal(at_a_terminal, capsys):
    at_a_terminal.held.listed = [{"id": "sess0000", "run_id": "0a1b2c", "exit": None}, {"id": "done0000", "run_id": "ffffff", "exit": 4}]
    at_a_terminal.how = ("detached", None)
    assert cli.main(["--attach", "0a1b2c"]) == 0 and at_a_terminal.attached == [("sess0000", {"redraw": True})]
    at_a_terminal.how = ("ended", 4)
    assert cli.main(["--attach", "done0000"]) == 4  # one that ended while nobody watched: how, and then it is forgotten
    assert at_a_terminal.attached[-1] == ("done0000", {"redraw": False}) and at_a_terminal.held.asked[-1] == ("remove", "done0000")
    capsys.readouterr()
    at_a_terminal.tty = False
    assert cli.main(["--attach", "0a1b2c"]) == 1 and "--attach needs a terminal" in capsys.readouterr().err
    assert cli.main(["--attach", "nope"]) == 1 and "no session 'nope'" in capsys.readouterr().err


def test_stop_waits_for_the_session_to_end_and_forgets_it(at_a_terminal, capsys):
    at_a_terminal.held.listed = [{"id": "sess0000", "run_id": "0a1b2c", "exit": None}]
    assert cli.main(["--stop", "sess0000"]) == 0
    assert at_a_terminal.held.asked == [("stop", "sess0000"), ("get", "sess0000"), ("get", "sess0000"), ("remove", "sess0000")]
    assert capsys.readouterr().out == "Stopped sess0000.\n"


def test_what_the_daemon_refuses_is_said_and_is_status_1(at_a_terminal, capsys):
    def refuse(args, **how):
        raise sessions.Failed("the session daemon did not start: see /x/daemon.log")
    at_a_terminal.held.terminal = refuse
    assert cli.main(["--project", "app"]) == 1
    assert capsys.readouterr().err == "❌ run.sh: the session daemon did not start: see /x/daemon.log\n"


def test_someone_sits_at_it_when_both_what_is_typed_and_what_is_shown_are_a_terminals(monkeypatch):
    tty, pipe = type("Tty", (), {"isatty": lambda self: True})(), type("Pipe", (), {"isatty": lambda self: False})()
    for stdin, stdout, sits in ((tty, tty, True), (pipe, tty, False), (tty, pipe, False), (pipe, pipe, False)):
        monkeypatch.setattr(cli, "sys", type("Sys", (), {"stdin": stdin, "stdout": stdout})())
        assert cli.in_a_terminal() is sits
