"""Acceptance: REQUIREMENTS.md › Web UI › Session lifecycle, WEB-37: when the web UI server starts, it
resumes each chat session whose holder went without saying how it ended (a reboot), as soon as
Docker answers (or once it has waited 300 s for it), and the session carries on as it was. And WEB-36: a restart of the
server alone ends no session.

The machine is HOME's sandbox service, a process of its own as its container starts it, and a chat on the stand-in run.sh
(tests/stubs/chat_run.py), all killed at once mid-turn, Docker's daemon with them; the service comes up again, and the web UI server after it (its main.py,
the stand-in in place of run.sh), beside a `docker` that does not answer until the test lets it. The same with a real machine that boots: tests/acceptance/test_stack_runs_end.py."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO, Sandbox
from support.web import STUB

from acceptance.services import SANDBOX, drop_block, kill_each, needs_services, new_block, prepare, service_daemon, until
from interfaces.driver.host import runs, sessions

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

DOCKER_LATE = '#!/bin/sh\n[ -e "{ready}" ] || {{ echo "Cannot connect to the Docker daemon" >&2; exit 1; }}\nexec "{docker}" "$@"\n'
SERVER = """
import runpy, sys
main, stub = sys.argv[1:3]
sys.path[0:0] = [main.rpartition("/")[0], sys.argv[3]]  # main.py's own folder first, as running it puts it
from interfaces.driver.host import runs
runs.command = lambda: [stub]
sys.argv = [main, "--port", "0"]
runpy.run_path(main, run_name="__main__")
"""


@pytest.fixture
def machine():
    """HOME, its services' environment file and one project, `proj`; the stand-in run.sh and docker in its bin/."""
    needs_services()
    block = new_block()
    home = Path(tempfile.mkdtemp(prefix="sbr-", dir="/tmp"))
    (home / "bin").mkdir()
    (home / "stub").mkdir()
    shutil.copy(STUB, home / "stub/run.sh")
    (home / "stub/run.sh").chmod(0o755)
    (home / "stand-in").mkdir()
    stand_in = Sandbox(home / "stand-in")
    stand_in.docker()
    (home / "docker-ready").touch()
    (home / "bin/docker").write_text(DOCKER_LATE.format(ready=home / "docker-ready", docker=stand_in.bin / "docker"))
    (home / "bin/docker").chmod(0o755)
    settings = home / ".config/claude-sandbox"
    (settings / "projects").mkdir(parents=True)
    (settings / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (settings / "projects/proj.json").write_text(json.dumps({"group": "work"}))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SANDBOX_", "XDG_")) and k != "INVOCATION_ID"}
    env.update(HOME=str(home), PATH=f"{home}/bin:{Path(sys.executable).parent}:/usr/bin:/bin", CLAUDE_SANDBOX_BROKER="",
               STUB_BOOT="0.05", STUB_DIR=str(home / "stub"), **{n: stand_in.env[n] for n in ("FAKE_DOCKER", "DOCKER_HOST", "CLAUDE_SANDBOX_NETWORK_RANGE")})
    prepare(home, env)
    yield home, env
    drop_block(block)
    stand_in.close()
    shutil.rmtree(home, ignore_errors=True)


def prompts(home) -> list[str]:
    """The prompts the stand-in agents were sent, in order."""
    file = home / "stub/commands"
    said = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
    return [c["text"] for c in said if c.get("type") == "prompt"]


def test_WEB_37_SBX_34_the_server_resumes_a_chat_lost_with_the_machine_as_soon_as_docker_answers(machine, monkeypatch):
    """WEB-37, SBX-34: a chat killed with the machine mid-turn, its holder and the sandbox service with it; the services come up
    again, while Docker does not answer yet: nothing is resumed then; once Docker answers, the session was lost and the chat is resumed (not after the 300 s wait), in the ended one's
    place, and carries on its turn."""
    home, env = machine
    daemon = service_daemon(home, SANDBOX, env)
    monkeypatch.setattr(runs, "command", lambda: [str(home / "stub/run.sh")])
    held = sessions.connect(env=env)
    chat = held.run("proj", "run", "0a1b2c", task="long", env=env)["session"]
    assert until(lambda: held.get(chat["id"])["status"] == "working", 30), held.get(chat["id"])
    assert until(lambda: len(prompts(home)) == 1, 10)
    [stub] = [int(p) for p in subprocess.run(["pgrep", "-f", str(home / "stub/run.sh")], capture_output=True, text=True).stdout.split()
              if b"holder" not in Path(f"/proc/{p}/cmdline").read_bytes()][:1]
    holder = int(Path(f"/proc/{stub}/stat").read_text().rsplit(")", 1)[1].split()[1])
    (home / "docker-ready").unlink()
    kill_each(daemon.proc.pid, holder, stub)  # the machine goes
    daemon.proc.wait(10)
    daemon.start()
    proc = subprocess.Popen([sys.executable, "-c", SERVER, str(REPO / "drivers/web/main.py"), str(home / "stub/run.sh"), str(REPO / "src")],
                            stdout=subprocess.PIPE, text=True, env=env, cwd=home)
    try:
        base = proc.stdout.readline().split()[1].rstrip("/")

        def listed() -> list[dict]:
            with urllib.request.urlopen(base + "/api/state", timeout=30) as said:
                return [s for s in json.load(said)["sessions"] if s["run_id"] == "0a1b2c"]
        assert [s["exit"] for s in listed()] == [None], f"SBX-28: not shown as running meanwhile: {listed()}"
        time.sleep(3)
        assert len(prompts(home)) == 1 and [s["id"] for s in listed()] == [chat["id"]], "resumed before Docker answered"
        (home / "docker-ready").touch()
        back = until(lambda: [s for s in listed() if s["exit"] is None and s["id"] != chat["id"]], 60)
        assert back, "WEB-37: not resumed within 60 s of Docker answering"
        assert back[0]["kind"] == "resume" and len(listed()) == 1, listed()
        assert until(lambda: len(prompts(home)) == 2, 20), "WEB-37: the resumed chat is told nothing"
        assert "while you were working on your turn" in prompts(home)[1]  # it carries on as it was
    finally:
        proc.terminate()
        proc.wait(20)
        proc.stdout.close()
        for s in held.list():
            held.remove(s["id"])
        daemon.stop()


def test_WEB_36_a_restart_of_the_server_cuts_no_session_off(own_services, machine):
    """WEB-36: a chat started through the web UI server is in the middle of a turn as the server is stopped, as systemd stops it
    (an update): the session goes on without it, and the server started next has it, running, in the same turn, takes its turn's
    interrupt and hands the agent, still the same one, the next prompt."""
    home, env = machine
    daemon = service_daemon(home, SANDBOX, env)
    held, servers = sessions.connect(env=env), []

    def serve():
        proc = subprocess.Popen([sys.executable, "-c", SERVER, str(REPO / "drivers/web/main.py"), str(home / "stub/run.sh"), str(REPO / "src")],
                                stdout=subprocess.PIPE, text=True, env=env, cwd=home)
        servers.append(proc)
        base = proc.stdout.readline().split()[1].rstrip("/")

        def ask(path, body=None):
            data = None if body is None else json.dumps(body).encode()
            with urllib.request.urlopen(urllib.request.Request(base + path, data, {"Content-Type": "application/json"}), timeout=60) as said:
                return json.load(said)
        return proc, ask

    def one(ask):
        [session] = ask("/api/state")["sessions"]
        return session
    try:
        first, ask = serve()
        sid = ask("/api/sessions", {"project": "proj", "kind": "run", "task": "long"})["id"]
        assert until(lambda: one(ask)["status"] == "working" and len(prompts(home)) == 1, 60), f"the check itself: {one(ask)}"
        first.terminate()
        first.wait(30)
        there = [(s["id"], s["exit"], s["status"]) for s in held.list()]
        assert there == [(sid, None, "working")], f"WEB-36: the server's end ended the session: {there}"
        _, ask = serve()
        now = one(ask)
        assert (now["id"], now["exit"], now["status"]) == (sid, None, "working"), f"WEB-36: {now}"
        ask(f"/api/sessions/{sid}/interrupt", {})
        assert until(lambda: one(ask)["status"] != "working", 60), f"WEB-36: the turn goes on: {one(ask)}"
        ask(f"/api/sessions/{sid}/messages", {"text": "and now this"})
        assert until(lambda: len(prompts(home)) == 2, 60), f"WEB-36: the agent got no prompt from the new server: {prompts(home)}"
        assert "and now this" in prompts(home)[1] and one(ask)["id"] == sid and one(ask)["exit"] is None
    finally:
        for proc in servers:
            proc.terminate()
            proc.wait(20)
            proc.stdout.close()
        for s in held.list():
            held.remove(s["id"])
        daemon.stop()
