"""run.sh as the thin client of the services' stack, on a real Docker under a real systemd (stack_host.py), for steps 5.11 and 5.12 of stage 5: it has its token from the Docker broker, by the uid of its process, and asks the sandbox service's port alone (REQUIREMENTS.md › Installation and running: INST-01, INST-05, INST-110, INST-111, INST-162; › Services › Service daemons: SVC-61;
SECURITY.md: SEC-125; STK-10). What the broker gives to whom: test_stack_secrets.py; each of run.sh's commands with a stand-in for the broker: drivers/cli/tests/acceptance/test_token.py.

The first of its tests shows what the steps rest on (ARCHITECTURE.md, To be shown first in stage 5: a terminal session over the sandbox service's port alone). What run.sh connects to and opens is what the kernel was asked for, by `strace`. One host for the file; the project's agent is a program that says what it is typed and how large its terminal is."""
import base64
import json
import re
import secrets
import shlex
import subprocess
import threading

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import HOME, HOME_STATE, NAME, PATH, ROOTS, SOCKET, STACKS, Up, answering, service_key, token
from real.acceptance.stack.stack_runs import PROJECT, lay_out
from acceptance.stack_secrets import DRIVER, named_in, of_processes, on_the_host, secrets_of
from real.acceptance.stack.web_stack import MIRROR

AGENT = '''import os, signal, sys
def size(*_):
    print("the terminal has %d columns and %d lines" % os.get_terminal_size(0), flush=True)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
if os.isatty(0):
    signal.signal(signal.SIGWINCH, size)
print("agent up", flush=True)
for line in sys.stdin:
    print("you said: " + line.strip(), flush=True)
    if line.strip() == "bye":
        sys.exit(0)
while True:
    signal.pause()
'''
RECIPE = f'FROM python:3.13-alpine\nENV AGENT_PROGRAM={base64.b64encode(AGENT.encode()).decode()}\nENTRYPOINT ["python3", "-u", "-c", "import base64, os; exec(base64.b64decode(os.environ[\'AGENT_PROGRAM\']))"]\n'
DETACH = "\x10\x11"  # Ctrl-P Ctrl-Q
# What run.sh has no business in (INST-162): the settings, the state and the secrets, wherever they are.
NOT_ITS = (f"{HOME}/.config/claude-sandbox", HOME_STATE, f"{HOME}/.agent-workspaces", f"{HOME}/.local/share/claude-sandbox", f"{HOME}/.claude", ROOTS, "/run/claude-sandbox-stack", "/etc/claude-sandbox")
TRACES = "/var/tmp/of-run-sh"

# A terminal of the host's with a program in it: a line of JSON on its input types ("type") or sizes it ("size"); each piece of what it shows is a line of base64 on its output, its end `exit <status>`.
PTY = r"""
import base64, fcntl, json, os, pty, signal, struct, sys, termios, threading
size = lambda fd, rows, columns: fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
pid, fd = pty.fork()
if pid == 0:
    size(0, 24, 80)
    os.execvp(sys.argv[1], sys.argv[1:])
def typed():
    for line in sys.stdin:
        asked = json.loads(line)
        if "size" in asked:
            size(fd, *asked["size"])
        else:
            os.write(fd, asked["type"].encode())
    os.kill(pid, signal.SIGHUP)
threading.Thread(target=typed, daemon=True).start()
while True:
    try:
        data = os.read(fd, 65536)
    except OSError:
        break
    if not data:
        break
    print(base64.b64encode(data).decode(), flush=True)
print("exit", os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), flush=True)
os._exit(0)
"""


class Terminal:
    """run.sh in a terminal of NAME's: `.type(text)`, `.size(lines, columns)`; `.until(text)` waits for it to be shown, after what was found last; `.ended()` its exit status; `.shown` all."""

    def __init__(self, host, *args):
        self.host, self.shown, self.seen, self.status, self.new = host, "", 0, None, threading.Condition()
        env = {"PATH": f"{HOME}/.local/bin:{PATH}", "HOME": HOME, "USER": NAME, "LANG": "C.UTF-8", "TERM": "xterm"}
        self.proc = subprocess.Popen(["docker", "exec", "-i", "-u", NAME, "-w", HOME, *[x for k, v in env.items() for x in ("-e", f"{k}={v}")], host.id, "python3", "-I", "-u", "-c", PTY, *traced(host, *args)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            with self.new:
                if line.startswith("exit "):
                    self.status = int(line.split()[1])
                else:
                    self.shown += base64.b64decode(line).decode(errors="replace")
                self.new.notify_all()
        with self.new:
            self.status = -1 if self.status is None else self.status
            self.new.notify_all()

    def _tell(self, **what) -> None:
        self.proc.stdin.write(json.dumps(what) + "\n")
        self.proc.stdin.flush()

    def type(self, text: str) -> None:
        self._tell(type=text)

    def size(self, lines: int, columns: int) -> None:
        self._tell(size=[lines, columns])

    def until(self, text: str, within: float = 120) -> str:
        with self.new:
            self.new.wait_for(lambda: text in self.shown[self.seen:] or self.status is not None, within)
            assert text in self.shown[self.seen:], f"{text!r} is not shown (exit status {self.status}):\n{self.shown[-2500:]}"
            self.seen = self.shown.index(text, self.seen) + len(text)
            return self.shown

    def ended(self, within: float = 60) -> int:
        with self.new:
            assert self.new.wait_for(lambda: self.status is not None, within), f"run.sh goes on:\n{self.shown[-2500:]}"
            return self.status

    def close(self) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def traced(host, *args) -> list[str]:
    """run.sh with these arguments, what it asks of the kernel written into a file of its own in TRACES."""
    host.traces.append((args[0], f"{TRACES}/{secrets.token_hex(6)}"))
    return ["strace", "-f", "-qq", "-y", "-s", "256", "-e", "trace=connect,open,openat,openat2", "-o", host.traces[-1][1], f"{host.checkout}/run.sh", *args]


def script(host, *args, timeout: int = 300):
    """run.sh from a script."""
    done = host.run(f"cd {HOME} && {shlex.join(traced(host, *args))} </dev/null", user=NAME, timeout=timeout)
    host.printed.append(done.said)
    return done


def asked_of_the_kernel(host, trace: str) -> tuple[set, set]:
    """(what it connected to: `<address>:<port>` or a unix socket's path; the files that it opened) by one trace."""
    text = host.sh(f"cat {trace}")
    connects = [line for line in text.splitlines() if re.search(r"\bconnect\(", line)]
    to = {m[1] for line in connects if (m := re.search(r'sun_path=@?"([^"]*)"', line))}
    to |= {f"{m[2]}:{m[1]}" for line in connects if (m := re.search(r'sin6?_port=htons\((\d+)\).*?(?:inet_addr\(|inet_pton\(AF_INET6, )"([^"]+)"', line))}
    return to, {m[1] for m in re.finditer(r"\bopen(?:at2?)?\(.*\) = \d+<([^>]*)>", text)}


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    h.traces, h.printed, h.sessions = [], [], []
    try:
        # The agent's base image from a mirror of Docker Hub that has no pull limit, before Docker Hub itself.
        h.sh(f"jq '. + {{\"registry-mirrors\": [\"{MIRROR}\"]}}' /etc/docker/daemon.json >/etc/docker/new && mv /etc/docker/new /etc/docker/daemon.json && systemctl restart docker")
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        lay_out(h)
        h.sh(f"cat >{shlex.quote(h.checkout)}/Dockerfile", user=NAME, input=RECIPE)
        h.committed("an agent that answers")
        h.sh(f"mkdir -m 777 {TRACES}")
        h.installed = h.install()
        # What an earlier version of the sandbox's left in the home, which is nobody's token any more (MIG-15).
        h.sh(f"mkdir -p -m 700 {HOME_STATE}; umask 077; cd {HOME_STATE}; [ -e service.key ] || echo of-before >service.key; [ -e driver.token ] || printf 'driver.%064d' 0 >driver.token", user=NAME)
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    return Up(host)


@pytest.fixture
def terminal(stack):
    opened = []

    def go(*args) -> Terminal:
        opened.append(Terminal(stack, *args))
        return opened[-1]
    yield go
    for t in opened:
        t.close()
        stack.printed.append(t.shown)


def row(host, run: str) -> list[str]:
    """The run's line of `run.sh --list`, in words; [] for none."""
    done = script(host, "--list")
    assert done.status == 0, f"INST-110: run.sh --list: exit status {done.status}: {done.said[-1500:]}"
    return next((words for line in done.said.splitlines() if run in (words := line.split())), [])


def test_INST_162_INST_01_a_terminal_session_goes_on_over_the_sandbox_services_port_alone_through_a_new_container_of_it(stack, terminal):
    """INST-162, INST-01, SEC-125 (To be shown first, 5.4): a run started in a terminal: what is typed comes to the agent, and the terminal's new size; detached, it runs on and is listed; attached from another terminal it takes what is typed there; the sandbox service's container made anew, the session that was attached goes on, by keys and by size; stopped, it is
    listed no more. What run.sh connected to all the while: test_INST_162_run_sh_connects_to…"""
    run = secrets.token_hex(3)
    first = terminal("--project", PROJECT, "--run-id", run)
    first.until("agent up", 300)
    first.type("hello\r")
    first.until("you said: hello")
    first.size(30, 100)
    first.until("the terminal has 100 columns and 30 lines")
    first.type(DETACH)
    assert first.ended() == 0 and "Detached" in first.shown, f"INST-02: {first.shown[-1500:]}"
    its = row(stack, run)
    assert its and "ended" not in its, f"INST-110: after detaching, --list has of the run {its}"
    second = terminal("--attach", run)
    second.until("you said: hello")  # what it showed, shown again: attached
    second.type("from another\r")
    second.until("you said: from another")
    before = stack.ids()["sandbox"]
    assert "result" in stack.ask("stack.restart", container="sandbox") and stack.ids()["sandbox"] != before, "the check itself: it has the container of before"
    second.type("after it\r")
    second.until("you said: after it", 180)
    second.size(40, 120)
    second.until("the terminal has 120 columns and 40 lines")
    second.type(DETACH)
    assert second.ended() == 0, f"INST-02: {second.shown[-1500:]}"
    done = script(stack, "--stop", run)
    assert done.status == 0 and not row(stack, run), f"INST-05: {done.said[-1500:]}"


def test_INST_111_SVC_61_a_chat_from_a_script_and_a_sweep_go_over_that_port_too(stack):
    """INST-162, INST-111, SVC-61: run.sh --chat from a script prints the session's id, and ends with its run once another run.sh has stopped that; run.sh --sweep-runs has the sweep's container sweep and ends with exit status 0."""
    run, found = secrets.token_hex(3), {}
    chat = threading.Thread(target=lambda: found.update(chat=script(stack, "--project", PROJECT, "--run-id", run, "--chat")))
    chat.start()
    runs = lambda: stack.run(f"docker inspect --format '{{{{.State.Running}}}}' sandbox-{run}").said.strip() == "true"  # noqa: E731
    assert stack.until(lambda: runs() or not chat.is_alive(), 300) and runs(), f"INST-111: the run's agent does not run: {found}"
    sid = row(stack, run)[0]
    assert script(stack, "--stop", sid).status == 0
    chat.join(120)
    assert not chat.is_alive() and sid in found["chat"].said, f"INST-111: {found}"
    swept = script(stack, "--sweep-runs")
    assert swept.status == 0, f"SVC-61: exit status {swept.status}: {swept.said[-1500:]}"


def test_SEC_125_run_sh_shows_the_token_nowhere_while_it_is_attached(stack, terminal):
    """SEC-125: with run.sh attached to a session: the driver's token is in the environment and on the command line of no process of the host's, in no file but root's own, and in nothing that run.sh printed so far."""
    run = secrets.token_hex(3)
    t = terminal("--project", PROJECT, "--run-id", run)
    t.until("agent up", 300)
    its = secrets_of(stack)
    seen = of_processes(stack, its)
    files = {path: what for path, what in on_the_host(stack, its).items() if DRIVER in what and not path.startswith((f"{ROOTS}/", "/run/claude-sandbox-stack/"))}
    t.type("bye\r")
    t.ended()
    assert not seen and not files, f"SEC-125: the token is in {seen} {files}"
    assert not (said := [named_in(text, its) for text in (*stack.printed, t.shown) if named_in(text, its)]), f"SEC-125: run.sh printed {said}"


def test_INST_162_CFG_31_CFG_30_an_export_and_an_import_of_it_go_over_the_stacks_socket_alone(stack):
    """INST-162, CFG-30, CFG-31, SEC-136: `run.sh --export FILE`, then `--import` of it: each ends with status 0, having connected to the stack's socket and to nothing else, the sandbox service's port least of all, and opened no file of the sandbox's but FILE."""
    folder = f"{HOME}/kept"
    stack.sh(f"mkdir -m 700 -p {folder} && rm -f {folder}/all.json", user=NAME)
    for option in ("--export", "--import"):
        done = script(stack, option, f"{folder}/all.json")
        assert done.status == 0, f"{option}: exit status {done.status}: {done.said[-1500:]}"
        to, opened = asked_of_the_kernel(stack, stack.traces[-1][1])
        others = {at for at in to if at != STACKS and (not at.startswith("/") or "claude-sandbox" in at or "docker" in at)}
        assert STACKS in to and not others, f"INST-162: {option} connects to {to}"
        assert f"{folder}/all.json" in opened and not [at for at in opened if at.startswith(tuple(f"{one}/" for one in NOT_ITS))], f"INST-162: {option} opens {sorted(at for at in opened if at.startswith(HOME))}"


def test_INST_162_run_sh_connects_to_the_sandbox_services_port_and_the_stacks_socket_and_to_nothing_else(stack):
    """INST-162, SEC-125, STK-10: of every run.sh of this file so far (a start in a terminal, --attach, --chat, --list, --stop, --sweep-runs), by what each process of it asked of the kernel: it connected to 127.0.0.1 at the sandbox service's port, to the socket on which the Docker broker gives the token, each time, and to no other address and no other socket of the sandbox's or Docker's."""
    assert {what for what, _ in stack.traces} >= {"--project", "--attach", "--list", "--stop", "--sweep-runs"}, f"the check itself: {[what for what, _ in stack.traces]}"
    wrong, asks_not = {}, []
    for what, trace in [(what, trace) for what, trace in stack.traces if what not in ("--export", "--import")]:
        to, _ = asked_of_the_kernel(stack, trace)
        others = {at for at in to if at != f"127.0.0.1:{PORTS['sandbox']}" and at != STACKS and (not at.startswith("/") or "claude-sandbox" in at or "docker" in at)}
        wrong |= {what: others} if others else {}
        asks_not += [what] if not {STACKS, f"127.0.0.1:{PORTS['sandbox']}"} <= to else []
    assert not wrong, f"INST-162: run.sh connects to {wrong}"
    assert not asks_not, f"SEC-125: not each of these asked the broker and then the sandbox service: {asks_not}"


def test_INST_162_run_sh_opens_no_file_of_the_sandboxs_settings_state_or_secrets(stack):
    """INST-162, SEC-125: none of them opened a file of the settings, of what lies in the home where the state was (an old service key and a token of nobody's among it), of root's, or of the agent's login."""
    opened = {what: its for what, trace in stack.traces if (its := {path for path in asked_of_the_kernel(stack, trace)[1] if any(path == at or path.startswith(f"{at}/") for at in NOT_ITS)})}
    assert stack.traces and any(asked_of_the_kernel(stack, trace)[1] for _, trace in stack.traces), "the check itself: nothing was opened"
    assert not opened, f"INST-162: run.sh opens {opened}"


def test_SEC_125_run_sh_asks_for_the_token_each_time_so_that_a_new_key_needs_nothing_of_NAME(stack):
    """SEC-125, STK-29: root removed the service key, and the stack was brought up, which made a new one: the next run.sh is answered, with nothing done in between."""
    old = service_key(stack)
    stack.sh(f"rm {ROOTS}/service.key")
    assert "result" in (said := stack.ask("stack.up")), said
    answering(stack)
    assert service_key(stack) != old and stack.ask("stack.token") == {"result": token(stack, "driver")}, "STK-29: no new key, or not its token"
    done = script(stack, "--list")
    assert done.status == 0, f"SEC-125: exit status {done.status}: {done.said[-1500:]}"


@pytest.mark.parametrize("command", ["--list", "--stop 0a1b2c", "--sweep-runs", f"--project {PROJECT} --run-id 0a1b2c --chat"])
def test_SEC_125_without_the_brokers_answer_run_sh_stops_naming_install_sh(stack, command):
    """SEC-125: the Docker broker does not run, the services do: whichever of run.sh's commands ends with exit status 1 and an error message naming ./install.sh, though a token lies in the home where one was once; no run is started."""
    stack.sh(f"systemctl stop claude-sandbox-broker.socket claude-sandbox-broker.service; rm -f {SOCKET} {STACKS}")
    try:
        done = script(stack, *command.split())
        assert done.status == 1 and re.search(r"❌ run\.sh: .*\./install\.sh", done.said) and "Traceback" not in done.said, f"SEC-125: exit status {done.status}: {done.said[-1500:]}"
    finally:
        stack.sh("systemctl start claude-sandbox-broker.socket")
    assert stack.run("docker inspect sandbox-0a1b2c").status != 0, "SEC-125: a run was started"
