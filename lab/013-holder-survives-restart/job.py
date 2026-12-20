"""The run's job, a stand-in for the driver interface's job command (views.py job), started by the
real sandbox daemon as `job.py stage RUN PID` with the run's env and its token. It beats once a
second (LAB/RUN/job.beat) and, once LAB/RUN/job.go exists, calls the daemon back as the run's agent
(`staged`, SBX-03) with its token, writing the answer to LAB/RUN/job.said."""
import json
import os
import socket
import sys
import time
from pathlib import Path

lab = Path(os.environ["LAB"]) / sys.argv[2]  # stage RUN PID: its files in LAB/RUN
lab.mkdir(exist_ok=True)
(lab / "job.pid").write_text(f"{os.getpid()} {sys.argv[1:]}")
sock = Path(os.environ["HOME"]) / ".local/state/claude-sandbox/sessions/daemon.sock"


def call(op, args):
    c = socket.socket(socket.AF_UNIX)
    c.connect(str(sock))
    f = c.makefile("rb")
    tok = os.environ["SANDBOX_SERVICE_TOKEN"]
    for o, a in (("hello", {}), (op, args)):
        c.sendall((json.dumps({"v": 1, "op": o, "args": a, "token": tok}) + "\n").encode())
        said = json.loads(f.readline())
    return said


done = False
while not (lab.parent / "job.stop").exists():
    (lab / "job.beat").write_text(str(time.time()))
    if (lab / "job.go").exists() and not done:
        (lab / "job.said").write_text(json.dumps(call("staged", {})))
        done = True
    time.sleep(1)
