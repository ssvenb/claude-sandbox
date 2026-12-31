#!/usr/bin/env python3
"""The program in the VM's container (059, 061, 063, 064), handed over as text: vm.py SPEC CHECK. SPEC, JSON:
    image      "base": a qcow2 overlay in the volume /v over the image's own /base/debian.qcow2; "stream": received at port 7000 of the address on `subnet`: a JSON line {size, sha256}, then the bytes
    subnet     the network with the broker (its CIDR): it waits until it is on it, and listens there alone
    user_key, host_key, host_pub     the agent's public key; the VM's host key, private and public
    user_data  the agent's own cloud-config, or null; memory, cpus, disk_gb; limit_as: bytes of address space for QEMU, or null
    arenas     glibc's MALLOC_ARENA_MAX for QEMU, or null
    cpu        QEMU's -cpu, or null: host
    serial     false: no serial port;  uefi: true: OVMF in place of the BIOS (its package has to be in the image)
    direct     the image's own kernel started by QEMU, quietly, and not by its boot loader; else there is a VGA device, without which Debian's GRUB resets the machine (grub-vga.sh)
CHECK is the text of 060's check.py. The standard library alone."""
import hashlib
import ipaddress
import json
import os
import re
import resource
import socket
import subprocess
import sys
import time

GIB = 1 << 30


def say(what, **more):
    print(json.dumps({"at": round(time.monotonic(), 2), "what": what, **more}), flush=True)


def on(subnet):
    while True:
        for a in re.findall(r"\|-- (\S+)\n\s+/32 host LOCAL", open("/proc/net/fib_trie").read()):
            if ipaddress.ip_address(a) in ipaddress.ip_network(subnet):
                return a
        time.sleep(0.2)


def received(at, path, most=10 * GIB):
    server = socket.create_server((at, 7000))
    say("listening")
    c, _ = server.accept()
    c.settimeout(60)
    f = c.makefile("rb", 1 << 20)
    head = json.loads(f.readline())
    if head["size"] > most:
        sys.exit(f"REFUSED {head['size']} bytes")
    digest, left, began = hashlib.sha256(), head["size"], time.monotonic()
    with open(path, "wb") as out:
        while left:
            got = f.read(min(left, 1 << 20))
            if not got:
                sys.exit(f"REFUSED cut short, {left} bytes missing")
            digest.update(got)
            out.write(got)
            left -= len(got)
    took = time.monotonic() - began
    say("received", bytes=head["size"], seconds=round(took, 2), MB_s=round(head["size"] / 1e6 / took, 1), sha256=digest.hexdigest())
    ok = head["sha256"] in (None, digest.hexdigest())
    c.sendall(json.dumps({"sha256": digest.hexdigest(), "ok": ok}).encode() + b"\n")
    c.close()
    if not ok:
        sys.exit("REFUSED sha256")


def seed(s):
    os.makedirs("/tmp/seed", exist_ok=True)
    vendor = {"users": [{"name": "agent", "shell": "/bin/bash", "sudo": "ALL=(ALL) NOPASSWD:ALL", "ssh_authorized_keys": [s["user_key"]]}], "ssh_deletekeys": True,
              "ssh_keys": {"ed25519_private": s["host_key"], "ed25519_public": s["host_pub"]}}
    for name, text in (("meta-data", f"instance-id: lab-{os.getpid()}-{time.time_ns()}\nlocal-hostname: vm\n"), ("vendor-data", "#cloud-config\n" + json.dumps(vendor)), ("user-data", s["user_data"] or "#cloud-config\n{}\n")):
        open(f"/tmp/seed/{name}", "w").write(text)
    subprocess.run(["genisoimage", "-quiet", "-output", "/tmp/seed.iso", "-volid", "CIDATA", "-joliet", "-rock", "/tmp/seed/meta-data", "/tmp/seed/user-data", "/tmp/seed/vendor-data"], check=True)


s, check = json.loads(sys.argv[1]), sys.argv[2]
say("begun", uid=os.getuid(), gid=os.getgid())
at, disk = on(s["subnet"]), "/v/disk.qcow2"
if s["image"] == "stream":
    received(at, disk)
    if s.get("only_receive"):
        sys.exit()
    checked = subprocess.run([sys.executable, "-I", "-c", check, disk, str(s["disk_gb"])], capture_output=True, text=True)
    say("checked", said=(checked.stdout + checked.stderr).strip())
    if checked.returncode:
        sys.exit(1)
    form, backing = checked.stdout.split()[1], None
else:
    base = "/base/debian.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", base, "-F", "qcow2", disk, f"{s['disk_gb']}G"], check=True)
    form, backing = "qcow2", {"driver": "qcow2", "read-only": True, "backing": None, "file": {"driver": "file", "read-only": True, "filename": base}}
seed(s)
drive = {"node-name": "disk", "driver": form, "file": {"driver": "file", "filename": disk}, **({"backing": backing} if form == "qcow2" else {})}


def limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, ((s["disk_gb"] + 1) * GIB,) * 2)
    if s.get("limit_as"):
        resource.setrlimit(resource.RLIMIT_AS, (s["limit_as"],) * 2)


qemu = subprocess.Popen(["qemu-system-x86_64", "-accel", "kvm", "-cpu", s.get("cpu") or "host", "-smp", str(s["cpus"]), "-m", str(s["memory"]), "-nodefaults", *([] if s.get("direct") else ["-device", "VGA"]), "-display", "none", "-serial", "none" if s.get("serial") is False else "file:/tmp/console", *(["-bios", "/usr/share/ovmf/OVMF.fd"] if s.get("uefi") else []), "-qmp", "unix:/tmp/qmp,server,nowait",
                         "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny", "-blockdev", json.dumps(drive), "-device", "virtio-blk-pci,drive=disk",
                         "-drive", "file=/tmp/seed.iso,format=raw,media=cdrom,readonly=on", "-netdev", f"user,id=n,hostfwd=tcp:{at}:2222-:22", "-device", "virtio-net-pci,netdev=n", "-device", "virtio-rng-pci",
                         *(["-kernel", "/direct/vmlinuz", "-initrd", "/direct/initrd", "-append", "root=/dev/vda1 ro quiet console=ttyS0"] if s.get("direct") else [])], preexec_fn=limits,
                        env={**os.environ, **({"MALLOC_ARENA_MAX": str(s["arenas"])} if s.get("arenas") else {})})
say("qemu", pid=qemu.pid)
sys.exit(qemu.wait())
