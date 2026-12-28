"""install-host.sh after a Sysbox package whose scripts failed (INST-12, INST-108), on a host of the test's own (tests/acceptance/stack_host.py: a real Docker under a real systemd) with Sysbox's real package from its GitHub release: dpkg leaves it unpacked
and not configured, so its programs are there and Docker lists no runtime of theirs, however often it is restarted. The next run installs it whole."""
import json

import pytest

from acceptance import stack_host

VERSION, SHA256 = "0.7.1", "9d6d5484f980d0a17f86c492c1262015c2afb66280bdb97215b79fde6a0261c5"  # of its .deb for amd64, on GitHub
PINNED = ("--sysbox-version", VERSION, "--sysbox-sha256", SHA256)
STATE = "dpkg-query -W -f='${db:Status-Status}' sysbox-ce"


@pytest.fixture
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        # As a host of a user's is before Sysbox: no runtime of it, not even stack_host.py's stand-in.
        settings = json.loads(h.sh("cat /etc/docker/daemon.json"))
        del settings["runtimes"]
        h.sh("rm /usr/local/bin/sysbox-runc; cat >/etc/docker/daemon.json && systemctl restart docker.service", input=json.dumps(settings))
        yield h
    finally:
        h.close()


def test_a_sysbox_that_was_left_half_installed_is_installed_whole_by_the_next_run(host):
    """A container that has ended lies there, beside which the package's scripts fail: said, with what to do. As long as it is there the next run tries again and says so again; without it, it installs, and the run after that changes nothing."""
    host.sh("docker build --quiet --tag none - && docker create --name somebodys none /none", input="FROM scratch\nLABEL a=b\n")
    for run in (1, 2):
        done = host.install_host(*(PINNED if run == 1 else ()))
        assert done.status == (1 if run == 1 else 0) and "Sysbox did not install" in done.said, f"run {run}: exit status {done.status}\n{done.said[-2500:]}"
        assert "docker ps --all" in done.said and "restart Docker (systemctl restart docker)" not in done.said, done.said[-2500:]
        state = host.sh(STATE)
        assert state not in ("installed", "not-installed", "config-files") and host.run("command -v sysbox-runc").status == 0, f"the check itself: the package is {state}"
    host.sh("docker rm somebodys")
    done = host.install_host(*PINNED)
    assert done.status == 0 and host.sh(STATE) == "installed", done.said[-3000:]
    assert "sysbox-runc" in host.docker("info", "--format", "{{range $name, $_ := .Runtimes}}{{$name}} {{end}}").split()
    pid = host.sh("systemctl show -p MainPID --value docker.service")
    again = host.install_host(*PINNED)
    assert again.status == 0 and "✓ sysbox-runc\n" in again.said and host.sh("systemctl show -p MainPID --value docker.service") == pid, again.said[-1500:]
