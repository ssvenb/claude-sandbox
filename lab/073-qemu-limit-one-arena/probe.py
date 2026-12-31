#!/usr/bin/env python3
"""ASM-103: QEMU with a Debian guest of 4 GiB and 2 CPUs, RLIMIT_AS of the guest plus 2 GiB and MALLOC_ARENA_MAX=1: STARTS (10) in a row, each with 40 readers of the guest's disk at once after the login; the last then SECONDS (600) under
load, which fills MIB (3000) of the guest's memory again and again. QEMU's address space is read each half second.

    probe.py [STARTS] [SECONDS] [MIB] [plain]     plain: without MALLOC_ARENA_MAX (ASM-91's way, a control)

Each start has a run of its own: a run's own network has 13 addresses, and each VM here a plugin's process on it."""
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, clock, docker, done, environment, say, verdict  # noqa: E402

ARGS = [a for a in sys.argv[1:] if a != "plain"]
ARENAS = None if "plain" in sys.argv else 1
STARTS, SECONDS, MIB = (int(a) for a in ARGS + ["10", "600", "3000"][len(ARGS):])
GIB = 1 << 30
READERS = "sudo sh -c 'for i in $(seq 40); do dd if=/dev/vda of=/dev/null bs=64k count=400 skip=$((i*200)) iflag=direct status=none & done; wait'; echo READ"
LOAD = (f"sudo mount -t tmpfs -o size={MIB + 50}m none /mnt; end=$(( $(date +%s) + {SECONDS} )); n=0; for c in 1 2; do (while [ $(date +%s) -lt $end ]; do timeout 5 sha256sum /dev/zero; done) >/dev/null 2>&1 & done; "
        f"while [ $(date +%s) -lt $end ]; do sudo dd if=/dev/urandom of=/mnt/x bs=1M count={MIB} status=none; a=$(sha256sum < /mnt/x); [ \"$a\" = \"$(sha256sum < /mnt/x)\" ] || echo CORRUPT; "
        f"dd if=/mnt/x of=$HOME/x bs=1M count=500 conv=fsync status=none; {READERS} >/dev/null; sudo rm /mnt/x $HOME/x; n=$((n+1)); echo round $n; done; echo LOAD-DONE")
LOOK = "for p in /proc/[0-9]*; do grep -q qemu-system $p/comm && grep -E 'VmPeak|VmHWM|Threads' $p/status && grep 'address space' $p/limits && { tr '\\0' '\\n' < $p/environ | grep MALLOC_ARENA; }; done"


class Watch:
    """QEMU's peaks while the block runs."""

    def __init__(self, g):
        self.g, self.over, self.seen, self.fixed = g, threading.Event(), {}, ""
        self.t = threading.Thread(target=self.look)

    def look(self):
        while not self.over.wait(0.5):
            said = docker("exec", self.g.name, "sh", "-c", LOOK)[1]
            for k, v in re.findall(r"(VmPeak|VmHWM|Threads):\s+(\d+)", said):
                self.seen[k] = max(int(v), self.seen.get(k, 0))
            if found := re.search(r"address space\s+(\d+)[^\n]*\n?(MALLOC_ARENA_MAX=\d+)?", said):
                self.fixed = f"limit {int(found[1]) / GIB:.0f} GiB, {found[2] or 'no MALLOC_ARENA_MAX'}"

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.t.join()

    def __str__(self):
        return f"{self.fixed}; VmPeak {self.seen.get('VmPeak', 0) / 1024 / 1024:.2f} GiB, VmHWM {self.seen.get('VmHWM', 0) / 1024 / 1024:.2f} GiB, at most {self.seen.get('Threads')} threads"


def up(g):
    return docker("inspect", "-f", "{{.State.Running}}", g.name)[1] == "true"


environment()
run, guests, ok = Run(73), [], 0  # the first alone is for the image
try:
    image(run)
    for n in range(1, STARTS + 1):
        if n > 1:
            run.forget()
            run = Run(1000 + n)
        g = Guest(run, 30 + n, memory=4096, cpus=2, limit_as=6 * GIB, arenas=ARENAS)
        guests.append(g)
        with Watch(g) as w:
            try:
                took, why = g.login(60 * SLOW), ""
            except RuntimeError as e:
                took, why = None, str(e)
            read = took is not None and "READ" in g.ssh(READERS, 120 * SLOW)[1]
        fine = bool(took and read and up(g))
        ok += fine
        say(f"start {n}: {'up' if fine else 'NOT UP: ' + (why or docker('logs', g.name)[1][-200:])}, login after {took and round(took, 1)} s, 40 readers {'done' if read else 'NOT done'}; {w}")
    verdict(ok == STARTS, f"{ok} of {STARTS} starts in a row")
    began = clock()
    with Watch(g) as w:
        lines = g.ssh(LOAD, SECONDS + 300 * SLOW)[1].splitlines()
    verdict("LOAD-DONE" in lines and "CORRUPT" not in lines and up(g) and clock() - began >= SECONDS, f"{clock() - began:.0f} s of load, {MIB} MiB filled each round: {lines[-2:]}; {w}")
    if not up(g):
        say("QEMU's last words:", docker("logs", g.name)[1].splitlines()[-2:], docker("inspect", "-f", "exit {{.State.ExitCode}}, killed for memory: {{.State.OOMKilled}}", g.name)[1])
    verdict(g.ssh("nproc; free -m | sed -n 2p", 60 * SLOW)[1].startswith("2"), "the guest answers after it, with 2 CPUs")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
