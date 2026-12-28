"""A run end to end on a real Docker (acceptance/real_docker.py), whose agent's container does what the test says (for test_run_container.py): the
services and the run's process as ever, in a checkout of the test's own (conftest.py's `cred`); `docker` this machine's, but that it builds, in place of the
agent's image, a small one of PROGRAM.

    runs.start(**env)     a chat on pipes (or, with `terminal=`, a pty of the test's, a run there), as a session starts one (runs.command()): a Run
    run.up()              once its container runs
    run.does(out=b"…")    its container does that, in the order it is told, and it is done: prints on one of its outputs (`err=` the other), as the bytes are;
                          `flood=n`: prints n pieces on each (flooded(which, n)), some lines, some not, over some seconds, and this does not wait for
                          its end; `exit=n`: ends with that status
    run.heard()           what it was given so far: {"in": bytes, "signals": [...], "sizes": [...]}
    run.out, run.err      what the run's process wrote on each of its outputs, from the container's first byte on (START)

The test and the container speak by files in a volume of a plugin of the run's (SBX-37), at its place on the host: no plugin mounts a directory of the host's (RTM-19)."""
import base64
import contextlib
import fcntl
import json
import os
import select
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time
from pathlib import Path

from support.harness import load

from acceptance import real_docker
from acceptance.services import EXECUTOR, needs_services, until

networks = load("src/services/sandbox/tests/acceptance/test_run_networks.py")
START = b"<<the container starts>>\n"  # its first bytes on each output
SECRET = "hunter2-" + os.urandom(8).hex()

PROGRAM = r'''
import base64, json, os, signal, sys, threading, time
at = "/told/"
def note(what, value):
    with open(at + "heard", "a") as f:
        f.write(json.dumps([what, value]) + "\n")
def write(fd, data):
    while data:
        data = data[os.write(fd, data):]
def flooded(which, n):
    return [f"{which}{i}" + ("\n" if i % 7 == 6 else "|") for i in range(n)]
def flood(n):
    for one, two in zip(flooded("out", n), flooded("err", n)):
        write(1, one.encode())
        write(2, two.encode())
        time.sleep(0.002)
def listen():
    while data := os.read(0, 65536):
        note("in", base64.b64encode(data).decode())
    note("in", None)
def size(*_):
    s = os.get_terminal_size(0)
    note("size", [s.lines, s.columns])
for name in ("SIGHUP", "SIGINT", "SIGTERM", "SIGQUIT"):
    signal.signal(getattr(signal, name), lambda signum, _: note("signal", signal.Signals(signum).name))
if os.isatty(0):
    import tty
    tty.setraw(0)
    signal.signal(signal.SIGWINCH, size)
    size()
threading.Thread(target=listen, daemon=True).start()
start = b"<<the container starts>>\n"
write(1, start)
if not os.isatty(0):
    write(2, start)
note("up", os.environ.get("TOKEN"))
done, floods = 0, []
while True:
    try:
        lines = open(at + "go").read().split("\n")[:-1]
    except OSError:
        lines = []
    for line in lines[done:]:
        [(what, value)] = json.loads(line).items()
        if what in ("out", "err"):
            write({"out": 1, "err": 2}[what], base64.b64decode(value))
        elif what == "flood":
            floods.append(threading.Thread(target=flood, args=(value,)))
            floods[-1].start()
        elif what == "exit":
            for f in floods:
                f.join()
            os._exit(value)
        done += 1
        with open(at + "did", "w") as f:
            f.write(str(done))
    time.sleep(0.01)
'''
PASSES = '''
def register(api):
    api.on_start(start)

def start(run):
    run.pass_value("TOKEN", {secret!r})
    run.pass_volume(run.plugin_volume("told"), "/told")
'''
# The user's docker, but that it removes no image, as test_run_networks.py's, and builds the test's recipe, saying which processes had it do so (its ancestors);
# and that a `start` waits, before or after, where the test says ({tmp}/start-waits: `before` or `after`), until {tmp}/start-goes-on is there.
DOCKER = r'''#!/bin/sh
unset DOCKER_HOST
export BUILDX_BUILDER=default
case "$1 $2" in rmi*|"image rm"*|"image remove"*|"image prune"*) echo "Error response from daemon: conflict: not in a test" >&2; exit 1 ;; esac
waits() {
  [ "$(cat "{tmp}/start-waits" 2>/dev/null)" = "$1" ] || return 0
  touch "{tmp}/start-came"
  while [ ! -e "{tmp}/start-goes-on" ]; do sleep 0.05; done
}
for last do :; done
if [ "$1" = start ] && case "$("{docker}" inspect --format '{{.Name}}' "$last")" in /sandbox-*) true ;; *) false ;; esac; then  # the agent's container, not the run's own (SBX-32)
  waits before
  "{docker}" "$@"
  status=$?
  waits after
  exit $status
fi
[ "$1" = build ] || exec "{docker}" "$@"
pid=$$
while [ "$pid" -gt 1 ]; do echo "$pid"; pid=$(sed 's/.*) //' "/proc/$pid/stat" | cut -d' ' -f2); done >"{tmp}/built-by"
cat >/dev/null
shift
for word do
  shift
  case "$word" in
    --label|--tag) flag=$word; set -- "$@" "$word" ;;
    *) case "$last" in --label|--tag) set -- "$@" "$word" ;; esac ;;
  esac
  last=$word
done
exec "{docker}" build "$@" - <"{tmp}/recipe"
'''


def flooded(which: str, n: int) -> bytes:
    """What a container that was told to `flood` n pieces prints on that output."""
    return "".join(f"{which}{i}" + ("\n" if i % 7 == 6 else "|") for i in range(n)).encode()


class Reading(threading.Thread):
    """What comes of a descriptor, `.data`, each part with when it came, `.parts`."""

    def __init__(self, fd: int):
        super().__init__(daemon=True)
        self.fd, self.data, self.parts, self.over = fd, b"", [], threading.Event()
        self.start()

    def run(self):
        while not self.over.is_set():
            try:
                if not select.select([self.fd], [], [], 0.2)[0]:
                    continue
                part = os.read(self.fd, 1 << 16)
            except (OSError, ValueError):
                return
            if not part:
                return
            self.parts.append((time.monotonic(), part))
            self.data += part


class Run:
    def __init__(self, runs, run_id: str, terminal=None, **env):
        self.runs, self.id, self.name = runs, run_id, f"sandbox-{run_id}"
        self.told, self.image, self.asked = runs.cred.sb.home / ".local/share/claude-sandbox/plugins/contained" / run_id / "told", None, 0
        shutil.rmtree(self.told, ignore_errors=True)
        self.told.mkdir(parents=True, mode=0o700)  # the service leaves one that is there as it is
        for name in ("go", "did", "heard"):  # the container's user is root: the files are to stay the test's
            (self.told / name).touch()
            (self.told / name).chmod(0o666)
        cred = runs.cred
        needs_services(cred.copy.root)
        cred.sb.env["RUN_ID"] = run_id
        made = cred.sb.config({**runs.config, "plugins": {"contained": {"enabled": True}}})
        file = made.with_name(f"{runs.project}.json")  # a project of its own: its image's tag is no other test's, which this Docker may build just now
        shutil.copy(made, file)
        env = {"PROJECT_CONFIG_FILE": str(file), **env}
        ends = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
        if terminal is not None:
            ends = dict.fromkeys(ends, terminal)
        self.proc = subprocess.Popen([*cred.copy.command, "--run-id", run_id, *([] if terminal is not None else ["--chat"])], cwd=cred.sb.cwd, env=cred.sb._env(env), start_new_session=True,
                                     preexec_fn=(lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)) if terminal is not None else None, **ends)
        runs.up.append(self)
        self.streams = {} if terminal is not None else {"out": Reading(self.proc.stdout.fileno()), "err": Reading(self.proc.stderr.fileno())}

    # --- its container ------------------------------------------------------------------------------------------

    def up(self, within: float = 120) -> "Run":
        assert until(lambda: self.proc.poll() is not None or [w for w, _ in self._heard() if w == "up"], within, 0.05) and self.proc.poll() is None, \
            f"the run's container did not come up:\n{self.said()}"
        self.container = real_docker.container(self.name)
        self.image = self.container["Image"]
        return self

    def does(self, **what) -> None:
        [(kind, value)] = what.items()
        with open(self.told / "go", "a") as f:
            f.write(json.dumps({kind: base64.b64encode(value).decode() if isinstance(value, bytes) else value}) + "\n")
        self.asked += 1
        assert kind == "exit" or until(lambda: (self.told / "did").read_text() == str(self.asked), 20, 0.01), f"the container did not do {kind}"

    def _heard(self) -> list:
        return [json.loads(line) for line in (self.told / "heard").read_text().split("\n")[:-1]]

    def heard(self) -> dict:
        got = self._heard()
        return {"in": b"".join(base64.b64decode(v) for w, v in got if w == "in" and v), "signals": [v for w, v in got if w == "signal"],
                "sizes": [v for w, v in got if w == "size"], "token": next((v for w, v in got if w == "up"), None)}

    # --- its process -------------------------------------------------------------------------------------------

    def printed(self, which: str) -> bytes:
        """What the container printed there, as the run's process wrote it: from START on; b"" before that came."""
        data = self.streams[which].data
        return data[data.index(START) + len(START):] if START in data else b""

    @property
    def out(self) -> bytes:
        return self.printed("out")

    @property
    def err(self) -> bytes:
        return self.printed("err")

    def said(self) -> str:
        return f"exit {self.proc.poll()}\n" + "\n".join(f"{w}: {s.data.decode(errors='replace')[-3000:]}" for w, s in self.streams.items())

    def prints(self, out: bytes, err: bytes, within: float = 40) -> None:
        """The run's process has written, from START on, just these bytes on each, none lost and none twice."""
        until(lambda: len(self.out) >= len(out) and len(self.err) >= len(err) or self.proc.poll() is not None, within, 0.05)
        for which, wanted, got in (("standard output", out, self.out), ("standard error", err, self.err)):
            assert got == wanted, f"SBX-10: on the run's {which} {len(got)} bytes, not the {len(wanted)} the container printed: {differs(got, wanted)}"

    def ends(self, within: float = 60) -> int:
        assert until(lambda: self.proc.poll() is not None, within, 0.05), f"the run's process goes on: {self.said()}"
        for stream in self.streams.values():
            stream.join(10)
        return self.proc.returncode

    def children(self) -> list[str]:
        """The command lines of what the run's process started that runs, with all that started in turn."""
        found, looking = [], [self.proc.pid]
        while looking:
            pid = looking.pop()
            with contextlib.suppress(OSError):
                for task in Path(f"/proc/{pid}/task").iterdir():
                    looking += map(int, (task / "children").read_text().split())
                if pid != self.proc.pid:
                    found.append(Path(f"/proc/{pid}/cmdline").read_text().replace("\0", " ").strip())
        return [c for c in found if c and EXECUTOR not in c]

    def through_the_service(self) -> None:
        """SBX-10: the run's process has the container's output from the sandbox service, and started nothing of its own for it."""
        assert not self.children(), f"SBX-03, SBX-10: the run's process has the container by a program of its own: {self.children()}"


def differs(got: bytes, wanted: bytes) -> str:
    at = next((n for n, (a, b) in enumerate(zip(got, wanted)) if a != b), min(len(got), len(wanted)))
    return f"from byte {at} on it is {got[max(0, at - 20):at + 40]!r}, not {wanted[max(0, at - 20):at + 40]!r}"


class Contained(networks.Runs):
    """`runs`: see the module's docstring; `.close()` leaves nothing of it in Docker (test_run_networks.py's)."""

    def __init__(self, cred):
        super().__init__(cred)
        self.tmp, self.project = cred.sb.tmp, f"contained-{os.urandom(4).hex()}"
        self.config = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
        cred.plugin("contained", PASSES.format(secret=SECRET))
        docker = cred.sb.bin / "docker"
        docker.write_text(DOCKER.replace("{docker}", shutil.which("docker", path=os.environ["PATH"])).replace("{tmp}", str(self.tmp)))
        self.recipe()

    def recipe(self, *steps: str) -> None:
        """What the image is built of: the program, after `steps` (lines of a Dockerfile)."""
        (self.tmp / "recipe").write_text("\n".join(["FROM claude-sandbox-contract:1", *steps, f"ENTRYPOINT {json.dumps(['python3', '-u', '-c', PROGRAM])}"]) + "\n")

    def start(self, terminal=None, **env) -> Run:
        self.ids.append(os.urandom(3).hex())
        return Run(self, self.ids[-1], terminal, **env)

    @property
    def service(self):
        """The sandbox service's daemon."""
        return self.cred.service.sandbox

    def killed(self) -> None:
        """The sandbox service gone at once with what it started for itself, as its container would be."""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.service.proc.pid, signal.SIGKILL)
        self.service.proc.wait(10)

    def close(self) -> None:
        (self.tmp / "start-goes-on").touch()
        for run in self.up:
            for stream in run.streams.values():
                stream.over.set()
        super().close()
        for image in real_docker.docker("images", "--format", "{{.Repository}}:{{.Tag}}", "--filter", f"reference=claude-agent:*{self.project}*").split():
            real_docker.docker("rmi", image, check=False)
        for run in self.up:
            for pipe in (run.proc.stdin, run.proc.stdout, run.proc.stderr):
                if pipe is not None:
                    with contextlib.suppress(OSError):
                        pipe.close()


def sized(fd: int, rows: int, columns: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
