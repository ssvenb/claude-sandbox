#!/usr/bin/env python3
"""The checks of research/kvm-broker/findings/04-image-choice.md ("Checks and limits", 3 and 4), before QEMU starts.

    check.py IMAGE LIMIT_GB [qcow2|raw]    exit 0 and the format and the virtual size; exit 1 and why

The header is read by these few lines alone; `qemu-img info` then runs with 30 s of CPU time, 30 s in all and 2 GiB of address space."""
import json
import resource
import struct
import subprocess
import sys

GIB = 1 << 30


def refuse(why):
    sys.exit(f"REFUSED {why}")


def header(path, asked):
    with open(path, "rb") as f:
        head = f.read(104)
    if head[:4] != b"QFI\xfb":
        for magic, name in ((b"KDMV", "vmdk"), (b"vhdxfile", "vhdx"), (b"<<< ", "vdi"), (b"# Disk DescriptorFile", "vmdk"), (b"QED\0", "qed"), (b"\x1f\x8b", "gzip"), (b"\xfd7zXZ", "xz"), (b"conectix", "vpc")):
            if head.startswith(magic):
                refuse(f"header: {name} is not taken")
        if asked == "qcow2":
            refuse("header: no qcow2")
        return "raw"  # never guessed by QEMU: it is told so
    if asked == "raw":
        return "raw"
    if len(head) < 72:
        refuse("header: cut short")
    version, backing = struct.unpack(">IQ", head[4:16])
    if version not in (2, 3):
        refuse(f"header: qcow2 version {version}")
    if backing:
        refuse("header: a backing file")
    if version == 3:
        if len(head) < 104:
            refuse("header: cut short")
        incompatible = struct.unpack(">Q", head[72:80])[0]
        if incompatible & 4:
            refuse("header: an external data file")
        if incompatible & ~0b11011:
            refuse(f"header: unknown incompatible features {incompatible:#x}")
    return "qcow2"


def limited():
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    resource.setrlimit(resource.RLIMIT_AS, (2 * GIB, 2 * GIB))


def main(path, limit, asked=None):
    form = header(path, asked)
    try:
        said = subprocess.run(["qemu-img", "info", "--output=json", "-f", form, path], capture_output=True, text=True, timeout=30, preexec_fn=limited)
    except subprocess.TimeoutExpired:
        refuse("qemu-img info: over 30 s")
    if said.returncode:
        refuse(f"qemu-img info: exit {said.returncode}: {said.stderr.strip()[-200:]}")
    info = json.loads(said.stdout)
    # the second look, by QEMU's own reading of the header
    if info.get("backing-filename") or (info.get("format-specific") or {}).get("data", {}).get("data-file"):
        refuse("qemu-img info: names another file")
    if info["virtual-size"] > int(limit) * GIB:
        refuse(f"virtual size {info['virtual-size'] / GIB:.1f} GiB, over {limit}")
    print(f"OK {form} {info['virtual-size'] / GIB:.1f} GiB")


main(*sys.argv[1:])
