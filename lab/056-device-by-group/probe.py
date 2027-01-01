#!/usr/bin/env python3
"""ASM-85: ten containers, one after another, that a plugin registers with the feature `kvm`, unprivileged, as <uid>:<the gid runtime.info answers>, each boots a guest by QEMU with -accel kvm, a container with a
Docker daemon under Sysbox beside them. Then three controls: without the group, under Sysbox (#588), and what the container's user is."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from host import SLOW, UID, GID, Run, clock, docker, done, environment, image, kvm_gid, say, there, until, verdict  # noqa: E402

GUEST = ("ls -ln /dev/kvm; grep -E '^(Uid|Gid|Groups|CapEff|CapBnd|NoNewPrivs|Seccomp):' /proc/self/status | tr '\\n\\t' '; '; echo; cat /proc/self/uid_map; "
         "exec qemu-system-x86_64 -accel kvm -cpu host -m 256 -nodefaults -display none -serial stdio -no-reboot -kernel /guest/vmlinuz -initrd /guest/initrd -append 'console=ttyS0 quiet panic=-1'")
OPEN = "ls -ln /dev/kvm; id; python3 -c 'import os; os.open(\"/dev/kvm\", os.O_RDWR); print(\"OPENED\")' 2>&1 | tail -1"

environment()
run = Run(1)
try:
    image(run)
    gid = kvm_gid(run)
    say(f"runtime.info answers kvm: {gid}; the user is {UID}:{GID}; groups that the host's user has do not matter: only <uid>:<gid> is asked for")
    dind = "claude-sandbox-lab-dind"
    built = run.port("image.build", name=dind, recipe="FROM docker:29-dind\n")
    assert built["exit"] == 0, built["output"]
    run.register("lab-docker-on", ["dockerd-entrypoint.sh", "dockerd", "--host=unix:///var/run/docker.sock"], image=dind, features=["nested_containers"], unprivileged=False, outbound=True)
    up = until(lambda: run.port("workload.exec", name="lab-docker-on", command=["docker", "info", "-f", "{{.ServerVersion}}"]).get("exit") == 0, 120 * SLOW, 2)
    runtime = docker("inspect", "-f", "{{.HostConfig.Runtime}} running={{.State.Running}}", "lab-docker-on")[1]
    verdict(up and runtime == "sysbox-runc running=true", f"beside them: a container with a Docker daemon that answers, under {runtime}")
    ok = 0
    for n in range(1, 11):
        name, t = f"lab-kvm-{n}", clock()
        run.register(name, ["sh", "-c", GUEST], features=["kvm"], user=f"{UID}:{gid}")
        said = run.ended(name, 60 * SLOW)
        shape = json.loads(docker("inspect", name)[1])[0]["HostConfig"]
        fine = "GUEST-UP" in said and "KVM guest: 1" in said
        ok += fine
        if n == 1:
            say(said.strip())
            say("its container:", {k: shape[k] for k in ("Runtime", "Privileged", "CapAdd", "CapDrop", "SecurityOpt", "Devices", "GroupAdd", "UsernsMode", "NetworkMode")})
        say(f"start {n}: {'guest up' if fine else 'NO GUEST: ' + said[-400:]}, {clock() - t:.1f} s from register_container to the container's end; beside: {docker('inspect', '-f', '{{.State.Running}}', 'lab-docker-on')[1]}")
        run.port("workload.remove", name=name)
    verdict(ok == 10, f"{ok} of 10 starts opened /dev/kvm and booted a guest whose kernel detects KVM")
    say("host's node after them:", *docker("run", "--rm", "-v", "/dev:/hd:ro", "--entrypoint", "ls", "claude-sandbox-kvmlab", "-ln", "/hd/kvm"))
    for what, more, wanted in ((f"control: as {UID}:{GID}, without the device's group", {"features": ["kvm"], "user": f"{UID}:{GID}"}, False),
                               (f"control: under Sysbox, as {UID}:{gid} (what the agent's container has today, #588)", {"features": ["kvm", "nested_containers"], "user": f"{UID}:{gid}"}, False)):
        name = f"lab-control-{int('Sysbox' in what)}"
        run.register(name, ["sh", "-c", OPEN], **more)
        said = run.ended(name, 60 * SLOW)
        verdict(("OPENED" in said) == wanted, f"{what}: {said.strip().splitlines()}")
finally:
    run.forget()
gone = until(lambda: not there("lab-docker-on"), 30 * SLOW)
verdict(gone, "after the run's end nothing of it is left")
done()
