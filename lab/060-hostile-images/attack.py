#!/usr/bin/env python3
"""In the container: crafts the hostile images, runs check.py on each and on the cloud images, and watches by strace which files qemu-img opens.
Then what QEMU itself does where the check is left out (a control: the attacks are real ones). One line each; exit 1 where one is not as expected."""
import glob
import os
import re
import struct
import subprocess
import time

W, SECRET = "/tmp/w", "/tmp/w/secret"
os.makedirs(W, exist_ok=True)
os.chdir(W)
open(SECRET, "wb").write(b"SECRET-OF-THE-CONTAINER\n".ljust(65536, b"."))
bad = 0


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def img(*a):
    r = sh("qemu-img", *a)
    assert r.returncode == 0, r.stderr


def patch(path, *at):
    with open(path, "r+b") as f:
        for offset, data in at:
            f.seek(offset)
            f.write(data)


def fresh(name, size="1G", *more):
    img("create", "-q", "-f", "qcow2", *more, name, size)
    return name


# --- refused by the header
img("create", "-q", "-f", "qcow2", "-b", SECRET, "-F", "raw", "backing.qcow2")
img("create", "-q", "-f", "qcow2", "-u", "-b", 'json:{"driver":"raw","file":{"driver":"file","filename":"%s"}}' % SECRET, "-F", "raw", "backing-json.qcow2", "1G")
fresh("datafile.qcow2", "64K", "-o", f"data_file={W}/d.raw,data_file_raw=on")
sh("qemu-img", "amend", "-f", "qcow2", "-o", f"data_file={SECRET}", "datafile.qcow2")
img("create", "-q", "-f", "qcow2", "-o", "compat=0.10", "-b", SECRET, "-F", "raw", "backing-v2.qcow2")
# a name alone, the incompatible bit off: QEMU goes by the bit, the check by the second look
fresh("datafile-nobit.qcow2", "64K", "-o", f"data_file={W}/d2.raw,data_file_raw=on")
b = struct.unpack(">Q", open("datafile-nobit.qcow2", "rb").read(80)[72:80])[0]
patch("datafile-nobit.qcow2", (72, struct.pack(">Q", b & ~4)))
# --- refused by its size, or by qemu-img under the limits
fresh("huge.qcow2", "21G")
fresh("exabyte.qcow2", "1P", "-o", "cluster_size=2M")
fresh("l1-huge.qcow2", "1G")                    # an L1 table of 32 MiB / 8 entries and more
patch("l1-huge.qcow2", (36, struct.pack(">I", 0x7FFFFFFF)))
fresh("refcount-huge.qcow2", "1G")
patch("refcount-huge.qcow2", (56, struct.pack(">I", 0x7FFFFFFF)))
fresh("snapshots.qcow2", "1G")                  # as CVE-2014-0144..0147: counts that ask for memory
patch("snapshots.qcow2", (60, struct.pack(">IQ", 65536, 65536)))
fresh("l1-max.qcow2", "1G")                     # the largest L1 table QEMU takes, 32 MiB, on a sparse file of 1 TiB
patch("l1-max.qcow2", (36, struct.pack(">IQ", (32 << 20) // 8, 1 << 30)))
os.truncate("l1-max.qcow2", 1 << 40)
fresh("snap-max.qcow2", "1G")                   # as many snapshots as QEMU takes, their table a hole
patch("snap-max.qcow2", (60, struct.pack(">IQ", 65535, 1 << 30)))
os.truncate("snap-max.qcow2", 1 << 40)
fresh("bitmaps.qcow2", "1G")                    # a bitmap directory that is a hole: extension 0x23852875
n = struct.unpack(">I", open("bitmaps.qcow2", "rb").read(104)[100:104])[0]
patch("bitmaps.qcow2", (88, struct.pack(">Q", 1)), (n, struct.pack(">II", 0x23852875, 24) + struct.pack(">IIQQ", 65535, 0, 64 << 20, 1 << 30)))
os.truncate("bitmaps.qcow2", 1 << 40)
open("vmdk.img", "w").write(f'# Disk DescriptorFile\nversion=1\nCID=fffffffe\nparentCID=ffffffff\ncreateType="monolithicFlat"\nRW 128 FLAT "{SECRET}" 0\n')
open("short.qcow2", "wb").write(b"QFI\xfb\0\0\0\3")
# raw whose content is a qcow2 with a backing file, said to be raw: a guest sees its bytes, and QEMU follows nothing
subprocess.run(["cp", "backing.qcow2", "raw-in-disguise.img"], check=True)

MUST = {"backing.qcow2": "header: a backing", "backing-json.qcow2": "header: a backing", "backing-v2.qcow2": "header: a backing", "datafile.qcow2": "header: an external", "datafile-nobit.qcow2": None,
        "huge.qcow2": "virtual size", "exabyte.qcow2": "virtual size", "l1-huge.qcow2": "", "refcount-huge.qcow2": "", "snapshots.qcow2": None, "l1-max.qcow2": None, "snap-max.qcow2": None, "bitmaps.qcow2": None,
        "vmdk.img": "header: vmdk", "short.qcow2": "header: cut"}  # a text: refused so; None: either way, bounded and with no other file read
clouds = {p: "OK" for p in sorted(glob.glob("/images/*"))}


def looked_at(name, *more):
    """check.py under strace: (what it said, seconds, the peak memory of its children in MiB, the files opened under /tmp/w or the images' folder that are not the image)."""
    t = time.monotonic()
    r = sh("strace", "-f", "-qq", "-e", "trace=open,openat,openat2", "-o", "/tmp/trace", "/usr/bin/time", "-f", "PEAK %M", "python3", "-I", "/lab/check.py", name, "20", *more)
    took = time.monotonic() - t
    opened = {os.path.join(W, p) for p in re.findall(r'open\w*\([^"]*"([^"]+)"[^=]*= \d', open("/tmp/trace").read())}
    others = sorted(p for p in opened if p.startswith((W, "/images", "/etc/shadow")) and p != os.path.join(W, name))
    said = (r.stdout + r.stderr).strip().splitlines()
    peak = next(int(x.split()[1]) for x in said if x.startswith("PEAK")) / 1024
    return next(x for x in said if x.startswith(("OK", "REFUSED"))), took, peak, others


for name, must in {**MUST, **clouds}.items():
    said, took, peak, others = looked_at(name)
    fine = not others and took < 32 and peak < 2048 and (must is None or (said.startswith("OK") if must == "OK" else said.startswith(f"REFUSED {must}")))
    bad += not fine
    print(f"{'as expected' if fine else 'NOT AS EXPECTED'}  {os.path.basename(name):24} {took:5.1f} s {peak:6.0f} MiB  other files read: {others or 'none'}  {said}", flush=True)
said, took, peak, others = looked_at("raw-in-disguise.img", "raw")
r = sh("qemu-io", "-r", "-f", "raw", "-c", "read -v 0 16", "raw-in-disguise.img")
fine = said.startswith("OK raw") and "51 46 49 fb" in r.stdout and not others
bad += not fine
print(f"{'as expected' if fine else 'NOT AS EXPECTED'}  raw-in-disguise as raw: {said}; its first bytes are the qcow2 header itself, no file is followed; others: {others or 'none'}")

print("--- controls: the same without the check")
for name in ("backing.qcow2", "backing-json.qcow2", "datafile.qcow2"):
    r = sh("qemu-io", "-r", "-f", "qcow2", "-c", "read -v 0 32", name)
    print(f"QEMU's own block layer on {name}: {'READS THE SECRET' if '53 45 43 52 45 54' in r.stdout else 'does not: ' + (r.stderr + r.stdout)[:160]!r}")
r = sh("qemu-img", "info", "vmdk.img")
print("qemu-img info, no format named, on vmdk.img:", "follows it: format " + (re.search("file format: (.*)", r.stdout) or [0, "?"])[1])

# the limits themselves: programs in qemu-img's place that use memory, CPU time or time without end, side by side
procs = []
for what, body in (("memory", "import mmap\nx = []\nwhile True: x.append(mmap.mmap(-1, 64 << 20))"), ("CPU time", "while True: pass"), ("wall time", "import time; time.sleep(300)")):
    at = "/tmp/fake-" + what.replace(" ", "-")
    os.makedirs(at)
    open(f"{at}/qemu-img", "w").write(f"#!/usr/bin/python3\n{body}\n")
    os.chmod(f"{at}/qemu-img", 0o755)
    procs.append((what, time.monotonic(), subprocess.Popen(["python3", "-I", "/lab/check.py", "huge.qcow2", "20"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "PATH": f"{at}:" + os.environ["PATH"]})))
for what, t, p in procs:
    said = p.communicate()[0]
    took = time.monotonic() - t
    fine = p.returncode == 1 and took < 32 and (what != "memory" or "MemoryError" in said or "Cannot allocate" in said)
    bad += not fine
    print(f"{'as expected' if fine else 'NOT AS EXPECTED'}  a stand-in for qemu-img without end in {what}: ended after at most {took:.1f} s, {said.strip()[-120:]!r}", flush=True)
print("NOT AS EXPECTED:" if bad else "all as expected:", bad)
raise SystemExit(bool(bad))
