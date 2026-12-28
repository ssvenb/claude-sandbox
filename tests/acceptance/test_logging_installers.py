"""Acceptance tests of REQUIREMENTS.md › Logging › Shell scripts (LOG-39) as install.sh and
install-host.sh do it, over a host of stand-ins (acceptance/installers.py): a warning is
`⚠️  COMPONENT: MESSAGE` on standard error and the script goes on; a refusal is
`❌ COMPONENT: MESSAGE` on standard error and exit status 1, COMPONENT the script's name."""
import os

import pytest

from acceptance.installers import drivers
from real.acceptance.repository.test_install_sh import ready

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the installers run as a user that is not root here")


def marked(text: str, mark: str) -> list[str]:
    return [line for line in text.splitlines() if mark in line]


def test_LOG_39_install_sh_warns_with_its_name_first_and_goes_on(host):
    """LOG-39: install.sh warns (sysbox-runc missing, INST-20's host): each warning line is
    `⚠️  install.sh: MESSAGE` on its standard error, and it goes on to finish (exit 0)."""
    ready(host)
    host.without("sysbox-runc")
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    warned = marked(done.stderr, "⚠️")
    assert warned, f"install.sh warned of nothing on its standard error:\n{done.stderr}"
    bad = [line for line in warned if not line.startswith("⚠️  install.sh: ") or len(line) == len("⚠️  install.sh: ")]
    assert not bad, "LOG-39: not `⚠️  install.sh: MESSAGE`:\n" + "\n".join(bad)
    assert not marked(done.stdout, "⚠️"), f"LOG-39: a warning on standard output:\n{done.stdout}"


@pytest.mark.parametrize("args", [["--project", "app"], ["--group", "a b"]], ids=["--project without --group", "a bad --group"])
def test_LOG_39_install_sh_dies_with_its_name_first_and_exit_status_1(host, args):
    """LOG-39: install.sh refuses (INST-51: --project without --group; a group's name that is not
    letters, digits, '_', '-' and '.'): `❌ install.sh: MESSAGE` on its standard error, exit status 1."""
    ready(host)
    (host.tmp / "app").mkdir(exist_ok=True)
    done = host.install(*[str(host.tmp / a) if a == "app" else a for a in args])
    assert done.returncode == 1, f"exit {done.returncode}\n{done.stderr}"
    died = marked(done.stderr, "❌")
    assert died and all(line.startswith("❌ install.sh: ") for line in died), f"LOG-39: {died}\n{done.stderr}"


def test_LOG_39_install_sh_names_itself_when_a_host_tool_is_missing(host):
    """LOG-39, INST-21: git missing: `❌ install.sh: …`, exit status 1."""
    ready(host)
    host.without("git")
    done = host.install()
    assert done.returncode == 1
    died = marked(done.stderr, "❌")
    assert died and died[0].startswith("❌ install.sh: "), f"LOG-39: {died}\n{done.stderr}"


def test_LOG_39_install_host_sh_dies_with_its_name_first_and_exit_status_1(host):
    """LOG-39, INST-10: install-host.sh run without root refuses: `❌ install-host.sh: MESSAGE` on its
    standard error, exit status 1."""
    done = host.install_host()
    assert done.returncode == 1, f"exit {done.returncode}\n{done.stderr}"
    died = marked(done.stderr, "❌")
    assert died and all(line.startswith("❌ install-host.sh: ") for line in died), f"LOG-39: {died}\n{done.stderr}"
