"""The agent service's agent_login_put (src/services/agent/host/daemon.py, AGS-08): the user's login
file written for the agent's provider, its other keys kept, under a lock on its directory, replaced
in one step; served in this process."""
import fcntl
import json
import os
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path

import pytest

from services.agent.host import daemon as agent_daemon
from interfaces.service.host.agent import AgentService, Error
from services.interface import wire

KEY = b"k" * 32
RUN = "0a1b2c-1a2b3c4d"


@pytest.fixture
def svc():
    home = Path(tempfile.mkdtemp(prefix="al-", dir="/tmp"))
    (home / ".config/claude-sandbox").mkdir(parents=True)
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={os.environ['PATH']}\n")
    (home / ".config/claude-sandbox/environment").chmod(0o600)
    (home / wire.STATE).mkdir(parents=True, mode=0o700)
    (home / wire.STATE / wire.KEY).write_bytes(KEY)
    (home / wire.STATE / wire.KEY).chmod(0o600)
    service = agent_daemon.Agent()
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    service.start(env)
    threading.Thread(target=service.serve, daemon=True).start()
    AgentService(None, env).open_run(RUN, os.getpid(), {**env, "RUN_ID": "0a1b2c"})
    claude = home / ".claude"
    claude.mkdir()
    login = claude / ".credentials.json"
    login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "old"}, "mcpOAuth": {"a|1": {"accessToken": "a"}},
                                 "other": [1]}))
    login.chmod(0o600)

    class Svc:
        pass
    s = Svc()
    s.home, s.login, s.service = home, login, service
    s.agent = AgentService(wire.sign(f"agent:claude@{RUN}", KEY), env)
    s.plugin = AgentService(wire.sign(f"plugin:p@{RUN}", KEY), env)
    yield s
    service.stop()
    shutil.rmtree(home, ignore_errors=True)


def test_the_login_is_written_its_other_keys_kept_replacing_the_file_0600(svc):
    before = svc.login.stat().st_ino
    svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    saved = json.loads(svc.login.read_text())
    assert saved == {"claudeAiOauth": {"accessToken": "new"}, "mcpOAuth": {"a|1": {"accessToken": "a"}}, "other": [1]}
    assert svc.login.stat().st_ino != before and stat.S_IMODE(svc.login.stat().st_mode) == 0o600
    assert os.listdir(svc.login.parent) == [".credentials.json"]  # nothing left beside it


def test_an_entry_of_a_key_is_written_its_others_kept(svc):
    svc.agent.agent_login_put(str(svc.login), "mcpOAuth", {"accessToken": "b"}, entry="b|2")
    assert json.loads(svc.login.read_text())["mcpOAuth"] == {"a|1": {"accessToken": "a"}, "b|2": {"accessToken": "b"}}


def test_it_waits_for_the_lock_another_holds_on_the_directory(svc):
    fd = os.open(svc.login.parent, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    done = threading.Thread(target=svc.agent.agent_login_put, args=(str(svc.login), "claudeAiOauth", {"accessToken": "new"}))
    try:
        done.start()
        time.sleep(1)
        assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "old"
    finally:
        os.close(fd)
    done.join(10)
    assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "new"


def test_a_lock_held_too_long_gives_up_with_a_timeout(svc, monkeypatch):
    monkeypatch.setattr(agent_daemon, "LOCK_WAIT", 0.3)
    fd = os.open(svc.login.parent, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(Error) as e:
            svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    finally:
        os.close(fd)
    assert e.value.kind == "timeout"
    assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "old"


def test_the_callers_own_lock_handed_with_the_request_is_the_one_it_writes_under(svc):
    """A provider that holds the directory's lock hands its descriptor: written at once, no deadlock."""
    fd = os.open(svc.login.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"}, lock=fd)
        assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "new"
        other = os.open(svc.login.parent, os.O_RDONLY)  # still the caller's: another cannot take it
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(other)
    finally:
        os.close(fd)


def test_a_lock_of_another_directory_is_refused(svc):
    fd = os.open(svc.home, os.O_RDONLY)
    try:
        with pytest.raises(Error) as e:
            svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"}, lock=fd)
    finally:
        os.close(fd)
    assert e.value.kind == "bad_request"


@pytest.mark.parametrize("path", ["relative/.credentials.json", "/a/../b/.credentials.json", "/"])
def test_a_path_that_is_no_files_absolute_path_is_refused(svc, path):
    with pytest.raises(Error) as e:
        svc.agent.agent_login_put(path, "claudeAiOauth", {})
    assert e.value.kind == "bad_request"


def test_a_login_file_that_is_a_link_or_no_json_object_is_left_as_it_is(svc):
    target = svc.home / "elsewhere.json"
    target.write_text("{}")
    svc.login.unlink()
    svc.login.symlink_to(target)
    with pytest.raises(Error) as e:
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert e.value.kind == "refused" and target.read_text() == "{}"
    svc.login.unlink()
    svc.login.write_text("[]")
    with pytest.raises(Error) as e:
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert e.value.kind == "conflict" and svc.login.read_text() == "[]"


def test_only_the_runs_agent_writes_the_login(svc):
    with pytest.raises(Error) as e:
        svc.plugin.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert e.value.kind == "refused"
    assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "old"
