"""What install.sh leaves alone on the host since the sandbox runs in the stack's containers: it registers no systemd user unit and needs neither a user session of systemd's nor lingering, and makes no key and no token (REQUIREMENTS.md › Installation and running: INST-158; › Services › Service daemons: SVC-05; › The services' containers: STK-29; SECURITY.md:
SVC-29, SEC-99), over a host of stand-ins (installers.py): the files it writes, and the systemctl and loginctl calls it makes. On a real systemd: test_stack_secrets.py, test_stack.py."""
import os
import shutil

import pytest
from support.harness import REPO

from acceptance.installers import calls, drivers, tree

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
STATE = ".local/state/claude-sandbox"  # where the keys were


# --- INST-158 ---------------------------------------------------------------------------------------------

def of_this_repository(host):
    """A checkout with this repository's drivers but the web driver, whose pages this file is not about: their manifests and their programs as they are, of which the drivers' image is built (STK-38)."""
    names = ("cli", "orchestrator")
    root = host.checkout(**dict.fromkeys(names, (None, {})))
    for name in names:
        shutil.copytree(REPO / "drivers" / name, root / "drivers" / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns("tests", "spec", "__pycache__"))
    return root


@pytest.mark.parametrize("session", ["with a user session of systemd's", "without one"])
def test_INST_158_install_sh_registers_no_user_unit_and_asks_nothing_of_lingering_or_a_user_session(host, session):
    """INST-158, STK-01, STK-30, SVC-01, JOB-03: lingering is off for the user, and `systemctl --user` answers or does not: ./install.sh ends with exit status 0, writes no unit, starts neither `loginctl` nor `systemctl --user`, says nothing of lingering, and has the stack brought up."""
    host.session()
    host.linger("no")
    if session == "without one":
        host.stub("systemctl", 'case "$*" in *--user*|*cat*|*show-environment*) echo "Failed to connect to bus: No medium found" >&2; exit 1 ;; esac\n')
    done = host.install(root=of_this_repository(host))
    said = done.stdout + done.stderr
    assert done.returncode == 0 and "stack.up" in host.stack.ops(), f"INST-158: exit status {done.returncode}:\n{said[-2500:]}"
    there = sorted(p.name for p in host.user_units().rglob("*")) if host.user_units().exists() else []
    assert not there, f"INST-158: there are the user units {there}"
    assert not calls(done, "loginctl", "systemctl --user"), f"INST-158: {calls(done, 'loginctl', 'systemctl --user')}"
    assert "linger" not in said and "enable-linger" not in said, f"INST-158: {[ln for ln in said.splitlines() if 'linger' in ln]}"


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


# --- STK-29, SVC-29, SEC-99 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("before", ["nothing there", "what an earlier version left"])
def test_STK_29_SEC_101_install_sh_makes_no_key_and_no_token_and_touches_none(host, before):
    """STK-29, SVC-29, SEC-99, SEC-101: root's program alone makes the service key and the tokens: after ./install.sh there is no file of either in the home, nor the directory where they were; where an earlier version left them, a link among them, each is as it was, and the run says nothing of what they hold."""
    host.session()
    state, files = host.home / STATE, {"service.key": "k" * 32, "driver.token": "driver." + "1" * 64}
    if before != "nothing there":
        state.mkdir(parents=True, mode=0o700)
        for name, text in files.items():
            (state / name).write_text(text)
        (state / "executor.token").symlink_to("/nowhere/at/all")
    was = tree(state) if state.exists() else None
    done = host.install(root=of_this_repository(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (tree(state) if state.exists() else None) == was, f"STK-29: install.sh made or changed {sorted(p.name for p in state.rglob('*'))}"
    assert not [p for p in host.home.rglob("*") if p.name in ("service.key", "driver.token", "executor.token") and p.parent != state], "STK-29: elsewhere in the home"
    assert not [text for text in files.values() if text in done.stdout + done.stderr + "\n".join(done.log)], "SEC-101: it reads what lies there"
