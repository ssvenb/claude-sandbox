#!/usr/bin/env python3
"""ASM-92: in a Debian VM as 061's (-cpu host), a user of the guest, of its group kvm, opens the guest's /dev/kvm and boots a Debian cloud image with -accel kvm to a login prompt within 120 s. The tiny guest of the lab first.

    probe.py [tiny]     tiny: that one alone, with QEMU copied in: where a third level is too slow for Debian"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "kvm-host"
sys.path.insert(0, str(HERE))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, clock, done, environment, say, sh, verdict  # noqa: E402

TINY = sys.argv[1:] == ["tiny"]
QEMU = "qemu-system-x86_64 -accel kvm -cpu host -nodefaults -display none -serial stdio -no-reboot"

environment()
say("#", "nested here:", sh("sh", "-c", "cat /sys/module/kvm_*/parameters/nested")[1])
run, guests = Run(64), []
try:
    image(run)
    g = Guest(run, 20, memory=1536)
    guests.append(g)
    if not verdict(g.login(60 * SLOW) is not None, "the VM is up"):
        g.why()
        raise SystemExit
    say(g.ssh("uname -r; systemd-detect-virt; grep -m1 -oE 'vmx|svm' /proc/cpuinfo; sudo modprobe -a kvm_amd kvm_intel 2>&1; ls -l /dev/kvm; cat /sys/module/kvm_*/parameters/nested")[1])
    verdict("crw" in g.ssh("ls -l /dev/kvm")[1], "the guest has a /dev/kvm")
    code, said = g.ssh("sudo sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends qemu-system-x86 >/dev/null' 2>&1 | tail -3; sudo usermod -aG kvm agent; which qemu-system-x86_64", 1800 * max(1, SLOW / 5))
    say("QEMU in the guest:", said)
    from debian import docker
    for f in ("vmlinuz", "initrd"):
        docker("exec", g.agent, "sh", "-c", f"cat /guest/{f} | ssh -i /tmp/key -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/tmp/known -o HostKeyAlias=vm -o 'ProxyCommand=python3 -I /tmp/client.py {g.relay} 0123456789abcdef proxy' agent@vm 'cat > {f}'")
    t = clock()
    said = g.ssh(f"id -nG; timeout {int(60 * SLOW)} {QEMU} -m 256 -kernel vmlinuz -initrd initrd -append 'console=ttyS0 quiet panic=-1'", 90 * SLOW)[1]
    verdict("GUEST-UP" in said and "KVM guest: 1" in said, f"the user `agent` boots the tiny guest with -accel kvm in there, {clock() - t:.1f} s: {said.splitlines()[-2:]}")
    if not TINY:
        t = clock()
        said = g.ssh("curl -fsSLo d.qcow2 https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-genericcloud-amd64-20261217-2695.qcow2; date +%s; "
                     f"(timeout {int(120 * SLOW)} {QEMU} -m 768 -drive file=d.qcow2,format=qcow2,if=virtio,snapshot=on > console 2>&1 &) ; for i in $(seq {int(120 * SLOW)}); do grep -aq 'login:' console && break; sleep 1; done; date +%s; tail -c 300 console", 200 * SLOW)[1]
        times = [int(x) for x in said.splitlines() if x.isdigit() and len(x) == 10]
        took = times[1] - times[0] if len(times) > 1 else None
        verdict("login:" in said, f"Debian's cloud image reaches its login prompt in there after {took} s")
        verdict(took is not None and took <= 120, "within 120 s") if SLOW == 1 else say("      (120 s is not measured here: this machine is emulated)")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
