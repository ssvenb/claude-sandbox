#!/usr/bin/env python3
"""The KVM broker: one virtual machine for one sandbox, and the only way into it.

It runs in a container of its own beside the sandbox (SBX-38), one for each run: the plugin's hook (plugin.py) starts it, and it ends with the run. It has the plugin's token and no device; the VM runs in a further
container, which has /dev/kvm and no token (host/vm.py), and which it starts anew for each VM.

It listens on --port in its container, which the agent's reaches at the name `virtualization` (SBX-39). Others may reach it there too, so it takes one JSON request for each connection, and ends one that does not bring
the secret that the two containers were handed, unanswered (SEC-115). Its answers are lines of JSON; bin/kvm asks:

    {"op": "up", "key": the agent's public key, "image"?: true, "sha256"?}     {"says": what it waits for, and for how long} at least every 30 s, {"send": true} once the image of the agent's is wanted, {"sha256"} of what
                                                                              arrived, last {"vm": {…}} or {"error": kind, "message"}. After {"send"} comes {"size"}, and then the image, which is passed on unread (SEC-156)
    {"op": "down"}        {"vm": null}, once the VM's container is gone
    {"op": "status"}      {"vm", "last", "host"} (VIRT-29)
    {"op": "hostkeys"}    {"hostkeys": [the VM's]}
    {"op": "ssh"}         {"ok": true}, and the connection is the VM's SSH port from then on

How many VMs there are on the host the brokers of all runs say to each other in the plugin data service alone (Claims). A VM's life is one thread's, `_live`, from its claim to the end of its container; what others want
of it they say in its fields, over the one condition `changed`."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hmac
import json
import os
import random
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

# The checkout's src/ (common.host, the services' clients): this runs as a script of its own.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "src"))
from common.host import get_logger  # noqa: E402
from interfaces.service.host.client import own_token  # noqa: E402
from interfaces.service.host.plugin_data import PluginData  # noqa: E402
from interfaces.service.host.sandbox import RunSandbox, handed  # noqa: E402

PROCESS = "broker"  # what plugin.py starts it as, which its VM's container is `reached` by (SBX-13)
RUN_ENTRY, VMS = "kvm", "vms/"  # the run's entry, by which data.runs() tells of it; the plugin's own entries of the VMs that there are on the host, by their runs' RUN_ID
TRIES, PAUSE = 3, (0.2, 1.2)  # for a place on the host, and the seconds between two
CONTROL, SSH = 7000, 2222  # where the program in the VM's container listens, and QEMU for the VM's SSH port (host/vm.py)
OWN_IMAGE, OTHER_IMAGE = 120, 300  # seconds a VM has to take a login (VIRT-22)
ALIVE = 4.0  # seconds between two words to the program in the VM's container, which ends the VM after 20 s without
SAYS = 25.0  # seconds between two lines of a `kvm up` that waits (VIRT-23)
FIRST = 10.0  # seconds a connection has to send its request
OFFER = 65.0  # seconds `kvm` has to open the image it sends, whose own limit is 60
GONE = 25.0  # seconds the VM's container has to be gone once it was told to end, of the 30 of `kvm down` (VIRT-28)
ANSWERS = 60.0  # seconds the VM's SSH port has to answer `ssh kvm` (VIRT-32)
PROBE_EVERY = 60.0  # seconds between two looks for the agent's processes (VIRT-43)
LOGIN = 15.0  # seconds one login of the broker's may take
TICK = 1.0
KEY = re.compile(r"(ssh-ed25519 [A-Za-z0-9+/]+={0,2})(?: .*)?")
SHA256 = re.compile(r"[0-9a-f]{64}")

# The processes in the agent's slice of the cgroup tree but its systemd manager's own (init.scope), which has what `sudo` started too; where this login has no slice itself, those of the user.
PROBE = """u=$(id -u agent 2>/dev/null) || { echo 0; exit 0; }
if grep -q /user.slice/ /proc/self/cgroup; then find /sys/fs/cgroup -path "*/user.slice/user-$u.slice/*" -name cgroup.procs ! -path '*/init.scope/*' -exec cat {} + 2>/dev/null | wc -l
else n=0; for p in /proc/[0-9]*; do [ "$(stat -c %u "$p" 2>/dev/null)" = "$u" ] && n=$((n + 1)); done; echo "$n"; fi"""

log = get_logger("virtualization")


class Over(Exception):
    """A VM's end, or that of its start. `kind`: limit, image, down, login, qemu, idle, failed; `why`: for `kvm status`, None where there was no VM yet; `message`: for a `kvm up` that waits."""

    def __init__(self, kind: str, message: str, why: str | None = None):
        super().__init__(message)
        self.kind, self.message, self.why = kind, message, why


def said_by(e: Exception) -> str:
    return getattr(e, "message", None) or str(e) or type(e).__name__


# --- a place on the host (VIRT-25, VIRT-41) -----------------------------------------------------------------------------------

class Claims:
    """The VMs on the host, each an entry of the plugin's own: the one thing that the brokers of all runs share, without a conditional put."""

    def __init__(self, data, run_id: str, limit: int, pause=time.sleep):
        self.data, self.run_id, self.limit, self.pause = data, run_id, limit, pause

    def there(self) -> set[str]:
        """The runs that have a VM; what was kept of those that are not open is removed. Listed before it is asked which are open: whoever claims has its run told of first."""
        claimed = {key.removeprefix(VMS) for key in self.data.list("plugin", VMS)}
        open_ = {run.split("-", 1)[0] for run, is_open in self.data.runs().items() if is_open}
        for run in claimed - open_:
            self.data.remove("plugin", VMS + run)
        return claimed & open_

    def take(self) -> None:
        """A place, or Over. Of two that ask at once both may withdraw, so each asks again after a while of its own; the claims are never ranked, by which more than the limit would run (lab/062)."""
        try:
            self.data.put("run", RUN_ENTRY, "")
            for n in range(TRIES):
                self.data.put("plugin", VMS + self.run_id, "")
                if len(self.there()) <= self.limit:
                    return
                self.release()
                if n < TRIES - 1:
                    self.pause(random.uniform(*PAUSE))
        except Exception as e:  # noqa: BLE001 - the service refuses, or is away
            self.release()
            raise Over("failed", f"how many VMs there are on this host could not be looked up: {said_by(e)}") from None
        raise Over("limit", f"the limit of {self.limit} VMs on this host is reached: run `kvm up` again later")

    def release(self) -> None:
        with contextlib.suppress(Exception):  # it counts no more once the run is closed, and the hook removes it where this process has ended
            self.data.remove("plugin", VMS + self.run_id)


# --- keys (SEC-158, SEC-159) ------------------------------------------------------------------------------------------------------

def pair() -> tuple[str, str]:
    """A new ed25519 key: the private one as OpenSSH has it, and the public one."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    return (key.private_bytes(s.Encoding.PEM, s.PrivateFormat.OpenSSH, s.NoEncryption()).decode(),
            key.public_key().public_bytes(s.Encoding.OpenSSH, s.PublicFormat.OpenSSH).decode())


# As the VM of the plugin's own image boots, before it takes a login: the package that this image has not lies on the same disk (host/vm.py).
RSYNC = "command -v rsync >/dev/null || { mkdir -p /run/cidata && mount -o ro LABEL=CIDATA /run/cidata && dpkg -i /run/cidata/rsync.deb; umount /run/cidata; }"


def seed(agent_key: str, broker_key: str, host: tuple[str, str], own: bool) -> dict:
    """What cloud-init takes from the CIDATA disk (VIRT-36)."""
    user = {"shell": "/bin/bash", "lock_passwd": True}
    data = {"users": [{"name": "agent", **user, "sudo": "ALL=(ALL) NOPASSWD:ALL", "ssh_authorized_keys": [agent_key]}, {"name": "broker", **user, "ssh_authorized_keys": [broker_key]}],
            "ssh_pwauth": False, "ssh_deletekeys": True, "ssh_keys": {"ed25519_private": host[0], "ed25519_public": host[1]},
            **({"bootcmd": [RSYNC]} if own else {})}
    return {"meta-data": json.dumps({"instance-id": f"kvm-{secrets.token_hex(8)}", "local-hostname": "kvm"}), "user-data": "#cloud-config\n" + json.dumps(data)}


# --- connections ---------------------------------------------------------------------------------------------------------------------

class Talk:
    """A connection of the agent's, read up to a line's end and not a byte further: what follows may be an image."""

    def __init__(self, sock: socket.socket):
        self.sock = sock

    def line(self, within: float) -> dict | None:
        """None where there came none."""
        line, until = bytearray(), time.monotonic() + within
        try:
            while not line.endswith(b"\n") and len(line) < 1 << 16 and (left := until - time.monotonic()) > 0:
                self.sock.settimeout(left)
                if not (byte := self.sock.recv(1)):
                    return None
                line += byte
            said = json.loads(line)
        except (OSError, ValueError, RecursionError):
            return None
        finally:
            with contextlib.suppress(OSError):
                self.sock.settimeout(None)
        return said if isinstance(said, dict) else None

    def say(self, **what) -> None:
        self.sock.sendall(json.dumps(what).encode() + b"\n")


def copy(a: socket.socket, b: socket.socket) -> None:
    """Until `a` has no more; that is then said to `b`, from which the answers still come."""
    buffer = memoryview(bytearray(1 << 20))
    with contextlib.suppress(OSError):
        while n := a.recv_into(buffer):
            b.sendall(buffer[:n])
    with contextlib.suppress(OSError):
        b.shutdown(socket.SHUT_WR)


def relay(a: socket.socket, b: socket.socket) -> None:
    back = threading.Thread(target=copy, args=(b, a), daemon=True)
    back.start()
    copy(a, b)
    back.join()


class Link(threading.Thread):
    """The connection to the program in the VM's container, held for as long as the VM is to live: made again where it breaks. `.events` what the program told, `.gone` once there is no such container."""

    def __init__(self, vm, changed, there, spec: dict):
        super().__init__(daemon=True, name="link")
        self.vm, self.changed, self.there, self.spec = vm, changed, there, spec
        self.events, self.gone = [], False
        self.sock, self.sending, self.asked = None, threading.Lock(), []
        self.start()

    def run(self) -> None:
        while not self.gone:
            with contextlib.suppress(OSError, ValueError):
                with socket.create_connection((self.vm.container, CONTROL), 3) as s:
                    self._hold(s)
            if not self.there():
                with self.changed:
                    self.gone = True
                    self.changed.notify_all()
            time.sleep(0.2)

    def _hold(self, s: socket.socket) -> None:
        s.settimeout(ALIVE / 4)
        with self.sending:
            s.sendall(json.dumps({"secret": self.vm.secret, "op": "hold", "from": len(self.events), **({"vm": self.spec} if self.spec else {})}).encode() + b"\n")
            self.sock, self.spec, asked = s, None, self.asked
            for op in asked:
                s.sendall(json.dumps({"op": op}).encode() + b"\n")
        said, last = b"", time.monotonic()
        try:
            while True:
                if time.monotonic() - last >= ALIVE:
                    with self.sending:
                        s.sendall(b'{"op": "alive"}\n')
                    last = time.monotonic()
                try:
                    piece = s.recv(1 << 16)
                except TimeoutError:
                    continue
                if not piece:
                    return
                *lines, said = (said + piece).split(b"\n")
                with self.changed:
                    self.events += map(json.loads, lines)
                    self.changed.notify_all()
        finally:
            with self.sending:
                self.sock = None

    def ask(self, op: str) -> None:
        """Said again as it is connected again: to end a VM twice is to end it."""
        with self.sending:
            self.asked.append(op)
            if self.sock is not None:
                with contextlib.suppress(OSError):
                    self.sock.sendall(json.dumps({"op": op}).encode() + b"\n")

    def event(self, name: str) -> dict | None:
        return next((e for e in self.events if name in e), None)


# --- the run's VM -----------------------------------------------------------------------------------------------------------------------

class VM:
    """One, from `kvm up` to its end. `state`: coming up, up, ending."""

    def __init__(self, key: str, agents: bool, sha256: str | None, clock):
        self.key, self.agents, self.sha256, self.clock = key, agents, sha256, clock
        self.state, self.began = "coming up", clock()
        self.phase, self.since = "looking for a place on the host", clock()
        self.wanted = self.offered = False  # the image: that it is to come, and that it does, `size` bytes long
        self.fed = False  # whether _feed takes it, and hears where it does not come
        self.size, self.digest = None, None
        self.stream = None  # where it goes
        self.end = None  # an Over that somebody else wants of it
        self.result = None  # how it ended, an Over
        self.secret, self.container, self.link = secrets.token_hex(32), None, None
        self.host = pair()
        self.connections, self.active, self.probed = 0, clock(), clock()

    @property
    def whose(self) -> str:
        return "agent's" if self.agents else "project's"


class Broker:
    def __init__(self, *, run_id: str, sandbox, claims: Claims, image: str, group: int, cpus: int, memory_gb: int, disk_gb: int, image_gb: int, idle_minutes: int, own: bool, clock=time.monotonic):
        self.run_id, self.sandbox, self.claims, self.image, self.group = run_id, sandbox, claims, image, group
        self.cpus, self.memory_gb, self.disk_gb, self.image_gb, self.idle, self.own, self.clock = cpus, memory_gb, disk_gb, image_gb, idle_minutes * 60, own, clock
        self.changed = threading.Condition(threading.RLock())
        self.vm: VM | None = None
        self.last = None
        self.folder = tempfile.TemporaryDirectory(prefix="kvm-", dir="/tmp")
        private, self.key = pair()
        self.key_file = self._file("key", private)

    def _file(self, name: str, text: str) -> str:  # in a container alone (SVC-50)
        path = os.path.join(self.folder.name, name)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(text)
        return path

    # --- what the agent asks ------------------------------------------------------------------------------------------------

    def up(self, talk: Talk, request: dict) -> None:
        key, sha256 = KEY.fullmatch(str(request.get("key"))), request.get("sha256")
        if not key or sha256 is not None and not SHA256.fullmatch(str(sha256)):
            return talk.say(error="request", message="the request brings no ed25519 key, or a SHA-256 that is none")
        agents, mine = request.get("image") is True, False
        with self.changed:
            self.changed.wait_for(lambda: self.vm is None or self.vm.state != "ending")
            if self.vm is not None and agents:
                return talk.say(error="request", message="the run has a VM, or one is coming up: run `kvm down` first")
            if self.vm is None:
                self.vm, mine = VM(key[1], agents, sha256, self.clock), True
                threading.Thread(target=self._live, args=(self.vm,), daemon=True, name="vm").start()
            vm = self.vm
        try:
            self._waited(talk, vm, mine and agents)
        except OSError:  # whoever waited has gone: what comes up goes on, but for an image that is not whole, of which _feed hears once it has begun
            if mine and agents and not vm.fed:
                self._ends(vm, Over("image", "`kvm up` ended before its image was whole"))

    def _waited(self, talk: Talk, vm: VM, sends: bool) -> None:
        phase, until, told = None, 0.0, False
        while True:
            with self.changed:
                self.changed.wait_for(lambda: vm.result or vm.state == "up" or vm.phase != phase or sends and vm.wanted or vm.digest and not told and vm.agents, max(0.0, until - self.clock()))
                result, up, now, seconds, asks, digest = vm.result, vm.state == "up", vm.phase, int(self.clock() - vm.since), sends and vm.wanted, vm.digest
            if digest and not told:
                talk.say(sha256=digest)
                told = True
            if result is not None:
                return talk.say(error=result.kind, message=result.message)
            if up:
                return talk.say(vm=self.described(vm))
            if asks:
                sends = False
                talk.say(send=True)
                vm.fed = True
                threading.Thread(target=self._feed, args=(talk, vm), daemon=True, name="image").start()
            if now != phase or self.clock() >= until:
                talk.say(says=f"{now}: {seconds} s")
                phase, until = now, self.clock() + SAYS

    def _feed(self, talk: Talk, vm: VM) -> None:
        """The image of the agent's passed on unread (SEC-156), to the VM's container once that is there."""
        offer = talk.line(OFFER)
        with self.changed:
            if offer is None:
                self._ends(vm, Over("image", "`kvm up` ended before its image was whole, or brought no byte of it for 60 s"))
                return
            vm.size, vm.offered = offer.get("size") if isinstance(offer.get("size"), int) else None, True
            self.changed.notify_all()
            self.changed.wait_for(lambda: vm.stream or vm.result)
            stream = vm.stream
        if stream is not None:
            copy(talk.sock, stream)  # where `kvm up` ends early the program in the VM's container has no last piece, and says so

    def _ends(self, vm: VM, over: Over) -> None:
        with self.changed:
            vm.end = vm.end or over
            self.changed.notify_all()

    def down(self, over: Over | None = None) -> None:
        """Back once the VM's container is gone, or GONE s are over."""
        with self.changed:
            if (vm := self.vm) is None:
                return
            self._ends(vm, over or Over("down", "`kvm down` ended the start", "kvm down"))
            self.changed.wait_for(lambda: vm.result is not None)

    def described(self, vm: VM) -> dict:
        with self.changed:
            return {"state": "up", "image": f"the agent's, SHA-256 {vm.digest}" if vm.agents else "the project's", "cpus": self.cpus, "memoryGb": self.memory_gb, "diskGb": self.disk_gb,
                    "connections": vm.connections, "idleSeconds": 0 if vm.connections else int(self.clock() - vm.active)}

    def status(self) -> dict:
        with self.changed:
            vm, last = self.vm, self.last
            its = None if vm is None or vm.state == "ending" else self.described(vm) if vm.state == "up" else {"state": "coming up", "seconds": int(self.clock() - vm.began)}
        return {"vm": its, "last": last, "host": {"vms": len(self.claims.there()), "hostVms": self.claims.limit}}

    def handle(self, request: dict) -> dict:
        op = request.get("op")
        try:
            if op == "down":
                self.down()
                return {"vm": None}
            if op == "status":
                return self.status()
        except Exception as e:  # noqa: BLE001 - the plugin data service's, most likely
            return {"error": "failed", "message": said_by(e)}
        if op == "hostkeys":
            with self.changed:
                return {"hostkeys": [self.vm.host[1]] if self.vm else []}
        return {"error": "request", "message": f"unknown op {op!r}"}

    def ssh(self, talk: Talk) -> None:
        """VIRT-31, VIRT-32. QEMU takes a connection whether or not anybody listens in the VM: its SSH server answers once it has said a word, which it does first."""
        with self.changed:
            vm = self.vm
            if vm is None or vm.state == "ending":
                return talk.say(error="no-vm", message="this sandbox has no VM: run `kvm up` first")
            if vm.state != "up":
                return talk.say(error="no-vm", message="the VM is still coming up: `kvm status` says for how long, and `kvm up` waits for it")
        until, said, s = time.monotonic() + ANSWERS, b"", None
        while not said and (left := until - time.monotonic()) > 0 and vm.state == "up":
            try:
                s = socket.create_connection((vm.container, SSH), min(left, 10))
                s.settimeout(min(left, 20))
                said = s.recv(1 << 12)
            except OSError:
                pass
            if not said:
                if s is not None:
                    s.close()
                time.sleep(min(1.0, max(0.0, until - time.monotonic())))
        with self.changed:
            if said and vm.state == "up":
                vm.connections += 1
            else:
                if said:
                    s.close()
                return talk.say(error="no-answer", message=f"the VM's SSH port does not answer within {ANSWERS:.0f} s" if vm.state == "up" else "the VM has ended meanwhile: run `kvm up` first")
        try:
            s.settimeout(None)
            talk.say(ok=True)
            talk.sock.sendall(said)
            relay(talk.sock, s)
        except OSError:
            pass
        finally:
            s.close()
            with self.changed:
                vm.connections -= 1
                vm.active = self.clock()

    # --- its life -----------------------------------------------------------------------------------------------------------------

    def _live(self, vm: VM) -> None:
        started = False
        try:
            self.claims.take()
            if vm.agents:
                self._wait(vm, lambda: vm.offered, wanted=True, phase="waiting for the first byte")
            self._wait(vm, lambda: True)
            self._start(vm)
            started = True
            log.info(f"run {self.run_id}: a VM from the {vm.whose} image starts")
            self._come_up(vm)
            self._stay(vm)
        except Over as e:
            over = e
        except Exception as e:  # noqa: BLE001 - whatever it was: no VM is left, and who waits for it hears why
            over = Over("failed", f"the VM could not be started or kept: {said_by(e)}", f"failed: {said_by(e)}")
        self._over(vm, over, started)

    def _over(self, vm: VM, over: Over, started: bool) -> None:
        with self.changed:
            if started and over.why:
                self.last = {"ended": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "why": over.why}
            vm.state = "ending"
            self.changed.notify_all()
        if vm.link is not None:
            vm.link.ask("down")
            with self.changed:
                gone = self.changed.wait_for(lambda: vm.link.gone, GONE)
            if not gone:
                log.warning(f"run {self.run_id}: the VM's container {vm.container} is still there {GONE:.0f} s after it was told to end")
        if vm.stream is not None:
            vm.stream.close()
        self.claims.release()
        if started:
            log.info(f"run {self.run_id}: the VM from the {vm.whose} image ended: " + " | ".join((over.why or over.message).splitlines()))  # LOG-45: one line
        with self.changed:
            vm.result, self.vm = over, None
            self.changed.notify_all()

    def _wait(self, vm: VM, test, within: float | None = None, **fields) -> bool:
        """Until `test()`, or not within so many seconds: False; `fields` are the VM's from here on. Over where the VM ended by itself or is to."""
        with self.changed:
            for name, value in fields.items():
                setattr(vm, name, value)
            if "phase" in fields:
                vm.since = self.clock()
            self.changed.notify_all()

            def ended():
                return vm.end or vm.link and (vm.link.gone or vm.link.event("ended") or vm.link.event("refused"))
            self.changed.wait_for(lambda: ended() or test(), within)
            if ended():
                raise vm.end or self._end_of(vm.link)
            return bool(test())

    def _end_of(self, link: Link) -> Over:
        if refused := link.event("refused"):
            return Over("image", f"the image is refused, and removed: {refused['refused']}")
        if (its := link.event("ended")) is None:
            return Over("failed", "the VM's container ended, and the VM with it", "the VM's container ended, and nobody says why")
        status = its["ended"]
        why = f"QEMU ended with exit status {status if status >= 0 else f'{128 - status} (signal {-status})'}" + (f"; the last it said:\n{its['error']}" if its.get("error") else "")
        return Over("qemu", why, why)

    def _start(self, vm: VM) -> None:
        self._wait(vm, lambda: True, phase="starting the VM's container")
        volume = self.sandbox.plugin_volume("vm")
        spec = workload(self.run_id, self.image, self.group, volume, "serve", env={"KVM_SECRET": vm.secret}, cleanup=True, reached=PROCESS)
        vm.container = self.sandbox.register_container(spec)
        vm.active = self.clock()  # of the container's start, until it is up
        vm.link = Link(vm, self.changed, lambda: self._there(vm.container),
                       {"image": "agent" if vm.agents else "project", "sha256": vm.sha256, "cpus": self.cpus, "memoryGb": self.memory_gb, "diskGb": self.disk_gb, "imageGb": self.image_gb, "seed": seed(vm.key, self.key, vm.host, self._is_own(vm))})

    def _is_own(self, vm: VM) -> bool:
        return self.own and not vm.agents

    def _there(self, container: str) -> bool:
        try:
            return self.sandbox.runtime("workload.inspect", {"name": container})["state"] != "ended"
        except Exception as e:  # noqa: BLE001 - the service away: nobody says that it is gone
            return getattr(e, "kind", None) != "not_found"

    def _stream(self, vm: VM) -> socket.socket:
        while True:
            try:
                s = socket.create_connection((vm.container, CONTROL), 3)
                break
            except OSError:
                self._wait(vm, lambda: False, 0.2)
        s.settimeout(None)
        s.sendall(json.dumps({"secret": vm.secret, "op": "image", "size": vm.size}).encode() + b"\n")
        return s

    def _come_up(self, vm: VM) -> None:
        began = vm.active
        if vm.agents:
            self._wait(vm, lambda: vm.link.event("received"), phase="streaming the image to the VM's container", stream=self._stream(vm))
            self._wait(vm, lambda: vm.link.event("started"), phase="checking the image", digest=vm.link.event("received")["received"])
            began = vm.since  # its last byte
        limit = OWN_IMAGE if self._is_own(vm) else OTHER_IMAGE
        self._wait(vm, lambda: True, phase="waiting for the VM to take an SSH login")
        hosts = self._file("known_hosts", f"kvm {vm.host[1]}\n")
        while self.clock() - began < limit:
            if self._login(vm, hosts, "true") is not None:
                self._wait(vm, lambda: True, state="up", active=self.clock(), probed=self.clock())
                return
            self._wait(vm, lambda: False, 1.0)
        vm.link.ask("console")
        self._wait(vm, lambda: vm.link.event("console"), 5)
        console = (vm.link.event("console") or {}).get("console")
        why = f"the VM took no SSH login within {limit} s"
        raise Over("login", f"{why}, and was ended; the last lines of its serial console:\n{console or '(nothing was printed there)'}", why)

    def _login(self, vm: VM, hosts: str, command: str) -> str | None:
        """What the command prints, run in the VM as the user `broker`; None where that could not be."""
        argv = ["ssh", "-i", self.key_file, "-p", str(SSH), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={hosts}", "-o", "GlobalKnownHostsFile=/dev/null",
                "-o", "HostKeyAlias=kvm", "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", f"ConnectTimeout={LOGIN:.0f}", "-o", "LogLevel=ERROR", f"broker@{vm.container}", command]
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            until = time.monotonic() + LOGIN
            while process.poll() is None and time.monotonic() < until:
                self._wait(vm, lambda: False, 0.1)
            return process.stdout.read() if process.returncode == 0 else None
        finally:
            process.kill()
            process.wait()
            process.stdout.close()

    def _stay(self, vm: VM) -> None:
        """Until the VM ends, or is to. Before it is ended for being idle it is always looked into once more."""
        hosts = self._file("known_hosts", f"kvm {vm.host[1]}\n")
        while True:
            self._wait(vm, lambda: False, TICK)
            with self.changed:
                now = self.clock()
                idle = vm.connections == 0 and now - vm.active >= self.idle
                look = self.idle and vm.connections == 0 and (idle or now - vm.probed >= PROBE_EVERY)
            if not look:
                continue
            vm.probed = now
            if self._busy(vm, hosts):
                with self.changed:
                    vm.active = self.clock()
                continue
            with self.changed:
                if idle and vm.connections == 0 and self.clock() - vm.active >= self.idle:
                    vm.state = "ending"  # no connection from here on
                    why = f"it was idle for {self.idle // 60} minute{"s" * (self.idle != 60)}: no `ssh kvm` connection was open and no process of the agent's was in it"
                    raise Over("idle", f"the VM was ended: {why}", why)

    def _busy(self, vm: VM, hosts: str) -> bool:
        """VIRT-43: a login that fails counts no process."""
        try:
            return int((self._login(vm, hosts, PROBE) or "0").strip() or 0) > 0
        except ValueError:
            return False


def name_of(run_id: str) -> str:
    """The VM's container's: one for the run, so that the next one has the same networks (NET-03)."""
    return f"claude-sandbox-kvm-{run_id}"


def workload(run_id: str, image: str, group: int, volume: str, what: str, **more) -> dict:
    """SEC-150: what the VM's container is started with, and the one that is started to see whether it could be (plugin.py)."""
    return {"name": name_of(run_id), "image": image, "command": "python3", "args": ["-I", "/opt/kvm/vm.py", what], "user": f"{os.getuid()}:{group}", "features": ["kvm"], "unprivileged": True, "reaper": True,
            "mounts": [{"source": {"volume": volume}, "target": "/vm", "readonly": False}], "outbound": True, **more}


# --- its port ------------------------------------------------------------------------------------------------------------------------------------

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64


def serve(broker: Broker, port: int, secret: str) -> Server:
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            talk = Talk(self.request)
            request = talk.line(FIRST) or {}
            brought = request.get("secret")
            if not isinstance(brought, str) or not hmac.compare_digest(brought.encode(), secret.encode()):
                return
            with contextlib.suppress(OSError):
                if request.get("op") == "ssh":
                    broker.ssh(talk)
                elif request.get("op") == "up":
                    broker.up(talk, request)
                else:
                    talk.say(**broker.handle(request))
    return Server(("", port), Handler)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("port", "group", "host-vms", "cpus", "memory-gb", "disk-gb", "image-gb", "idle-minutes"):
        p.add_argument(f"--{name}", type=int, required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--image", required=True, help="the VM's container's")
    p.add_argument("--own", action="store_true", help="the project's image is the plugin's own")
    args = p.parse_args(argv)
    token, secret = own_token(), handed("secret")
    if token is None or secret is None:
        log.error("no token or no secret: this is the virtualization plugin's to start, in a container of its own")
        return 2
    claims = Claims(PluginData(token), args.run_id, args.host_vms)
    claims.release()  # one that a broker of this run's before has left: its VM is gone, or goes as the next one starts
    broker = Broker(run_id=args.run_id, sandbox=RunSandbox(token), claims=claims, image=args.image, group=args.group, cpus=args.cpus, memory_gb=args.memory_gb, disk_gb=args.disk_gb, image_gb=args.image_gb,
                    idle_minutes=args.idle_minutes, own=args.own)
    server = serve(broker, args.port, secret.decode().strip())

    def end():
        broker.down(Over("down", "the run ended", "the run ended"))
        server.shutdown()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=end, daemon=True).start())
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
