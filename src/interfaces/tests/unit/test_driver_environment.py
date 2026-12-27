"""src/interfaces/driver/host/environment.py: the host services' environment file, as each service
reads it at its start (INST-90, INST-91, INST-94), and the session daemon's start through it."""
import os
import re

import pytest

from interfaces.driver.host import environment

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def write(home, text, mode=0o600):
    file = home / environment.FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    file.chmod(mode)
    return file


def test_the_file_is_the_users_config_of_the_sandbox(home):
    assert environment.path() == home / ".config/claude-sandbox/environment"


def test_INST_90_its_variables_win_over_those_inherited_and_a_setting_it_lacks_is_unset(home):
    write(home, "SANDBOX_HOST_NAME=box\nSANDBOX_SETTINGS_DIR=/p a/b=c $HOME\nMY_SECRET=x=y \nEMPTY=\nno line\n=x\n")
    env = {"SANDBOX_SETTINGS_DIR": "/old", "CLAUDE_SANDBOX_LOG": "debug", "MY_SECRET": "old", "OTHER": "kept"}
    its = {"SANDBOX_HOST_NAME": "box", "SANDBOX_SETTINGS_DIR": "/p a/b=c $HOME", "MY_SECRET": "x=y ", "EMPTY": ""}
    assert environment.load(env) == its and env == {**its, "OTHER": "kept"}


def test_INST_90_what_is_the_images_or_the_compose_files_stays(home):
    write(home, "".join(f"{name}=/of-the-file\n" for name in ("PATH", "HOME", "CLAUDE_SANDBOX_SERVICES", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE")))
    env = {"PATH": "/image", "SSL_CERT_FILE": "/image.crt"}
    assert environment.load(env) == {} and env == {"PATH": "/image", "SSL_CERT_FILE": "/image.crt"}


def test_USR_10_the_hosts_name_is_the_files_whatever_this_process_was_started_with(home, monkeypatch):
    """Regression: a run without a session works its plan out itself, in the environment of whoever started it: a name forged there was taken."""
    monkeypatch.setenv("SANDBOX_HOST_NAME", "forged")
    monkeypatch.setattr(environment.socket, "gethostname", lambda: "its-own")
    assert environment.host_name() == "its-own"
    write(home, "SANDBOX_HOST_NAME=box\n")
    assert environment.host_name() == "box"
    write(home, "SANDBOX_HOST_NAME=box\n", 0o666)
    assert environment.host_name() == "its-own"


def test_STK_06_a_program_says_by_a_file_whether_it_is_connected(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "READY", tmp_path / "ready")
    for connected in (False, True, True, False, False):
        assert environment.ready(connected) is connected and environment.READY.exists() is connected
    monkeypatch.setattr(environment, "READY", tmp_path / "none/ready")
    assert environment.ready(True) is True


def test_a_missing_file_is_refused_naming_it_and_install_sh(home):
    with pytest.raises(environment.Refused, match=f"{home / environment.FILE} is missing: run ./install.sh"):
        environment.load({})


def test_a_link_is_refused_even_to_a_safe_file(home):
    real = write(home, "PATH=/bin\n")
    target = real.with_name("real")
    real.rename(target)
    real.symlink_to(target)
    with pytest.raises(environment.Refused, match=f"{real} is a symbolic link"):
        environment.load({})


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o666])
def test_a_file_others_may_write_is_refused(home, mode):
    file = write(home, "PATH=/bin\n", mode)
    with pytest.raises(environment.Refused, match=f"{file} is writable by others"):
        environment.load({})


def test_a_file_others_may_only_read_is_taken(home):
    write(home, "A=1\n", 0o644)
    assert environment.load({}) == {"A": "1"}


def test_a_file_not_the_users_own_is_refused(home, monkeypatch):
    file = write(home, "PATH=/bin\n")
    monkeypatch.setattr(environment.os, "geteuid", lambda: os.stat(file).st_uid + 1)
    with pytest.raises(environment.Refused, match=f"{file} is not yours"):
        environment.load({})


def test_what_is_not_a_regular_file_is_refused(home):
    file = home / environment.FILE
    file.mkdir(parents=True)
    with pytest.raises(environment.Refused, match=str(file)):
        environment.load({})


def test_a_service_that_is_refused_ends_logging_one_error_line_naming_why(home, capsys, monkeypatch):
    """LOG-17: one error line of its diagnostics (LOG-10 off the journal), naming the file."""
    from interfaces.driver.host import get_logger
    monkeypatch.delenv("JOURNAL_STREAM", raising=False)
    with pytest.raises(SystemExit) as stopped:
        environment.start(get_logger("web UI server"))
    assert stopped.value.code == 1
    [line] = capsys.readouterr().err.splitlines()
    assert re.fullmatch(rf"\S+ ERROR web UI server: cannot start: {re.escape(str(home / environment.FILE))} is missing: "
                        r"run \./install\.sh to write it", line), line


def test_the_files_debug_setting_wins_over_the_inherited_one_and_is_unset_where_it_lacks_it(home):
    """INST-90 (LOG-12): CLAUDE_SANDBOX_LOG as the file has it, unset where the file has none."""
    write(home, "PATH=/bin\nCLAUDE_SANDBOX_LOG=debug\n")
    env = {"CLAUDE_SANDBOX_LOG": "info"}
    environment.load(env)
    assert env == {"CLAUDE_SANDBOX_LOG": "debug"}
    write(home, "PATH=/bin\n")
    env = {"CLAUDE_SANDBOX_LOG": "debug"}
    environment.load(env)
    assert env == {}


def test_INST_93_the_users_executor_has_the_file_outside_the_home_and_every_other_in_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(environment, "ELSEWHERE", tmp_path / "run/environment")
    assert environment.path() == tmp_path / "home/.config/claude-sandbox/environment"
    (tmp_path / "run").mkdir()
    (tmp_path / "run/environment").write_text("SANDBOX_HOST_NAME=box\n")
    (tmp_path / "run/environment").chmod(0o400)
    assert environment.path() == tmp_path / "run/environment" and environment.host_name() == "box"
