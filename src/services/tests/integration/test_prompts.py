"""A prompt on its way to the agent (SBX-44, SBX-45) where only the parts together say what becomes of it: at the input of a real container, through a real Docker whose attachments are cut and a sandbox service that is killed in the middle of a big
prompt, which goes there in pieces; and as the run's process is killed with the bridge's confirmation on its way to it. The rest of the way is the acceptance tests' (test_prompts.py there), whose sessions these are."""
import contextlib
import hashlib
import json
import os
import random
import shutil
import signal
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from support.harness import load

from acceptance import real_docker
from acceptance.services import needs_services, until

prompts = load("src/services/tests/acceptance/test_prompts.py")
contained = load("src/services/tests/acceptance/contained.py")
fixtures = load("src/services/tests/acceptance/conftest.py")
cred, whole = fixtures.cred, prompts.whole

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

# A bridge as chat-wire.mjs is one, in Python, which the image has: it notes of each command it takes the text's digest.
BRIDGE = r'''
import hashlib, json, os, re
def emit(**event):
    os.write(1, ("\x1e" + json.dumps(event) + "\n").encode())
def note(**what):
    with open("/told/heard", "a") as f:
        f.write(json.dumps(what) + "\n")
emit(type="hello", agent="stand-in", confirms=True)
emit(type="ready", agent="stand-in", commands=[])
last, kept = 0, b""
while data := os.read(0, 65536):
    *lines, kept = (kept + data).split(b"\n")
    for line in lines:
        try:
            command = json.loads(line)
        except ValueError:
            note(torn=len(line))
            continue
        head = re.match(rb'\{"n": "([0-9a-f]{64})", ', line)
        whole = hashlib.sha256(line[head.end():]).hexdigest().encode() == head[1]
        if whole and command["n"] == last + 1:
            last = command["n"]
            note(took=hashlib.sha256(command["text"].encode()).hexdigest())
        else:
            note(damaged=command["n"]) if not whole else note(again=command["n"])
        emit(type="got", n=last)
'''


class Between:
    """What stands between the sandbox service and this machine's Docker: `.cut()` ends every connection there is, an attachment's among them, what is on it lost."""

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="bd-", dir="/tmp"))
        self.server, self.conns, self.lock = socket.socket(socket.AF_UNIX), [], threading.Lock()
        self.server.bind(str(self.folder / "docker.sock"))
        self.server.listen(64)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        with contextlib.suppress(OSError):
            while True:
                one, _ = self.server.accept()
                other = socket.socket(socket.AF_UNIX)
                other.connect("/var/run/docker.sock")
                with self.lock:
                    self.conns.append((one, other))
                for a, b in ((one, other), (other, one)):
                    threading.Thread(target=self._pass, args=(a, b), daemon=True).start()

    @staticmethod
    def _pass(a, b):
        with contextlib.suppress(OSError):
            while data := a.recv(1 << 16):
                b.sendall(data)
        with contextlib.suppress(OSError):
            b.shutdown(socket.SHUT_WR)

    def cut(self) -> None:
        with self.lock:
            conns, self.conns = self.conns, []
        for pair in conns:
            for one in pair:
                with contextlib.suppress(OSError):
                    one.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self.server.close()
        self.cut()
        shutil.rmtree(self.folder, ignore_errors=True)


@pytest.fixture
def real(cred, tmp_path):
    """A chat session whose agent's container is a real Docker's, with BRIDGE in it: `real()` the Chat, ready, its `.told()` what the bridge noted; `real.between` the Between, `real.runs` acceptance's (its `.killed()`, `.service`)."""
    real_docker.needed()
    if not os.path.exists("/var/run/docker.sock"):
        pytest.skip("this machine's Docker is not at /var/run/docker.sock")
    needs_services(cred.copy.root)
    between, runs, made = Between(), contained.Contained(cred), []
    (runs.tmp / "recipe").write_text(f"FROM {real_docker.IMAGE}\nENTRYPOINT {json.dumps(['python3', '-u', '-c', BRIDGE])}\n")
    cred.service.extra["DOCKER_HOST"] = f"unix://{between.folder}/docker.sock"  # the service's own (RTM-02)

    def start():
        run_id = os.urandom(3).hex()
        runs.ids.append(run_id)
        told = cred.sb.home / ".local/share/claude-sandbox/plugins/contained" / run_id / "told"
        told.mkdir(parents=True, mode=0o700)
        (told / "heard").touch()
        (told / "heard").chmod(0o666)
        cred.sb.env["RUN_ID"] = run_id
        file = cred.sb.config({**runs.config, "plugins": {"contained": {"enabled": True}}})
        project = file.with_name(f"{runs.project}.json")
        shutil.copy(file, project)
        one = prompts.Chat(cred.sb.home, tmp_path, "real", argv=[*cred.copy.command, "--run-id", run_id, "--chat"], env=cred.sb._env({"PROJECT_CONFIG_FILE": str(project)}), run_id=run_id)
        made.append(one)
        one.told = lambda: [json.loads(line) for line in (told / "heard").read_text().split("\n")[:-1]]
        return one.ready(120)
    start.between, start.runs = between, runs
    yield start
    try:
        if not runs.service.answers():
            runs.service.start()
        for one in made:
            one.ask("remove", id=one.id)
        until(lambda: not [one for one in made if real_docker.container(f"sandbox-{one.run_id}")], 20, 0.2)
    finally:
        runs.close()
        between.close()


def test_SBX_44_a_big_prompt_reaches_a_real_container_whole_once_and_in_order_though_its_input_is_cut_and_the_service_killed(real):
    """Regression for what went on in pieces: with one of them twice (the run's process sends again what the service that was killed had not said it took) or missing (an attachment that ended with it) within a text, the line could still be read, and
    the agent got a prompt that was not the user's."""
    one, dice, wanted = real(), random.Random(44), []
    for n in range(14):
        text = f"{n}:" + "".join(f"{dice.randrange(10**9):09}" for _ in range(40_000))  # 360 KB: six pieces
        one.prompt(text)
        wanted.append(hashlib.sha256(text.encode()).hexdigest())
        time.sleep(dice.choice([0, 0.003, 0.01, 0.02, 0.05]))
        if n % 3 == 2:
            real.runs.killed()
            real.runs.service.start()
        else:
            real.between.cut()

    def took():
        return [note["took"] for note in one.told() if "took" in note]
    until(lambda: len(took()) >= len(wanted), 60, 0.1)
    time.sleep(1)
    assert took() == wanted, f"SBX-44: {[wanted.index(t) if t in wanted else 'another' for t in took()]}: {[note for note in one.told() if 'took' not in note]}"
    assert until(lambda: not [e for e in one.users() if e.get("queued")], 15, 0.1)
    assert [note for note in one.told() if "took" not in note], "the check itself: nothing was cut on its way"


def test_SBX_45_the_runs_process_killed_with_the_confirmation_on_its_way_loses_no_prompt(whole, cred, tmp_path):
    """The one gap (ARCHITECTURE.md, A prompt on its way to the agent): the bridge took the second prompt, and its `got` was lost with the run's process. It counts as not delivered, and the resumed run's agent, another bridge, gets it: neither of the
    two has it twice, and it is not lost."""
    one, between = whole(), whole.between
    one.prompt("first")
    one.has(["first"], steady=0.5)
    assert until(lambda: not one.users()[0].get("queued"), 10, 0.02)
    holder = prompts.holder_of(one.id)
    [process] = map(int, Path(f"/proc/{holder}/task/{holder}/children").read_text().split())
    cuts = between.cuts
    between.arm(2)  # the service says that it took the input, then what the container printed: that, the `got` first, is lost with the connection
    one.prompt("second")
    assert until(lambda: between.cuts > cuts, 20, 0.0005), "the check itself: nothing was lost"
    os.kill(process, signal.SIGKILL)  # before it asks for the rest again, half a second later
    over = one.ended(60)
    assert one.took == ["first", "second"], one.took
    assert prompts.shown(over["events"]) == [("first", False, False), ("second", False, True)], f"the check itself, the confirmation came through: {prompts.shown(over['events'])}"
    one.notes.rename(tmp_path / "of-the-first.notes")

    def resumed():
        """A session of the run resumed, once it is ready; None where it ended: the run is open until the service takes the process of before as gone."""
        again = prompts.Chat(one.home, tmp_path, "whole", argv=[*cred.copy.command, "--resume", one.run_id, "--chat"], env=cred.sb._env({prompts.ADDRESSES: between.value}), run_id=one.run_id)
        again.notes = one.notes
        until(lambda: again.snapshot()["ready"] or again.snapshot()["session"]["exit"] is not None, 60, 0.1)
        return again if again.snapshot()["ready"] else None
    again = until(resumed, 60, 1)
    assert again, "the run is not resumed"
    try:
        assert until(lambda: "second" in again.took, 30, 0.05), again.took
        time.sleep(1)
        assert again.prompts() == ["second"], again.took
        assert not [e for e in again.users() if e.get("queued") or e.get("undelivered")]
    finally:
        again.ask("remove", id=again.id)
