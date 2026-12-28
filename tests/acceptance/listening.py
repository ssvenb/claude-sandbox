"""What a process listens on, as the kernel lists it, for the tests of the services' addresses and of a run's containers (SVC-12, SVC-71, SBX-32)."""
import os
import socket
from pathlib import Path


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
