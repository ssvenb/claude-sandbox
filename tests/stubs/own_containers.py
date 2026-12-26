"""The runs' own containers in a stand-in Docker (ARCHITECTURE.md, What a run's containers are handed; SBX-32): `claude-sandbox-run-<session>`, a session's holder with
the run's process, and `claude-sandbox-executor-<session>`, the run's job executor. No test but the stack's (tests/acceptance/stack_host.py) has the host image, so their
programs are processes of this machine, started as the container would start them, from the checkout that the sandbox service itself runs from:

    is_one(name), process(body, base)   whether a container of that name is one; its {"argv", "env", "cwd"}, of the create's `body` and the environment `base` that the
                                        sandbox service has, which stands in for the image's:
        its command                     `/opt/venv/bin/python` this Python, `/opt/claude-sandbox/` the checkout
        its environment                 `base`, less what is the service's own; over it what the request says; the services at `base`'s addresses (or those
                                        that FAKE_DOCKER_SERVICES has there, for a test in between); SANDBOX_HANDED the
                                        directory on this machine that is mounted at /run/claude-sandbox; the plan's files laid out at CLAUDE_SANDBOX_PLAN_PLACE, which the
                                        root's conftest.py gives each pytest process, since /tmp is one here
    python3 own_containers.py FD        the container's first process (docker-init): what runs in it, read as JSON from the descriptor, and its end: whatever is left below
                                        this process then is killed, though it left its parent and its session. Its exit status is the program's (128 + n for signal n)
    kill(pid)                           `docker kill`, `docker rm --force` of the one whose first process that is: every process in it at once
"""
import ctypes
import json
import os
import re
import signal
import subprocess
import sys

NAME = re.compile(r"/?claude-sandbox-(?:run|executor)-[0-9a-f]+")
IMAGES_PYTHON, IMAGES_CODE = "/opt/venv/bin/python", "/opt/claude-sandbox/"
PROGRAMS = re.compile(r"(.*/)src/(?:services/sandbox/host/holder|interfaces/driver/host/executor)\.py")
ADDRESSES, HANDED, PLACE = "CLAUDE_SANDBOX_SERVICES", "SANDBOX_HANDED", "CLAUDE_SANDBOX_PLAN_PLACE"
THE_SERVICES = ("SANDBOX_SERVICE_TOKEN", "CLAUDE_SANDBOX_LOG", "INVOCATION_ID", "JOURNAL_STREAM")


def is_one(name: str) -> bool:
    return NAME.fullmatch(name) is not None


def process(body: dict, base: dict) -> dict:
    argv = [*body["Entrypoint"], *(body.get("Cmd") or [])]
    code = next((m[1] for m in map(PROGRAMS.fullmatch, argv) if m), IMAGES_CODE)
    argv = [sys.executable if word == IMAGES_PYTHON else code + word[len(IMAGES_CODE):] if word.startswith(IMAGES_CODE) else word for word in argv]
    mounted = {target: source for source, target, _ in (b.rsplit(":", 2) for b in body["HostConfig"]["Binds"])}
    asked = dict(e.split("=", 1) for e in body["Env"])
    env = {k: v for k, v in base.items() if k not in THE_SERVICES}
    env["PATH"] = os.pathsep.join(filter(None, [os.path.dirname(sys.executable), base.get("PATH")]))
    env.update(asked)
    env[ADDRESSES] = base.get("FAKE_DOCKER_SERVICES") or base.get(ADDRESSES) or re.sub(r"=[a-z-]+:", "=127.0.0.1:", asked[ADDRESSES])
    env[HANDED] = mounted[asked[HANDED]]
    if os.environ.get(PLACE):
        env[PLACE] = os.environ[PLACE]
    return {"argv": argv, "env": env, "cwd": "/"}


def below(pid: int) -> list:
    """Every process below that one, by the process table."""
    children: dict = {}
    for entry in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{entry}/stat", "rb") as f:
                children.setdefault(int(f.read().rsplit(b")", 1)[1].split()[1]), []).append(int(entry))
        except (OSError, IndexError):
            continue
    found, looking = [], [pid]
    while looking:
        more = children.get(looking.pop(), [])
        found += more
        looking += more
    return found


def kill(pid: int, signum: int = signal.SIGKILL, itself: bool = True) -> None:
    for one in [*([pid] if itself else []), *below(pid)]:
        try:
            os.kill(one, signum)
        except ProcessLookupError:
            pass


def main(fd: int) -> int:
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER: what leaves its parent is this one's
    with os.fdopen(fd) as f:
        what = json.load(f)
    own = subprocess.Popen(what["argv"], env=what["env"], cwd=what["cwd"], start_new_session=True)
    while True:
        pid, status = os.waitpid(-1, 0)
        if pid == own.pid:
            own.returncode = os.waitstatus_to_exitcode(status)
            break
    while below(os.getpid()):
        kill(os.getpid(), itself=False)
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            break
    return own.returncode if own.returncode >= 0 else 128 - own.returncode


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1])))
