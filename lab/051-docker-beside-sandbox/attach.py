"""docker run -it with input typed into it, on a real pseudo-terminal of the sandbox's own."""
import os, pty, select, sys, time
pid, fd = pty.fork()
if pid == 0: os.execvp("docker", ["docker", "run", "--rm", "-it", "alpine:3.22", "sh"])
out, sent, end = b"", False, time.time() + 80
while time.time() < end:
    if select.select([fd], [], [], 1)[0]:
        try: d = os.read(fd, 4096)
        except OSError: break
        if not d: break
        out += d
        if not sent and b"# " in out: os.write(fd, b"tty; echo typed-$((6*7)); exit 3\n"); sent = True
code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) if out else -1
print("tty and answer:", b"/dev/pts/" in out and b"typed-42" in out, "exit code:", code)
if b"typed-42" not in out: print(out[-600:].decode(errors="replace"))
