"""The service key and the tokens as install.sh writes them, and that it registers no systemd user unit (REQUIREMENTS.md › Services › Service daemons: SVC-04, SVC-05; › Installation and running: INST-158;
SECURITY.md: SVC-29, SEC-99), over a host of stand-ins (installers.py): the files it writes and the systemctl and loginctl calls it makes. The services, the drivers, the user's executor and the sweep
all run in containers (STK-01, STK-30; test_stack_install.py, test_web_options.py, test_stack.py)."""
import os
import stat

import pytest

from acceptance.installers import ME, calls, drivers
from acceptance.services import token

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")


# --- STK-01, SVC-01: no unit of a service's ---------------------------------------------------------------

def test_STK_01_STK_30_INST_158_there_is_no_user_unit(host):
    """STK-01, STK-30, SVC-01, JOB-03, SVC-63: INST-158, ORC-76: on a host without any unit install.sh registers none: no service's, driver's, the user's executor's or the sweep's, no file, no call of systemd's user manager that changes something."""
    host.session()
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "stack.up" in host.stack.ops(), "the check itself: the stack was not brought up"
    there = {p.name for p in host.user_units().rglob("*")}
    called = calls(done, "systemctl --user enable", "systemctl --user start", "systemctl --user restart", "systemctl --user daemon-reload")
    assert not there and not called, f"INST-158: a unit is registered: {sorted(there)} {called}"


# --- SVC-04 ----------------------------------------------------------------------------------------

def test_SVC_04_without_lingering_install_sh_stops_naming_enable_linger_before_any_unit(host):
    """SVC-04."""
    host.session()
    host.linger("no")
    done = host.install(root=drivers(host))
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"sudo loginctl enable-linger {ME}" in done.stdout + done.stderr
    assert not host.user_units().exists() or not list(host.user_units().iterdir())
    assert not calls(done, "systemctl --user enable"), done.log


# --- SVC-05 ----------------------------------------------------------------------------------------

def test_SVC_05_without_systemd_install_sh_registers_no_service_unit_says_why_and_goes_on(host):
    """SVC-05: no unit; said that the services need systemd and no run starts without them; exit 0."""
    host.no_systemd()
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not calls(done, "systemctl --user enable"), done.log
    said = (done.stdout + done.stderr).lower()
    assert "no run" in said and [line for line in said.splitlines() if "systemd" in line and "services" in line], \
        f"SVC-05: not said that the services need systemd and no run starts without them:\n{done.stdout}{done.stderr}"


# --- SVC-29 ----------------------------------------------------------------------------------------

def test_SVC_29_install_sh_writes_a_service_key_of_32_random_bytes_for_the_user_alone_and_keeps_it(host):
    """SVC-29 (SECURITY.md): $HOME/.local/state/claude-sandbox/service.key, 32 bytes, 0600, where it is
    missing; kept as it is by the next run."""
    host.session()
    root = drivers(host)
    assert host.install(root=root).returncode == 0
    key = host.home / ".local/state/claude-sandbox/service.key"
    assert key.is_file() and not key.is_symlink(), f"SVC-29: no {key}"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600 and key.stat().st_uid == os.getuid()
    first = key.read_bytes()
    assert len(first) == 32 and first != bytes(32)
    assert host.install(root=root).returncode == 0
    assert key.read_bytes() == first, "SVC-29: a second run replaced the key"
    other = host.tmp / "home2"  # another user's HOME (Host.env's HOME is host.home): a key of its own
    other.mkdir()
    first_home, host.home = host.home, other
    host.no_systemd()  # the stack that is there is the first HOME's
    try:
        done = host.install(root=root)
    finally:
        host.home = first_home
    assert done.returncode == 0, done.stdout + done.stderr
    assert (other / ".local/state/claude-sandbox/service.key").read_bytes() != first, "the key is not random"


# --- SEC-99 ----------------------------------------------------------------------------------------

STATE = ".local/state/claude-sandbox"


@pytest.mark.parametrize("identity", ["driver", "executor"])
def test_SEC_99_install_sh_writes_the_drivers_and_the_users_executors_tokens_for_the_user_alone(host, identity):
    """SEC-99: driver.token and executor.token beside the service key: the token of `driver`, of `executor` (SVC-29: the
    identity, `.`, its HMAC-SHA256 under the key), 0600, the user's own; the next run leaves a file that holds it as it
    is, and writes one that holds another, is gone or is open to others anew; a link there is replaced, never written
    through."""
    host.session()
    root = drivers(host)
    file = host.home / STATE / f"{identity}.token"
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr

    def sound(when):
        assert file.is_file() and not file.is_symlink(), f"SEC-99: {when}: no {file}"
        st = file.stat()
        assert stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid(), f"SEC-99: {when}: {oct(st.st_mode)}"
        assert file.read_text().strip() == token(host.home, identity), f"SEC-99: {when}: not the token of {identity}"
    sound("after the first run")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    assert host.install(root=root).returncode == 0
    sound("after the second run")
    assert file.stat().st_mtime == 1_700_000_000, "SEC-99: a file that holds the token already was written again"
    elsewhere = host.tmp / "theirs"
    elsewhere.write_text("theirs")
    for how in ("another token", "gone", "a link", "a new key"):
        if how == "another token":
            file.write_text(f"{identity}." + "0" * 64)
        elif how == "a new key":  # the key removed: a new one is made, and the old tokens are of no use
            (host.home / STATE / "service.key").unlink()
        else:
            file.unlink()
            if how == "a link":
                file.symlink_to(elsewhere)
        assert host.install(root=root).returncode == 0, how
        sound(f"where there was {how}")
    assert elsewhere.read_text() == "theirs", "SEC-99: written through a link"
    said = done.stdout + done.stderr + "\n".join(done.log)
    assert token(host.home, identity).rpartition(".")[2] not in said, "SVC-32: the token is on a command line or in what is said"
