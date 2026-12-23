"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs and › Delegation service: a project
group's run with the orchestrator plugin (`--group test`, as the session daemon starts a run, with
`docker` stood in for: tests/stubs/fake_docker.py), the user's delegation service and orchestrator
driver running (as their user units start them, in the run's HOME: ORC-58, ORC-59, ORC-76) or not; what the run's container finds on its
socket (ORC-216); and the agent's stage, which registers its MCP server."""
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
from support.harness import FakeDocker, host_environment

from acceptance.delegation_service import DRIVER_UNIT, SERVICE_UNIT, Delegating, needs_split

from interfaces.driver.host import runs

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}


def orchestrator(**settings):
    """The run's role orchestrates the group (ORC-222: its `orchestrates`, a setting of the sandbox's
    own) and has the orchestrator plugin enabled for it (ORC-02)."""
    return {**BASE, "orchestrates": True, "plugins": {"orchestrator": {"enabled": True, **settings}}}


def plugin_only(**settings):
    """The orchestrator plugin enabled for the run's role, which does not orchestrate the group (ORC-223)."""
    return {**BASE, "plugins": {"orchestrator": {"enabled": True, **settings}}}


def orchestrates_only():
    """The run's role orchestrates the group, the orchestrator plugin not enabled for it (ORC-224)."""
    return {**BASE, "orchestrates": True}


@pytest.fixture
def run_sh(sb, short_tmp):
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)

    def run(*args, config, **env):
        sb.config(config)
        done = subprocess.run([*runs.command(), *args], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=90, check=False)
        done.created = [c for c in FakeDocker(sb.tmp / "fake-docker").calls() if c[0] in ("create", "start")]
        return done
    return run


DELEGATION = ".local/state/claude-sandbox/delegation"  # ORC-59: the delegation service's directory in HOME


@pytest.fixture
def service(sb):
    """The user's delegation service and orchestrator driver, each as its systemd user unit starts it
    (ORC-58, ORC-76) in the run's HOME, with the environment file and service key install.sh leaves
    there (acceptance/delegation_service.py's Delegating); `.root` the service's directory (ORC-59)."""
    host_environment(sb.home, {"PATH": os.environ["PATH"]})
    env = {k: v for k, v in os.environ.items() if k != "SANDBOX_DELEGATION_DIR"}
    both = Delegating(sb.home, {**env, "HOME": str(sb.home), "XDG_STATE_HOME": str(sb.tmp / "state")}, begin=False)
    both.root = sb.home / DELEGATION
    both.start()
    yield both
    both.stop()


def binds(done):
    [create] = [c[2] for c in done.created if c[0] == "create"]
    return create["HostConfig"]["Binds"]


def test_ORC_61_ORC_59_a_group_run_has_the_service_open_its_socket_in_HOMEs_directory_and_mounts_it(run_sh, service):
    """ORC-61, ORC-59, SVC-39: the service answers: the run's own directory in the service's
    directory in HOME ($HOME/.local/state/claude-sandbox/delegation/…), mounted read-only at
    /run/delegation; never the service's directory itself (SVC-13)."""
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode == 0, done.stderr
    [source] = [b.split(":")[0] for b in binds(done) if b.split(":")[1:] == ["/run/delegation", "ro"]]
    assert Path(source).parent == service.root, f"ORC-59: the run's socket is not in {service.root}: {source}"


@pytest.mark.parametrize("settings", [{"maxSessions": 0}, {"maxSessions": -2}, {"maxSessions": 1.5}, {"maxSessions": "many"},
                                      {"roles": "coder"}, {"roles": {"coder": True}}],
                         ids=["max-0", "max-negative", "max-fraction", "max-text", "roles-text", "roles-object"])
def test_ORC_160_ORC_61_bad_limits_stop_the_run_before_its_container_and_open_no_socket(run_sh, service, settings):
    """ORC-160: maxSessions no whole number from 1 on, or roles no list: an error message, the run
    stopped before its container starts; ORC-61: no socket asked for (no socket in the service's
    directory but its own)."""
    done = run_sh("--group", "test", config=orchestrator(**settings))
    assert done.returncode != 0
    assert done.stderr.strip()
    assert done.created == []
    sockets = [p for p in service.root.rglob("*") if p.is_socket()] if service.root.is_dir() else []
    assert [p for p in sockets if p != service.root / "daemon.sock"] == []


def test_ORC_63_without_the_service_the_run_stops_naming_its_user_unit_and_install_sh(run_sh, short_tmp):
    """ORC-63: the service does not answer: an error naming the systemd user unit
    claude-sandbox-delegation.service and `./install.sh`, before the container starts."""
    done = run_sh("--group", "test", config=orchestrator(), SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert done.returncode != 0
    assert SERVICE_UNIT in done.stderr, f"ORC-63: the message names no {SERVICE_UNIT}:\n{done.stderr}"
    assert "./install.sh" in done.stderr, done.stderr
    assert done.created == []


@pytest.fixture
def alone(sb):
    """The delegation service alone, the orchestrator driver not started (`.orchestrator.start()` does)."""
    host_environment(sb.home, {"PATH": os.environ["PATH"]})
    both = Delegating(sb.home, {**os.environ, "HOME": str(sb.home)}, begin=False)
    both.service.start()
    yield both
    both.stop()


def test_ORC_296_without_a_driver_the_run_stops_after_10_s_naming_its_unit_and_install_sh(run_sh, request):
    """ORC-296: the delegation service answers, but no orchestrator driver is connected to it within 10 s
    after the run asks for its socket: an error naming the systemd user unit
    claude-sandbox-orchestrator.service and `./install.sh`, before the container starts."""
    needs_split()
    request.getfixturevalue("alone")
    began = time.monotonic()
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode != 0
    assert DRIVER_UNIT in done.stderr and "./install.sh" in done.stderr, f"ORC-296:\n{done.stderr}"
    assert done.created == []
    assert time.monotonic() - began >= 9, "ORC-296: the run did not wait for a driver to connect"


def test_ORC_296_a_driver_that_connects_within_10_s_lets_the_run_go_on(run_sh, request):
    """ORC-296: the driver started some seconds after the run (its unit still coming up): the run goes on,
    its container started."""
    needs_split()
    both = request.getfixturevalue("alone")
    late = threading.Timer(4, both.orchestrator.start)
    late.start()
    try:
        done = run_sh("--group", "test", config=orchestrator())
    finally:
        late.join()
    assert done.returncode == 0, f"ORC-296:\n{done.stderr}"
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"


class Planted:
    """A socket listening in `folder` as daemon.sock, counting the connections it is offered."""

    def __init__(self, folder: Path, short: Path):
        self.server = socket.socket(socket.AF_UNIX)
        (link := short / "planted").symlink_to(folder)  # AF_UNIX paths are capped near 108 bytes
        self.server.bind(str(link / "daemon.sock"))
        self.server.listen(8)
        self.server.settimeout(0.2)
        self.connections = 0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def _accept(self):
        while not self.stopped.is_set():
            try:
                conn, _ = self.server.accept()
            except (socket.timeout, OSError):
                continue
            self.connections += 1
            conn.close()

    def close(self):
        self.stopped.set()
        self.thread.join(5)
        self.server.close()


@pytest.mark.parametrize("how", ["a link", "open to others"])
def test_ORC_87_an_unsafe_delegation_directory_refuses_the_run_without_connecting(run_sh, sb, short_tmp, how):
    """ORC-87 (SECURITY.md): the delegation service's directory in HOME (ORC-59) a link, or open to
    other users, with something listening there: the run is refused, naming the directory, before
    its container starts, and nothing connects to what listens there."""
    root = sb.home / DELEGATION
    root.parent.mkdir(parents=True, exist_ok=True)
    if how == "a link":
        (real := sb.tmp / "real-delegation").mkdir(mode=0o700)
        root.symlink_to(real)
        planted = Planted(real, short_tmp)
    else:
        root.mkdir()
        root.chmod(0o777)
        planted = Planted(root, short_tmp)
    try:
        done = run_sh("--group", "test", config=orchestrator())
    finally:
        planted.close()
    assert done.returncode != 0
    assert done.created == []
    assert planted.connections == 0, "ORC-87: the run connected to what listens in an unsafe directory"
    assert str(root) in done.stderr, f"ORC-87: the refusal names no {root}:\n{done.stderr}"


# What the run's container does with its socket (SVC-26, ORC-216), stood in for as the container starts:
# each socket in the directory mounted at /run/delegation asked hello, then each request of $ASK, one
# connection each, as anything in the container may send it; their answers into $SAID.
CONTAINER = r"""
import json, os, socket, stat, sys
[c] = json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")))[-1:]
binds = c["create"]["HostConfig"]["Binds"] if isinstance(c.get("create"), dict) else []
[source] = [b.split(":")[0] for b in binds if b.split(":")[1:2] == ["/run/delegation"]] or [None]
said = {"source": source, "answers": []}
socks = [os.path.join(source, f) for f in sorted(os.listdir(source))
         if stat.S_ISSOCK(os.lstat(os.path.join(source, f)).st_mode)] if source else []
said["sockets"] = socks
def ask(path, request):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(30)
    # Through its directory's descriptor: the host path of HOME's run directory (ORC-59, ORC-61) may be
    # longer than AF_UNIX's 108 bytes, as the container's /run/delegation never is.
    fd = os.open(os.path.dirname(path), os.O_PATH)
    try:
        s.connect(f"/proc/self/fd/{fd}/{os.path.basename(path)}")
        f = s.makefile("rb")
        out = []
        for line in request:
            s.sendall(json.dumps(line).encode() + b"\n")
            got = f.readline()
            out.append(json.loads(got) if got.strip() else None)
        f.close()
        return out
    except Exception as e:
        return [f"{type(e).__name__}: {e}"]
    finally:
        os.close(fd)
        s.close()
for path in socks:
    hello = {"v": 1, "op": "hello", "args": {}}
    said["answers"].append([ask(path, [hello, r]) for r in json.load(open(os.environ["ASK"]))])
json.dump(said, open(os.environ["SAID"], "w"))
"""


@pytest.fixture
def container(sb, run_sh):
    """The run's container, as it starts, asks its socket what `container.ask` holds (requests:
    {"op", "args"}); `container.said()` what it found and was answered."""
    import sys
    (sb.tmp / "container.py").write_text(CONTAINER)
    sb.docker(on_start=f'"{sys.executable}" -I "{sb.tmp / "container.py"}"\n')
    sb.env.update(ASK=str(sb.tmp / "ask.json"), SAID=str(sb.tmp / "said.json"))

    class Container:
        @staticmethod
        def ask(requests):
            (sb.tmp / "ask.json").write_text(json.dumps([{"v": 1, **r} for r in requests]))

        @staticmethod
        def said():
            file = sb.tmp / "said.json"
            return json.loads(file.read_text()) if file.exists() else {}
    return Container


def test_ORC_216_the_runs_socket_serves_the_tools_as_service_interface_ops_of_the_container(container, run_sh, service):
    """ORC-216, SVC-15, SVC-26: on the run's socket (the one socket in the directory mounted at
    /run/delegation), hello answers the service interface's hello, listing the tools of ORC-55 as
    ops of the container; `group` answers {"ok": …}."""
    container.ask([{"op": "group", "args": {}}])
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode == 0, done.stderr
    said = container.said()
    assert len(said.get("sockets", [])) == 1, f"SVC-39: the run's directory holds no one socket: {said}"
    [[answers]] = said["answers"]
    assert len(answers) == 2, f"ORC-216: the run's socket answered hello and group with {answers}"
    hello, group = answers
    assert isinstance(hello, dict) and isinstance(hello.get("ok"), dict), f"SVC-15: hello answered {hello}"
    ops = hello["ok"].get("ops") or {}
    assert "group" in ops and "start_session" in ops, f"ORC-216: the tools are no ops on the run's socket: {hello}"
    assert ops["start_session"]["callers"] == ["container"], ops["start_session"]
    assert isinstance(group, dict) and "ok" in group, f"ORC-216: group answered {group}"


def test_ORC_216_delegation_serve_asked_on_the_runs_socket_is_refused(container, run_sh, service):
    """ORC-216, SVC-26, SVC-27: the container (whatever token it sends) may not call delegation_serve:
    refused with the kind `refused`."""
    container.ask([{"op": "delegation_serve", "args": {}, "token": "plugin:orchestrator@abc123.00"}])
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode == 0, done.stderr
    said = container.said()
    assert len(said.get("sockets", [])) == 1, f"SVC-39: the run's directory holds no one socket: {said}"
    answer = said["answers"][0][0][-1]
    assert isinstance(answer, dict) and (answer.get("error") or {}).get("kind") == "refused", \
        f"ORC-216: delegation_serve on the run's socket: {answer}"


def mcp_servers(sb, short_tmp, **env) -> dict:
    """The MCP servers the agent's stage registers with the orchestrator plugin enabled, its run's
    socket there (DELEGATION_DIR), and `env`."""
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    try:
        run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"',
                    DELEGATION_DIR=str(short_tmp), **env).ok()
    finally:
        s.close()
    last = (run.out.splitlines() or [""])[-1].strip()
    return json.loads(last) if last else {}


def test_ORC_102_ORC_02_the_agent_waits_up_to_900_s_for_the_orchestrator_tools(sb, short_tmp):
    """ORC-102, ORC-02: with ORCHESTRATES=1 (ORC-222) the agent's stage registers the MCP server
    `orchestrator` with a 900 s tool timeout."""
    assert mcp_servers(sb, short_tmp, ORCHESTRATES="1")["orchestrator"]["timeout"] == 900_000


@pytest.mark.parametrize("orchestrates", [None, "", "0"], ids=["unset", "empty", "zero"])
def test_ORC_223_without_ORCHESTRATES_1_the_agent_gets_no_orchestrator_mcp_server(sb, short_tmp, orchestrates):
    """ORC-223: the orchestrator plugin enabled for a run that has no ORCHESTRATES=1: its agent's stage
    registers no MCP server `orchestrator`."""
    sb.env.pop("ORCHESTRATES", None)
    env = {} if orchestrates is None else {"ORCHESTRATES": orchestrates}
    assert "orchestrator" not in mcp_servers(sb, short_tmp, **env)


def test_ORC_223_a_run_not_orchestrating_asks_the_service_for_nothing_and_has_no_socket(run_sh, service):
    """ORC-223: the orchestrator plugin enabled for the group's run of a role that does not
    orchestrate the group: the run goes on, its container started, asking the delegation service for
    no socket (no /run/delegation, no run's directory in the service's)."""
    done = run_sh("--group", "test", config=plugin_only())
    assert done.returncode == 0, done.stderr
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"
    assert not [b for b in binds(done) if b.split(":")[1:2] == ["/run/delegation"]], binds(done)
    sockets = [p for p in service.root.rglob("*") if p.is_socket()] if service.root.is_dir() else []
    assert [p for p in sockets if p != service.root / "daemon.sock"] == [], sockets


def test_ORC_223_a_run_not_orchestrating_is_not_stopped_without_the_service(run_sh, short_tmp):
    """ORC-223: the orchestrator plugin enabled, the role not orchestrating, and no delegation service
    answering: the run is not stopped (no ORC-63 refusal), its container started."""
    done = run_sh("--group", "test", config=plugin_only(), SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert done.returncode == 0, done.stderr
    assert SERVICE_UNIT not in done.stderr and DRIVER_UNIT not in done.stderr, done.stderr
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"


def test_ORC_224_ORC_50_a_role_orchestrating_without_the_plugin_runs_the_groups_run_refusing_nothing(run_sh, short_tmp):
    """ORC-224, ORC-50: the role orchestrates the group, the orchestrator plugin not enabled for it,
    no delegation service answering: the group's run starts all the same (nothing refused), its
    container with no /run/delegation, the agent with no orchestrator MCP server."""
    done = run_sh("--group", "test", config=orchestrates_only(), SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert done.returncode == 0, done.stderr
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"
    assert not [b for b in binds(done) if b.split(":")[1:2] == ["/run/delegation"]], binds(done)
