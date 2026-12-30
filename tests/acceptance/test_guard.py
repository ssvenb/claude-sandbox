"""What a test run leaves behind (issue #537): the processes and files of a pytest process that is killed go with it (guard.py), and nobody else's."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from acceptance import real_docker
from acceptance.guard import PLACE, Guard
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


def test_a_killed_runs_lock_goes_and_another_runs_stays(tmp_path):
    """pytest leaves a directory that has one alone for three days: a machine's disk fills with those of killed runs."""
    runs = tmp_path / "pytest-of-somebody"
    path = os.pathsep.join(map(str, (REPO / "tests", REPO / "src", REPO / "tests/stubs")))
    program = "import sys; from acceptance.guard import Guard; g = Guard(); print(flush=True); sys.stdin.read()"
    proc = subprocess.Popen([sys.executable, "-c", program], env={**os.environ, "PYTHONPATH": path, "PYTEST_DEBUG_TEMPROOT": str(tmp_path)},
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    with proc:
        proc.stdout.readline()
        for name, pid in (("pytest-0", proc.pid), ("pytest-1", os.getpid())):
            (runs / name).mkdir(parents=True)
            (runs / name / ".lock").write_text(str(pid))
        proc.kill()
    until(lambda: not (runs / "pytest-0/.lock").exists(), 20)
    assert not (runs / "pytest-0/.lock").exists() and (runs / "pytest-1/.lock").exists()


def test_a_killed_runs_containers_and_networks_go_and_another_tests_stay():
    """Of this machine's own Docker: no process of the run's, so found by their label and the address range held."""
    real_docker.needed()
    image, mine = real_docker.image(), f"claude-sandbox-guard-{os.getpid()}"
    path = os.pathsep.join(map(str, (REPO / "tests", REPO / "src", REPO / "tests/stubs")))
    program = """
import subprocess, sys
from acceptance import real_docker
image, mine, held = *sys.argv[1:], real_docker.Range()
serve = ("--entrypoint", "python3", image, "/peer.py", "serve", "x", "8000")
real_docker.docker("run", "--detach", "--name", mine + "-labelled", *serve)
subprocess.run(["docker", "network", "create", "--subnet", held.first(28), mine + "-net"], check=True, capture_output=True)
subprocess.run(["docker", "run", "--detach", "--name", mine + "-on-it", "--network", mine + "-net", *serve], check=True, capture_output=True)
print(flush=True)
sys.stdin.read()
"""
    real_docker.docker("run", "--detach", "--name", f"{mine}-other", "--entrypoint", "python3", image, "/peer.py", "serve", "x", "8000")
    there = lambda: {n for n in (*real_docker.docker("ps", "--all", "--format", "{{.Names}}").split(), *real_docker.networks()) if n.startswith(mine)}  # noqa: E731
    try:
        proc = subprocess.Popen([sys.executable, "-c", program, image, mine], env={**os.environ, "PYTHONPATH": path}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        with proc:
            proc.stdout.readline()
            assert there() == {f"{mine}-{w}" for w in ("labelled", "on-it", "net", "other")}
            proc.kill()
        until(lambda: there() == {f"{mine}-other"}, 60, 0.5)
        assert there() == {f"{mine}-other"}
    finally:
        real_docker.docker("rm", "--force", *(f"{mine}-{w}" for w in ("labelled", "on-it", "other")), check=False)
        real_docker.docker("network", "rm", f"{mine}-net", check=False)


def test_a_block_given_back_is_not_the_processes_any_more(run):
    """Another run may have it by then, and processes with it in their environment."""
    proc, said = run
    proc.kill()
    proc.wait(10)
    until(lambda: not any(map(alive, said["left"])) and not Path(said["tree"]).exists(), 20)
    assert alive(said["other"]), "a process of a block given back was killed"


def test_a_process_started_by_another_run_has_not_that_ones_mark(run):
    """What it inherited names the process that started it: this one, whose other processes go on."""
    proc, said = run
    ours = subprocess.Popen(["sleep", "300"], env={PLACE: os.environ[PLACE]})
    try:
        proc.kill()
        until(lambda: not any(map(alive, said["left"])) and not Path(said["tree"]).exists(), 20)
        assert ours.poll() is None, "a process of the run that started the killed one was killed with it"
    finally:
        ours.kill()
        ours.wait(10)


def test_this_process_has_a_guard_that_leaves_what_runs_alone():
    block = new_block()
    try:
        proc = subprocess.Popen(["sleep", "300"], env={ADDRESSES: block.value})
        assert not until(lambda: proc.poll() is not None, 1)
    finally:
        drop_block(block)
    assert proc.wait(10) == -signal.SIGKILL
