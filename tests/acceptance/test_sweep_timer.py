"""The sweep of kept runs' systemd user timer, as install.sh registers it (REQUIREMENTS.md › Services ›
Service daemons: SVC-63, SVC-64), over a host of stand-ins (installers.py): the unit files install.sh
writes and the systemctl calls it makes."""
import os
import re

import pytest
from support.harness import REPO

from acceptance.installers import calls, drivers, systemd_value

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")

TIMER = "claude-sandbox-sweep-runs.timer"
SERVICE = "claude-sandbox-sweep-runs.service"
# What systemd reads as once an hour: a calendar event of every hour, or one hour between runs.
HOURLY_CALENDAR = {"hourly", "*-*-* *:00:00", "*:00", "*:0", "*:00:00"}
ONE_HOUR = {"1h", "60min", "60m", "3600", "3600s", "1hour", "1 h", "1 hour", "60 min"}


def no_systemd(host):
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()


def checkout(host):
    """A checkout with drivers of its own (installers.drivers), its run.sh the repo's launcher."""
    root = drivers(host)
    (root / "run.sh").symlink_to(REPO / "run.sh")
    return root


def lines_of(unit) -> list:
    return [line.strip() for line in unit.read_text().splitlines()]


def test_SVC_63_install_sh_registers_the_hourly_sweep_timer_and_its_service_enabled_and_started(host):
    """SVC-63: install.sh registers claude-sandbox-sweep-runs.timer and claude-sandbox-sweep-runs.service
    beside the services' units: the service runs this checkout's `run.sh --sweep-runs`, the timer runs
    it once every hour, and the timer is enabled and started."""
    host.session()
    root = checkout(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    timer, service = host.user_units() / TIMER, host.user_units() / SERVICE
    assert timer.is_file(), f"SVC-63: no {timer}"
    assert service.is_file(), f"SVC-63: no {service}"

    starts = [line for line in lines_of(service) if line.startswith("ExecStart=")]
    assert len(starts) == 1, f"SVC-63: the sweep's service runs one command: {starts}"
    start = starts[0].removeprefix("ExecStart=")
    try:  # quoted, as the services' units are (systemd_value), or not
        start = systemd_value(starts[0], "ExecStart")
    except AssertionError:
        pass
    assert "--sweep-runs" in start.split(), f"SVC-63: the sweep's service does not run run.sh --sweep-runs: {start}"
    program = next((w for w in start.split() if w.endswith("run.sh")), "")
    assert program and os.path.realpath(program.strip('"')) in {os.path.realpath(root / "run.sh"),
                                                                 os.path.realpath(root / "drivers/cli/run.sh")}, \
        f"SVC-63: the sweep's service runs no run.sh of this checkout ({root}): {start}"

    timer_lines = lines_of(timer)
    settings = {k.strip(): v.strip() for k, _, v in (line.partition("=") for line in timer_lines if "=" in line)}
    hourly = settings.get("OnCalendar", "").lower() in HOURLY_CALENDAR or \
        settings.get("OnUnitActiveSec", "").lower() in ONE_HOUR
    assert hourly, f"SVC-63: the timer does not run the sweep once every hour:\n{timer.read_text()}"
    named = settings.get("Unit", SERVICE)
    assert named == SERVICE, f"SVC-63: the timer starts {named}, not {SERVICE}"
    assert any(re.fullmatch(r"WantedBy=timers\.target", line) for line in timer_lines), \
        f"SVC-63: the timer is not enabled with the user's timers (WantedBy=timers.target):\n{timer.read_text()}"

    enables = calls(done, "systemctl --user enable")
    assert any(TIMER in c and "--now" in c.split() for c in enables), \
        f"SVC-63: the timer is not enabled and started (systemctl --user enable --now {TIMER}): {enables}"


def test_SVC_64_without_systemd_install_sh_registers_no_sweep_timer_and_says_to_sweep_by_hand(host):
    """SVC-64: where systemd does not run, install.sh registers no sweep timer (no file, no systemctl
    call naming it) and says that runs kept after their last session was deleted are deleted for good
    only by `run.sh --sweep-runs` run by hand; exit 0."""
    no_systemd(host)
    done = host.install(root=checkout(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (host.user_units() / TIMER).exists() and not (host.user_units() / SERVICE).exists()
    assert not [c for c in done.log if TIMER in c or SERVICE in c], done.log
    said = done.stdout + done.stderr
    told = [line for line in said.splitlines() if "--sweep-runs" in line]
    assert told, f"SVC-64: install.sh does not say that kept runs are deleted for good only by run.sh --sweep-runs:\n{said}"
