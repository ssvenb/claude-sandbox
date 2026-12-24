"""The address range install-host.sh sets for the networks of the sandbox's containers (INST-144), checked before it changes
anything (INST-145): `network_range.py UNIT [CIDR]`, as root, says it on standard output.

It is CIDR, install-host.sh's `--network-range`; else the one an earlier run wrote into the command of the broker's
unit, UNIT; else the default. One that is none, or in which a route of this host lies (but one of half the address
space or more, the default route or a VPN's two halves in its place, and those of the sandbox's own networks), is refused, and named with that route.

Standard library only, run with the system's python3 (`-I`) from root's copy of the checkout. The routes are asked of the
kernel (rtnetlink), those of every routing table, a VPN's own among them: `ip` is none of the programs the host needs (INST-08).
"""
from __future__ import annotations

import ipaddress
import re
import socket
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]  # the sandbox API's module; src, for common.host
import sandbox_api as api  # noqa: E402
from common.host import Die, refuse, say  # noqa: E402

WIDEST, NARROWEST = 12, 20
GETROUTE, NEWROUTE, DUMP, ERROR, DONE = 26, 24, 0x301, 2, 3  # rtnetlink(7), netlink(7)
TO, OUT = 1, 4  # a route's attributes: its destination, the number of the interface it goes out at


def checked(cidr: str) -> ipaddress.IPv4Network:
    """The range `cidr` names: Die where it is none for the networks."""
    try:
        found = ipaddress.ip_network(cidr)
    except ValueError:
        found = None
    if not isinstance(found, ipaddress.IPv4Network) or not WIDEST <= found.prefixlen <= NARROWEST or str(found) != cidr:
        raise Die(f"--network-range {cidr or '(empty)'}: that is no range for the networks of the sandbox's containers: give the "
                  f"first address of an IPv4 range and its prefix, /{WIDEST} to /{NARROWEST}, as in {api.RANGE}.")
    return found


def set_before(unit: Path) -> str | None:
    """The range in the command of the broker's unit, as an earlier run wrote it."""
    try:
        text = unit.read_text()
    except FileNotFoundError:
        return None
    found = re.search(r"^ExecStart=.* --network-range (\S+)", text, re.M)
    return found[1] if found else None


def routes_in(answer: bytes) -> tuple[list[tuple[ipaddress.IPv4Network, int]], bool]:
    """The routes of one of the kernel's answers, each as where it goes and the number of its interface (0: none), and
    whether it was the last answer. Those of half the address space or more (/0, /1) are left out."""
    found = []
    while len(answer) >= 16:
        size, kind = struct.unpack_from("=IH", answer)
        if kind == DONE:
            return found, True
        if kind == ERROR:
            code, = struct.unpack_from("=i", answer, 16)
            raise OSError(-code, "the kernel does not say its routes")
        if kind == NEWROUTE and answer[17] > 1:  # its destination's prefix
            given, at = {}, 28
            while at + 4 <= size:
                length, name = struct.unpack_from("=HH", answer, at)
                given[name] = answer[at + 4:at + length]
                at += max(4, (length + 3) & ~3)
            found.append((ipaddress.ip_network((given[TO], answer[17])), struct.unpack("=I", given[OUT])[0] if OUT in given else 0))
        answer = answer[max(16, (size + 3) & ~3):]
    return found, False


def routes() -> list[tuple[ipaddress.IPv4Network, int]]:
    """Every IPv4 route of this host, of all its routing tables, but those of half the address space or more."""
    found, last = [], False
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as kernel:
        kernel.settimeout(10)
        kernel.send(struct.pack("=IHHII12B", 28, GETROUTE, DUMP, 1, 0, socket.AF_INET, *[0] * 11))
        while not last:
            more, last = routes_in(kernel.recv(1 << 18))
            found += more
    return found


def own_blocks() -> list[ipaddress.IPv4Network]:
    """The address blocks of the sandbox's own networks: those with the owner's label (SEC-105), whoever's."""
    def docker(*args):
        return subprocess.run(["docker", "network", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False).stdout.split()

    ids = docker("ls", "--quiet", "--filter", f"label={api.OWNER}")
    # One removed meanwhile fails the inspect, which still says the others.
    said = docker("inspect", "--format", "{{range .IPAM.Config}}{{.Subnet}} {{end}}", *ids) if ids else []
    return [ipaddress.ip_network(block) for block in said if ":" not in block]


def interface(number: int) -> str:
    try:
        return f" (on {socket.if_indextoname(number)})" if number else ""
    except OSError:  # it went meanwhile
        return ""


def free(wanted: ipaddress.IPv4Network) -> None:
    """Die where a route of this host lies in `wanted`, or `wanted` in it, that is not one of the sandbox's own networks'."""
    own = own_blocks()
    try:
        there = routes()
    except OSError as e:
        raise Die(f"this host's routes could not be read ({e}), so whether {wanted} is free for the networks of the sandbox's containers is not known.") from e
    own += own_blocks()  # one made meanwhile
    taken = [(to, out) for to, out in there if to.overlaps(wanted) and not any(to.subnet_of(block) for block in own)]
    if taken:
        to, out = min(taken, key=lambda route: route[0].prefixlen)
        raise Die(f"the range {wanted} for the networks of the sandbox's containers overlaps this host's route {to}{interface(out)}: "
                  f"give one that is free with --network-range CIDR, its prefix /{WIDEST} to /{NARROWEST}.")


def main(args: list[str]) -> int:
    if len(args) not in (1, 2):
        sys.exit("usage: network_range.py UNIT [CIDR]")
    try:
        wanted = checked(args[1] if len(args) > 1 else set_before(Path(args[0])) or api.RANGE)
        free(wanted)
    except Die as e:
        return refuse(e, "install-host.sh")
    say(wanted)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
