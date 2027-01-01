#!/usr/bin/env python3
"""ASM-91: a Debian guest of 4 GiB, QEMU with RLIMIT_AS of the guest's memory plus 2 GiB, SECONDS under load (memory filled and read again, the disk written, both CPUs busy, the network through the relay); then QEMU is asked, by
its control socket, for 3 GiB more, and is refused while the guest goes on; and with no allowance at all QEMU does not start.

    probe.py [SECONDS] [MIB]     600 s; how much memory the guest fills: 3000 (on a machine with less than that to spare, less)

The first run of this (results/emulated-first.log) had QEMU die as it booted the guest: so the limit is tried three times as the assumption has it, QEMU's address space noted each second, once without a limit to see what it takes,
and the load then runs with the one change that may help: MALLOC_ARENA_MAX=1, by which glibc keeps no arena of 64 MiB or more for each thread."""
import json
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, clock, docker, done, environment, say, sh, until, verdict  # noqa: E402

SECONDS, MIB = int(sys.argv[1]) if len(sys.argv) > 1 else 600, int(sys.argv[2]) if len(sys.argv) > 2 else 3000
GIB = 1 << 30
LOAD = (f"sudo mount -t tmpfs -o size={MIB + 50}m none /mnt; end=$(( $(date +%s) + {SECONDS} )); n=0; (while [ $(date +%s) -lt $end ]; do sha256sum /dev/zero & p=$!; sleep 5; kill $p; done) >/dev/null 2>&1 & "
        f"while [ $(date +%s) -lt $end ]; do dd if=/dev/urandom of=/mnt/x bs=1M count={MIB} status=none; a=$(sha256sum < /mnt/x); [ \"$a\" = \"$(sha256sum < /mnt/x)\" ] || echo CORRUPT; "
        f"dd if=/mnt/x of=$HOME/x bs=1M count=200 conv=fsync status=none; rm /mnt/x $HOME/x; n=$((n+1)); echo round $n; done; echo LOAD-DONE; free -m | sed -n 2p; dmesg 2>/dev/null | grep -ci oom")
QMP = '''
import json, socket
s = socket.socket(socket.AF_UNIX); s.connect("/tmp/qmp"); f = s.makefile("rw")
f.readline()
for c in ({"execute": "qmp_capabilities"}, {"execute": "object-add", "arguments": {"qom-type": "memory-backend-ram", "id": "more", "size": 3 << 30}}, {"execute": "query-status"}):
    f.write(json.dumps(c) + "\\n"); f.flush()
    while "event" in (a := json.loads(f.readline())): pass
    print(json.dumps(a))
'''


def memory(g):
    said = docker("exec", g.name, "sh", "-c", "for p in /proc/[0-9]*; do grep -q qemu-system $p/comm && grep -E 'VmPeak|VmSize|VmHWM|VmRSS' $p/status && grep 'address space' $p/limits; done")[1]
    return {k: int(v) for k, v in re.findall(r"(Vm\w+):\s+(\d+) kB", said)}, " ".join(re.findall(r"Max address space\s+(\d+)", said))


environment()
say("#", sh("sh", "-c", "free -m | sed -n 2p")[1], "(this machine's memory, MiB: total used free shared cache available)")
run, guests = Run(63), []
try:
    image(run)
    def boots(n, what, **how):
        """Whether the guest takes a login; what QEMU's address space came to meanwhile."""
        g, seen, over = Guest(run, n, memory=4096, **how), {}, threading.Event()
        guests.append(g)

        def watch():
            while not over.wait(1):
                m, _ = memory(g)
                if m:
                    n_ = docker("exec", g.name, "sh", "-c", "for p in /proc/[0-9]*; do grep -q qemu-system $p/comm && { grep Threads $p/status; grep -cE '^[0-9a-f]+-[0-9a-f]+ ---p' $p/maps; }; done")[1].split()
                    seen.update({k: max(v, seen.get(k, 0)) for k, v in m.items()}, threads=max(int(n_[1]) if len(n_) > 1 else 0, seen.get("threads", 0)))
        t = threading.Thread(target=watch)
        t.start()
        try:
            took, why = g.login(60 * SLOW), ""
        except RuntimeError as e:
            took, why = None, str(e)
        if took is not None:
            g.ssh("sudo sh -c 'for i in $(seq 40); do dd if=/dev/vda of=/dev/null bs=64k count=400 skip=$((i*200)) iflag=direct status=none & done; wait'", 60 * SLOW)
            alive = docker("inspect", "-f", "{{.State.Running}}", g.name)[1] == "true"
            took, why = (took, "") if alive else (None, "ended as 40 readers used the disk at once: " + docker("logs", g.name)[1].splitlines()[-1])
        over.set()
        t.join()
        say(f"{what}: {'up' if took else 'ENDED: ' + why}; VmPeak {seen.get('VmPeak', 0) / 1024 / 1024:.2f} GiB, VmHWM {seen.get('VmHWM', 0) / 1024 / 1024:.2f} GiB, at most {seen.get('threads')} threads")
        return g if took else None

    as_asked = [boots(n, f"RLIMIT_AS = guest + 2 GiB, try {n - 4}", limit_as=6 * GIB) for n in (5, 6, 7)]
    verdict(all(as_asked), f"the assumption as it is: a 4 GiB guest starts and stays up under RLIMIT_AS = 6 GiB, in {sum(map(bool, as_asked))} of 3")
    [run.port("workload.remove", name=x.name) for x in guests]
    free = boots(8, "no limit")
    run.port("workload.remove", name=guests[-1].name)
    g = boots(9, "RLIMIT_AS = guest + 2 GiB, MALLOC_ARENA_MAX=1", limit_as=6 * GIB, arenas=1)
    if not verdict(g, "with MALLOC_ARENA_MAX=1 it starts and stays up under the same limit"):
        raise SystemExit(1)
    say("at the login:", *memory(g))
    lines, began = [], clock()
    t = threading.Thread(target=lambda: lines.extend(g.ssh(LOAD, SECONDS + 300 * SLOW)[1].splitlines()))
    t.start()
    peak = {}
    while t.is_alive():
        m, _ = memory(g)
        peak = {k: max(v, peak.get(k, 0)) for k, v in m.items()} or peak
        t.join(5)
    say(f"the load, {clock() - began:.0f} s, {MIB} MiB filled each round:", lines[-4:])
    verdict("LOAD-DONE" in lines and "CORRUPT" not in lines and clock() - began >= SECONDS, "the load went through, memory read back as written")
    say("QEMU's peak:", {k: f"{v / 1024 / 1024:.2f} GiB" for k, v in peak.items()}, f"so {peak['VmPeak'] / 1024 / 1024 - 4:.2f} GiB of address space beside the guest's 4")
    said = docker("exec", g.name, "python3", "-I", "-c", QMP)[1]
    say(said)
    verdict("annot allocate" in said or "cannot set up" in said, "3 GiB more are refused to QEMU")
    verdict('"status": "running"' in said and g.ssh("echo alive", 60 * SLOW)[1] == "alive", "the guest goes on after that")
    h = Guest(run, 10, memory=4096, limit_as=4 * GIB)
    guests.append(h)
    ended = until(lambda: docker("inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", h.name)[1].startswith("exited"), 60 * SLOW)
    said = docker("logs", h.name)[1].splitlines()[-1]
    verdict(ended and "alloc" in said.lower(), f"control: with no allowance (RLIMIT_AS = 4 GiB) QEMU does not start: {said}")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
