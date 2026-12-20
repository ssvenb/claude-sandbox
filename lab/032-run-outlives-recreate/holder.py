# A run's holder stand-in, in the run container: serves DIR/sock (answers with the run and how many
# lines it has written) and writes DIR/out once a second, each line with what the sandbox service
# answered on the run's network (name "sandbox", port 9000), or "down".
import os, socket, sys, threading, time
d, run = sys.argv[1], sys.argv[2]; n = 0
def sock():
    p = f"{d}/sock"
    if os.path.exists(p): os.unlink(p)
    s = socket.socket(socket.AF_UNIX); s.bind(p); s.listen()
    while True:
        c, _ = s.accept(); c.sendall(f"holder {run} pid {os.getpid()}: {n} lines written\n".encode()); c.close()
threading.Thread(target=sock, daemon=True).start()
with open(f"{d}/out", "a") as out:
    while True:
        try:
            c = socket.create_connection(("sandbox", 9000), 0.5); a = c.recv(100).decode().strip(); c.close()
        except OSError as e:
            a = f"down ({type(e).__name__})"
        n += 1; out.write(f"{time.time():.3f} tick {n} {a}\n"); out.flush(); time.sleep(1)
