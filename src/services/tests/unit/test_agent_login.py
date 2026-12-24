"""The agent service's agent_login_put (src/services/agent/host/daemon.py, AGS-08): the user's login
file written for the agent's provider, its other keys kept, replaced in one step, under the lock its
caller holds on its directory (AGS-13); served in this process."""
import fcntl
import json
import os
import stat
import threading
import types

import pytest

from acceptance.services import token
from services.agent.host import daemon as agent_daemon
from interfaces.service.host.agent import AgentService, Error

RUN = "0a1b2c-1a2b3c4d"


@pytest.fixture
def svc(home, env, serve):
    service = serve(agent_daemon.Agent())
    AgentService(None, env).open_run(RUN, {**env, "RUN_ID": "0a1b2c"})
    login = home / ".claude/.credentials.json"
    login.parent.mkdir()
    login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "old"}, "mcpOAuth": {"a|1": {"accessToken": "a"}},
                                 "other": [1]}))
    login.chmod(0o600)
    return types.SimpleNamespace(home=home, login=login, service=service,
                                 agent=AgentService(token(home, f"agent:claude@{RUN}"), env),
                                 plugin=AgentService(token(home, f"plugin:p@{RUN}"), env))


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


def test_it_writes_though_another_holds_the_lock_on_the_directory(svc):
    """AGS-08, AGS-13: the provider holds the lock from before it reads the login until this has written it: the service
    neither takes it nor waits for it, and leaves it held."""
    fd, other = (os.open(svc.login.parent, os.O_RDONLY) for _ in range(2))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
        assert json.loads(svc.login.read_text())["claudeAiOauth"]["accessToken"] == "new"
        with pytest.raises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)
        os.close(other)


def test_writes_at_once_lose_none_of_each_others_entries(svc):
    """One write at a time: each reads what the one before it wrote."""
    def put(n):
        svc.agent.agent_login_put(str(svc.login), "mcpOAuth", {"n": n}, entry=f"e|{n}")
    side_by_side = [threading.Thread(target=put, args=(n,)) for n in range(12)]
    for t in side_by_side:
        t.start()
    for t in side_by_side:
        t.join(30)
    assert json.loads(svc.login.read_text())["mcpOAuth"] == {"a|1": {"accessToken": "a"}, **{f"e|{n}": {"n": n} for n in range(12)}}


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
