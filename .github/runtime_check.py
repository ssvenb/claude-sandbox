#!/usr/bin/env python3
"""The runtime port on a real Docker, through the broker install-host.sh set up (tests.yml, "Docker
through the broker"): asked as a plugin of a run asks it, at the address of the user's sandbox service, which
install.sh started (REQUIREMENTS.md › Runtime port; SBX-11): a build, a container with and without a
mount, and what is refused; before it, that every service install.sh started answers at its address and the user's job
executor runs. The standard library alone; the wire is the service interface's (SVC-14).

    runtime_check.py CONTEXT     a build context whose Dockerfile makes an image with /seen, a file holding
                                 "hello" as CONTEXT/seen does; exit status 1 and why where something is wrong
"""
import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

STATE = Path.home() / ".local/state/claude-sandbox"
SERVICES = Path(__file__).resolve().parents[1] / "src/services"
RUN, IMAGE = "c1c1c1-00000000", "claude-sandbox-ci"


def address(service):
    """Where the service answers (SVC-71): as install.sh left it, at 127.0.0.1 and its manifest's port."""
    return "127.0.0.1", json.loads((SERVICES / service / "service.json").read_text())["port"]


def token(identity):
    """A caller's token (SVC-29): the driver's as install.sh wrote it (SEC-99), another's signed here with the key."""
    if identity == "driver":
        return (STATE / "driver.token").read_text().strip()
    key = (STATE / "service.key").read_bytes()
    return f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"


def connected(service, identity="driver"):
    """A connection to the service, which proved itself (SEC-97), and its answers' reader."""
    s = socket.create_connection(address(service), timeout=600)
    answers, nonce = s.makefile("rb"), secrets.token_hex(32)
    s.sendall(json.dumps({"v": 1, "op": "hello", "args": {"identity": identity, "nonce": nonce}}).encode() + b"\n")
    said = json.loads(answers.readline())["ok"]
    under = token(identity).rpartition(".")[2].encode()
    assert said.get("proof") == hmac.new(under, f"{said['service']}.{nonce}".encode(), hashlib.sha256).hexdigest(), \
        f"what answers at {address(service)} is not the {service} service install.sh started"
    return s, answers


def ask(op, args, identity="driver", keep=False):
    """The sandbox service's answer to one op, as the driver or as `identity`; with `keep`, the connection too, open."""
    s, answers = connected("sandbox", identity)
    s.sendall(json.dumps({"v": 1, "op": op, "args": args, "token": token(identity)}).encode() + b"\n")
    said = json.loads(answers.readline())
    if keep:
        return said, s
    s.close()
    return said


def installed():
    """What install.sh registered runs: each service answers at its address with its proof, and so does the user's job
    executor's unit (JOB-03), which listens nowhere."""
    for manifest in sorted(SERVICES.glob("*/service.json")):
        connected(manifest.parent.name)[0].close()
        print(f"{manifest.parent.name}: answers at {address(manifest.parent.name)}", flush=True)
    unit = subprocess.run(["systemctl", "--user", "is-active", "claude-sandbox-jobs.service"], capture_output=True, text=True,
                          env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ})
    assert unit.stdout.strip() == "active", f"claude-sandbox-jobs.service is {unit.stdout.strip()}{unit.stderr}"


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
    installed()
    said = ask("open_run", {"run": RUN, "env": dict(os.environ), "agent": "ci", "plugins": [{"name": "ci", "sibling": False}]})
    assert "ok" in said, f"open_run: {said}"
    held, connection = ask("hold_run", {"run": RUN}, keep=True)  # as a run's process does (SVC-76)
    assert "ok" in held, f"hold_run: {held}"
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
        connection.close()


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except AssertionError as e:
        sys.exit(f"runtime_check.py: {e}")
