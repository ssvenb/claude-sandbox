"""What a test run leaves behind (issue #537): the processes and files of a pytest process that is killed go with it (guard.py), and nobody else's."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from acceptance.guard import Guard
from acceptance.services import ADDRESSES, alive, new_block, drop_block, until
from support.harness import REPO

pytestmark = pytest.mark.skipif(Guard().socket is None, reason="no pidfd_open(2) here")

# A process as a pytest process is one, that has started: one with its block's addresses, in a session of its own; one below that without them, in another; one forked from it, still
# its image; and one of a block that it has given back; one
# that has its test's HOME alone. It says which, and waits to be killed, or for its input to end.
RUN = r"""
import json, os, subprocess, sys, tempfile, time
from acceptance import services
block, given = services.BLOCKS[-1], services.Block()
alone = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
below = "import subprocess, sys; subprocess.Popen(['sleep', '300'], env={}, start_new_session=True); open(sys.argv[1], 'w').close(); import time; time.sleep(300)"
up = tempfile.mktemp(dir=sys.argv[1])
daemon = subprocess.Popen([sys.executable, "-c", below, up], **alone)
while not os.path.exists(up):
    time.sleep(0.01)
[under] = [int(p) for p in open(f"/proc/{daemon.pid}/task/{daemon.pid}/children").read().split()]
other = subprocess.Popen(["sleep", "300"], env={services.ADDRESSES: given.value}, **alone)
if (forked := os.fork()) == 0:
    os.setsid()
    time.sleep(300)
homely = subprocess.Popen(["sleep", "300"], env={"HOME": sys.argv[1]}, **alone)
services.GUARD.home(sys.argv[1])
given.release()
tree = tempfile.mkdtemp(dir=sys.argv[1])
services.GUARD.removes(tree)
print(json.dumps({"left": [daemon.pid, under, forked, homely.pid], "other": other.pid, "tree": tree, "block": block.value}), flush=True)
sys.stdin.read()
"""


@pytest.fixture
def run(tmp_path):
    path = os.pathsep.join(map(str, (REPO / "tests", REPO / "src", REPO / "tests/stubs")))
    proc = subprocess.Popen([sys.executable, "-c", RUN, str(tmp_path)], env={**os.environ, "PYTHONPATH": path}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    said = json.loads(proc.stdout.readline())
    yield proc, said
    for pid in (proc.pid, *said["left"], said["other"]):
        if alive(pid):
            os.kill(pid, signal.SIGKILL)
    proc.stdin.close()
    proc.stdout.close()
    proc.wait(10)


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM, None], ids=["killed", "terminated", "at its end"])
def test_what_a_pytest_process_leaves_goes_with_it_however_it_goes(run, how):
    proc, said = run
    assert all(map(alive, said["left"])) and Path(said["tree"]).is_dir()
    if how is None:
        proc.stdin.close()
    else:
        proc.send_signal(how)
    proc.wait(10)
    until(lambda: not any(map(alive, said["left"])) and not Path(said["tree"]).exists(), 20)
    assert [pid for pid in said["left"] if alive(pid)] == [], "of [with its addresses, below that one, forked, in its HOME] these go on"
    assert not Path(said["tree"]).exists()


def test_what_a_worker_leaves_goes_when_the_first_process_of_its_run_is_killed(tmp_path):
    """As pytest-xdist has it: the worker has the first process's marks, and a guard of its own, which goes on until its work is done."""
    path = os.pathsep.join(map(str, (REPO / "tests", REPO / "src", REPO / "tests/stubs")))
    first = "import os, subprocess, sys; from acceptance import services; subprocess.run([sys.executable, '-c', *sys.argv[1:]])"
    proc = subprocess.Popen([sys.executable, "-c", first, RUN, str(tmp_path)], env={**os.environ, "PYTHONPATH": path}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    said = json.loads(proc.stdout.readline())
    try:
        proc.kill()
        until(lambda: not any(map(alive, said["left"])) and not Path(said["tree"]).exists(), 20)
        assert [pid for pid in said["left"] if alive(pid)] == [] and not Path(said["tree"]).exists()
    finally:
        for pid in (*said["left"], said["other"]):
            if alive(pid):
                os.kill(pid, signal.SIGKILL)
        proc.stdin.close()
        proc.stdout.close()
        proc.wait(10)


def test_a_block_given_back_is_not_the_processes_any_more(run):
    """Another run may have it by then, and processes with it in their environment."""
    proc, said = run
    proc.kill()
    proc.wait(10)
    until(lambda: not any(map(alive, said["left"])) and not Path(said["tree"]).exists(), 20)
    assert alive(said["other"]), "a process of a block given back was killed"


def test_this_process_has_a_guard_that_leaves_what_runs_alone():
    block = new_block()
    try:
        proc = subprocess.Popen(["sleep", "300"], env={ADDRESSES: block.value})
        assert not until(lambda: proc.poll() is not None, 1)
    finally:
        drop_block(block)
    assert proc.wait(10) == -signal.SIGKILL
