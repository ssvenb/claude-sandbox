"""ASM-12 probe: the real job runner (src/services/interface/server/jobs.py) where it is run.
    probe.py CHECKOUT"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]) / "src"))
from services.interface.server import jobs  # noqa: E402  the system under test
from services.interface.wire import Error  # noqa: E402

ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
MARK = "317"  # sleep 317: the timed-out job's children, to find any that is left


def leftovers():
    found = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            cmd = p.read_bytes().replace(b"\0", b" ").decode().strip()
        except OSError:
            continue
        if cmd == f"sleep {MARK}":
            found.append(f"{p.parent.name}:{cmd}")
    return found


print(f"probe pid={os.getpid()} uid={os.getuid()} pid1={Path('/proc/1/cmdline').read_bytes().replace(bytes(1), b' ').decode().strip()!r}")
print("jobs.scopes() ->", jobs.scopes())
print("a job's answer ->", jobs.run(["python3", "-c", "print(42)"], ENV, None, 5))
sid = jobs.run(["python3", "-c", "import os, json; print(json.dumps([os.getpid(), os.getsid(0), os.getpgid(0)]))"],
               ENV, None, 5)
print(f"a job's [pid, sid, pgid] -> {sid} (probe's sid {os.getsid(0)}): own session = {sid[0] == sid[1] == sid[2]}")
t = time.monotonic()
try:
    # the job starts two grandchildren in the background (one in a session of its own), then sleeps
    jobs.run(["sh", "-c", f"sleep {MARK} & setsid sleep {MARK} & sleep {MARK}"], ENV, None, 1)
    print("a job past its timeout -> answered (NOT killed)")
except Error as e:
    print(f"a job past its timeout -> {e.kind}: {e} (after {time.monotonic() - t:.1f} s)")
time.sleep(0.5)
print("processes left of it ->", leftovers() or "none")
