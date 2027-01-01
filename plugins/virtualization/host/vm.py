#!/usr/bin/env python3
"""The one program of the VM's container (ARCHITECTURE.md of this plugin), which its image has at /opt/kvm/vm.py (vm.Dockerfile). The standard library and the image's tools alone.

    vm.py serve                 receives and checks an image, starts QEMU and ends with it, as the KVM broker (broker.py) says
    vm.py probe                 prints {"kvm": null or why /dev/kvm cannot be opened, "forwards": net.ipv4.ip_forward} (VIRT-13, VIRT-14)
    vm.py check IMAGE DISK_GB   SEC-154's look at an image that is not the plugin's own: exit status 1 and why it is refused

`serve` listens at PORT of its address on the network that it shares with the broker alone (SEC-151). A connection's first line is JSON and brings the secret of KVM_SECRET, or the connection is
ended (SEC-152): the guest's own connections come from this container too.

    {"secret", "op": "hold", "from": n, "vm": {…}}     the broker's, as long as the VM is to live: each event from the n-th on is a line to it. It then says {"op": "alive"} every few seconds,
                                                       {"op": "console"} and {"op": "down"}. `vm`: image ("project" or "agent"), sha256, cpus, memoryGb, diskGb, imageGb, seed {name: text}
    {"secret", "op": "image", "size": n or null}       the image of the agent's: pieces, each after its length in 4 bytes, and a length of 0 once it is whole

The events: {"received": its SHA-256}, {"refused": why}, {"started": true}, {"ended": QEMU's exit status, "error": its last lines}, {"console": the last lines of the serial console}.
Once nothing was heard of the broker for SILENCE s, or the VM has ended, all in the volume is removed and the container ends (VIRT-38, VIRT-40)."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import queue
import re
import resource
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

GIB = 1 << 30
PORT, SSH = 7000, 2222  # where it listens; where QEMU does, for the VM's SSH port
SILENCE = 20.0  # seconds without a word of the broker's until the VM is ended
FIRST = 10.0  # seconds a connection has to send its first line
STALLS, WHOLE = 60.0, 30 * 60.0  # seconds an image may bring no byte, and may take in all (VIRT-27)
SPARE = GIB  # bytes of the disk that an image leaves free
CPU_TIME, MEMORY, LOOK = 30, 2 * GIB, 120  # what qemu-img may take to look at an image (SEC-154), and how long it may last by the clock
OVERHEAD = 2 * GIB  # of QEMU's address space beside the VM's memory (SEC-155)
LINES = 20  # of the serial console that are shown
VOLUME, BASE, KERNEL = "/vm", "/base/image.qcow2", "/own"  # the run's volume; the project's image; of the plugin's own the kernel, the initrd and the package rsync


class Refused(Exception):
    """An image that is not taken, and why."""


# --- an image ------------------------------------------------------------------------------------------------------------

def header(path: str) -> None:
    """What a qcow2's first bytes say, in these few lines alone, before QEMU's code reads them."""
    with open(path, "rb") as f:
        head = f.read(104)
    if head[:4] != b"QFI\xfb" or len(head) < 72:
        raise Refused("it is no qcow2 image")
    version, backing = struct.unpack(">IQ", head[4:16])
    if version not in (2, 3) or version == 3 and len(head) < 104:
        raise Refused(f"it is no qcow2 image of version 2 or 3 (its header says {version})")
    if backing:
        raise Refused("it names a backing file")
    if snapshots := struct.unpack(">I", head[60:64])[0]:
        raise Refused(f"it holds a snapshot ({snapshots} in all)")
    if version == 3 and struct.unpack(">Q", head[72:80])[0] & 4:
        raise Refused("it names an external data file")


def bounded() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_TIME, CPU_TIME))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def looked_at(path: str, disk_gb: int, started=lambda process: None) -> None:
    """SEC-154, or Refused. `started(process)` is told of qemu-img, for it to be ended."""
    header(path)
    process = subprocess.Popen(["qemu-img", "info", "--output=json", "-f", "qcow2", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, preexec_fn=bounded)
    started(process)
    try:
        said, error = process.communicate(timeout=LOOK)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise Refused(f"looking at it took more than {LOOK} s") from None
    if process.returncode < 0:
        raise Refused(f"looking at it took more than {CPU_TIME} s of CPU time or {MEMORY // GIB} GiB of memory")
    if process.returncode:
        raise Refused(f"qemu-img cannot read it, with {CPU_TIME} s of CPU time and {MEMORY // GIB} GiB of memory: {error.strip()[-300:]}")
    info = json.loads(said)
    its = (info.get("format-specific") or {}).get("data") or {}
    if info.get("backing-filename") or info.get("full-backing-filename"):
        raise Refused("it names a backing file")
    if its.get("data-file"):
        raise Refused("it names an external data file")
    if info.get("snapshots"):
        raise Refused("it holds a snapshot")
    if info["virtual-size"] > disk_gb * GIB:
        raise Refused(f"its virtual size, {info['virtual-size'] / GIB:.1f} GiB, is over diskGb ({disk_gb})")


def received(stream: socket.socket, path: str, size: int | None, most_gb: int, sha256: str | None) -> str:  # in a container alone (SVC-50)
    """The image written to `path` as it comes: its SHA-256. Refused past SEC-153's bounds, and where it does not come whole (VIRT-27)."""
    digest, n, until = hashlib.sha256(), 0, time.monotonic() + WHOLE

    def check(more: int) -> None:
        if n + more > most_gb * GIB:
            raise Refused(f"it is larger than imageGb ({most_gb}) GiB")
        disk = os.statvfs(os.path.dirname(path))
        if disk.f_bavail * disk.f_frsize - more < SPARE:
            raise Refused(f"the host's disk has no space left for it ({disk.f_bavail * disk.f_frsize / GIB:.1f} GiB are free)")

    def some(buffer) -> int:
        left = until - time.monotonic()
        if left <= 0:
            raise Refused(f"it was not whole after {WHOLE / 60:.0f} minutes")
        stream.settimeout(min(STALLS, left))
        try:
            got = stream.recv_into(buffer)
        except TimeoutError:
            raise Refused(f"it brought no byte for {STALLS:.0f} s" if left > STALLS else f"it was not whole after {WHOLE / 60:.0f} minutes") from None
        except OSError:
            got = 0
        if not got:
            raise Refused(f"it did not come whole: it broke off after {n} bytes")
        return got

    def exactly(view) -> None:
        at = 0
        while at < len(view):
            at += some(view[at:])
    check(size or 0)
    length, buffer, looked = bytearray(4), memoryview(bytearray(1 << 20)), 0
    with open(path, "wb") as out:
        while True:
            exactly(memoryview(length))
            left = int.from_bytes(length, "big")
            if not left:
                break
            while left:
                got = some(buffer[:min(left, len(buffer))])
                if n + got > most_gb * GIB or n - looked > 64 << 20:
                    check(got)
                    looked = n
                digest.update(buffer[:got])
                try:
                    out.write(buffer[:got])
                    out.flush()
                except OSError as e:
                    raise Refused(f"it cannot be kept: {e.strerror}") from None
                n, left = n + got, left - got
    if size is not None and n != size:
        raise Refused(f"it did not come whole: {n} bytes of {size}")
    if sha256 is not None and digest.hexdigest() != sha256:
        raise Refused(f"its SHA-256 is {digest.hexdigest()}, not the one that --sha256 gives")
    return digest.hexdigest()


# --- QEMU ------------------------------------------------------------------------------------------------------------------

def without_kvm(cpuinfo: str) -> str:
    """SEC-157: the host's CPU without hardware virtualization of its own."""
    vendor = re.search(r"^vendor_id\s*:\s*(\S+)", cpuinfo, re.M)
    return "host,svm=off" if vendor and vendor[1] in ("AuthenticAMD", "HygonGenuine") else "host,vmx=off"


def arguments(vm: dict, at: str, base: str, disk: str, seed: str, cpu: str, kernel: str | None) -> list[str]:
    """QEMU's. It is told each file's format, and that the image has no backing file, never left to guess."""
    drive = {"node-name": "disk", "driver": "qcow2", "file": {"driver": "file", "filename": disk},
             "backing": {"driver": "qcow2", "read-only": True, "backing": None, "file": {"driver": "file", "read-only": True, "filename": base}}}
    own = ["-kernel", f"{kernel}/vmlinuz", "-initrd", f"{kernel}/initrd", "-append", "root=/dev/vda1 ro console=ttyS0"] if kernel else ["-device", "VGA"]  # VIRT-34, VIRT-35
    return ["qemu-system-x86_64", "-accel", "kvm", "-cpu", cpu, "-smp", str(vm["cpus"]), "-m", f"{vm['memoryGb']}G", "-nodefaults", "-no-user-config", "-display", "none", "-serial", "stdio",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny", "-blockdev", json.dumps(drive), "-device", "virtio-blk-pci,drive=disk",
            "-blockdev", json.dumps({"node-name": "seed", "driver": "raw", "read-only": True, "file": {"driver": "file", "read-only": True, "filename": seed}}), "-device", "virtio-blk-pci,drive=seed",
            "-netdev", f"user,id=net,hostfwd=tcp:{at}:{SSH}-:22", "-device", "virtio-net-pci,netdev=net", "-device", "virtio-rng-pci", *own]


def text(data: bytes, lines: int) -> str:
    """The last lines that were printed, without what moves a terminal's cursor."""
    said = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b.", "", data.decode("utf-8", "replace")).replace("\r", "\n")
    return "\n".join([line for line in ("".join(c for c in line if c.isprintable() or c == "\t").rstrip() for line in said.split("\n")) if line][-lines:])


class Tail(threading.Thread):
    """The last bytes of what comes of a pipe."""

    def __init__(self, pipe):
        super().__init__(daemon=True)
        self.pipe, self.data = pipe, b""
        self.start()

    def run(self):
        while piece := os.read(self.pipe.fileno(), 1 << 16):
            self.data = (self.data + piece)[-(64 << 10):]


def address() -> str:
    """This container's on the network that leads nowhere, which it shares with the broker alone: its outbound one is where its default route goes."""
    with open("/proc/net/route") as f:
        routes = [line.split()[:2] for line in f.readlines()[1:]]
    out = {name for name, to in routes if to == "00000000"}
    inner = sorted({name for name, _ in routes} - out)
    if len(inner) != 1:
        sys.exit(f"vm.py: of this container's networks not one alone is without a way out: {inner}, {sorted(out)}")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        return socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", inner[0].encode()))[20:24])  # SIOCGIFADDR


# --- what the broker says and hears -----------------------------------------------------------------------------------------

def first_line(c: socket.socket, most: int = 1 << 16) -> bytes:
    """Up to its end and not a byte more: what follows is the image's."""
    line, until = bytearray(), time.monotonic() + FIRST
    while not line.endswith(b"\n") and len(line) < most and (left := until - time.monotonic()) > 0:
        c.settimeout(left)
        if not (byte := c.recv(1)):
            break
        line += byte
    return bytes(line)


class Program:
    def __init__(self, secret: str, at: str, volume: str = VOLUME, base: str = BASE, kernel: str = KERNEL):
        self.secret, self.at, self.volume, self.base, self.kernel = secret, at, volume, base, kernel
        self.changed = threading.Condition()
        self.events, self.told = [], 0
        self.word = time.monotonic()  # when the broker was last heard of
        self.vm: queue.Queue = queue.Queue()
        self.streams: queue.Queue = queue.Queue()
        self.child, self.console = None, None
        self.ending = threading.Lock()  # had by who ends the program, for good

    def tell(self, **event) -> None:
        with self.changed:
            self.events.append(event)
            self.changed.notify_all()

    def serve(self) -> None:
        """Until the VM has ended, or is to."""
        self.clear()  # what one that was killed has left (VIRT-40)
        server = socket.create_server((self.at, PORT))
        threading.Thread(target=self._accept, args=(server,), daemon=True).start()
        threading.Thread(target=self._listen_for_silence, daemon=True).start()
        vm = self.vm.get()
        try:
            self._run(vm)
        except Refused as e:
            self.clear()
            self.tell(refused=str(e))
        except Exception as e:  # noqa: BLE001 - whatever it was: the broker hears of it
            self.tell(refused=f"{type(e).__name__}: {e}")
        with self.changed:
            self.changed.wait_for(lambda: self.told == len(self.events), 5)
        self.end()

    def _run(self, vm: dict) -> None:  # in a container alone (SVC-50)
        base = self.base
        if vm["image"] == "agent":
            stream, size = self.streams.get()
            base = f"{self.volume}/image.qcow2"
            with stream:
                digest = received(stream, base, size, vm["imageGb"], vm.get("sha256"))
            self.tell(received=digest)
            looked_at(base, vm["diskGb"], self._started)
        disk, seed = f"{self.volume}/disk.qcow2", "/tmp/seed.iso"
        # -u: the image is not opened here, out of its bounds; its size is known.
        self._does("qemu-img", "create", "-q", "-f", "qcow2", "-u", "-b", base, "-F", "qcow2", disk, f"{vm['diskGb']}G")
        os.makedirs("/tmp/seed", exist_ok=True)
        for name, its in vm["seed"].items():
            with open(f"/tmp/seed/{name}", "w") as f:
                f.write(its)
        own = self.kernel if vm["image"] != "agent" and os.path.exists(f"{self.kernel}/vmlinuz") else None
        self._does("genisoimage", "-quiet", "-output", seed, "-volid", "CIDATA", "-joliet", "-rock", *(f"/tmp/seed/{name}" for name in vm["seed"]), *([f"{own}/rsync.deb"] if own else []))
        with open("/proc/cpuinfo") as f:
            cpu = without_kvm(f.read())

        def limits() -> None:
            resource.setrlimit(resource.RLIMIT_FSIZE, ((vm["diskGb"] + 1) * GIB,) * 2)  # with the disk's own tables
            resource.setrlimit(resource.RLIMIT_AS, (vm["memoryGb"] * GIB + OVERHEAD,) * 2)
        qemu = subprocess.Popen(arguments(vm, self.at, base, disk, seed, cpu, own), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=limits,
                                env={**os.environ, "MALLOC_ARENA_MAX": "1"})  # SEC-155: the one never without the other
        self._started(qemu)
        self.console, error = Tail(qemu.stdout), Tail(qemu.stderr)
        self.tell(started=True)
        status = qemu.wait()
        error.join(2)
        self.clear()
        self.tell(ended=status, error=text(error.data, 5))

    def _started(self, process) -> None:
        """What `end` kills; a program that is ended already starts nothing more."""
        self.child = process
        if self.ending.locked():
            process.kill()

    def _does(self, *command: str) -> None:
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode:
            raise Refused(f"{command[0]} failed: {done.stderr.strip()[-300:]}")

    def clear(self) -> None:  # in a container alone (SVC-50)
        for name in os.listdir(self.volume):
            path = os.path.join(self.volume, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                with contextlib.suppress(FileNotFoundError):  # as QEMU is killed, who waits for it and who killed it both come here
                    os.unlink(path)

    def end(self) -> None:
        self.ending.acquire()  # never let go of: whoever else ends it waits for that
        try:
            if self.child is not None:
                self.child.kill()
                self.child.wait()
            self.clear()
            sys.stdout.flush()
        finally:
            os._exit(0)

    def _listen_for_silence(self) -> None:
        while time.monotonic() - self.word < SILENCE:
            time.sleep(0.5)
        print(f"vm.py: nothing was heard of the broker for {SILENCE:.0f} s", flush=True)
        self.end()

    def _accept(self, server) -> None:
        while True:
            c, _ = server.accept()
            threading.Thread(target=self._connection, args=(c,), daemon=True).start()

    def _connection(self, c: socket.socket) -> None:
        keep = False
        try:
            said = json.loads(first_line(c))
            brought = said.get("secret")
            if not isinstance(brought, str) or not hmac.compare_digest(brought.encode(), self.secret.encode()):
                return
            c.settimeout(None)
            if said.get("op") == "image":
                keep = True
                self.streams.put((c, said.get("size")))
            elif said.get("op") == "hold":
                self._held(c, said)
        except (OSError, ValueError, AttributeError, RecursionError):
            pass
        finally:
            if not keep:
                c.close()

    def _held(self, c: socket.socket, said: dict) -> None:
        self.word = time.monotonic()
        if said.get("vm"):
            self.vm.put(said["vm"])
        threading.Thread(target=self._tells, args=(c, said.get("from", 0)), daemon=True).start()
        for line in c.makefile("rb"):
            self.word = time.monotonic()
            op = json.loads(line).get("op")
            if op == "down":
                self.end()
            elif op == "console":
                self.tell(console=text(self.console.data if self.console else b"", LINES))

    def _tells(self, c: socket.socket, n: int) -> None:
        try:
            while True:
                with self.changed:
                    self.changed.wait_for(lambda: len(self.events) > n)
                    event = self.events[n]
                c.sendall(json.dumps(event).encode() + b"\n")
                n += 1
                with self.changed:
                    self.told = max(self.told, n)
                    self.changed.notify_all()
        except OSError:  # it comes back, and is told the rest
            pass


def probe() -> dict:  # in a container alone (SVC-50)
    try:
        os.close(os.open("/dev/kvm", os.O_RDWR))
        why = None
    except OSError as e:
        why = e.strerror
    with open("/proc/sys/net/ipv4/ip_forward") as f:
        return {"kvm": why, "forwards": f.read().strip()}


def main(argv: list[str]) -> int:
    if argv == ["serve"]:
        Program(os.environ.pop("KVM_SECRET"), address()).serve()
    elif argv == ["probe"]:
        print(json.dumps(probe()))
    elif len(argv) == 3 and argv[0] == "check":
        try:
            looked_at(argv[1], int(argv[2]))
        except Refused as e:
            print(f"REFUSED: the project's image (.plugins.virtualization.image): {e}", file=sys.stderr)
            return 1
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
