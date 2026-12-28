"""STO-14 (and with it STO-01..STO-03): `tests/unit/test_architecture.py` fails on host code that reaches a service's
state but through the storage port (ARCHITECTURE.md, rules 34 and 38 to 40), naming the file and the line.

Read through the check itself, as test_layers.py reads SVC-68 and RTM-06: a copy of this checkout (architecture.py)
with stand-ins, and the check run on it. Two copies, made once for the module:
- BREAKING: every stand-in below with its breaking line;
- ALLOWED: the same stand-ins, each with a line in its place that does the like and may (same files, same line
  numbers), and what STO-14 does not check: a comment, a docstring and test code that name all of it.
The check passes on ALLOWED, so what it fails on in BREAKING is those lines."""
from __future__ import annotations

import pytest

from acceptance import architecture as arch

PORT = "from orchestration.host import storage"
HOME = 'os.path.expanduser("~/.local/state/claude-sandbox/%s")'
PLACE = 'Path.home() / ".local/state/claude-sandbox/%s"'
WIRE = 'from services.interface import wire; '  # a service's way to its own directory, wire.directory(<service>)
HARMLESS = "str(target)"  # a place named, and nothing of the home looked at (USR-01)

# {id: (the stand-in's file, its breaking line, the line in its place that may)}
STAND_INS = {
    # host code outside layer 3 that uses the port
    "plugin-uses-the-port": ("plugins/sto14-a/host/reach.py", PORT, HARMLESS),
    "agent-uses-the-port": ("agents/sto14-agent/host/reach_a.py", PORT, HARMLESS),
    "driver-interface-uses-the-port": ("src/interfaces/driver/host/stand_in_a.py", PORT, HARMLESS),
    "service-client-uses-the-port": ("src/interfaces/service/host/stand_in_a.py", PORT, HARMLESS),
    "driver-uses-the-port": ("drivers/web/infra/stand_in_a.py", PORT, HARMLESS),
    # host code outside the port that uses its backend
    "service-uses-the-backend": ("src/services/agent/host/stand_in_a.py", "from storage import files", PORT),
    "service-names-the-backend": ("src/services/agent/host/stand_in_b.py", PORT + '; storage.Storage.over("files", "agent", {})',
                                  PORT + '; storage.Storage("agent", {"homes": ("record", 1)})'),
    "driver-interface-uses-the-backend": ("src/interfaces/driver/host/stand_in_b.py", "from storage import files", HARMLESS),
    "layer-2-beside-the-port-uses-the-backend": ("src/orchestration/host/stand_in_a.py", "from storage import files", HARMLESS),
    # a service that opens another's namespace
    "service-opens-anothers-namespace": ("src/services/poll/host/stand_in_a.py", PORT + '; storage.Storage("agent", {"homes": ("record", 1)})',
                                         PORT + '; storage.Storage("poll", {"homes": ("record", 1)})'),
    "service-opens-anothers-namespace-by-name": ("src/services/credentials/host/stand_in_a.py",
                                                 "from orchestration.host.storage import Storage; Storage(service=\"plugin-data\", collections={})",
                                                 "from orchestration.host.storage import Storage; Storage(service=\"credentials\", collections={})"),
    # a service's module that reaches a file of its state, or another's; in its place, one of its working files
    "service-reads-a-state-file": ("src/services/agent/host/stand_in_c.py", f"open({HOME % 'agent/runs/a/home.json'}).read()",
                                   f"open({HOME % 'agent/homes/claude/0a1b2c/settings.json'}).read()"),
    "service-reads-text": ("src/services/sandbox/host/stand_in_a.py", f"({PLACE % 'sessions/0a1b2c3d/state.json'}).read_text()",
                           f"({PLACE % 'sessions/0a1b2c3d/log'}).read_text()"),
    # what the user has entered (CFG-29, AUTH-37, AGS-08): kept through the port alone, by the service that keeps it alone
    "service-reads-the-settings-past-the-port": ("src/services/sandbox/host/stand_in_e.py", f"open({HOME % 'sessions/settings/system.json'}).read()", f"open({HOME % 'sessions/0a1b2c3d/log'}).read()"),
    "service-opens-the-signing-keys-namespace": ("src/services/sandbox/host/stand_in_f.py", PORT + '; storage.Storage("credentials", {"signing": ("record", 1)})',
                                                 PORT + '; storage.Storage("sandbox", {"settings": ("record", 1)})'),
    "driver-interface-opens-the-logins": ("src/interfaces/driver/host/stand_in_f.py", PORT + '; storage.Storage("agent", {"logins": ("blob", 1)})', HARMLESS),
    "service-lists": ("src/services/plugin_data/host/stand_in_a.py", f"os.listdir({HOME % 'plugin-data/plugins/keeper'})",
                      f"os.listdir({HOME % 'plugin-data/files/keeper'})"),
    "service-globs": ("src/services/sandbox/host/stand_in_b.py", f'sorted(({PLACE % "runs"}).glob("*.json"))',
                      f'sorted(({PLACE % "sessions/runs/a/sockets"}).glob("*"))'),
    "service-writes": ("src/services/credentials/host/stand_in_b.py", f'open({HOME % "credentials/runs/a/run.json"}, "w").close()',
                       f'open({HOME % "credentials/runs/a/credentials/token"}, "w").close()'),
    "service-writes-text": ("src/services/sandbox/host/stand_in_c.py", f'({PLACE % "sessions/offers.json"}).write_text("x")', HARMLESS),
    "service-renames": ("src/services/plugin_data/host/stand_in_b.py", f"os.replace({HOME % 'plugin-data/plugins/keeper/a'}, {HOME % 'plugin-data/plugins/keeper/b'})",
                        f"os.replace({HOME % 'plugin-data/files/keeper/a'}, {HOME % 'plugin-data/files/keeper/b'})"),
    "service-removes": ("src/services/sandbox/host/stand_in_d.py", f"os.unlink({HOME % 'sessions/runs/a/tied.json'})",
                        f"os.unlink({HOME % 'sessions/runs/a/sockets/x/socket'})"),
    "service-reads-by-its-directory": ("src/services/credentials/host/stand_in_c.py",
                                       WIRE + '(wire.directory("credentials") / "runs" / "a" / "run.json").read_text()',
                                       WIRE + '(wire.directory("credentials") / "runs" / "a" / "credentials" / "token").read_text()'),
    # the credential proxy has no working file (SVC-12: its routes are reached over tunnels, and it makes no directory for them): its own directory is no other than any here
    "service-without-working-files-writes": ("src/services/credproxy/host/stand_in_a.py", WIRE + '(wire.directory("credproxy") / "runs" / "a" / "0" / "routes").write_text("x")', HARMLESS),
    # a driver, the driver interface, a plugin or an agent that names a place there, the file of a token among them, which the service interface alone reads (SEC-100)
    "driver-interface-names-the-records": ("src/interfaces/driver/host/stand_in_c.py", PLACE % "runs/0a1b2c.json", HARMLESS),
    "driver-interface-names-the-key": ("src/interfaces/driver/host/stand_in_d.py", PLACE % "service.key", HARMLESS),
    "driver-names-the-offers": ("drivers/web/infra/stand_in_b.py", PLACE % "sessions/offers.json", HARMLESS),
    "driver-names-its-token": ("drivers/web/infra/stand_in_c.py", PLACE % "driver.token", HARMLESS),
    "driver-interface-names-the-executors-token": ("src/interfaces/driver/host/stand_in_e.py", PLACE % "executor.token", HARMLESS),
    "driver-names-a-session": ("drivers/orchestrator/stand_in_a.py", f"print({HOME % 'sessions/0a1b2c3d/state.json'})",
                               HARMLESS),
    "plugin-names-its-entries": ("plugins/sto14-b/host/reach.py", f"print({HOME % 'plugin-data/plugins/sto14-b/key'})",
                                 HARMLESS),
    "agent-names-an-open-run": ("agents/sto14-agent/host/reach_b.py", PLACE % "agent/runs/a/run.json", HARMLESS),
}

# What STO-14 does not check: comments, docstrings, test code.
UNCHECKED = '''"""Kept at ~/.local/state/claude-sandbox/runs/<RUN_ID>.json by `from storage import files`."""


def main():
    """~/.local/state/claude-sandbox/sessions/offers.json, through orchestration.host.storage."""
    # ~/.local/state/claude-sandbox/sessions/0a1b2c3d/state.json
    return None
'''
TEST_CODE = '''from pathlib import Path


def test_x():
    assert not (Path.home() / ".local/state/claude-sandbox/runs/0a1b2c.json").exists()
'''


def build(root, breaking: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`: {id: where its line is}."""
    placed = {}
    for key, (rel, line, instead) in STAND_INS.items():
        kind, name, *_ = rel.split("/")
        if kind == "plugins":
            arch.plugin(root, name, "pass")
        elif kind == "agents":
            arch.agent(root, name, "pass")
        placed[key] = arch.module(root, rel, line if breaking else instead)
    arch.plugin(root, "sto14-unchecked", "pass")
    arch.write(root / "plugins/sto14-unchecked/host/reach.py", UNCHECKED)
    arch.write(root / "plugins/sto14-unchecked/tests/unit/test_reach.py", TEST_CODE)
    return placed


@pytest.fixture(scope="module")
def allowed(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("allowed"))
    return build(root, breaking=False), arch.run_check(root)


@pytest.fixture(scope="module")
def breaking(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("breaking"))
    return build(root, breaking=True), arch.run_check(root)


def test_STO_14_the_check_passes_on_a_services_own_namespace_and_its_working_files(allowed):
    """STO-14: a service that opens its own namespace and reaches its working files, and comments, docstrings and test code that name all the
    rest, pass the check."""
    _, verdict = allowed
    assert verdict.code == 0, verdict.out[-6000:]


@pytest.mark.parametrize("key", STAND_INS)
def test_STO_14_host_code_that_reaches_state_past_the_port_fails_the_check_naming_the_file_and_the_line(key, breaking):
    """STO-14: host code outside layer 3 that uses the port, outside the port that uses its backend; a service that
    opens another's namespace, or reads, lists, writes, renames or removes a file under claude-sandbox that is no
    working file of its own; a driver, the driver interface, a plugin or an agent that names a place there, the
    service key and the driver's and the stack's executor's tokens among them: the check fails, naming the file and the line."""
    placed, verdict = breaking
    where, line = placed[key], STAND_INS[key][1]
    assert verdict.code != 0, f"STO-14: the check passes, though {where.path}:{where.line} has `{line}`"
    assert verdict.names(where.path, where.line), (
        f"STO-14: the check does not name {where.path}:{where.line} (`{line}`):\n"
        + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])
