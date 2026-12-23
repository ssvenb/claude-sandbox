"""Acceptance: REQUIREMENTS.md › Web UI › Session lifecycle, WEB-37: when the web UI server starts, it
resumes each chat session whose holder went without saying how it ended (a reboot), as soon as
Docker answers (or once it has waited 300 s for it), and the session carries on as it was.

The server's start is its sessions' restore (what drivers/web/main.py does as it comes up), on a
session daemon that came up with the machine; a chat on the stand-in run.sh (tests/support's `chat`,
as it is), killed with the machine mid-turn; a `docker` that does not answer until the test lets it.
"""
import os
import signal
import time
from pathlib import Path

from domain import sessions, state
from support.web import sent_prompts

from services.sandbox.host import sessions as service

DOCKER_LATE = '#!/bin/sh\n[ "$1" != info ] && exit 0\n[ -e "{ready}" ] || exit 1\necho \'{{"Runtimes": {{}}}}\'\n'


def killed_with_the_machine(chat, real):
    """The daemon, the holder and the sandbox go at once, without a word; a daemon comes up after."""
    with chat.daemon.all.lock:
        real._data = real._end = real.save = real.close = lambda *_: None
        real.sock.shutdown(service.socket.SHUT_RDWR)
        holder = int(Path(f"/proc/{real.pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        os.kill(holder, signal.SIGKILL)
        os.killpg(real.pid, signal.SIGKILL)
    for _ in range(100):
        try:
            os.kill(real.pid, 0)
            time.sleep(0.02)
        except ProcessLookupError:
            break
    after = service.Sessions(chat.daemon.dir)
    after.restore()
    chat.daemon.sessions = chat.daemon.all = after


def resumed(run_id):
    with state.lock:
        return next((b for b in state.sessions.values() if b.run_id == run_id and b.exit is None), None)


def test_WEB_37_the_server_resumes_a_chat_lost_with_the_machine_as_soon_as_docker_answers(chat, monkeypatch):
    """WEB-37: a chat killed with the machine mid-turn; the server starts while Docker does not answer
    yet: nothing is resumed then; once Docker answers, the chat is resumed within a few seconds
    (not after the 300 s wait), in the ended one's place, and carries on its turn."""
    monkeypatch.setenv("HOME", str(chat.daemon.home))  # the server's HOME: the sandbox service there keeps the runs' records (SBX-17)
    ready = chat.tmp / "docker-ready"
    (chat.tmp / "bin/docker").write_text(DOCKER_LATE.format(ready=ready))
    s = chat(task="long")
    real = chat.until(s, lambda r: r.status() == "working")
    killed_with_the_machine(chat, real)
    state.sessions.clear()
    sessions.restore()  # the web UI server starting
    time.sleep(2)
    assert resumed(s.run_id) is None, "resumed before Docker answered"
    ready.touch()
    back = None
    for _ in range(250):  # 5 s
        back = resumed(s.run_id)
        if back:
            break
        time.sleep(0.02)
    assert back is not None, "not resumed within 5 s of Docker answering"
    assert back.kind == "resume" and len(state.sessions) == 1
    chat.until(back, lambda r: len(sent_prompts(chat)) == 2)
    assert "while you were working on your turn" in sent_prompts(chat)[1]  # it carries on as it was
    back.stop()
    chat.until(back, lambda r: r.exit is not None)
