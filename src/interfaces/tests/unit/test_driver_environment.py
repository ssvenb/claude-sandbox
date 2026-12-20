"""src/interfaces/driver/host/environment.py: the host services' environment file, as each service
reads it at its start (INST-90, INST-91, INST-94), and the session daemon's start through it."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from interfaces.driver.host import environment

SCRIPT = Path(environment.__file__).resolve()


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


def test_its_path_and_settings_win_over_those_inherited_and_a_setting_it_lacks_is_unset(home):
    """INST-90: PATH and SANDBOX_SETTINGS_DIR; SANDBOX_DELEGATION_DIR is no name of the file (INST-88, ORC-59)."""
    write(home, "PATH=/env/bin:/usr/bin\nSANDBOX_SETTINGS_DIR=/p a/b=c $HOME\nSANDBOX_DELEGATION_DIR=/file\n")
    env = {"PATH": "/inherited", "SANDBOX_SETTINGS_DIR": "/old", "OTHER": "kept"}
    assert environment.load(env) == {"PATH": "/env/bin:/usr/bin", "SANDBOX_SETTINGS_DIR": "/p a/b=c $HOME"}
    assert env == {"PATH": "/env/bin:/usr/bin", "SANDBOX_SETTINGS_DIR": "/p a/b=c $HOME", "OTHER": "kept"}


def test_the_variables_that_named_a_file_of_the_settings_are_not_taken(home):
    """INST-90, SET-31: SANDBOX_PROJECTS_DIR and SANDBOX_AUTH_FILE in the file are no settings of it."""
    write(home, "PATH=/bin\nSANDBOX_PROJECTS_DIR=/p\nSANDBOX_AUTH_FILE=/a\n")
    env = {}
    environment.load(env)
    assert env == {"PATH": "/bin"}


def test_it_takes_nothing_but_path_and_the_sandboxs_settings(home):
    write(home, "PATH=/bin\nLD_PRELOAD=/evil.so\nSANDBOX_ROLES_FILE=/r\nnot a line\n")
    env = {}
    environment.load(env)
    assert env == {"PATH": "/bin"}


def test_a_file_without_path_keeps_the_inherited_one(home):
    write(home, "SANDBOX_SETTINGS_DIR=/a\n")
    env = {"PATH": "/inherited"}
    environment.load(env)
    assert env == {"PATH": "/inherited", "SANDBOX_SETTINGS_DIR": "/a"}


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
    write(home, "PATH=/bin\n", 0o644)
    assert environment.load({}) == {"PATH": "/bin"}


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
        environment.start("web UI server", get_logger("web UI server"))
    assert stopped.value.code == 1
    [line] = capsys.readouterr().err.splitlines()
    assert re.fullmatch(rf"\S+ ERROR web UI server: cannot start: {re.escape(str(home / environment.FILE))} is missing: "
                        r"run \./install\.sh to write it", line), line


def test_the_files_debug_setting_wins_over_the_inherited_one_and_is_unset_where_it_lacks_it(home):
    """INST-90 (LOG-12): CLAUDE_SANDBOX_LOG as the file has it, unset where the file has none."""
    write(home, "PATH=/bin\nCLAUDE_SANDBOX_LOG=debug\n")
    env = {"CLAUDE_SANDBOX_LOG": "info"}
    environment.load(env)
    assert env == {"PATH": "/bin", "CLAUDE_SANDBOX_LOG": "debug"}
    write(home, "PATH=/bin\n")
    env = {"CLAUDE_SANDBOX_LOG": "debug"}
    environment.load(env)
    assert env == {"PATH": "/bin"}


def run_script(home, *argv, **env):
    return subprocess.run([sys.executable, "-I", SCRIPT, *argv], capture_output=True, text=True, timeout=30,
                          env={"HOME": str(home), "PATH": "/inherited", "SANDBOX_SETTINGS_DIR": "/old", **env})


def test_as_a_script_it_becomes_the_command_with_the_files_environment(home, tmp_path):
    write(home, "PATH=/env/bin\nSANDBOX_SETTINGS_DIR=/p\nSANDBOX_DELEGATION_DIR=/file\n")
    show = tmp_path / "show.py"
    show.write_text("import os, sys\nprint(sys.argv[1:], os.getpid(), os.environ['PATH'], os.environ['SANDBOX_SETTINGS_DIR'],"
                    " 'SANDBOX_DELEGATION_DIR' in os.environ)\n")
    done = run_script(home, "session daemon", show, "a b")
    assert done.returncode == 0, done.stderr
    assert done.stdout.split(" ", 2)[0] == "['a"  # its arguments are the command's
    assert done.stdout.rstrip().endswith("/env/bin /p False")


def test_as_a_script_it_refuses_to_start_the_command_without_the_file(home, tmp_path):
    ran = tmp_path / "ran"
    script = tmp_path / "touch.py"
    script.write_text(f"open({str(ran)!r}, 'w')\n")
    done = run_script(home, "session daemon", script)
    assert done.returncode == 1 and not ran.exists()
    assert f"ERROR environment: session daemon cannot start: {home / environment.FILE} is missing: run ./install.sh" in done.stderr

