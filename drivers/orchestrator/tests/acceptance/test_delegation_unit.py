"""REQUIREMENTS.md › Plugins › orchestrator › Delegation service (ORC-58, ORC-59, ORC-216) and ›
Services (SVC-02, SVC-10, SVC-15, SVC-27): the delegation service as its systemd user unit starts it
(the command src/services/delegation/service.json gives, run from /, in a HOME as
install.sh leaves it: the environment file and the service key), spoken to on its socket as any
client of the service interface would (acceptance/services.py's Wire)."""
import json
import os
import stat
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.delegation_service import DELEGATION, DRIVER_UNIT, SERVICE_UNIT, needs_split
from acceptance.services import Wire, command, manifest

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

# ORC-55: the orchestrator's tools, each an op of the service on a run's socket (ORC-216).
TOOLS = ["group", "start_session", "list_sessions", "read_session", "send_message", "answer_question",
         "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions", "create_branch",
         "merge_pull_request"]


def hello(d) -> dict:
    with Wire(d.socket) as w:
        said = w.call("hello")
    assert isinstance(said, dict) and isinstance(said.get("ok"), dict), f"SVC-15: hello answered {said}"
    return said["ok"].get("ops") or {}


# --- ORC-58, ORC-59 -------------------------------------------------------------------------------

def test_ORC_58_SVC_02_the_delegation_service_declares_its_own_user_unit_and_the_driver_only_its_own():
    """ORC-58, SVC-02: src/services/delegation/service.json gives the unit's name,
    claude-sandbox-delegation.service, a description and a command in the service's folder; ORC-76: the
    orchestrator driver's manifest declares claude-sandbox-orchestrator.service alone."""
    needs_split()
    found = manifest(DELEGATION[0])
    assert found.get("name") == SERVICE_UNIT, f"ORC-58: {found}"
    assert isinstance(found.get("description"), str) and found["description"].strip(), f"SVC-02: {found}"
    assert isinstance(found.get("command"), str) and found["command"].strip(), f"SVC-02: {found}"
    assert any(str(REPO / "src/services/delegation") in word for word in command(DELEGATION[0])), \
        f"SVC-02: the command is no program of the service's: {command(DELEGATION[0])}"
    units = json.loads((REPO / "drivers/orchestrator/driver.json").read_text())["units"]
    assert [u["name"] for u in units] == [DRIVER_UNIT], f"ORC-76: {units}"


def test_ORC_58_ORC_59_the_unit_serves_on_daemon_sock_in_HOMEs_delegation_directory(delegation_home):
    """ORC-58, ORC-59, SVC-10, SVC-12: started as its user unit, the delegation service listens on
    $HOME/.local/state/claude-sandbox/delegation/daemon.sock (0600, its directory 0700) and answers
    there, with no directory named to it."""
    d = delegation_home.delegation()
    assert d.running(), f"ORC-59: nothing answers at {d.socket}:\n{d.said()}"
    assert stat.S_IMODE(d.socket.lstat().st_mode) == 0o600
    assert stat.S_IMODE(d.socket.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("variable", ["XDG_STATE_HOME", "XDG_RUNTIME_DIR", "TMPDIR", "SANDBOX_DELEGATION_DIR"])
def test_ORC_59_its_directory_is_HOMEs_whatever_the_environment_says(delegation_home, variable):
    """ORC-59: whatever XDG_STATE_HOME, XDG_RUNTIME_DIR, TMPDIR or SANDBOX_DELEGATION_DIR say (a
    systemd unit, a login shell), it serves at HOME's delegation directory, and nowhere they name."""
    elsewhere = delegation_home.path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    d = delegation_home.delegation(**{variable: str(elsewhere)})
    assert d.running(), f"ORC-59: nothing answers at {d.socket} with {variable}={elsewhere}:\n{d.said()}"
    assert not [p for p in elsewhere.rglob("*") if p.is_socket()], f"ORC-59: it listens in {variable}'s {elsewhere}"


def test_ORC_59_no_directory_in_tmp(delegation_home):
    """ORC-59: no /tmp/claude-sandbox-delegation-<uid> of the service's (the place before part 4)."""
    old = Path(f"/tmp/claude-sandbox-delegation-{os.getuid()}")
    sock = old / "service.sock"
    before = sock.exists()
    d = delegation_home.delegation()
    d.running()
    assert before or not sock.exists(), f"ORC-59: it listens at {sock}"
    assert d.answers(), f"ORC-59: nothing answers at {d.socket}:\n{d.said()}"


# --- ORC-216 --------------------------------------------------------------------------------------

def test_ORC_216_its_ops_are_service_interface_ops_delegation_serve_for_a_runs_plugin_and_the_driver(delegation_home):
    """ORC-216, SVC-15, SVC-27: hello lists `delegation_serve`, callable by a plugin of the run and
    by the driver alone, and the run lifecycle ops (open_run, close_run) of the driver."""
    d = delegation_home.delegation()
    assert d.running(), f"ORC-216: nothing answers at {d.socket}:\n{d.said()}"
    ops = hello(d)
    assert "delegation_serve" in ops, f"ORC-216: no op delegation_serve: {sorted(ops)}"
    assert sorted(ops["delegation_serve"]["callers"]) == ["driver", "plugin"], ops["delegation_serve"]
    for op in ("open_run", "close_run"):
        assert op in ops and ops[op]["callers"] == ["driver"], f"SVC-34: {op}: {ops.get(op)}"


def test_ORC_216_the_tools_are_ops_of_the_runs_container_alone(delegation_home):
    """ORC-216, ORC-55, SVC-26: each of the orchestrator's tools is an op only `container@<run>` (a
    request on the run's socket) may call."""
    d = delegation_home.delegation()
    assert d.running(), f"ORC-216: nothing answers at {d.socket}:\n{d.said()}"
    ops = hello(d)
    missing = [t for t in TOOLS if t not in ops]
    assert not missing, f"ORC-216: the tools {missing} are no ops of the service: {sorted(ops)}"
    for tool in TOOLS:
        assert ops[tool]["callers"] == ["container"], f"ORC-216: {tool} callable by {ops[tool]['callers']}"


@pytest.mark.parametrize("tool", ["group", "list_sessions"])
def test_ORC_216_a_tool_called_by_the_driver_on_the_daemons_socket_is_refused(delegation_home, tool):
    """ORC-216, SVC-27: a tool asked on the service's own socket (the driver, no token) is refused
    with the kind `refused`, naming the caller and the op; the connection goes on serving."""
    d = delegation_home.delegation()
    assert d.running(), f"ORC-216: nothing answers at {d.socket}:\n{d.said()}"
    with Wire(d.socket) as w:
        assert "ok" in (w.call("hello") or {})
        said = w.call(tool)
        assert isinstance(said, dict) and isinstance(said.get("error"), dict), f"ORC-216: {tool} answered {said}"
        assert said["error"].get("kind") == "refused", said
        assert "driver" in said["error"].get("message", "") and tool in said["error"].get("message", ""), said
        assert w.call("ping") == {"ok": "pong"}
