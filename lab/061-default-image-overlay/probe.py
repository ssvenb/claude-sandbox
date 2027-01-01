#!/usr/bin/env python3
"""ASM-93: two VMs at once from one container image whose layer holds the base file, each with an overlay in a volume of its own (plugin_volume), as <uid>:<kvm gid>, unprivileged: SSH within 60 s, the base file unchanged."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, docker, done, environment, say, verdict  # noqa: E402

environment()
run, guests = Run(61), []
SUM = "sha256sum /base/debian.qcow2 | cut -c1-64"
try:
    image(run)
    before = docker("run", "--rm", "--entrypoint", "sh", "claude-sandbox-kvmlab", "-c", SUM)[1]
    guests = [Guest(run, n) for n in (1, 2)]
    for g in guests:
        took = g.login(60 * SLOW)
        if not verdict(took is not None, f"VM {g.n}: SSH login, strict host key checking, {took and round(took, 1)} s after its container's start"):
            g.why()
        verdict(took is not None and took <= 60, f"VM {g.n}: within 60 s") if SLOW == 1 else say(f"      (within 60 s: {'yes' if took and took <= 60 else 'NO'}; no verdict, as this machine is slower than a host: LAB_SLOW={SLOW:g})")
    for g in guests:
        said = g.ssh(f"echo vm-{g.n} | sudo tee /etc/mark; sync; systemd-detect-virt; df -h / | tail -1; sudo cloud-init status")[1]
        say(f"VM {g.n}:", " | ".join(said.splitlines()))
    marks = [g.ssh("cat /etc/mark")[1] for g in guests]
    verdict(marks == ["vm-1", "vm-2"], f"both run, each with a disk of its own: {marks}")
    for g in guests:
        inside = docker("exec", g.name, "sh", "-c", f"id -u; id -g; grep CapEff /proc/self/status; {SUM}; ls -l /base/debian.qcow2 /v; touch /base/x 2>&1")[1]
        say(f"VM {g.n}'s container:", " | ".join(inside.splitlines()))
        verdict(before in inside, f"VM {g.n}: the base file has the sum of before, {before[:16]}…")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
