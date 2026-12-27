"""The contract checks of stage 3 (REQUIREMENTS.md › Services, SECURITY.md › Services): what `tests/unit/test_architecture.py`
fails on, naming the file and the line, and `tests/unit/test_manifests.py`, naming the manifests:

    SVC-82   a process ID that crosses from one component to another, or is looked up or signalled by one it was given
    SVC-83   a driver, or what of the driver interface it imports, that loads or starts plugin or agent code, or a service
    SVC-84   a service's port, CLAUDE_SANDBOX_SERVICES or a daemon.sock named outside the service interface
    SVC-88   a path of the host as a mount's source, a unix socket with a path or a name, `systemd-run`, and a process that outlives
             the call of a plugin's or an agent's that started it
    SEC-101  the service key's file named, or a token made, by anyone but the services and root's program
    SVC-73   a service's manifest without a port of its own from 1024 to 32767

Read through the check itself, as test_storage_layers.py reads STO-14: a copy of this checkout (architecture.py)
with stand-ins, and the check run on it. Two copies, made once for the module:
- BREAKING: every stand-in below with its breaking line;
- ALLOWED: the same stand-ins, each with a line in its place that does the like and may (same files, same line
  numbers), and what these requirements do not check: a comment, a docstring and test code that name all of it.
The check passes on ALLOWED, so what it fails on in BREAKING is those lines."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from acceptance import architecture as arch
from acceptance.services import PORTS, data_folder

HARMLESS = "target.exists()"
CLIENT = 'from interfaces.service.host.client import Client; Client("agent").call('
SERVICE = "from services.interface.server import Service; "
FILE = 'open(os.path.expanduser("~/.local/state/claude-sandbox/agent/homes/claude/0a1b2c/owner"), "w").write(%s)'

# A supervisor's scan (SVC-82): its own descendants looked up under /proc, and signalled; and what may stand in its place.
SCAN = '[p for p in Path("/proc").glob("[0-9]*/stat") if p.read_text().rsplit(")", 1)[1].split()[1] == str(os.getpid())]'
SIGNALLED = f"[os.kill(int(p.parent.name), 9) for p in {SCAN}]"
OWN = 'Path("/proc/self/stat").read_text()'
SUPERVISORS = "src/interfaces/plugin/host/api.py"  # one of the two modules that hold supervisors; the other is the executor

# {id: (the stand-in's file, or "plugin" for a plugin's own plugin.py start(run), or "+" and
# a file of the checkout's own that it is appended to; its breaking line, the line in its place)}
STAND_INS = {
    # SVC-82: a process ID
    "SVC-82-an-ops-argument": ("src/services/agent/host/stand_in_a.py",
                               SERVICE + 'Service("agent").op("look", args={"run": "string", "pid": "integer"}, callers=("driver",))',
                               SERVICE + 'Service("agent").op("look", args={"run": "string", "size": "integer"}, callers=("driver",))'),
    "SVC-82-in-a-request": ("src/interfaces/driver/host/stand_in_a.py", CLIENT + '"open_run", run="a", owner=os.getpid())',
                            CLIENT + '"open_run", run="a", owner=os.getuid())'),
    "SVC-82-another-processs-in-a-request": ("src/interfaces/driver/host/stand_in_b.py",
                                             CLIENT + '"note", run="a", owner=subprocess.Popen(["true"]).pid)',
                                             CLIENT + '"note", run="a", owner=subprocess.Popen(["true"]).wait())'),
    "SVC-82-in-a-record": ("src/interfaces/driver/host/stand_in_c.py",
                           CLIENT + '"records", op="record.put", args={"value": {"owner": os.getpid()}})',
                           CLIENT + '"records", op="record.put", args={"value": {"owner": os.getuid()}})'),
    "SVC-82-in-an-entry": ("plugin", 'run.data.put("run", "broker", str(os.getpid()))', 'run.data.put("run", "broker", str(os.getuid()))'),
    "SVC-82-in-a-file": ("src/services/agent/host/stand_in_b.py", FILE % "str(os.getpid())", FILE % "str(os.getuid())"),
    "SVC-82-in-an-argument": ("plugin", 'subprocess.run([sys.executable, "tidy.py", "--owner", str(os.getpid())])',
                              'subprocess.run([sys.executable, "tidy.py", "--owner", str(os.getuid())])'),
    "SVC-82-in-a-variable": ("drivers/web/infra/stand_in_a.py", 'subprocess.Popen(["true"], env={"OWNER": str(os.getpid())})',
                             'subprocess.Popen(["true"], env={"OWNER": str(os.getuid())})'),
    "SVC-82-proc-by-an-id-given": ("plugin", 'open(f"/proc/{os.environ[\'OWNER\']}/stat").read()', 'open("/proc/self/stat").read()'),
    "SVC-82-proc-by-an-id-found": ("plugin", '[open(f"/proc/{p}/cmdline").read() for p in os.listdir("/proc") if p.isdigit()]',
                                   'open("/proc/uptime").read()'),
    "SVC-82-a-signal-to-an-id-given": ("drivers/orchestrator/stand_in_a.py", 'os.kill(int(os.environ["OWNER"]), 15)',
                                       'subprocess.Popen(["sleep", "9"]).send_signal(15)'),
    "SVC-82-a-look-by-a-signal": ("src/services/sandbox/host/stand_in_a.py", "os.kill(int(target.name), 0)",
                                  'subprocess.Popen(["sleep", "9"]).kill()'),
    # SVC-82: a supervisor's scan of its own descendants, in any module that ARCHITECTURE.md does not name as supervisors'
    "SVC-82-a-scan-of-its-own-beside-the-executor": ("src/interfaces/driver/host/stand_in_supervisor.py", SCAN, OWN),
    "SVC-82-a-scan-of-its-own-beside-the-plugin-api": ("src/interfaces/plugin/host/stand_in_supervisor.py", SCAN, OWN),
    "SVC-82-a-scan-of-its-own-in-the-agent-interface": ("src/interfaces/agent/host/stand_in_supervisor.py", SCAN, OWN),
    "SVC-82-a-scan-of-its-own-in-a-service": ("src/services/sandbox/host/stand_in_supervisor.py", SCAN, OWN),
    "SVC-82-a-scan-of-its-own-in-a-driver": ("drivers/orchestrator/stand_in_supervisor.py", SCAN, OWN),
    "SVC-82-a-scan-of-its-own-in-a-plugin": ("plugin", SCAN, OWN),
    "SVC-82-its-own-signalled-in-the-driver-interface": ("src/interfaces/driver/host/stand_in_signaller.py", SIGNALLED,
                                                         'subprocess.Popen(["sleep", "9"]).terminate()'),
    # and what a supervisor's module may not do either: hand a process ID to another process
    "SVC-82-handed-on-by-a-supervisors-module": (f"+{SUPERVISORS}", CLIENT + '"note", run="a", owner=os.getpid())',
                                                 CLIENT + '"note", run="a", owner=os.getuid())'),
    # SVC-83: plugin and agent code (what a driver imports: DRAGGED, below)
    "SVC-83-loaded-by-what-a-driver-imports": ("src/interfaces/driver/host/stand_in_load.py",
                                               "from interfaces.plugin.host import api; api.load(None, None)",
                                               "from interfaces.plugin.host import plugins; plugins.plugin_root()"),
    "SVC-83-loaded-through-another-module": ("src/interfaces/driver/host/stand_in_deeper.py",
                                             "from interfaces.agent.host import agents; agents.load(None)",
                                             "from interfaces.agent.host import agents; agents.agent_root()"),
    "SVC-83-a-plugins-program-started": ("src/interfaces/driver/host/stand_in_start.py",
                                         'from interfaces.plugin.host import plugins; subprocess.run([str(plugins.plugin_root() / "x" / "suggest")])',
                                         "from interfaces.plugin.host import plugins; subprocess.run([\"true\"])"),
    "SVC-83-an-agents-command-started": ("src/interfaces/driver/host/stand_in_command.py",
                                         'import json; subprocess.run(json.loads(target.read_text())["signIn"], check=False)',
                                         'import json; print(json.loads(target.read_text())["signIn"])'),
    "SVC-83-loaded-by-a-driver": ("drivers/web/infra/stand_in_b.py", 'import runpy; runpy.run_path(str(target / "agent.py"))',
                                  "import runpy; runpy.run_path(str(target / \"own.py\"))"),
    "SVC-83-loaded-by-a-service": ("src/services/poll/host/stand_in_a.py", 'import runpy; runpy.run_path(str(target / "plugin.py"))',
                                   "import runpy; runpy.run_path(str(target / \"own.py\"))"),
    "SVC-83-started-by-a-service": ("src/services/credentials/host/stand_in_a.py", 'subprocess.run(["python3", str(target / "plugin.py")])',
                                    'subprocess.run(["true"])'),
    # SVC-84: a service's address
    "SVC-84-a-port-of-a-driver": ("drivers/web/infra/stand_in_c.py", 'print("127.0.0.1:17816")', 'print("127.0.0.1:8787")'),
    "SVC-84-a-port-of-a-plugin": ("plugin", 'import socket; socket.create_connection(("127.0.0.1", 17810))',
                                  'import socket; socket.create_connection(("127.0.0.1", 8787))'),
    "SVC-84-the-variable": ("src/interfaces/driver/host/stand_in_d.py", 'os.environ.get("CLAUDE_SANDBOX_SERVICES")',
                            'os.environ.get("SANDBOX_SETTINGS_DIR")'),
    "SVC-84-a-daemon-sock": ("drivers/orchestrator/stand_in_b.py", 'print("daemon.sock")', 'print("daemon")'),
    "SVC-84-a-daemon-sock-of-a-service": ("src/services/agent/host/stand_in_c.py", 'print("daemon.sock")', 'print("daemon")'),
    # SEC-101: the service key
    "SEC-101-the-keys-file-in-the-driver-interface": ("src/interfaces/driver/host/stand_in_e.py", 'print("service.key")',
                                                      'print("driver.token")'),
    "SEC-101-the-keys-file-in-what-install.sh-runs": ("+src/interfaces/driver/host/installer.py", 'print("service.key")', 'print("other.key")'),
    "SEC-101-the-keys-file-in-run.sh": ("+drivers/cli/main.py", 'print("service.key")', 'print("other.key")'),
    "SEC-101-a-token-made-in-what-install.sh-runs": ("src/orchestration/host/stand_in_sign.py", 'from services.interface import wire; wire.sign("executor", b"k")', 'from services.interface import wire; wire.encode("executor")'),
    "SEC-101-the-keys-file-in-the-service-client": ("src/interfaces/service/host/stand_in_a.py", 'print("service.key")', 'print("other.key")'),
    "SEC-101-the-keys-file-in-a-plugin": ("plugin", 'print("service.key")', 'print("other.key")'),
    "SEC-101-a-token-made-in-the-service-client": ("src/interfaces/service/host/stand_in_b.py",
                                                   'from services.interface import wire; wire.sign("driver", b"k")',
                                                   'from services.interface import wire; wire.encode("driver")'),
}

VOLUME, OF_THE_HOST = '{"source": {"volume": "plugin/p/0a1b2c/data"}, "target": "/m"}', '{"source": {"host_path": "/etc"}, "target": "/m"}'
PAIR = "import socket; socket.socketpair()"  # between a process and its own child: it has neither a path nor a name
WAITED = 'subprocess.run(["sleep", "9"])'
# SVC-88, as STAND_INS; "agent": an agent's own agent.py start(run); "plugins/<name>/…": a module of that plugin's host code.
NO_WAY_PAST = {
    # a path of the host as a mount's source, by the port's field of before and as the broker takes it
    "SVC-88-a-path-mounted-by-a-service": ("src/services/sandbox/host/stand_in_mount.py", f"print([{OF_THE_HOST}])", f"print([{VOLUME}])"),
    "SVC-88-a-path-mounted-beside-the-adapter": ("src/orchestration/host/stand_in_mount.py", f"print([{OF_THE_HOST}])", f"print([{VOLUME}])"),
    "SVC-88-a-path-mounted-by-the-driver-interface": ("src/interfaces/driver/host/stand_in_mount.py", f"print([{OF_THE_HOST}])", f"print([{VOLUME}])"),
    "SVC-88-a-path-mounted-by-a-plugin": ("plugin", f'run.register_container({{"name": "x", "image": "y", "mounts": [{OF_THE_HOST}]}})',
                                          f'run.register_container({{"name": "x", "image": "y", "mounts": [{VOLUME}]}})'),
    "SVC-88-a-path-as-it-is-mounted-by-a-plugin": ("plugin", 'run.register_container({"name": "x", "image": "y", "mounts": [{"source": "/etc", "target": "/m"}]})',
                                                   'run.register_container({"name": "x", "image": "y", "mounts": [{"source": {"secret": "sandbox/x"}, "target": "/m"}]})'),
    "SVC-88-a-path-mounted-by-an-agent": ("agent", f'run.runtime("workload.run", {{"name": "x", "image": "y", "mounts": [{OF_THE_HOST}]}})',
                                          f'run.runtime("workload.run", {{"name": "x", "image": "y", "mounts": [{VOLUME}]}})'),
    # a unix socket that has a path or a name
    "SVC-88-a-socket-bound-by-a-service": ("src/services/sandbox/host/stand_in_socket.py", "import socket; socket.socket(socket.AF_UNIX).bind(str(target))", PAIR),
    "SVC-88-a-socket-that-has-a-name-alone": ("src/services/agent/host/stand_in_socket.py", 'import socket; socket.socket(socket.AF_UNIX).bind("\\0of-the-sandbox")', PAIR),
    "SVC-88-a-socket-connected-to-by-a-driver": ("drivers/web/infra/stand_in_socket.py", "import socket; socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).connect(str(target))", PAIR),
    "SVC-88-a-socket-connected-to-by-the-driver-interface": ("src/interfaces/driver/host/stand_in_socket.py", "from socket import AF_UNIX, socket; socket(AF_UNIX).connect(str(target))", PAIR),
    "SVC-88-a-server-on-a-socket-of-a-plugins": ("plugin", "import socketserver; socketserver.UnixStreamServer(str(target), None)", PAIR),
    "SVC-88-a-server-on-a-socket-of-an-agents": ("agent", 'import asyncio; asyncio.start_unix_server(print, str(target))', PAIR),
    # systemd-run
    "SVC-88-systemd-run-by-a-service": ("src/services/sandbox/host/stand_in_unit.py", 'subprocess.run(["systemd-run", "--user", "true"])', 'subprocess.run(["true"])'),
    "SVC-88-systemd-run-by-its-path-in-the-driver-interface": ("src/interfaces/driver/host/stand_in_unit.py", 'subprocess.run(["/usr/bin/systemd-run", "--user", "--scope", "true"])', 'subprocess.run(["true"])'),
    "SVC-88-systemd-run-in-a-drivers-place": ("drivers/orchestrator/stand_in_unit.py", 'os.execvp("systemd-run", ["systemd-run", "--user", "true"])', 'os.execvp("true", ["true"])'),
    "SVC-88-systemd-run-by-a-plugin": ("plugin", 'subprocess.run(["systemd-run", "--user", "true"])', 'subprocess.run(["true"])'),
    # a plugin's or an agent's process that the function that starts it does not wait for
    "SVC-88-a-process-a-plugin-leaves-behind": ("plugin", 'subprocess.Popen(["sleep", "9"], start_new_session=True)', 'subprocess.Popen(["sleep", "9"], start_new_session=True).wait()'),
    "SVC-88-a-process-that-has-a-name-and-is-left": ("plugin", 'left = subprocess.Popen(["sleep", "9"]); print(left.args)', 'left = subprocess.Popen(["sleep", "9"]); left.wait()'),
    "SVC-88-a-process-left-by-a-plugins-module": ("plugins/svc88-module/host/work.py", 'subprocess.Popen(["sleep", "9"])', 'subprocess.Popen(["sleep", "9"]).communicate()'),
    "SVC-88-a-process-an-agent-leaves-behind": ("agent", 'import subprocess; subprocess.Popen(["sleep", "9"])', f"import subprocess; {WAITED}"),
    "SVC-88-a-process-spawned-and-left": ("plugin", 'os.spawnlp(os.P_NOWAIT, "sleep", "sleep", "9")', 'run.start_process("work", ["./work.py"])'),
}
assert not set(NO_WAY_PAST) & set(STAND_INS)
# What makes a driver import the driver interface's stand-ins, in both copies: SVC-83 holds what a driver imports.
DRAGGED = ("load", "through", "start", "command")
THROUGH = '"""A stand-in that imports another (SVC-83)."""\nfrom . import stand_in_deeper  # noqa: F401\n'

UNCHECKED = '''"""At 127.0.0.1:17810 by CLAUDE_SANDBOX_SERVICES, once a daemon.sock; its token under service.key, its pid no more. {"source": {"host_path": "/etc"}}."""


def main():
    """os.kill(int(os.environ["OWNER"]), 15), wire.sign("driver", b"k"), plugin.py, systemd-run --user true, socket.AF_UNIX"""
    # 17816, CLAUDE_SANDBOX_SERVICES, daemon.sock, service.key, os.getpid(); socket.socket(socket.AF_UNIX).bind("/x"); systemd-run; subprocess.Popen(["sleep", "9"])
    return None
'''
TEST_CODE = '''import os
import socket
import subprocess
from pathlib import Path


def test_x():
    os.kill(int(os.environ.get("OWNER") or os.getpid()), 0)
    assert not Path("/proc/17810/daemon.sock").exists() and os.environ.get("CLAUDE_SANDBOX_SERVICES") != "service.key"


def test_y(tmp_path):
    subprocess.Popen(["systemd-run", "--user", "true"])
    socket.socket(socket.AF_UNIX).bind(str(tmp_path / "s"))
    assert {"source": {"host_path": "/etc"}, "target": "/m"}
'''


def build(root, breaking: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`: {id: where its line is}."""
    placed = {}
    arch.plugin(root, "svc88-module", "pass")
    for key, (rel, line, instead) in {**STAND_INS, **NO_WAY_PAST}.items():
        said = line if breaking else instead
        placed[key] = arch.plugin(root, f"stage3-{key.lower()}", said) if rel == "plugin" else arch.agent(root, f"stage4-{key.lower()}", said) if rel == "agent" else \
            arch.append(root, rel[1:], said) if rel.startswith("+") else arch.module(root, rel, said)
    arch.write(root / "src/interfaces/driver/host/stand_in_through.py", THROUGH)
    arch.write(root / "drivers/web/infra/stand_in_imports.py", '"""A stand-in of a driver that imports them (SVC-83)."""\n' + "".join(
        f"from interfaces.driver.host import stand_in_{name}  # noqa: F401\n" for name in DRAGGED))
    arch.plugin(root, "stage3-unchecked", "pass")
    arch.write(root / "plugins/stage3-unchecked/host/reach.py", UNCHECKED)
    arch.write(root / "plugins/stage3-unchecked/tests/unit/test_reach.py", TEST_CODE)
    return placed


@pytest.fixture(scope="module")
def allowed(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("allowed"))
    return build(root, breaking=False), arch.run_check(root)


@pytest.fixture(scope="module")
def breaking(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("breaking"))
    return build(root, breaking=True), arch.run_check(root)


def test_SVC_82_SVC_83_SVC_84_SVC_88_SEC_101_the_check_passes_on_the_like_that_may_and_on_comments_and_tests(allowed):
    """SVC-82, SVC-83, SVC-84, SVC-88, SEC-101: a process its own starter ends, its own entry of /proc, a manifest read, another
    address, the driver's own token, a volume mounted, a pair of sockets, a process waited for, run.start_process, and comments, docstrings and test code that name all the rest, pass the check."""
    _, verdict = allowed
    assert verdict.code == 0, verdict.out[-6000:]


@pytest.mark.parametrize("key", STAND_INS)
def test_SVC_82_SVC_83_SVC_84_SEC_101_the_check_fails_naming_the_file_and_the_line(key, breaking):
    """SVC-82: an op's argument that is a process ID; one handed on in a request, a record, an entry, a file, an argument
    or a variable; /proc looked up, or a signal sent, by one given or found, its own descendants among them in any module
    but the two that hold supervisors (executor.py, api.py), which may hand no process ID on either. SVC-83: a plugin.py or an agent.py loaded,
    or a program or a declared command of theirs started, by a driver, by a module of the driver interface a driver
    imports (directly or through another) or by a service. SVC-84: a service's port, CLAUDE_SANDBOX_SERVICES, a connection
    to a service, a daemon.sock, outside the service interface. SEC-101: the service key's file, or a token made, but
    by a service: in what install.sh runs and in run.sh too, since root's program alone makes them (STK-29). Each fails the check, which names the file and the line."""
    placed, verdict = breaking
    where, line = placed[key], STAND_INS[key][1]
    assert verdict.code != 0, f"{key}: the check passes, though {where.path}:{where.line} has `{line}`"
    assert verdict.names(where.path, where.line), (
        f"{key}: the check does not name {where.path}:{where.line} (`{line}`):\n"
        + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])


@pytest.mark.parametrize("key", NO_WAY_PAST)
def test_SVC_88_the_check_fails_on_what_would_cross_a_containers_boundary_naming_the_file_and_the_line(key, breaking):
    """SVC-88: a path of the host as a mount's source, a unix socket made, bound or connected to that has a path or a name, or `systemd-run`, in a service, layer 2 beside the Docker adapter, the driver interface, a driver, a plugin or an
    agent; and a process that a plugin's or an agent's function starts and does not wait for: the check fails, naming the file and the line."""
    placed, verdict = breaking
    where, line = placed[key], NO_WAY_PAST[key][1]
    assert verdict.code != 0, f"{key}: the check passes, though {where.path}:{where.line} has `{line}`"
    assert verdict.names(where.path, where.line), (
        f"{key}: the check does not name {where.path}:{where.line} (`{line}`):\n" + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])


# --- SVC-73 ----------------------------------------------------------------------------------------------------

FOLDERS = {name: name for name in PORTS} | {"plugin-data": data_folder()}
# {id: (the ports in place of the manifests' own, None for none; the manifests the check must name)}
WRONG = {
    "none": ({"agent": None}, ["agent"]),
    "below-1024": ({"agent": 1023}, ["agent"]),
    "of-the-kernels-for-outgoing-connections": ({"agent": 32768}, ["agent"]),
    "a-text": ({"agent": "17811"}, ["agent"]),
    "one-twice": ({"agent": PORTS["poll"]}, ["agent", "poll"]),
}


@pytest.fixture(scope="module")
def manifests(tmp_path_factory):
    """`manifests({service: port})`: tests/unit/test_manifests.py run in a copy of this checkout whose services' manifests
    declare the ports of ARCHITECTURE.md but for those given: (its exit status, what it printed)."""
    root = arch.copy_checkout(tmp_path_factory.mktemp("manifests"))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)  # the check reads the scripts' modes in git too

    def run(ports: dict):
        for name, folder in FOLDERS.items():
            file = root / "src/services" / folder / "service.json"
            found = {**json.loads(file.read_text()), "port": {**PORTS, **ports}[name]}
            file.write_text(json.dumps({k: v for k, v in found.items() if v is not None}, indent=2) + "\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider",
                               "tests/unit/test_manifests.py"], cwd=root, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=300)
        return done.returncode, done.stdout + done.stderr
    return run


def test_SVC_73_the_manifests_check_passes_where_each_service_declares_a_port_of_its_own(manifests):
    """SVC-73: a port from 1024 to 32767 in each service.json (`port`), no two the same, the ends of the range too."""
    for ports in ({}, {"agent": 1024, "poll": 32767}):
        status, said = manifests(ports)
        assert status == 0, said[-4000:]


@pytest.mark.parametrize("how", WRONG)
def test_SVC_73_the_manifests_check_fails_on_a_missing_a_wrong_and_a_doubled_port_naming_the_manifests(manifests, how):
    """SVC-73: no port, one out of the range or no number, and one two services declare: the check fails, naming the
    manifests (src/services/<name>/service.json)."""
    ports, named = WRONG[how]
    status, said = manifests(ports)
    assert status != 0, f"SVC-73: the check passes with {ports}"
    missing = [n for n in named if f"src/services/{FOLDERS[n]}/service.json" not in said]
    assert not missing, f"SVC-73: the check does not name the manifests of {missing}:\n{said[-3000:]}"
