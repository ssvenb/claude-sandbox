"""The agent service's login_lock and agent_login_put (src/services/agent/host/daemon.py, AGS-08, AGS-13), served in this process: the user's
login file read and written for the agent's provider by the user's executor, a real one, under the lock on the file's directory."""
import contextlib
import fcntl
import json
import os
import stat
import threading
import types

import pytest

from acceptance.services import token, until, user_executor
from services.agent.host import daemon as agent_daemon
from interfaces.service.host.agent import AgentService, Error

RUN = "0a1b2c-1a2b3c4d"


@pytest.fixture
def svc(home, env, serve):
    service = serve(agent_daemon.Agent())
    AgentService(None, env).open_run(RUN, {**env, "RUN_ID": "0a1b2c"}, [
        {"path": f"{home}/.claude", "kind": "directory", "writes": [".credentials.json", "another.json"]}])
    login = home / ".claude/.credentials.json"
    login.parent.mkdir()
    login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "old"}, "mcpOAuth": {"a|1": {"accessToken": "a"}},
                                 "other": [1]}))
    login.chmod(0o600)
    executor = user_executor(home, env)
    yield types.SimpleNamespace(home=home, env=env, executor=executor, login=login, service=service,
                                agent=AgentService(token(home, f"agent:claude@{RUN}"), env),
                                plugin=AgentService(token(home, f"plugin:p@{RUN}"), env))
    executor.stop()


@contextlib.contextmanager
def locked(svc, path=None):
    """The login's lock the agent's meanwhile: `.first`, what the file holds."""
    stream = svc.agent.login_lock(str(path or svc.login))
    try:
        yield stream
    finally:
        stream.close()


def free(directory) -> bool:
    """Whether nobody holds the lock on the directory."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def test_the_login_is_written_its_other_keys_kept_replacing_the_file_0600(svc):
    before = svc.login.stat().st_ino
    with locked(svc) as held:
        assert held.first["file"] == svc.login.read_text() and held.first["version"] and "fixed" not in held.first and not free(svc.login.parent)
        said = svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert said["version"] != held.first["version"]
    saved = json.loads(svc.login.read_text())
    assert saved == {"claudeAiOauth": {"accessToken": "new"}, "mcpOAuth": {"a|1": {"accessToken": "a"}}, "other": [1]}
    assert svc.login.stat().st_ino != before and stat.S_IMODE(svc.login.stat().st_mode) == 0o600
    assert os.listdir(svc.login.parent) == [".credentials.json"]  # nothing left beside it


def test_an_entry_of_a_key_is_written_its_others_kept(svc):
    with locked(svc):
        svc.agent.agent_login_put(str(svc.login), "mcpOAuth", {"accessToken": "b"}, entry="b|2")
    assert json.loads(svc.login.read_text())["mcpOAuth"] == {"a|1": {"accessToken": "a"}, "b|2": {"accessToken": "b"}}


def test_AGS_13_the_lock_is_waited_for_and_let_go_as_its_stream_ends(svc):
    """One who has it (the user's own CLI, another run's agent) is waited for; what is written meanwhile is what the next is given."""
    got = []

    def second():
        with locked(svc) as held:
            got.append(held.first["file"])
    with locked(svc):
        asking = threading.Thread(target=second, daemon=True)
        asking.start()
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
        asking.join(0.5)
        assert asking.is_alive() and got == []
    asking.join(20)
    assert json.loads(got[0])["claudeAiOauth"] == {"accessToken": "new"}
    assert until(lambda: free(svc.login.parent), 10)


def test_AGS_08_nothing_is_written_by_who_does_not_hold_the_lock(svc):
    other = AgentService(token(svc.home, f"agent:other@{RUN}"), svc.env)
    with locked(svc):
        for who, path in ((other, svc.login), (svc.agent, svc.login.with_name("another.json"))):
            with pytest.raises(Error, match="does not hold the lock") as e:
                who.agent_login_put(str(path), "claudeAiOauth", {"accessToken": "new"})
            assert e.value.kind == "refused"
    assert until(lambda: not svc.service.locks, 10)
    with pytest.raises(Error, match="does not hold the lock"):  # nor by who has let it go
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert json.loads(svc.login.read_text())["claudeAiOauth"] == {"accessToken": "old"}


def test_writes_at_once_lose_none_of_each_others_entries(svc):
    """One write at a time: each reads what the one before it wrote."""
    def put(n):
        svc.agent.agent_login_put(str(svc.login), "mcpOAuth", {"n": n}, entry=f"e|{n}")
    side_by_side = [threading.Thread(target=put, args=(n,)) for n in range(12)]
    with locked(svc):
        for t in side_by_side:
            t.start()
        for t in side_by_side:
            t.join(30)
    assert json.loads(svc.login.read_text())["mcpOAuth"] == {"a|1": {"accessToken": "a"}, **{f"e|{n}": {"n": n} for n in range(12)}}


@pytest.mark.parametrize("path", ["relative/.credentials.json", "/a/../b/.credentials.json", "/"])
def test_a_path_that_is_no_files_absolute_path_is_refused(svc, path):
    with pytest.raises(Error) as e:
        svc.agent.login_lock(path)
    assert e.value.kind == "refused"  # none that was handed (AGS-14)


def test_a_login_file_that_is_a_link_or_no_json_object_is_left_as_it_is(svc):
    target = svc.home / "elsewhere.json"
    target.write_text("{}")
    svc.login.unlink()
    svc.login.symlink_to(target)
    with locked(svc) as held:
        assert held.first["file"] == "{}" and "is a link" in held.first["fixed"]
        with pytest.raises(Error, match="is a link: it is left as it is"):
            svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert target.read_text() == "{}"
    svc.login.unlink()
    svc.login.write_text("[]")
    with locked(svc), pytest.raises(Error, match="holds no JSON object: it is left as it is"):
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    assert svc.login.read_text() == "[]"


def test_only_the_runs_agent_reads_or_writes_the_login(svc):
    for ask in (lambda: svc.plugin.login_lock(str(svc.login)), lambda: svc.plugin.agent_login_put(str(svc.login), "claudeAiOauth", {})):
        with pytest.raises(Error) as e:
            ask()
        assert e.value.kind == "refused"


def test_without_the_users_executor_there_is_no_login_and_why_is_said(svc):
    svc.executor.stop()
    assert until(lambda: "executor" not in svc.service.jobs.executors, 10)
    with pytest.raises(Error, match="the user's job executor is not connected"):
        svc.agent.login_lock(str(svc.login))


def test_a_run_opened_before_there_were_agent_files_goes_on_with_its_login_and_a_new_one_has_none(svc, env, serve):
    """STK-12: a session runs on through the update that brings AGS-14 and AGS-15; its record says nothing of its files."""
    at = {"collection": "runs", "key": [RUN]}
    record = svc.service.store.ask("record.get", at)["value"]
    svc.service.stop()
    del record["state"]["files"], record["args"]["agent_files"]
    svc.service.store.ask("record.put", {**at, "value": record})
    again = serve(agent_daemon.Agent())
    assert until(lambda: "executor" in again.jobs.executors, 20)
    with locked(svc) as held:
        assert held.first["file"]
        svc.agent.agent_login_put(str(svc.login), "claudeAiOauth", {"accessToken": "new"})
    with pytest.raises(Error, match="is none of the files"):
        svc.agent.login_lock("/a/../b")
    AgentService(None, env).open_run("0d1e2f-5e6f7a8b", {**env, "RUN_ID": "0d1e2f"})
    with pytest.raises(Error, match="is none of the files"):
        AgentService(token(svc.home, "agent:claude@0d1e2f-5e6f7a8b"), env).login_lock(str(svc.login))
