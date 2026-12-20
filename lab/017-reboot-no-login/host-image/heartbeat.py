"""The host-side container's stand-in program: every 2 s, write $HOME/heartbeat with the time, its
uid and what the broker answers to image.list (the broker serves only the user's uid)."""
import json, os, socket, time
while True:
    try:
        c = socket.socket(socket.AF_UNIX); c.connect("/run/claude-sandbox/broker.sock")
        c.sendall(b'{"v": 1, "op": "image.list", "args": {}}\n')
        said = c.makefile("rb").readline().decode().strip() or "(closed without an answer)"
        c.close()
    except OSError as e:
        said = f"broker: {e}"
    with open(os.path.join(os.environ["HOME"], "heartbeat"), "w") as f:
        f.write(json.dumps({"t": time.time(), "uid": os.getuid(), "broker": said[:200]}) + "\n")
    time.sleep(2)
