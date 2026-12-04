"""drivers/web/infra/processes.py: a session's command line, held under holder.py, and plugin servers' sockets."""
import socket
import subprocess
import sys

import pytest
from infra import paths, processes

from interfaces.driver.host import runs


def test_a_session_is_a_run_of_the_driver_interfaces_as_a_chat_under_its_run_id():
    assert paths.RUN == runs.command()  # a process of its own, which takes run.sh's arguments
    run = [*paths.RUN, "--project", "app"]
    assert processes.command("app", "run", "0a1b2c") == [*run, "--run-id", "0a1b2c", "--chat"]
    assert processes.command("app", "resume", "0a1b2c") == [*run, "--resume", "0a1b2c", "--chat"]
    assert processes.command("app", "run", "0a1b2c", "reviewer")[-3:] == ["--chat", "--role", "reviewer"]
    assert processes.command("app", "resume", "0a1b2c", "", "fix/x")[-3:] == ["--chat", "--branch", "fix/x"]


def test_a_plugins_server_is_reached_on_its_socket_never_through_a_planted_link(tmp_path):
    real = socket.socket(socket.AF_UNIX)
    real.bind(str(tmp_path / "real"))
    real.listen()
    processes.connect(str(tmp_path / "real")).close()
    (tmp_path / "planted").symlink_to(tmp_path / "real")  # this machine's docker.sock, say
    with pytest.raises(OSError):
        processes.connect(str(tmp_path / "planted"))
    (tmp_path / "file").write_text("")
    with pytest.raises(OSError, match="not a socket"):
        processes.connect(str(tmp_path / "file"))
    real.close()
    with pytest.raises(ConnectionRefusedError):  # nothing listens there any more
        processes.connect(str(tmp_path / "real"))
    with pytest.raises(FileNotFoundError):
        processes.connect(str(tmp_path / "none"))


@pytest.fixture
def spawned(tmp_path, monkeypatch):
    """What subprocess.Popen was asked to start, and the exit codes systemd-run (on the PATH) answers each manager with."""
    started, units = [], {"--user": 0, "": 0}
    monkeypatch.setattr(processes, "scoped", [])
    monkeypatch.setattr(processes.shutil, "which", lambda _: "/usr/bin/systemd-run")
    monkeypatch.setattr(processes.subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, units["--user" if "--user" in cmd else ""]))
    monkeypatch.setattr(processes.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    return started, units


def test_a_session_is_held_by_holder_py_in_a_session_of_its_own(spawned, tmp_path, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    processes.hold(tmp_path, ["run.sh", "--chat"], "/home")
    [(cmd, kw)] = spawned[0]
    assert cmd == [sys.executable, str(paths.HOLDER), str(tmp_path), "--", "run.sh", "--chat"]
    assert kw["cwd"] == "/home" and kw["start_new_session"] and kw["stdin"] == subprocess.DEVNULL
    assert (tmp_path / "log").exists()


def test_a_session_under_systemd_goes_into_a_scope_of_the_users_manager(spawned, tmp_path, monkeypatch):
    monkeypatch.setenv("INVOCATION_ID", "x")
    processes.hold(tmp_path, ["true"], tmp_path)
    processes.hold(tmp_path, ["true"], tmp_path)  # asked once
    assert [cmd[:6] for cmd, _ in spawned[0]] == [["systemd-run", "--user", "--scope", "--quiet", "--collect", "--"]] * 2


def test_a_session_under_a_system_unit_goes_into_a_system_scope(spawned, tmp_path, monkeypatch):
    """A system unit has no user manager to ask: its sessions must not stay in its cgroup, a restart stops that."""
    monkeypatch.setenv("INVOCATION_ID", "x")
    spawned[1]["--user"] = 1
    processes.hold(tmp_path, ["true"], tmp_path)
    assert spawned[0][0][0][:2] == ["systemd-run", "--scope"]


def test_a_session_under_systemd_without_a_scope_says_a_restart_stops_it(spawned, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("INVOCATION_ID", "x")
    spawned[1].update({"--user": 1, "": 1})
    processes.hold(tmp_path, ["true"], tmp_path)
    assert spawned[0][0][0][0] == sys.executable and "KillMode=process" in capsys.readouterr().err
