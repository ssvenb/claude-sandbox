"""ASM-20 (c), on the host: `run.sh --attach ID` (drivers/cli/main.py with this python3, no venv) on a
pseudo-terminal of its own: waits for the session's prompt, types a line, reads the session's echo of
it, then detaches with Ctrl-P Ctrl-Q, as a person would.    attach.py CHECKOUT ID"""
import os
import pty
import select
import sys
import time

checkout, sid = sys.argv[1], sys.argv[2]
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.executable, [sys.executable, "-I", f"{checkout}/drivers/cli/main.py", "--attach", sid])
seen = b""


def read_until(word, within=15):
    global seen
    end = time.monotonic() + within
    while word not in seen and time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                seen += os.read(fd, 4096)
            except OSError:
                break
    return word in seen


print("    attached, the session's first line seen:", read_until(b"ready in pid"))
os.write(fd, b"hello from the host\r")
print("    typed 'hello from the host', the session's echo seen:", read_until(b"the container got: hello from the host"))
os.write(fd, b"\x10\x11")  # Ctrl-P Ctrl-Q
print("    Ctrl-P Ctrl-Q, detached:", read_until(b"Detached"))
_, status = os.waitpid(pid, 0)
print("    run.sh --attach exit status:", os.waitstatus_to_exitcode(status))
print("    what the terminal showed:")
for line in seen.decode(errors="replace").replace("\r", "").splitlines():
    if line.strip():
        print("      |", line.strip()[:120])
