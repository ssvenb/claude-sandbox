"""Acceptance tests of REQUIREMENTS.md › Logging as the service daemons do it (LOG-10, LOG-12, LOG-20,
LOG-21, LOG-30) and the credential proxy's container-side forwarder (LOG-14), and of SECURITY.md ›
Logging as the credential proxy does it (SEC-86..SEC-88).

Each daemon is started as its container starts it (acceptance/services.py's Daemon), its standard output
and error a file the test reads: no journal's stream, so its diagnostic lines are
`TIMESTAMP LEVEL COMPONENT: MESSAGE` (LOG-10). Debug is on where the environment file (INST-88,
INST-90) says CLAUDE_SANDBOX_LOG=debug."""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.credproxy import Upstream, request, served
from acceptance.services import (AGENT, CREDPROXY, DATA, POLL, SANDBOX, Daemon, close_run, data_folder, open_run,
                                 shown, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

STAMPED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d) (ERROR|WARNING|INFO|DEBUG) ([a-z][\w .-]*): (.*)$")
# (its folder in src/services/, its directory): every service daemon of the checkout
SERVICES = [("credentials", "credentials"), (data_folder(), DATA), SANDBOX, AGENT, POLL, CREDPROXY]
RUN = "0a1b2c-1a2b3c4d"


def lines(text: str, level: str | None = None) -> list[tuple]:
    """The diagnostic lines (LOG-10) of what a daemon wrote: [(timestamp, LEVEL, component, message)]."""
    found = [m.groups() for m in map(STAMPED.match, text.splitlines()) if m]
    return [f for f in found if level is None or f[1] == level]


def commit() -> str:
    return subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def daemon_of(home: Path, which, debug: bool = False) -> Daemon:
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    if debug:
        env["CLAUDE_SANDBOX_LOG"] = "debug"
        file = home / ".config/claude-sandbox/environment"
        file.write_text(file.read_text() + "CLAUDE_SANDBOX_LOG=debug\n")  # INST-88, INST-90
    folder, name = which
    return Daemon(home, env, name=name, folder=folder)


@pytest.fixture
def started():
    made = []

    def start(d: Daemon) -> Daemon:
        made.append(d)
        return d.start()
    yield start
    for d in made:
        d.stop()


# --- LOG-20: a service daemon's start and stop --------------------------------------------------------

@pytest.mark.parametrize("which", SERVICES, ids=[s[1] for s in SERVICES])
def test_LOG_20_a_service_daemon_logs_its_version_and_address_when_it_starts_and_why_it_stops(home, which, started):
    """LOG-20: as it starts serving, one info line naming its version (the commit the host image it runs from
    was built from, which lies beside the code: `<code>.commit`, ARCHITECTURE.md, The host image; no git repository is there) and its address
    (SVC-71); as it stops (SIGTERM, as Docker stops it), one info line saying
    that it stops and why (the signal)."""
    d = started(daemon_of(home, which))
    version = commit()
    info = lines(d.said(), "INFO")
    begun = [i for i in info if version[:7] in i[3] and shown(d.address) in i[3]]
    assert len(begun) == 1, f"LOG-20: not one info line naming {version[:7]} and {shown(d.address)}:\n{d.said()}"
    d.stop()
    after = lines(d.said(), "INFO")[len(info):]
    stops = [i for i in after if "stop" in i[3].lower() and ("SIGTERM" in i[3] or "signal" in i[3].lower())]
    assert len(stops) == 1, f"LOG-20: not one info line saying it stops on a signal:\n{d.said()}"


@pytest.mark.parametrize("which", SERVICES, ids=[s[1] for s in SERVICES])
def test_LOG_10_LOG_12_a_daemon_writes_no_line_but_its_diagnostics_and_no_debug_line_unless_asked(home, which, started):
    """LOG-10, LOG-12 (LOG-08: nothing written but through the diagnostics logger): every line a
    daemon writes outside the journal is `TIMESTAMP LEVEL COMPONENT: MESSAGE`, one component for the
    daemon; without CLAUDE_SANDBOX_LOG=debug, none at debug."""
    d = started(daemon_of(home, which))
    with d.wire() as w:
        w.call("hello")
    d.stop()
    said = d.said().splitlines()
    assert said, f"LOG-20: {which[1]} logged nothing"
    stray = [line for line in said if not STAMPED.match(line)]
    assert not stray, "LOG-10: lines not `TIMESTAMP LEVEL COMPONENT: MESSAGE`:\n" + "\n".join(stray)
    assert len({c for _, _, c, _ in lines(d.said())}) == 1, f"LOG-10: one component a daemon:\n{d.said()}"
    assert not lines(d.said(), "DEBUG"), f"LOG-12: debug lines without CLAUDE_SANDBOX_LOG=debug:\n{d.said()}"


# --- LOG-21: a run opened and closed --------------------------------------------------------------------

@pytest.mark.parametrize("which", SERVICES, ids=[s[1] for s in SERVICES])
def test_LOG_21_a_service_logs_one_info_line_as_it_opens_a_run_and_one_as_it_closes_it(home, which, started):
    """LOG-21: open_run and close_run (SVC-34): one info line each naming the run's id and what the
    service did."""
    d = started(daemon_of(home, which))
    before = len(lines(d.said()))
    assert "ok" in open_run(home, RUN, {"HOME": str(home), "PATH": os.environ["PATH"]}, which[1])
    assert until(lambda: [i for i in lines(d.said(), "INFO")[before:] if RUN in i[3]], 5), \
        f"LOG-21: no info line naming {RUN} once it was opened:\n{d.said()}"
    opened = [i for i in lines(d.said(), "INFO")[before:] if RUN in i[3]]
    assert len(opened) == 1 and "open" in opened[0][3].lower(), f"LOG-21: {opened}"
    middle = len(lines(d.said()))
    assert "ok" in close_run(home, RUN, which[1])
    assert until(lambda: [i for i in lines(d.said(), "INFO")[middle:] if RUN in i[3]], 5), \
        f"LOG-21: no info line naming {RUN} once it was closed:\n{d.said()}"
    closed = [i for i in lines(d.said(), "INFO")[middle:] if RUN in i[3]]
    assert len(closed) == 1 and "clos" in closed[0][3].lower(), f"LOG-21: {closed}"


# --- LOG-30, SEC-86, SEC-87, SEC-88: what passes through the credential proxy ----------------------------

SECRETS = {"authorization": "Bearer sk-AUTHSECRET", "cookie": "session=COOKIESECRET",
           "proxy-authorization": "Basic PROXYSECRET"}


def test_SEC_86_SEC_87_SEC_88_LOG_30_the_credential_proxy_logs_no_secret_query_or_body_even_at_debug(home, started):
    """SEC-86 (no Authorization, Proxy-Authorization or Cookie header's value), SEC-87 (a URL without
    its query string and fragment), SEC-88 (no request's or response's body), at any level, debug
    on; LOG-30: ten requests that succeed write no more lines above debug than one does."""
    d = started(daemon_of(home, CREDPROXY, debug=True))
    upstream = Upstream(b'{"answer": "RESPONSEBODYSECRET"}')
    try:
        assert "ok" in open_run(home, RUN, {"HOME": str(home), "PATH": os.environ["PATH"]}, CREDPROXY[1])
        sock = served(home, f"plugin:upstream-proxy@{RUN}", "upstream-proxy",
                      [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox"}],
                      {"HOME": str(home), "PATH": os.environ["PATH"]})["api"]
        before = len([i for i in lines(d.said()) if i[1] != "DEBUG"])
        assert request(sock, "POST", "/v1/x?sig=QUERYSECRET#FRAGSECRET", b'{"prompt": "REQUESTBODYSECRET"}',
                       headers=SECRETS).status == 200
        time.sleep(1)
        one = len([i for i in lines(d.said()) if i[1] != "DEBUG"]) - before
        for _ in range(9):
            assert request(sock, "POST", "/v1/x?sig=QUERYSECRET", b'{"prompt": "REQUESTBODYSECRET"}',
                           headers=SECRETS).status == 200
        time.sleep(1)
        ten = len([i for i in lines(d.said()) if i[1] != "DEBUG"]) - before
    finally:
        upstream.close()
    said = d.said()
    for word in ("AUTHSECRET", "COOKIESECRET", "PROXYSECRET", "QUERYSECRET", "FRAGSECRET", "REQUESTBODYSECRET",
                 "RESPONSEBODYSECRET"):
        assert word not in said, f"SEC-86..SEC-88: {word} in the credential proxy's diagnostics:\n{said}"
    assert lines(said, "DEBUG"), f"LOG-12: CLAUDE_SANDBOX_LOG=debug in the environment file, yet no debug line:\n{said}"
    assert ten == one, f"LOG-30: one request wrote {one} lines above debug, ten wrote {ten}:\n{said}"


# --- LOG-14: the credential proxy's forwarder in the container ---------------------------------------------

def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.parametrize("debug", [False, True], ids=["debug off", "debug on"])
def test_LOG_14_the_forwarders_lines_are_in_LOG_10s_format_with_LOG_12s_levels(tmp_path, debug):
    """LOG-14: the credential proxy's forwarder (src/services/credproxy/container/forward.py), a
    connection to a route whose socket is not there: what it writes to its log is
    `TIMESTAMP LEVEL COMPONENT: MESSAGE` (LOG-10), no bare `HH:MM:SS` stamp, and at debug only where
    CLAUDE_SANDBOX_LOG=debug (LOG-12)."""
    log, port = tmp_path / "forward.log", free_port()
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_SANDBOX_LOG", "JOURNAL_STREAM")}
    if debug:
        env["CLAUDE_SANDBOX_LOG"] = "debug"
    done = subprocess.run([sys.executable, "-I", str(REPO / "src/services/credproxy/container/forward.py"), "--log", str(log),
                           f"{port}={tmp_path / 'no-such.sock'}"], env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    try:
        for _ in range(2):
            with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
                c.settimeout(5)
                try:
                    c.recv(1)
                except OSError:
                    pass
        logged = until(lambda: log.exists() and log.read_text().strip(), 5)
        assert logged or not debug, "LOG-33: debug on, the forwarder logged nothing of the route it could not reach"
    finally:
        subprocess.run(["pkill", "-f", f"--log {log}"], check=False)
    written = log.read_text().splitlines() if log.exists() else []
    stray = [line for line in written if not STAMPED.match(line)]
    assert not stray, "LOG-14: not LOG-10's format:\n" + "\n".join(stray)
    if not debug:
        assert not [i for i in lines(log.read_text()) if i[1] == "DEBUG"], "LOG-14, LOG-12: debug lines with debug off"
