"""Acceptance tests: REQUIREMENTS.md › Web UI › Settings menu › General, the server's **Update and
restart** (WEB-64, WEB-270, WEB-271) through its HTTP API (POST /api/server/sync, what the button
calls), the web UI server in this process on a checkout of the test's own: its install.sh, and a git
and a systemctl on PATH that log what they are asked."""
import json
import os
import time

import pytest
from support.web import api_server

LOGGED = '#!/bin/sh\necho "$(basename "$0") $*" >> "{log}"\n'
# systemctl: the server's own unit (web.service, a user unit) and a driver's (a.service) run; the
# server's unit runs $PROGRAM (its ExecStart as `systemctl show` gives it).
SYSTEMCTL = LOGGED + ('case "$*" in *"is-active --quiet a.service"|*"is-active --quiet web.service") exit 0 ;; *is-active*) exit 3 ;;\n'
                      '  *"show -p ExecStart --value web.service") echo "{{ path=$PROGRAM ; argv[]=$PROGRAM --host x ; ignore_errors=no }}" ;; esac\n')


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A checkout with a driver a.service and the server's web.service; `checkout(git=…, install=…)`
    the shell bodies git and install.sh run after logging; `.log` each call, `.call` the server."""
    from infra import paths
    root, bin_dir, log = tmp_path / "checkout", tmp_path / "bin", tmp_path / "calls.log"
    for name, unit in (("a", {"name": "a.service", "command": "a.sh"}), ("web", {"name": "web.service", "command": "serve.sh"})):
        (root / "drivers" / name).mkdir(parents=True)
        (root / "drivers" / name / "driver.json").write_text(json.dumps({"name": name, "units": [unit]}))
    bin_dir.mkdir()
    monkeypatch.setattr(paths, "ROOT", root)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    (tmp_path / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/web.service\n")
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))

    def make(git="", install="", systemd=True, program="/bin/sh"):
        monkeypatch.setenv("PROGRAM", program)
        for path, text in {bin_dir / "git": LOGGED.format(log=log) + git, root / "install.sh": LOGGED.format(log=log) + install,
                           bin_dir / "systemctl": SYSTEMCTL.format(log=log)}.items():
            path.write_text(text + "\n")
            path.chmod(0o755)
        if systemd:
            monkeypatch.setenv("INVOCATION_ID", "x")
        else:
            monkeypatch.delenv("INVOCATION_ID", raising=False)
        call = api_server(tmp_path, monkeypatch)
        try:
            return call("POST", "/api/server/sync")
        finally:
            call.server.shutdown()
    make.log = log
    make.calls = lambda: log.read_text().splitlines() if log.exists() else []
    return make


def settle(checkout, seconds=2.5):
    """What was called once a detached restart (a second late) had its time."""
    time.sleep(seconds)
    return checkout.calls()


def test_WEB_64_update_pulls_main_runs_install_sh_restarts_the_drivers_units_and_itself_under_systemd(checkout):
    """WEB-64: pull main, run install.sh, restart the drivers' units (WEB-236) and, under systemd,
    the server itself."""
    status, body, _ = checkout()
    assert status == 200, body
    assert body["restarting"] is True
    calls = settle(checkout)
    pulls = [c for c in calls if c.startswith("git ") and " pull" in c]
    assert pulls and pulls[0].endswith("origin main"), calls
    assert any(c.startswith("install.sh") for c in calls), calls
    restarts = [c for c in calls if c.startswith("systemctl") and " restart " in c]
    assert any(c.endswith("restart a.service") for c in restarts), calls
    assert any(c.endswith("restart web.service") for c in restarts), calls
    assert calls.index(pulls[0]) < next(i for i, c in enumerate(calls) if c.startswith("install.sh"))


@pytest.mark.parametrize("failing", ["git", "install.sh"])
def test_WEB_270_a_failed_pull_or_install_restarts_nothing_and_answers_the_command_and_its_output_tail(checkout, failing):
    """WEB-270: pulling main or install.sh fails: nothing is restarted, and the answer names the
    failing command with the last 2000 characters of its output."""
    output = "".join(f"line {i} of what went wrong\n" for i in range(400))  # far more than 2000 characters
    fail = f"cat <<'EOF' >&2\n{output}EOF\nexit 1"
    status, body, _ = checkout(**({"git": fail} if failing == "git" else {"install": fail}))
    assert status >= 400, body
    shown = body if isinstance(body, str) else " ".join(str(v) for v in (body or {}).values())
    tail = output[-2000:].strip()
    assert tail in shown.replace("\\n", "\n"), f"not the output's last 2000 characters: {shown[:300]!r}"
    assert output[-2100:-2000].strip() not in shown, "more than the last 2000 characters"
    assert ("git" in shown and "pull" in shown) if failing == "git" else "install.sh" in shown, shown[:300]
    calls = settle(checkout)
    assert not [c for c in calls if c.startswith("systemctl") and " restart " in c], calls
    if failing == "git":
        assert not any(c.startswith("install.sh") for c in calls), calls


def test_WEB_271_WEB_64_not_under_systemd_the_update_runs_install_sh_and_restarts_nothing(checkout):
    """WEB-271 (the server's part), WEB-64: no systemd: install.sh runs, nothing restarts, and the
    answer says the server is not restarting (the page then says to restart it by hand)."""
    status, body, _ = checkout(systemd=False)
    assert status == 200, body
    assert body["restarting"] is False
    calls = settle(checkout)
    assert any(c.startswith("install.sh") for c in calls), calls
    assert not [c for c in calls if c.startswith("systemctl") and " restart " in c], calls


def test_WEB_64_under_systemd_a_unit_whose_program_the_update_removed_is_not_restarted(checkout, tmp_path):
    """WEB-64 (#411): the server's own unit runs a program the update removed (claude-box's ran
    drivers/web/serve-oauth.sh): the drivers' units are restarted, the server is not, and the answer
    says the update was not applied in full, naming the unit and the program."""
    gone = str(tmp_path / "checkout/drivers/web/serve-oauth.sh")
    status, body, _ = checkout(program=gone)
    assert status == 200, body
    assert body["restarting"] is False
    [failed] = body["failed"]
    assert failed["unit"] == "web.service" and gone in failed["message"], body
    restarts = [c for c in settle(checkout) if c.startswith("systemctl") and " restart " in c]
    assert any(c.endswith("restart a.service") for c in restarts), restarts
    assert not any(c.endswith("restart web.service") for c in restarts), restarts
