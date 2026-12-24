"""Acceptance tests of REQUIREMENTS.md › Services › Service daemons: a service's address (SVC-71, SVC-72, SVC-74,
SVC-10, SVC-12, LOG-17, LOG-20) and SECURITY.md's SEC-96, through each service's daemon, started as its unit starts
it (acceptance/services.py), and what it listens on, as the kernel lists it (/proc/net/tcp)."""
import os
import re
import socket
import stat
import time
from pathlib import Path

import pytest

from acceptance.services import (ADDRESSES, ENVIRONMENT, PORTS, STATE, Daemon, address_of, addresses, alive,
                                 data_folder, manifest, prepare, shown, token, until)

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

@pytest.mark.parametrize("name", SERVICES)
def test_SVC_71_SVC_12_a_daemon_answers_at_the_address_the_variable_gives_for_its_name_and_there_alone(home, name):
    """SVC-71: each service has one name (its hello says it), and its daemon listens on the <host>:<port>
    CLAUDE_SANDBOX_SERVICES gives for it; SVC-12: on that alone: no other port and no unix socket while no run is
    open, and no daemon.sock is left anywhere in HOME."""
    d = service(home, name)
    try:
        d.start()
        with d.wire() as w:
            assert w.call("hello")["ok"]["service"] == name
        tcp, unix = listening(d.proc.pid)
        assert tcp == {address_of(home, name)}, f"SVC-12: it listens on {tcp}"
        assert not unix, f"SVC-12: it listens on unix sockets: {unix}"
        assert not list(home.rglob("daemon.sock")), "SVC-12: a daemon.sock"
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


def test_SVC_71_a_service_the_variable_does_not_name_is_at_127_0_0_1_and_its_manifests_port(home):
    """SVC-71: the variable gives an address for other services only: the credential proxy's daemon takes 127.0.0.1
    and the port its manifest declares, and says so: as it serves (LOG-20), or, where something listens there on this
    machine, as it refuses to start (SVC-74). No other test
    starts a daemon at a manifest's port, and this one passes whether the port is free or not."""
    d = service(home, "credproxy")
    environment(home, ",".join(f"{n}={shown(a)}" for n, a in addresses(os.environ[ADDRESSES]).items() if n != "credproxy"))
    d.env.pop(ADDRESSES, None)
    try:
        d.start(wait=False)
        said = until(lambda: re.search(r"127\.0\.0\.1:17814\b", d.said()), 30, 0.1)
        assert said, f"SVC-71: it names no 127.0.0.1:17814:\n{d.said()}"
    finally:
        d.stop()


def test_SVC_71_a_daemon_goes_by_the_environment_file_over_what_it_inherits(home):
    """SVC-71, INST-90: the variable of the environment file, not the one the daemon was started with."""
    mine = addresses(os.environ[ADDRESSES])
    inherited = f"credentials={shown(mine['poll'])}"
    d = Daemon(home, {**os.environ, "HOME": str(home), ADDRESSES: inherited})
    try:
        d.start()
        tcp, _ = listening(d.proc.pid)
        assert tcp == {mine["credentials"]}, f"INST-90: it listens on {tcp}, inherited {inherited}"
    finally:
        d.stop()


def test_SVC_71_a_name_that_resolves_to_loopback_and_an_IPv6_address_are_addresses_too(home):
    """SVC-71, SEC-96: `localhost:<port>` and `[::1]:<port>`: both loopback, so the daemon serves there."""
    host, port = address_of(home, "credentials")
    hosts = ["localhost"]
    try:
        with socket.socket(socket.AF_INET6) as s:
            s.bind(("::1", 0))
        hosts.append("[::1]")
    except OSError:
        pass  # this machine has no IPv6 loopback
    for written in hosts:
        environment(home, f"credentials={written}:{port}")
        d = Daemon(home)
        try:
            d.start(wait=False)
            assert until(lambda: d.proc.poll() is not None or listening(d.proc.pid)[0], 20, 0.1) and d.proc.poll() is None, \
                f"SVC-71: {written}:{port} is refused:\n{d.said()}"
            assert {p for _, p in listening(d.proc.pid)[0]} == {port}
        finally:
            d.stop()


# --- SVC-72 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ["credentials", "credentials=127.0.0.1", "credentials=:1", "=127.0.0.1:2000",
                                   "credentials=127.0.0.1:port", "credentials=127.0.0.1:70000",
                                   "nosuch=127.0.0.1:2000", "again"])
def test_SVC_72_a_malformed_unknown_or_repeated_entry_stops_a_daemon_naming_the_variable_and_the_entry(home, entry):
    """SVC-72: an entry that is not <name>=<host>:<port>, names no service, or names one a second time (another
    service's as well as its own): the daemon that looks up its address fails, naming the variable and the entry,
    listening nowhere."""
    good = f"poll={shown(address_of(home, 'poll'))}"
    where = address_of(home, "credentials")
    value = f"{good},{good}" if entry == "again" else f"{good},{entry}"
    environment(home, value)
    d = Daemon(home)
    status = ended(d)
    assert status == 1, f"SVC-72: exit status {status}:\n{d.said()}"
    said = d.said()
    assert ADDRESSES in said and (good if entry == "again" else entry) in said, f"SVC-72: {said}"
    assert "serving" not in said, said
    with pytest.raises(OSError):
        socket.create_connection(where, timeout=2)


# --- SVC-74, LOG-17 ----------------------------------------------------------------------------------

def test_SVC_74_LOG_17_a_daemon_whose_address_is_in_use_refuses_to_start_and_leaves_what_listens_there(home):
    """SVC-74: after 5 s at the least (what restarts there has that long to go), naming the address and
    CLAUDE_SANDBOX_SERVICES, exit status 1; LOG-17: in one error line; what listens there goes on."""
    where = address_of(home, "credentials")
    with socket.create_server(where) as other:
        d = Daemon(home)
        began = time.monotonic()
        status = ended(d, 60)
        took = time.monotonic() - began
        assert status == 1, d.said()
        errors = [ln for ln in d.said().splitlines() if " ERROR " in ln]
        assert len(errors) == 1 and shown(where) in errors[0] and ADDRESSES in errors[0], f"SVC-74, LOG-17: {d.said()}"
        assert took >= 5, f"SVC-74: it gave up after {took:.1f} s"
        with socket.create_connection(where, timeout=5) as c:  # what listened there still does
            other.settimeout(5)
            for _ in range(200):  # what the daemon's tries left in its queue comes first
                got, peer = other.accept()
                got.close()
                if peer == c.getsockname():
                    break
            else:
                raise AssertionError("SVC-74: what listened there is gone")


def test_SVC_74_a_daemon_whose_address_is_freed_within_5_s_serves_there(home):
    """SVC-74: the address in use as it starts (the daemon before it, on its way out) and let go of a moment after
    its first try: it serves there."""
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


# --- SEC-96 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", SERVICES)
def test_SEC_96_a_daemon_told_to_listen_beyond_loopback_refuses_to_start_naming_the_address(home, name):
    """SEC-96: 0.0.0.0 is no loopback address: exit status 1, naming it, listening nowhere (POLL-23: the polling
    service among them)."""
    port = address_of(home, name)[1]
    environment(home, f"{name}=0.0.0.0:{port}")
    d = service(home, name)
    status = ended(d)
    assert status == 1 and f"0.0.0.0:{port}" in d.said(), f"SEC-96: exit status {status}:\n{d.said()}"
    assert "serving" not in d.said(), d.said()


@pytest.mark.parametrize("host", ["192.0.2.1", "[::]", "no-such-host.invalid"])
def test_SEC_96_an_address_of_another_machine_every_address_and_a_name_that_is_no_loopback_are_refused(home, host):
    """SEC-96: a host that is no loopback address, or a name that resolves to none."""
    port = address_of(home, "credentials")[1]
    environment(home, f"credentials={host}:{port}")
    d = Daemon(home)
    status = ended(d, 60)
    assert status == 1 and f"{host}:{port}" in d.said(), f"SEC-96: exit status {status}:\n{d.said()}"


# --- SVC-10, LOG-20 -----------------------------------------------------------------------------------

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


@pytest.mark.parametrize("name", ["sandbox", "poll"])
def test_LOG_20_a_daemon_that_starts_serving_logs_its_version_and_its_address(home, name):
    """LOG-20: one info line with the commit it runs from (`version`) and its address, no socket's path."""
    d = service(home, name)
    try:
        d.start()
        where = shown(address_of(home, name))
        lines = until(lambda: [ln for ln in d.said().splitlines() if where in ln], 10)
        assert len(lines) == 1 and " INFO " in lines[0] and "version" in lines[0], f"LOG-20:\n{d.said()}"
        assert "daemon.sock" not in d.said()
    finally:
        d.stop()


def test_SVC_13_SVC_71_two_users_services_on_one_machine_need_only_other_addresses(home, tmp_path):
    """SVC-71: two HOMEs, each with addresses of its own: both services serve, each with its own key (a caller of one
    does no handshake with the other's, SEC-97, SVC-28)."""
    from acceptance.services import drop_block, new_block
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
