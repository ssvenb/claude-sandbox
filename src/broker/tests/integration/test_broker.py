"""The broker and its client together (#154): src/broker/broker.py on a socket of its own, and
src/contract/host/bin/docker talking to it, docker itself a stand-in that logs what it was asked.
Not as root, so the broker hands docker the checked paths rather than staged mounts (--no-bind)."""
import io
import json
import os
import pwd
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
BROKER = ROOT / "src/broker/broker.py"
CLIENT = ROOT / "src/contract/host/bin/docker"
ME = pwd.getpwuid(os.getuid()).pw_name
CID = "f" * 64

# The stand-in: each call a JSON line in $LOG; `create` answers an id, `start` says hello on stdout,
# reads a line of stdin when attached with -i, and exits 7 (or waits for a signal with SLEEP=1),
# `ps` lists what $OWNED names, `build` keeps its stdin (the context).
FAKE = f"""#!{sys.executable}
import json, os, signal, sys, time
log = os.environ.get("FAKE_LOG") or "{{log}}"
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[0] == "create":
    print("{CID}")
elif args[0] == "start" and "--attach" in args:
    signal.signal(signal.SIGTERM, lambda *_: (print("got TERM", flush=True), sys.exit(143)))
    print("hello from the container", flush=True)
    if "--interactive" in args:
        print("read:", sys.stdin.readline().strip(), flush=True)
    if os.path.exists("{{sleep}}"):
        time.sleep(30)
    sys.exit(7)
elif args[0] == "ps":
    print(open("{{owned}}").read() if os.path.exists("{{owned}}") else "", end="")
elif args[0] == "build":
    open("{{context}}", "wb").write(sys.stdin.buffer.read())
elif args[0] == "inspect":
    print("2026-01-01T00:00:00Z")
"""


@pytest.fixture
def box(short_tmp):
    """A broker for this user on `box.sock`; `box.docker(*args)` runs the client against it."""
    class Box:
        tmp = short_tmp
        sock = short_tmp / "b.sock"
        log = short_tmp / "log"
        sleep = short_tmp / "sleep"
        owned = short_tmp / "owned"
        context = short_tmp / "context.tar"

        def calls(self):
            return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

        def docker(self, *args, env=None, **kw):
            return subprocess.run([str(CLIENT), *map(str, args)], env={**self.env, **(env or {})},
                                  capture_output=True, text=True, timeout=30, **kw)

        def popen(self, *args, **kw):
            return subprocess.Popen([str(CLIENT), *map(str, args)], env=self.env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, **kw)

    b = Box()
    fake = short_tmp / "fake-docker"
    fake.write_text(FAKE.format(log=b.log, sleep=b.sleep, owned=b.owned, context=b.context))
    fake.chmod(0o755)
    b.env = {"PATH": os.environ["PATH"], "CLAUDE_SANDBOX_BROKER": str(b.sock), "HOME": str(short_tmp)}
    proc = subprocess.Popen([sys.executable, "-I", str(BROKER), "--user", ME, "--socket", str(b.sock),
                             "--docker", str(fake), "--stage-dir", str(short_tmp / "stage"),
                             "--allow-root", str(short_tmp), "--no-bind"])
    for _ in range(100):
        if b.sock.exists():
            break
        time.sleep(0.05)
    b.proc = proc
    yield b
    proc.terminate()
    proc.wait(10)


def test_a_run_is_created_labelled_and_started_with_the_callers_stdio(box):
    (box.tmp / "w").mkdir()
    done = box.docker("run", "-i", "--rm", "-e", "A=1", "-v", f"{box.tmp}/w:/workspace", "--name", "sandbox-abc123",
                      "claude-agent:claude", input="typed\n")
    assert done.returncode == 7, done.stderr  # the container's own exit status
    assert done.stdout == "hello from the container\nread: typed\n"
    create, start = [c for c in box.calls() if c[0] in ("create", "start")]
    assert create == ["create", "--interactive", "--rm", "--env=A=1", f"--volume={box.tmp}/w:/workspace:rw",
                      "--name=sandbox-abc123", "--label", f"claude-sandbox.owner={os.getuid()}", "claude-agent:claude"]
    assert start == ["start", "--attach", "--interactive", CID]


def test_what_could_reach_the_host_is_refused_and_never_reaches_docker(box):
    for args in (["run", "--privileged", "img"], ["run", "-v", "/:/host", "img"], ["run", "--network=host", "img"],
                 ["build", "--allow", "security.insecure", "-"], ["volume", "create"]):
        done = box.docker(*args)
        assert done.returncode == 125 and "claude-sandbox broker: refused" in done.stderr, args
    assert box.calls() == []


def test_a_signal_to_the_client_reaches_the_docker_it_runs(box):
    box.sleep.write_text("")
    p = box.popen("run", "img")
    assert p.stdout.readline() == "hello from the container\n"
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=20)
    assert p.returncode == 143 and out == "got TERM\n"


def test_another_users_container_is_not_there(box):
    box.owned.write_text(f"{'a' * 64} sandbox-abc123\n")
    done = box.docker("rm", "-f", "sandbox-def456")
    assert done.returncode == 1 and "No such container: sandbox-def456" in done.stderr
    assert box.docker("rm", "-f", "sandbox-abc123").returncode == 0
    assert box.calls()[-1] == ["rm", "--force", "a" * 64]


def test_a_build_context_is_packed_by_the_client_as_dockerignore_says(box):
    ctx = box.tmp / "ctx"
    (ctx / "web/node_modules").mkdir(parents=True)
    (ctx / "src").mkdir()
    (ctx / "Dockerfile").write_text("FROM scratch\n")
    (ctx / ".dockerignore").write_text("web/\n**/*.pem\n.git/\n")
    (ctx / "src/app.py").write_text("print(1)\n")
    (ctx / "src/key.pem").write_text("secret\n")
    (ctx / "web/node_modules/big").write_text("x")
    (ctx / "src/etc").symlink_to("/etc")
    done = box.docker("build", "-q", "-t", "claude-agent:claude-x", ctx)
    assert done.returncode == 0, done.stderr
    assert box.calls()[-1] == ["build", "--quiet", "--tag=claude-agent:claude-x", "-"]
    with tarfile.open(fileobj=io.BytesIO(box.context.read_bytes())) as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert set(members) == {".dockerignore", "Dockerfile", "src", "src/app.py", "src/etc"}
    assert members["src/etc"].issym() and members["src/etc"].linkname == "/etc"  # a link, never what it points to


def test_a_user_the_broker_is_not_for_is_turned_away(short_tmp):
    sock = short_tmp / "root.sock"
    proc = subprocess.Popen([sys.executable, "-I", str(BROKER), "--user", "root", "--socket", str(sock),
                             "--docker", "/bin/false", "--stage-dir", str(short_tmp / "stage"), "--no-bind"])
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        if os.getuid() == 0:
            pytest.skip("root is the broker's user here")
        done = subprocess.run([str(CLIENT), "ps"], env={"PATH": os.environ["PATH"], "CLAUDE_SANDBOX_BROKER": str(sock)},
                              capture_output=True, text=True, timeout=30)
        assert done.returncode == 125 and "refused this user" in done.stderr
    finally:
        proc.terminate()
        proc.wait(10)


def test_without_a_broker_the_client_is_the_next_docker_on_the_path(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text('#!/bin/sh\necho "real docker $*"\n')
    (bin_dir / "docker").chmod(0o755)
    env = {"PATH": f"{CLIENT.parent}:{bin_dir}:/usr/bin:/bin", "CLAUDE_SANDBOX_BROKER": str(tmp_path / "none.sock")}
    done = subprocess.run(["docker", "run", "--privileged", "x"], env=env, capture_output=True, text=True, timeout=30)
    assert done.stdout == "real docker run --privileged x\n"  # your own Docker: nothing to broker
    python_only = tmp_path / "python"
    python_only.mkdir()
    (python_only / "python3").symlink_to(sys.executable)
    done = subprocess.run(["docker", "ps"], env={**env, "PATH": f"{CLIENT.parent}:{python_only}"},
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 127 and "docker: command not found" in done.stderr
