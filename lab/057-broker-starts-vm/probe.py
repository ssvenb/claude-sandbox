#!/usr/bin/env python3
"""ASM-86: a program that a plugin started with start_process registers the VM's container with the token it was handed; how long after the run's session ended the container is gone, the program alive, killed before, or its run's
connection simply gone. Docker itself is asked whether it is there.

    probe.py [ROUND…]     1 to 5; all without"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "kvm-host"
sys.path.insert(0, str(HERE))
from host import IMAGE, SLOW, UID, Run, clock, docker, done, environment, image, kvm_gid, say, sh, there, until, verdict  # noqa: E402

# What runs in the plugin's process's container: the lab's client, then the call with the token the product mounted there.
PROGRAM = (HERE / "cs.py").read_text() + '''
import sys, time
tok = open(os.environ["SANDBOX_HANDED"] + "/token").read()
print("caller", tok.rpartition(".")[0], "uid", os.getuid(), flush=True)
spec = json.loads(sys.argv[1])
try:
    print("registered", Wire("sandbox", tok).call("register_container", spec=spec), flush=True)
except Exception as e:
    print("refused", e, flush=True)
time.sleep(3600)
'''
VM = "exec qemu-system-x86_64 -accel kvm -cpu host -m 256 -nodefaults -display none -serial stdio -no-reboot -kernel /guest/vmlinuz -initrd /guest/initrd -append 'console=ttyS0 quiet panic=-1 lab.ssh lab.key=none'"


def one(n, how):
    import json
    run, vm = Run(10 + n), f"lab-vm-{n}"
    try:
        image(run)
        spec = {"name": vm, "image": IMAGE, "command": "sh", "args": ["-c", VM], "features": ["kvm"], "unprivileged": True, "user": f"{UID}:{kvm_gid(run)}"}
        process = run.plugin.call("start_process", name="broker", command=["python3", "-I", "-c", PROGRAM, json.dumps(spec)])
        up = until(lambda: "GUEST-SSH" in docker("logs", vm)[1], 60 * SLOW, 0.5)
        said = docker("logs", process)[1]
        if n == 1:
            say(said)
        if not verdict(up and f"registered {vm}" in said, f"{how}: the process {process} registered {vm}, whose guest is up"):
            say(said, docker("logs", vm)[1][-500:])
        if how == "process killed before":
            docker("kill", "-s", "KILL", process)
            until(lambda: docker("inspect", "-f", "{{.State.Running}}", process)[1] != "true", 20)
            left = not until(lambda: not there(vm), 5)
            verdict(left, "  the process alone killed: 5 s later the VM's container is still there (the run is open)")
        t, began = clock(), time.time()
        run.drop() if how == "connection gone" else run.end()
        answered = clock() - t
        gone = until(lambda: not there(vm), 60, 0.05)
        took = clock() - t
        if how == "connection gone":  # the session ends only once the service has given the run up, 8 to 10 s after its connection went (SVC-34): when, its log says
            closed = sh("sudo", "journalctl", "-t", "claude-sandbox-sandbox", "-o", "short-unix", "--no-pager", "-g", f"{run.id}: closed")[1].splitlines()
            ended = float(next(x for x in closed if x[:1].isdigit()).split()[0]) - began
            verdict(gone and took - ended < 10, f"  {how}: {vm} gone {took:.1f} s after the connection went, {took - ended:.1f} s after the session's end, which the service logged {ended:.1f} s after the connection went")
        else:
            verdict(gone and took < 10, f"  {how}: {vm} gone {took:.1f} s after the session's end was asked for (close_run answered after {answered:.1f} s)")
        until(lambda: not there(process), 30)
        verdict(not there(process), "  the process's own container is gone too")
    finally:
        run.forget()


environment()
for n, how in enumerate(("process alive", "process alive", "process killed before", "process killed before", "connection gone"), 1):
    if len(sys.argv) < 2 or str(n) in sys.argv[1:]:
        one(n, how)
done()
