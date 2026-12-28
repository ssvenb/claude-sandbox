"""Fixtures of the command line driver's acceptance tests: run.sh itself, in terminals of the test's
own (a pty) or from a script, against a stand-in docker and a session daemon of the test's own."""
import contextlib
import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import termios
import time

import pytest
from support.standins import AN_AGENT

from interfaces.driver.host import sessions
from acceptance.checkout import BASE, TOK, stood_in
from acceptance.entered import of_the_project
from acceptance.services import agents_creates, needs_services, settings_of
from acceptance.token_broker import TokenBroker

# The agent in its container, stood in for: it says it is up, says back what it is told, and leaves
# with status 5 when told "bye".
AGENT = 'echo "agent up"; while read -r line; do echo "you said: $line"; [ "$line" != bye ] || exit 5; done'
APART = {"--list", "--attach", "--stop", "--log", "--sweep-runs", "--export", "--import", "--help"}  # what run.sh is asked beside a run
HOOK = "the agent's host hook ran"  # what the stand-in agent says in a run that runs its hooks


class Terminal:
    """`argv` running in a terminal of the test's own: what it shows, what is typed, its end."""

    def __init__(self, argv, env, cwd):
        self.ours, theirs = pty.openpty()
        fcntl.ioctl(self.ours, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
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
        end = time.monotonic() + within
        while self.proc.poll() is None and time.monotonic() < end:
            if select.select([self.ours], [], [], 0.05)[0]:
                try:
                    self.shown += os.read(self.ours, 65536).decode(errors="replace")
                except OSError:
                    pass
        code = self.proc.wait(1)
        with contextlib.suppress(OSError):  # its last words, said between the last look at the terminal and its end
            while select.select([self.ours], [], [], 0)[0] and (data := os.read(self.ours, 65536)):
                self.shown += data.decode(errors="replace")
        return code

    def close(self):
        os.close(self.ours)
        self.ours = None
        return self.proc.wait(30)


@pytest.fixture(autouse=True)
def token_broker(request):
    """What gives run.sh its token (SEC-125), in the environment of each test that has an `sb`."""
    if "sb" not in request.fixturenames:
        yield None
        return
    sb = request.getfixturevalue("sb")
    broker = TokenBroker(sb.home)
    sb.env.update(broker.env)
    yield broker
    broker.close()


@pytest.fixture
def state(sb, tmp_path, monkeypatch):
    """The state folder of the session daemon run.sh reaches: under the test's HOME (sb.home), which
    alone isolates it (INST-141), never under XDG_STATE_HOME."""
    needs_services()
    monkeypatch.setenv("HOME", str(tmp_path / "daemon-home"))
    host_environment(tmp_path / "daemon-home", os.environ)
    yield sb.home / ".local/state"
    quiet = sessions.connect(env=sb._env({}))
    try:
        for s in quiet.list():
            quiet.remove(s["id"])
    except Exception:  # noqa: BLE001 - nothing to remove
        pass


@pytest.fixture
def own_checkout(sb):
    """The checkout whose run.sh the tests call: one of the test's own, with the stand-in plugins and agents."""
    return stood_in(sb.tmp / "checkout")


@pytest.fixture
def cli(sb, state, own_checkout, credentials_service):  # noqa: F811  the fixture, by name
    """`cli.terminal(*args)`: run.sh in a new terminal; `cli.script(*args)`: run.sh from a script; a run that names neither a project nor a project group is one of the project
    `project` (CFG-20), unless it is asked for `as_it_is`; `cli.enter()`: what the test has changed of the settings entered (entered.py);
    `cli.listed()`: the rows of `run.sh --list`; `cli.held`: the session daemon's client. run.sh is `own_checkout`'s, whose
    services are HOME's; `cli.root` its root, `cli.hook` what its agent's host hook says."""
    needs_services()
    copy = own_checkout
    with open(copy.agents / AN_AGENT / "agent.py", "a") as f:
        f.write(f"\n\n_as_it_was = register\n\n\ndef register(api):\n    _as_it_was(api)\n    api.on_start(lambda run: print({HOOK!r}, flush=True))\n")
    sb.roots(copy.plugins, copy.agents)  # by whose manifests this process cuts a configuration into its files (sb.config)
    credentials_service.root = copy.root
    fake = sb.docker(on_start=AGENT)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps(TOK))
    auth.chmod(0o600)
    sb.env["TERM"] = "xterm"
    host_environment(sb.home, sb.env)
    sb.config(BASE)
    opened = []

    class Cli:
        root, hook = copy.root, HOOK
        held = sessions.connect(env=sb._env({}))
        docker = fake
        cwd = sb.cwd
        home = sb.home

        @staticmethod
        def env(**more):
            return sb._env(more)

        enter = staticmethod(credentials_service.enter)

        @staticmethod
        def terminal(*args, cwd=None, as_it_is=False, **env):
            args = args if as_it_is or APART & set(args) else of_the_project(args)
            opened.append(Terminal([copy.root / "run.sh", *args], sb._env(env), cwd or sb.cwd))
            return opened[-1]

        @staticmethod
        def script(*args, input="", cwd=None, timeout=90, as_it_is=False, **env):
            args = args if as_it_is or APART & set(args) else of_the_project(args)
            return subprocess.run([copy.root / "run.sh", *args], env=sb._env(env), cwd=cwd or sb.cwd, input=input,
                                  capture_output=True, text=True, timeout=timeout)

        @staticmethod
        def listed():
            done = Cli.script("--list")
            assert done.returncode == 0, done.stderr
            return [line.split() for line in done.stdout.splitlines()[1:]]

        @staticmethod
        def starts():
            """How many agents' containers were made to be started."""
            return len(agents_creates(fake.calls()))
    yield Cli
    for t in opened:
        if t.proc.poll() is None:
            t.proc.kill()
        if t.ours is not None:
            os.close(t.ours)

from acceptance.services import host_environment, credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
