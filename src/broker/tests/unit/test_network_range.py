"""network_range.py: the address range install-host.sh sets for the containers' networks (INST-144, INST-145)."""
import socket
import struct
import subprocess
import sys
from ipaddress import ip_network

import pytest
from support.harness import REPO

sys.path.insert(0, str(REPO / "src/broker"))
import network_range  # noqa: E402
from common.host import Die  # noqa: E402

PROGRAM = REPO / "src/broker/network_range.py"


@pytest.fixture
def host(monkeypatch):
    """A host with these `routes` (each an interface's number beside it), and the sandbox's networks' blocks `own`."""
    class Host:
        routes, own = [], []
    monkeypatch.setattr(network_range, "routes", lambda: [(ip_network(to), 0) for to in Host.routes])
    monkeypatch.setattr(network_range, "own_blocks", lambda: [ip_network(block) for block in Host.own])
    return Host


@pytest.mark.parametrize("cidr", ["10.0.0.0/12", "10.213.0.0/16", "192.168.240.0/20"])
def test_a_range_of_a_12_to_a_20_is_one(cidr):
    assert network_range.checked(cidr) == ip_network(cidr)


@pytest.mark.parametrize("cidr", ["10.0.0.0/11", "10.0.0.0/21", "10.213.0.1/16", "10.213.0.0", "10.213.0.0/255.255.0.0", "fd00::/16", "x", "",
                                  "10.213.0.0/16\n", "10.213.0.0/16 --docker-socket /x"])
def test_anything_else_is_refused_and_named(cidr):
    with pytest.raises(Die, match="(?s)--network-range .*no range"):
        network_range.checked(cidr)


def test_the_range_is_the_one_given_else_the_units_else_the_default(tmp_path, host, capsys):
    unit = tmp_path / "broker.service"
    assert network_range.main([str(unit)]) == 0
    unit.write_text("# --network-range 10.1.0.0/16\nExecStart=/usr/bin/python3 -I /x/broker.py --user svc\n")  # as versions before wrote it
    assert network_range.main([str(unit)]) == 0
    unit.write_text("ExecStart=/usr/bin/python3 -I /x/broker.py --user svc --network-range 10.77.0.0/16\nKillMode=process\n")
    assert network_range.main([str(unit)]) == 0
    assert network_range.main([str(unit), "10.78.0.0/16"]) == 0
    assert capsys.readouterr().out.split() == ["10.213.0.0/16", "10.213.0.0/16", "10.77.0.0/16", "10.78.0.0/16"]


@pytest.mark.parametrize("route", ["10.213.4.0/28", "10.0.0.0/8", "10.213.0.0/16", "10.213.0.1/32"])
def test_a_route_in_the_range_or_around_it_is_refused_and_named(tmp_path, host, capsys, route):
    host.routes = ["192.168.1.0/24", route]
    assert network_range.main([str(tmp_path / "none")]) == 1
    said = capsys.readouterr()
    assert said.out == "" and said.err.startswith("❌ install-host.sh: ") and "10.213.0.0/16" in said.err and f"route {route}" in said.err


def test_a_route_beside_it_and_those_of_the_sandboxs_own_networks_are_none_of_its_business(tmp_path, host):
    host.routes = ["10.212.0.0/16", "10.213.0.16/28", "10.213.0.17/32", "10.213.0.31/32"]
    host.own = ["10.213.0.16/28"]
    assert network_range.main([str(tmp_path / "none")]) == 0
    host.routes.append("10.213.0.32/28")
    assert network_range.main([str(tmp_path / "none")]) == 1


def test_routes_that_cannot_be_read_stop_it(tmp_path, host, monkeypatch, capsys):
    def fails():
        raise OSError("no such thing")
    monkeypatch.setattr(network_range, "routes", fails)
    assert network_range.main([str(tmp_path / "none")]) == 1
    assert "could not be read (no such thing)" in capsys.readouterr().err


def message(kind, body):
    return struct.pack("=IHHII", 16 + len(body), kind, 0, 1, 0) + body


def route(prefix, *attributes):
    body = struct.pack("=8BI", socket.AF_INET, prefix, 0, 0, 254, 3, 0, 1, 0)
    for name, value in attributes:
        body += struct.pack("=HH", 4 + len(value), name) + value + b"\0" * (-len(value) % 4)
    return message(network_range.NEWROUTE, body)


def test_the_kernels_answer_is_read_route_by_route_without_those_of_half_the_address_space_or_more():
    out = struct.pack("=I", 3)
    halves = [route(1, (1, socket.inet_aton(half)), (4, out)) for half in ("0.0.0.0", "128.0.0.0")]  # a VPN's, for the default route
    answer = (b"".join(halves) + route(0, (5, socket.inet_aton("192.168.1.1")), (4, out)) + route(9, (15, out), (1, socket.inet_aton("10.128.0.0")), (4, out))
              + route(32, (1, socket.inet_aton("10.9.9.9"))))
    answer = route(2, (1, socket.inet_aton("0.0.0.0")), (4, out)) + answer
    found = [(ip_network("0.0.0.0/2"), 3), (ip_network("10.128.0.0/9"), 3), (ip_network("10.9.9.9/32"), 0)]
    assert network_range.routes_in(answer) == (found, False)
    assert network_range.routes_in(answer + message(network_range.DONE, b"\0" * 4)) == (found, True)
    with pytest.raises(OSError):
        network_range.routes_in(message(network_range.ERROR, struct.pack("=i", -1)))


def test_this_hosts_own_routes_are_read_of_every_table():
    """The loopback's are in the table `local`, which `ip route` leaves out."""
    assert ip_network("127.0.0.0/8") in [to for to, _ in network_range.routes()]


def test_the_sandboxs_networks_are_those_with_the_owners_label(tmp_path, monkeypatch):
    (tmp_path / "docker").write_text('#!/bin/sh\necho "$*" >>"$0.log"\n'
                                     'case "$2" in ls) echo n1; echo n2 ;; *) echo "10.213.0.0/28 fd00::/64 "; echo "10.213.0.16/28 "; exit 1 ;; esac\n')
    (tmp_path / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    assert network_range.own_blocks() == [ip_network("10.213.0.0/28"), ip_network("10.213.0.16/28")]
    first, second = (tmp_path / "docker.log").read_text().splitlines()
    assert first == "network ls --quiet --filter label=claude-sandbox.owner" and second.endswith(" n1 n2")


def test_it_runs_as_a_program_of_its_own():
    """As install-host.sh starts it: with any python3, isolated, from any copy of the checkout."""
    done = subprocess.run([sys.executable, "-I", str(PROGRAM), "/none", "127.0.0.0/12"], capture_output=True, text=True, check=False)
    assert done.returncode == 1 and "route 127.0.0.0/8" in done.stderr and "Traceback" not in done.stderr
