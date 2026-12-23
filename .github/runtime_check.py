#!/usr/bin/env python3
"""The runtime port on a real Docker, through the broker install-host.sh set up (tests.yml, "Docker
through the broker"): asked as a plugin of a run asks it, on the socket of the user's sandbox service, which
install.sh started (REQUIREMENTS.md › Runtime port; SBX-11): a build, a container with and without a
mount, and what is refused. The standard library alone; the wire is the service interface's (SVC-14).

    runtime_check.py CONTEXT     a build context whose Dockerfile makes an image with /seen, a file holding
                                 "hello" as CONTEXT/seen does; exit status 1 and why where something is wrong
"""
import hashlib
import hmac
import json
import os
import socket
import sys
import time
from pathlib import Path

STATE = Path.home() / ".local/state/claude-sandbox"
RUN, IMAGE = "c1c1c1-00000000", "claude-sandbox-ci"


def ask(op, args, identity=None):
    """The sandbox service's answer to one op, as the driver or as `identity`."""
    request = {"v": 1, "op": op, "args": args}
    if identity:
        key = (STATE / "service.key").read_bytes()
        request["token"] = f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(600)
        s.connect(str(STATE / "sessions/daemon.sock"))
        with s.makefile("rb") as answers:
            for line in ({"v": 1, "op": "hello", "args": {}}, request):
                s.sendall(json.dumps(line).encode() + b"\n")
                said = json.loads(answers.readline())
    return said


def runtime(op, **args):
    return ask("runtime", {"op": op, "args": args}, f"plugin:ci@{RUN}")


def ok(op, **args):
    said = runtime(op, **args)
    print(f"{op}: {str(said)[:300]}", flush=True)
    assert "ok" in said, f"{op}: {said}"
    return said["ok"]


def printed(name, *command, **more):
    """What a container of the image prints: started, awaited, its output, then removed."""
    ok("workload.run", name=name, image=IMAGE, args=list(command), network="none", **more)
    end = time.monotonic() + 60
    while ok("workload.inspect", name=name)["state"] != "ended":
        assert time.monotonic() < end, f"{name} did not end"
        time.sleep(0.5)
    said = ok("workload.log", name=name)
    assert ok("workload.remove", name=name) is True
    return said


def main(context: str) -> None:
    said = ask("open_run", {"run": RUN, "pid": os.getpid(), "env": dict(os.environ), "agent": "ci",
                            "plugins": [{"name": "ci", "sibling": False}]})
    assert "ok" in said, f"open_run: {said}"
    try:
        built = ok("image.build", name=IMAGE, context=context)
        assert built["exit"] == 0, built["output"]
        assert printed("claude-sandbox-ci-1", "cat", "/seen") == "hello\n"
        mount = {"source": {"host_path": context}, "target": "/w", "readonly": True}
        assert printed("claude-sandbox-ci-2", "cat", "/w/seen", mounts=[mount]) == "hello\n"
        etc = {"source": {"host_path": "/etc"}, "target": "/h", "readonly": True}
        for what, args in (("a mount of /etc", {"image": IMAGE, "mounts": [etc]}), ("an image not the sandbox's", {"image": "alpine"})):
            refused = runtime("workload.run", name="claude-sandbox-ci-3", **args)
            print(f"{what}: {refused}", flush=True)
            assert refused.get("error", {}).get("kind") == "refused", f"{what} was not refused: {refused}"
        assert ok("workload.list") == [], "a container is left"
    finally:
        ask("close_run", {"run": RUN})


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except AssertionError as e:
        sys.exit(f"runtime_check.py: {e}")
