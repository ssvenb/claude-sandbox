"""src/interfaces/driver/host/environment.py: the host services' environment file, as each service
reads it at its start (INST-90, INST-91, INST-94), and the session daemon's start through it."""
import os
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
    write(home, "PATH=/env/bin:/usr/bin\nSANDBOX_PROJECTS_DIR=/p a/b=c $HOME\nSANDBOX_AUTH_FILE=\n")
    env = {"PATH": "/inherited", "SANDBOX_PROJECTS_DIR": "/old", "SANDBOX_DELEGATION_DIR": "/gone", "OTHER": "kept"}
    assert environment.load(env) == {"PATH": "/env/bin:/usr/bin", "SANDBOX_PROJECTS_DIR": "/p a/b=c $HOME", "SANDBOX_AUTH_FILE": ""}
    assert env == {"PATH": "/env/bin:/usr/bin", "SANDBOX_PROJECTS_DIR": "/p a/b=c $HOME", "SANDBOX_AUTH_FILE": "", "OTHER": "kept"}


def test_it_takes_nothing_but_path_and_the_sandboxs_settings(home):
    write(home, "PATH=/bin\nLD_PRELOAD=/evil.so\nSANDBOX_ROLES_FILE=/r\nnot a line\n")
    env = {}
    environment.load(env)
    assert env == {"PATH": "/bin"}


def test_a_file_without_path_keeps_the_inherited_one(home):
    write(home, "SANDBOX_AUTH_FILE=/a\n")
    env = {"PATH": "/inherited"}
    environment.load(env)
    assert env == {"PATH": "/inherited", "SANDBOX_AUTH_FILE": "/a"}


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


def test_a_service_that_is_refused_ends_saying_why(home, capsys):
    with pytest.raises(SystemExit) as stopped:
        environment.start("web UI server")
    assert stopped.value.code == 1
    assert f"web UI server: {home / environment.FILE} is missing: run ./install.sh" in capsys.readouterr().err


def run_script(home, *argv, **env):
    return subprocess.run([sys.executable, "-I", SCRIPT, *argv], capture_output=True, text=True, timeout=30,
                          env={"HOME": str(home), "PATH": "/inherited", "SANDBOX_AUTH_FILE": "/old", **env})


def test_as_a_script_it_becomes_the_command_with_the_files_environment(home, tmp_path):
    write(home, "PATH=/env/bin\nSANDBOX_PROJECTS_DIR=/p\n")
    show = tmp_path / "show.py"
    show.write_text("import os, sys\nprint(sys.argv[1:], os.getpid(), os.environ['PATH'], os.environ['SANDBOX_PROJECTS_DIR'],"
                    " 'SANDBOX_AUTH_FILE' in os.environ)\n")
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
    assert f"session daemon: {home / environment.FILE} is missing: run ./install.sh" in done.stderr


INSTALL_SH = Path(__file__).resolve().parents[4] / "install.sh"


def environment_section(home, **env):
    """install.sh's section that writes the environment file, run alone in HOME."""
    text = INSTALL_SH.read_text()
    start = text.index("step \"The host services' environment\"")
    section = text[start:text.index('ok "$envdir/environment"', start)]
    script = "die() { printf '%s\\n' \"$*\" >&2; exit 1; }\nstep() { :; }\n" + section
    return subprocess.run(["bash", "-c", script], env={"PATH": os.environ["PATH"], "HOME": str(home), **env},
                          capture_output=True, text=True, check=False)


@pytest.mark.parametrize("name", environment.NAMES)
@pytest.mark.parametrize("brk", ["\n", "\r"])
def test_install_sh_refuses_a_value_with_a_line_break_naming_it_leaving_the_file(tmp_path, name, brk):
    file = tmp_path / environment.FILE
    file.parent.mkdir(parents=True)
    file.write_text("PATH=/kept\n")
    value = f"{os.environ['PATH']}:/odd{brk}PATH=/evil" if name == "PATH" else f"/x{brk}PATH=/evil"
    done = environment_section(tmp_path, **{name: value})
    assert done.returncode == 1 and name in done.stderr
    assert file.read_text() == "PATH=/kept\n"


def test_install_sh_writes_values_without_a_line_break(tmp_path):
    done = environment_section(tmp_path, SANDBOX_AUTH_FILE="/a b")
    assert done.returncode == 0, done.stderr
    assert "SANDBOX_AUTH_FILE=/a b\n" in (tmp_path / environment.FILE).read_text()
