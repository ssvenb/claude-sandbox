#!/usr/bin/env python3
"""The runtime port on a real Docker, through the broker install-host.sh set up (tests.yml, "Docker
through the broker"): asked as a plugin of a run asks it, at the address of the user's sandbox service, which
install.sh started (REQUIREMENTS.md › Runtime port; SBX-11): a build from a recipe, a container, a volume of a plugin's (SBX-37) and a container with a way out (NET-04), the broker as root, its mounts staged,
what is refused (a path and a port of the host's, RTM-19; the names, the labels and the images of the sandbox's own, SBX-46, SBX-51, SBX-53), what the broker itself refuses its user of a service's container (SEC-119), and that no container but the run's own is reached,
a service's least of all (SBX-43); before it, that the sandbox service install.sh started answers at its port of this machine and no other service at its own (STK-10), that each is ready in its container of the stack (STK-01, STK-06, STK-08), and that
the user's job executor, the sweep and the drivers' containers run beside them (STK-30), with no systemd user unit of the sandbox's at all (INST-158); and that the web UI answers where install.sh without a flag has it. The standard library alone, of Python 3.13 or later (SVC-86: `.venv/bin/python -I`); the wire is the service
interface's (SVC-14), in its TLS 1.3 connection with the key of the caller's token (SEC-97).

    runtime_check.py CONTEXT     a build context, which a plugin may neither build from nor mount; exit status 1 and why where something is wrong
"""
import functools
import hashlib
import hmac
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

KEY = f"/var/lib/claude-sandbox/{os.getuid()}/service.key"  # root's (STK-29)
SERVICES = Path(__file__).resolve().parents[1] / "src/services"
RUN, IMAGE = "c1c1c1-00000000", "claude-sandbox-ci"


def address(service):
    """Where the service answers (SVC-71): as install.sh left it, at 127.0.0.1 and its manifest's port."""
    return "127.0.0.1", json.loads((SERVICES / service / "service.json").read_text())["port"]


@functools.cache
def service_key():
    """The stack's service key, which root alone reads: the runner may ask as root."""
    return subprocess.run(["sudo", "-n", "cat", KEY], capture_output=True, check=True).stdout


def token(identity):
    """A caller's token (SVC-29): the driver's as the Docker broker gives it (SEC-125), another's signed here with the key."""
    if identity == "driver":
        return broker("stack.token")["result"]
    return f"{identity}.{hmac.new(service_key(), identity.encode(), hashlib.sha256).hexdigest()}"


def connected(service, identity="driver"):
    """A connection to the service, sealed with the key the identity's token gives (SEC-97), its hello answered, and its answers' reader."""
    name = service.replace("_", "-")
    key = hmac.new(token(identity).rpartition(".")[2].encode(), name.encode(), hashlib.sha256).digest()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version, context.check_hostname = ssl.TLSVersion.TLSv1_3, False  # a certificate is refused: no authority is trusted
    context.set_psk_client_callback(lambda hint: (identity, key))
    try:
        s = context.wrap_socket(socket.create_connection(address(service), timeout=600))
    except ssl.SSLError as e:
        raise AssertionError(f"what answers at {address(service)} is not the {service} service install.sh started: {e}") from None
    answers = s.makefile("rb")
    s.sendall(json.dumps({"v": 2, "op": "hello", "args": {}}).encode() + b"\n")
    said = json.loads(answers.readline())
    assert said.get("ok", {}).get("service") == name, f"{service}: {said}"
    return s, answers


def ask(op, args, identity="driver", keep=False):
    """The sandbox service's answer to one op, as the driver or as `identity`; with `keep`, the connection too, open."""
    s, answers = connected("sandbox", identity)
    s.sendall(json.dumps({"v": 2, "op": op, "args": args}).encode() + b"\n")
    said = json.loads(answers.readline())
    if keep:
        return said, s
    s.close()
    return said


def broker(op, **args):
    """What the Docker broker install-host.sh set up answers its user: of the stack, on a socket of its own (SEC-123)."""
    with socket.socket(socket.AF_UNIX) as s:
        s.connect("/run/claude-sandbox-host/stack.sock" if op.startswith("stack.") else "/run/claude-sandbox/broker.sock")
        s.sendall(json.dumps({"v": 1, "op": op, "args": args}).encode() + b"\n")
        return json.loads(s.makefile("rb").readline())


# STK-30: the containers of the stack that are no service's: these two, and the drivers' by their manifests (CMP-14), but those that are handed files of an option's (the sign-in's).
EXECUTOR = {name for name in ("user-executor", "jobs") if f"\n  {name}:\n" in (SERVICES.parents[1] / "src/broker/compose.yml").read_text()}  # the stack's executor, by the name that the template has for it (JOB-03)
BESIDE = {"sweep"} | EXECUTOR | {name for f in (SERVICES.parents[1] / "drivers").glob("*/driver.json") for name, its in json.loads(f.read_text()).get("containers", {}).items() if "handed" not in its}


def installed():
    """What install.sh started runs: the sandbox service answers at its address with its proof, and no other service at its own; the stack runs every one, and
    those of BESIDE, each ready, and no other; and there is no systemd user unit of the sandbox's (INST-158)."""
    connected("sandbox")[0].close()
    print(f"sandbox: answers at {address('sandbox')}", flush=True)
    for manifest in sorted(SERVICES.glob("*/service.json")):
        name = manifest.parent.name
        with socket.socket() as s:
            assert name == "sandbox" or s.connect_ex(address(name)) != 0, f"STK-10: something answers at {address(name)}, the {name} service's"
    units = subprocess.run(["systemctl", "--user", "list-unit-files", "--no-legend", "claude-sandbox*"], capture_output=True, text=True,
                           env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ})
    assert not units.stdout.strip(), f"INST-158: there are the user units {units.stdout}"
    said = broker("stack.status")
    print(f"stack.status: {said}", flush=True)
    running = {name for name, its in said.get("result", {}).get("containers", {}).items() if its["running"] and its["ready"]}
    wanted = {m.parent.name.replace("_", "-") for m in SERVICES.glob("*/service.json")} | BESIDE
    assert running == wanted, f"STK-01, STK-30: in the stack run {sorted(running)}, not {sorted(wanted)}: {said}"


def at_the_web_ui(path, host="127.0.0.1:8787"):
    """(status, content type, body) of a request at the address that the web UI has where install.sh was given no flag for it."""
    c = http.client.HTTPConnection("127.0.0.1", 8787, timeout=60)
    try:
        c.request("GET", path, headers={"Host": host})
        r = c.getresponse()
        return r.status, r.getheader("Content-Type", ""), r.read().decode(errors="replace")
    finally:
        c.close()


def web_ui():
    """the web server hands out the page, and passes the API's requests on to its driver, which answers a name that is not its own with 403."""
    page, state, strange = at_the_web_ui("/"), at_the_web_ui("/api/state"), at_the_web_ui("/api/state", host="elsewhere.example")
    for name, (status, kind, body) in (("/", page), ("/api/state", state), ("/api/state under another name", strange)):
        print(f"the web UI, {name}: {status} {kind} {body[:120]!r}", flush=True)
    assert page[0] == 200 and page[1].startswith("text/html") and "<script" in page[2], f"the page is {page[:2]}"
    assert state[0] == 200 and isinstance(json.loads(state[2]), dict), f"the API is not behind it: {state[:2]}"
    assert strange[0] == 403, f"a request under another name is answered with {strange[0]}"


def there():
    """The names of the user's containers there are, as the broker has them, the stack's own among them."""
    return sorted(c["name"] for c in broker("sandbox.list")["result"])


def runtime(op, **args):
    return ask("runtime", {"op": op, "args": args}, f"plugin:ci@{RUN}")


def ok(op, **args):
    said = runtime(op, **args)
    print(f"{op}: {str(said)[:300]}", flush=True)
    assert "ok" in said, f"{op}: {said}"
    return said["ok"]


def printed(name, *command, **more):
    """What a container of the image prints: registered, so that the plugin reaches it (SBX-43), awaited, its output, then removed."""
    as_plugin("register_container", spec={"name": name, "image": IMAGE, "args": list(command), **more})
    said = ended(name)
    assert ok("workload.remove", name=name) is True
    return said


def as_plugin(op, **args):
    said = ask(op, args, f"plugin:ci@{RUN}")
    print(f"{op}: {str(said)[:300]}", flush=True)
    assert "ok" in said, f"{op}: {said}"
    return said["ok"]


def ended(name):
    end = time.monotonic() + 60
    while ok("workload.inspect", name=name)["state"] != "ended":
        assert time.monotonic() < end, f"{name} did not end"
        time.sleep(0.5)
    return ok("workload.log", name=name)


def volume_and_network() -> None:
    """SBX-37, NET-04: a volume of the plugin's, written to by one container it registers and read by another; one that asks for a way out is on
    a network of the sandbox's own and reaches the internet's names, one that does not is on none."""
    volume = as_plugin("plugin_volume", name="shared")
    mounts = [{"source": {"volume": volume}, "target": "/v", "readonly": False}]
    for name, command, outbound in (("claude-sandbox-ci-4", "echo kept >/v/file && nslookup github.com >/dev/null && echo out", True),
                                    ("claude-sandbox-ci-5", "cat /v/file; ip route", False)):
        as_plugin("register_container", spec={"name": name, "image": IMAGE, "command": "sh", "args": ["-c", command], "user": str(os.getuid()),
                                              "mounts": mounts, **({"outbound": True} if outbound else {})})
        said, on = ended(name), ok("workload.inspect", name=name)["networks"]
        assert (said, len(on)) == (("out\n", 1) if outbound else ("kept\n", 0)), f"{name} printed {said!r}, on {on}"


def out_of_reach(others: list) -> None:
    """SBX-43: each container of the user's that is not the run's, the services' in the stack: a command in it, a look at it, its output and its removal are answered as of one that never was, and the
    plugin's list has none of them."""
    def answers(name):
        said = [runtime(op, name=name, **more) for op, more in (("workload.exec", {"command": ["true"]}), ("workload.inspect", {}), ("workload.log", {}), ("workload.remove", {}))]
        return json.dumps(said).replace(name, "<name>")
    never = answers("claude-sandbox-ci-never")
    for name in others:
        said = answers(name)
        print(f"{name}, which is not the run's: {said[:300]}", flush=True)
        assert said == never, f"SBX-43: {name} is answered otherwise than one that never was: {said}, not {never}"
    assert ok("workload.list") == [], "SBX-43: the list has a container that is not the run's"
    assert there() == others, "SBX-43: one of them is gone"


# SBX-51: the names of the sandbox's own images: the three of STK-38, the web server's and the agents'.
OWN = ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server", "claude-agent")


def images():
    """The IDs of the stack's images and of the sandbox's others, as the broker has them."""
    return sorted((i["id"], sorted(i["tags"])) for i in broker("image.list")["result"] if any(t.startswith(OWN) for t in i["tags"]))


def not_a_plugins(context: str) -> None:
    """SBX-46, SBX-51, RTM-19: refused through the real service and broker, naming what it is, and nothing is another after it: the services' containers and the image they would run after a reboot."""
    before, there_before = images(), there()
    path = {"source": {"host_path": context}, "target": "/w", "readonly": True}
    recipe = "FROM alpine\n"
    asked = {
        "a build from a directory": ("image.build", {"name": IMAGE, "context": context}, "context"),
        **{f"a build under the name {name}": ("image.build", {"name": name, "recipe": recipe}, "name") for own in OWN for name in (own, f"docker.io/library/{own}:latest")},
        "a label of the sandbox's": ("image.build", {"name": IMAGE, "recipe": recipe, "labels": {"claude-sandbox.service": "agent"}}, "labels"),
        "Docker Compose's label of the stack": ("image.build", {"name": IMAGE, "recipe": f"{recipe}LABEL com.docker.compose.project=claude-sandbox\n"}, "recipe"),
        "the same, from a build argument": ("image.build", {"name": IMAGE, "recipe": f"{recipe}ARG OF\nLABEL com.docker.compose.project=$OF\n", "args": {"OF": "claude-sandbox"}}, "com.docker.compose.project"),
        "the removal of an image": ("image.remove", {"ids": [i for i, _ in before]}, "image.remove"),
        "a mount of a path of the host's": ("workload.run", {"name": "claude-sandbox-ci-6", "image": IMAGE, "mounts": [path]}, "mounts"),
        "a port of the host's": ("workload.run", {"name": "claude-sandbox-ci-6", "image": IMAGE, "ports": [{"port": 8080, "host_ip": "127.0.0.1"}]}, "ports"),
        "a service's container's name": ("workload.run", {"name": "claude-sandbox-agent-1", "image": IMAGE}, "claude-sandbox-agent-1"),
        "its own agent's container's name": ("workload.run", {"name": f"sandbox-{RUN[:6]}", "image": IMAGE}, f"sandbox-{RUN[:6]}"),
    }
    for what, (op, args, named) in asked.items():
        said = runtime(op, **args)
        print(f"{what}: {said}", flush=True)
        assert said.get("error", {}).get("kind") == "refused" and named in said["error"]["message"], f"{what} was not refused, naming {named}: {said}"
    assert images() == before and there() == there_before, "SBX-51, SBX-46: an image or a container is another after what was refused"


def not_the_brokers_users() -> None:
    """SEC-119, asked of the broker itself, past the sandbox service: a service's container is to its user as one that never was, and none is made with a label or under a name of a service's; each service's container is the one of before."""
    def stack():
        return broker("stack.status")["result"]["containers"]
    before, there_before = stack(), there()
    for op, args in (("sandbox.exec", {"command": ["true"]}), ("sandbox.stop", {"timeout": 0}), ("sandbox.remove", {"force": True}), ("sandbox.logs", {})):
        said, never = (json.dumps(broker(op, id=name, **args)).replace(name, "<name>") for name in ("claude-sandbox-agent-1", "claude-sandbox-ci-never"))
        print(f"the broker, {op} of a service's container: {said[:300]}", flush=True)
        assert said == never and json.loads(said).get("missing") is True, f"SEC-119: {op} of a service's container is answered {said[:300]}, and of one that never was {never}"
    for what, args in (("a service's label", {"name": "claude-sandbox-ci-7", "labels": {"claude-sandbox.service": "agent"}}), ("a service's kind", {"name": "claude-sandbox-ci-7", "labels": {"claude-sandbox.kind": "service"}}),
                       ("a service's name", {"name": "claude-sandbox-agent-2"})):
        said = broker("sandbox.create", image=IMAGE, **args)
        print(f"the broker, a container with {what}: {said}", flush=True)
        assert said.get("refused") is True, f"SEC-119: a container with {what} was not refused: {said}"
    assert stack() == before and there() == there_before, f"SEC-119: the stack or a container is another after what was refused: {stack()}, {there()}"


def main(context: str) -> None:
    installed()
    web_ui()
    said = ask("open_run", {"run": RUN, "env": {**os.environ, "RUN_ID": RUN[:6]}, "agent": "ci", "plugins": [{"name": "ci", "sibling": False}]})
    assert "ok" in said, f"open_run: {said}"
    held, connection = ask("hold_run", {"run": RUN}, keep=True)  # as a run's process does (SVC-76)
    assert "ok" in held, f"hold_run: {held}"
    before = there()
    try:
        out_of_reach(before)
        built = ok("image.build", name=IMAGE, recipe="FROM alpine\nRUN echo hello >/seen\n")
        assert built["exit"] == 0, built["output"]
        assert printed("claude-sandbox-ci-1", "cat", "/seen") == "hello\n"
        not_a_plugins(context)
        assert ok("image.build", name=IMAGE, recipe="FROM alpine\n")["exit"] == 0  # the refused build took the name from the image that had it
        not_the_brokers_users()
        refused = runtime("workload.run", name="claude-sandbox-ci-3", image="alpine")
        print(f"an image not the sandbox's: {refused}", flush=True)
        assert refused.get("error", {}).get("kind") == "refused", f"an image not the sandbox's was not refused: {refused}"
        assert there() == before, "a container is left"
        volume_and_network()
    finally:
        ask("close_run", {"run": RUN})
        connection.close()
        ask("forget_run", {"run": RUN})  # its volume with it (SVC-36)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except AssertionError as e:
        sys.exit(f"runtime_check.py: {e}")
