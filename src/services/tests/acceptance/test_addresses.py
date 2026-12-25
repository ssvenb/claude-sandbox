"""Acceptance tests of REQUIREMENTS.md › Services › Service daemons: where a service listens (SVC-71, SVC-74, SVC-10, SVC-12, LOG-17; where
its callers look for it: SVC-71, SVC-72 in src/interfaces' test_service_client_faults.py) and SECURITY.md's SEC-96, through each service's daemon, started as its container starts
it (acceptance/services.py), and what it listens on, as the kernel lists it (/proc/net/tcp). Its container's published port, and the networks it is on:
tests/acceptance/test_stack.py."""
import os
import re
import socket
import stat
import time
from pathlib import Path

import pytest

from acceptance.services import (ADDRESSES, BLOCKS, ENVIRONMENT, PORTS, STATE, Daemon, address_of, alive, data_folder, drop_block, manifest,
                                 new_block, prepare, reachable, shown, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

# Each service's name (SVC-71): its folder in src/services/ (SVC-02), its directory's name (SVC-10).
SERVICES = {"sandbox": ("sandbox", "sessions"), "agent": ("agent", "agent"), "credentials": ("credentials", "credentials"),
            "plugin-data": (data_folder(), "plugin-data"), "credproxy": ("credproxy", "credproxy"),
            "delegation": ("delegation", "delegation"), "poll": ("poll", "poll")}


def service(home, name: str, env: dict | None = None) -> Daemon:
    folder, directory = SERVICES[name]
    return Daemon(home, env, name=directory, folder=folder)


def environment(home, value: str | None) -> None:
    """CLAUDE_SANDBOX_SERVICES in the host services' environment file (INST-88): `value`, or none."""
    file = home / ENVIRONMENT
    lines = [ln for ln in file.read_text().splitlines() if not ln.startswith(f"{ADDRESSES}=")]
    file.write_text("\n".join([*lines, *([f"{ADDRESSES}={value}"] if value is not None else [])]) + "\n")


def ended(d: Daemon, within: float = 30) -> int:
    """The daemon started, and its exit status once it ended."""
    d.start(wait=False)
    try:
        assert until(lambda: d.proc.poll() is not None, within, 0.05) is True, \
            f"the {d.service} service's daemon goes on:\n{d.said()}"
        return d.proc.returncode
    finally:
        said = d.said()
        d.stop()
        d.out.write_text(said)


def inodes(pid: int) -> set[str]:
    """The sockets process `pid` and its children hold, by inode."""
    pids = [pid]
    try:
        pids += [int(p) for p in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except OSError:
        pass
    found = set()
    for p in pids:
        for fd in Path(f"/proc/{p}/fd").glob("*"):
            try:
                to = os.readlink(fd)
            except OSError:
                continue
            if to.startswith("socket:["):
                found.add(to[8:-1])
    return found


def listening(pid: int) -> tuple[set, set]:
    """What process `pid` listens on: ({(ip, port)} over TCP, {path} on unix sockets)."""
    mine, tcp, unix = inodes(pid), set(), set()
    for table in ("tcp", "tcp6"):
        for line in Path(f"/proc/net/{table}").read_text().splitlines()[1:]:
            words = line.split()
            if words[3] != "0A" or words[9] not in mine:
                continue
            ip, port = words[1].split(":")
            raw = b"".join(bytes.fromhex(ip[i:i + 8])[::-1] for i in range(0, len(ip), 8))
            tcp.add((socket.inet_ntop(socket.AF_INET if table == "tcp" else socket.AF_INET6, raw), int(port, 16)))
    for line in Path("/proc/net/unix").read_text().splitlines()[1:]:
        words = line.split()
        if words[3] == "00010000" and words[6] in mine:  # __SO_ACCEPTCON
            unix.add(words[7] if len(words) > 7 else "")
    return tcp, unix


# --- SVC-71, SVC-12 ----------------------------------------------------------------------------------

EVERY = {"0.0.0.0", "::"}  # every address of the machine, or the container, it runs in
IN_THE_STACK = [n for n in SERVICES if n != "sandbox"]  # until stage 4's part 4.3b2 the sandbox service is a systemd user unit


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SVC_71_SVC_12_a_daemon_listens_at_its_manifests_port_on_every_address_of_its_container_and_nowhere_else(home, name):
    """SVC-71: each service has one name (its hello says it), and its daemon listens at the port its manifest declares; SVC-12: on every address
    there is, since a name leads callers to whichever of its container's networks they share with it (ARCHITECTURE.md, Finding a service), on
    no other port and no unix socket while no run is open; no daemon.sock is left anywhere in HOME."""
    d = service(home, name)
    try:
        d.start()
        with d.wire() as w:
            assert w.call("hello")["ok"]["service"] == name
        tcp, unix = listening(d.proc.pid)
        assert {p for _, p in tcp} == {address_of(home, name)[1]}, f"SVC-12: it listens on {tcp}"
        assert {ip for ip, _ in tcp} <= EVERY and tcp, f"SVC-12: it listens on {tcp}, not on every address of its container"
        assert not unix, f"SVC-12: it listens on unix sockets: {unix}"
        assert not list(home.rglob("daemon.sock")), "SVC-12: a daemon.sock"
        with socket.create_connection((reachable(), address_of(home, name)[1]), timeout=5):
            pass  # as a container of one of its networks reaches it
    finally:
        d.stop()


def test_SVC_71_SEC_96_the_sandbox_service_a_unit_on_the_host_listens_on_loopback_alone(home):
    """SVC-71, SEC-96, for part 4.3a (its row in "Stage 4 of the restructuring"): the sandbox service is a process of the host still, so it listens on 127.0.0.1
    itself, at its manifest's port, and there alone."""
    d = service(home, "sandbox")
    try:
        d.start()
        tcp, unix = listening(d.proc.pid)
        assert tcp == {("127.0.0.1", address_of(home, "sandbox")[1])} and not unix, f"SEC-96: it listens on {tcp}, {unix}"
    finally:
        d.stop()


@pytest.mark.parametrize("name", SERVICES)
def test_SVC_71_SVC_73_a_services_manifest_declares_its_port(name):
    """SVC-71, SVC-73: `port` in service.json: from 1024 to 32767, no other service's."""
    ports = {n: (manifest(folder) or {}).get("port") for n, (folder, _) in SERVICES.items()}
    mine = ports[name]
    assert isinstance(mine, int) and not isinstance(mine, bool) and 1024 <= mine <= 32767, f"SVC-73: {name}: port {mine!r}"
    assert mine == PORTS[name], f"{name}: port {mine}, not {PORTS[name]} (ARCHITECTURE.md, Finding a service)"
    assert list(ports.values()).count(mine) == 1, f"SVC-73: {ports}"


@pytest.mark.parametrize("said", ["another-port", "another-host", "malformed", "nothing"])
@pytest.mark.parametrize("name", ["sandbox", "credentials"])
def test_SVC_71_a_daemon_listens_at_its_manifests_port_whatever_the_variable_says(home, name, said):
    """SVC-71: CLAUDE_SANDBOX_SERVICES is for a service's callers: a daemon started with one that gives another port or host for its name, that is malformed
    (SVC-72: it looks up no address), or with none, in its environment and in the user's environment file, listens at the port its manifest declares."""
    other = new_block()
    try:
        port = BLOCKS[-2].ports[name]
        value = {"another-port": f"{name}=127.0.0.1:{other.ports[name]}", "another-host": f"{name}=192.0.2.1:{other.ports[name]}",
                 "malformed": f"{name}=nowhere", "nothing": None}[said]
        d = service(home, name)  # its checkout's manifests declare the ports HOME's environment file had: port among them
        place = d.place()
        d.place = lambda: place
        environment(home, value)
        d.env.pop(ADDRESSES, None)
        if value is not None:
            d.env[ADDRESSES] = value
        try:
            d.start(wait=False)
            assert until(lambda: d.proc.poll() is not None or listening(d.proc.pid)[0], 20, 0.1) and d.proc.poll() is None, \
                f"SVC-71: it does not start with {ADDRESSES}={value}:\n{d.said()}"
            assert {p for _, p in listening(d.proc.pid)[0]} == {port}, f"SVC-71: it listens on {listening(d.proc.pid)[0]}, not at its manifest's {port}"
        finally:
            d.stop()
    finally:
        drop_block(other)


# --- SVC-74, LOG-17 ----------------------------------------------------------------------------------

@pytest.mark.parametrize("at", ["127.0.0.1", "0.0.0.0"])
def test_SVC_74_LOG_17_a_daemon_whose_port_is_in_use_refuses_to_start_and_leaves_what_listens_there(home, at):
    """SVC-74: something else has its port, on one address or on every one: after 5 s at the least (what restarts there has that long to go) it refuses to
    start, naming the port, exit status 1; LOG-17: in one error line; what listens there goes on."""
    port = address_of(home, "credentials")[1]
    with socket.create_server((at, port)) as other:
        d = Daemon(home)
        began = time.monotonic()
        status = ended(d, 60)
        took = time.monotonic() - began
        assert status == 1, d.said()
        errors = [ln for ln in d.said().splitlines() if " ERROR " in ln]
        assert len(errors) == 1 and re.search(rf"\b{port}\b", errors[0]), f"SVC-74, LOG-17: {d.said()}"
        assert ADDRESSES not in errors[0], f"SVC-74: {ADDRESSES} says nothing of where a daemon listens (SVC-71): {errors[0]}"
        assert took >= 5, f"SVC-74: it gave up after {took:.1f} s"
        with socket.create_connection(("127.0.0.1", port), timeout=5) as c:  # what listened there still does
            other.settimeout(5)
            for _ in range(200):  # what the daemon's tries left in its queue comes first
                got, peer = other.accept()
                got.close()
                if peer == c.getsockname():
                    break
            else:
                raise AssertionError("SVC-74: what listened there is gone")


def test_SVC_74_a_daemon_whose_port_is_freed_within_5_s_serves_there(home):
    """SVC-74: the port in use as it starts and let go of a moment after its first try: it serves there."""
    where = address_of(home, "credentials")
    other = socket.create_server(where)
    d = Daemon(home)
    try:
        d.start(wait=False)
        until(lambda: (home / STATE / "credentials").is_dir() or d.proc.poll() is not None, 20, 0.02)  # past its checks
        time.sleep(0.5)
        assert d.proc.poll() is None, f"SVC-74: it did not try for 5 s:\n{d.said()}"
        other.close()
        assert until(d.answers, 20, 0.1), f"SVC-74: it does not serve at {shown(where)} once that is free:\n{d.said()}"
    finally:
        other.close()
        d.stop()


# --- SVC-10 -------------------------------------------------------------------------------------------

def test_SVC_10_POLL_23_the_polling_service_keeps_no_directory(home):
    """SVC-10: a directory of its own for each service that keeps state or working files, none for the polling
    service, which keeps neither."""
    d = service(home, "poll")
    try:
        d.start()
        assert not (home / STATE / "poll").exists(), "SVC-10: the polling service made itself a directory"
    finally:
        d.stop()


@pytest.mark.parametrize("name", [n for n in SERVICES if n != "poll"])
def test_SVC_10_a_service_that_keeps_something_keeps_it_in_its_0700_directory_whatever_XDG_STATE_HOME_says(home, name):
    """SVC-10, INST-141, ORC-59: $HOME/.local/state/claude-sandbox/<directory>, 0700."""
    d = service(home, name, {**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "elsewhere")})
    try:
        d.start()
        own = home / STATE / SERVICES[name][1]
        assert own.is_dir() and stat.S_IMODE(own.stat().st_mode) == 0o700, own
        assert not (home / "elsewhere").exists()
    finally:
        d.stop()


def test_SVC_13_SVC_71_two_users_services_on_one_machine_need_only_other_addresses(home, tmp_path):
    """SVC-71: two HOMEs, each with ports of its own: both services serve, each with its own key (a caller of one
    does no handshake with the other's, SEC-97, SVC-28)."""
    block = new_block()
    try:
        other = tmp_path / "other"
        other.mkdir()
        prepare(other, {"PATH": os.environ["PATH"]})
        one, two = Daemon(home), Daemon(other, {**os.environ, "HOME": str(other)})
        try:
            one.start()
            two.start()
            assert one.address != two.address
            for d, theirs, valid in ((one, home, True), (two, home, False)):
                try:
                    with d.wire(token(theirs, "driver")) as w:
                        assert "ok" in w.call("hello") and "ok" in w.call("forget_run", {"run": "0a1b2c"})
                        assert valid, "SVC-28: the other user's driver was answered"
                except OSError:
                    assert not valid, d.said()
            assert alive(one.proc.pid) and alive(two.proc.pid)
        finally:
            one.stop()
            two.stop()
    finally:
        drop_block(block)
