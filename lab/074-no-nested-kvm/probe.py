#!/usr/bin/env python3
"""Whether a guest whose QEMU has the CPU's virtualization flag off has a usable /dev/kvm: two Debian VMs from the same image, `-cpu host` (control) and `-cpu host,vmx=off` (svm=off on AMD); in each, as root:
the flag, the modules, the device, a node of it made by hand, KVM_CREATE_VM, and the CPU's own registers of its virtualization."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, docker, done, environment, say, sh, verdict  # noqa: E402

LOOK = r'''
import fcntl, json, os, re, subprocess
r = {}
info = open("/proc/cpuinfo").read()
r["flag"] = sorted(set(re.findall(r"\b(vmx|svm)\b", info)))
for m in ("kvm", "kvm_intel", "kvm_amd"):
    p = subprocess.run(["modprobe", m], capture_output=True, text=True); r["modprobe " + m] = "loaded" if p.returncode == 0 else p.stderr.strip()[-60:]
r["/dev/kvm"] = os.path.exists("/dev/kvm")
def vm(path):
    try:
        f = os.open(path, os.O_RDWR)
        v = fcntl.ioctl(f, 0xAE00, 0); fcntl.ioctl(f, 0xAE01, 0)
        return f"API {v}, KVM_CREATE_VM works"
    except OSError as e:
        return f"{type(e).__name__}: {e.strerror}"
r["use it"] = vm("/dev/kvm")
os.mknod("/root/kvm", 0o20600, os.makedev(10, 232)); r["a node made by hand"] = vm("/root/kvm")
subprocess.run(["modprobe", "msr"], capture_output=True)
for name, at in (("IA32_FEATURE_CONTROL", 0x3A), ("IA32_VMX_BASIC", 0x480), ("VM_HSAVE_PA (AMD)", 0xC0010117)):
    try:
        f = os.open("/dev/cpu/0/msr", os.O_RDONLY); r[name] = hex(int.from_bytes(os.pread(f, 8, at), "little"))
    except OSError as e:
        r[name] = e.strerror
print("SEEN " + json.dumps(r))
'''
FLAG = "vmx" if " vmx " in open("/proc/cpuinfo").read() else "svm"

environment()
say("#", "nested here:", sh("sh", "-c", "cat /sys/module/kvm_*/parameters/nested")[1])
run, guests = Run(74), []
try:
    image(run)
    seen = {}
    for n, cpu in ((51, "host"), (52, f"host,{FLAG}=off")):
        g = Guest(run, n, cpu=cpu)
        guests.append(g)
        took = g.login(60 * SLOW)
        verdict(took is not None, f"-cpu {cpu}: the VM boots; login after {took and round(took, 1)} s")
        g.put("/tmp/look.py", LOOK)
        said = sh("sudo", "docker", "exec", g.agent, "sh", "-c", "ssh -i /tmp/key -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/tmp/known -o HostKeyAlias=vm -o LogLevel=ERROR "
                  f"-o 'ProxyCommand=python3 -I /tmp/client.py {g.relay} 0123456789abcdef proxy' agent@vm 'sudo python3 -I -' < /tmp/look.py")[1]
        seen[cpu] = json.loads(said.split("SEEN ")[1])
        for k, v in seen[cpu].items():
            say(f"    {k}: {v}")
        say("    QEMU said:", [x for x in docker("logs", g.name)[1].splitlines() if not x.startswith("{")])
    on, off = seen.values()
    verdict(on["flag"] == [FLAG] and "works" in on["use it"], "control: with the flag the guest has a /dev/kvm that makes a VM")
    verdict(not off["flag"] and not off["/dev/kvm"] and "works" not in off["use it"] + off["a node made by hand"], "without it: no flag, no /dev/kvm, and no VM by a node made by hand")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
