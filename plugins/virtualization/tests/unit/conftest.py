"""Each test has a block of ports of its own. And, for the KVM broker, the program of the VM's container as a process of this machine, at an address of its own (`machine`), with stand-ins for QEMU's tools on its PATH."""
import json
import os
import signal
import subprocess
import sys
import types

import pytest
from support.harness import REPO
from support.poll import until
from support.services import _own_ports, own_block  # noqa: F401

PROGRAM = REPO / "plugins/virtualization/host/vm.py"
SERVES = f"""import importlib.util, sys
spec = importlib.util.spec_from_file_location("vm", {str(PROGRAM)!r}); vm = importlib.util.module_from_spec(spec); spec.loader.exec_module(vm)
vm.SILENCE, vm.SPARE, vm.STALLS = float(sys.argv[3]), 0, 1.5
import os; vm.Program(os.environ.pop("KVM_SECRET"), sys.argv[1], sys.argv[2], sys.argv[2] + "-base", sys.argv[2] + "-own").serve()
"""
# qemu-img: `create` makes the disk, `info` answers of any image what a good one of 1 GiB has. QEMU: says a word on its console, and goes on, or ends as the file {volume}-ends says: status and words.
TOOLS = {"qemu-img": r'''for last do :; done
case "$1" in info) echo '{"virtual-size": 1073741824, "format-specific": {"data": {}}}' ;; *) shift; for a do case "$a" in */disk.qcow2) echo disk >"$a" ;; esac; done ;; esac''',
         "genisoimage": "exit 0",
         "qemu-system-x86_64": r'''printf '%s\n' "$@" >"$VOLUME-args"; env | grep MALLOC >>"$VOLUME-args"; ulimit -v >>"$VOLUME-args"
i=0; while [ $i -lt 30 ]; do i=$((i + 1)); printf 'console \033[1mline %s\033[0m\r\n' $i; done
if [ -e "$VOLUME-ends" ]; then . "$VOLUME-ends"; fi
exec sleep 300'''}


def address() -> str:
    return f"127.{os.getpid() % 250 + 1}.{os.urandom(1)[0]}.{os.urandom(1)[0] % 250 + 1}"


@pytest.fixture
def machine(tmp_path):
    """`machine(secret, silence=)`: the program started: `.at` its address, `.volume` its directory, `.files()` what is in that, `.args()` QEMU's, `.runs()`, `.ends(shell)` how QEMU ends, said before; each one started has them anew but for the volume."""
    folder = tmp_path / "tools"
    folder.mkdir()
    for name, text in TOOLS.items():
        (folder / name).write_text(f"#!/bin/sh\n{text}\n")
        (folder / name).chmod(0o755)
    volume, started = tmp_path / "volume", []
    volume.mkdir()
    (tmp_path / "volume-base").touch()
    beside = lambda what: tmp_path / f"volume-{what}"  # noqa: E731

    def start(secret: str, silence: float = 20.0):
        at = address()
        env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "KVM_SECRET": secret, "VOLUME": str(volume)}
        process = subprocess.Popen([sys.executable, "-c", SERVES, at, str(volume), str(silence)], env=env, start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        started.append(process)
        listens = f"{int.from_bytes(bytes(map(int, at.split('.'))), 'little'):08X}:{7000:04X}"
        assert until(lambda: listens in open("/proc/net/tcp").read() or process.poll() is not None) and process.poll() is None, process.stdout.read()
        return types.SimpleNamespace(at=at, process=process, runs=lambda: process.poll() is None)
    start.volume, start.beside = volume, beside
    start.files = lambda: sorted(p.name for p in volume.iterdir())
    start.args = lambda: beside("args").read_text().splitlines()
    start.ends = lambda shell: beside("ends").write_text(shell)
    yield start
    for process in started:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        process.stdout.close()


def qcow2(size: int = 200, version: int = 3, backing: int = 0, snapshots: int = 0, features: int = 0) -> bytes:
    """A qcow2's header, and nothing after it that is one's."""
    head = bytearray(104)
    head[:16] = b"QFI\xfb" + version.to_bytes(4, "big") + backing.to_bytes(8, "big")
    head[60:64], head[72:80] = snapshots.to_bytes(4, "big"), features.to_bytes(8, "big")
    return bytes(head) + os.urandom(size - 104)


def line(sock) -> dict:
    said = b""
    while not said.endswith(b"\n") and (byte := sock.recv(1)):
        said += byte
    return json.loads(said) if said else {}
