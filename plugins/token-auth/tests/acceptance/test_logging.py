"""Acceptance tests of REQUIREMENTS.md › Logging as token-auth's metadata server does it, the run
container's helper that answers Google's libraries with the run's gcp token
(gcp-service-account/bin/metadata.py): its lines in LOG-10's format with LOG-12's levels (LOG-14), and
no token in them (SECURITY.md's SEC-86). It is started as the container starts it, on this machine:
it says its port and goes on in the background, writing its log to the file `--log` names."""
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2]  # plugins/token-auth
METADATA = HERE / "gcp-service-account/bin/metadata.py"
STAMPED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d) (ERROR|WARNING|INFO|DEBUG) ([a-z][\w .-]*): (.*)$")
SECRET = "ya29.METADATATOKENSECRET"
PATH = "/computeMetadata/v1/instance/service-accounts/default/token"


def ask(port: int, path: str, flavor: bool = True) -> int:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Metadata-Flavor": "Google"} if flavor else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


@pytest.mark.parametrize("debug", [False, True], ids=["debug off", "debug on"])
def test_LOG_14_SEC_86_the_metadata_servers_lines_are_in_LOG_10s_format_and_hold_no_token(tmp_path, debug):
    """LOG-14: requests answered (a token, a request without the Metadata-Flavor header, a path
    that is not there) and one it cannot answer (the token file gone): every line of its log is
    `TIMESTAMP LEVEL COMPONENT: MESSAGE` (LOG-10), no bare `HH:MM:SS` stamp; at debug only where
    CLAUDE_SANDBOX_LOG=debug (LOG-12). SEC-86: the token it hands out is in none of them."""
    token, log = tmp_path / "gcp-token", tmp_path / "metadata.log"
    token.write_text(SECRET)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_SANDBOX_LOG", "JOURNAL_STREAM")}
    if debug:
        env["CLAUDE_SANDBOX_LOG"] = "debug"
    started = subprocess.run([sys.executable, "-I", str(METADATA), "--token-file", str(token), "--account",
                              "sa@proj.iam.gserviceaccount.com", "--project", "proj", "--log", str(log)],
                             env=env, capture_output=True, text=True, timeout=30)
    assert started.returncode == 0, started.stderr
    port = int(started.stdout.split()[0])
    try:
        assert ask(port, PATH) == 200
        assert ask(port, PATH, flavor=False) == 403
        assert ask(port, "/computeMetadata/v1/nothing") == 404
        token.unlink()
        assert ask(port, PATH) == 503
        time.sleep(0.5)
    finally:
        subprocess.run(["pkill", "-f", f"--log {log}"], check=False)
    written = log.read_text().splitlines() if log.exists() else []
    assert not [line for line in written if SECRET in line], "SEC-86: the token in the metadata server's log"
    stray = [line for line in written if not STAMPED.match(line)]
    assert not stray, "LOG-14: not LOG-10's format:\n" + "\n".join(stray)
    levels = {STAMPED.match(line).group(2) for line in written}
    if not debug:
        assert "DEBUG" not in levels, "LOG-14, LOG-12: debug lines with debug off:\n" + log.read_text()


# --- LOG-18: a run's start abandoned -----------------------------------------------------------------

GH = {"kind": "github-app", "auth": "coder"}


def test_LOG_18_a_run_whose_first_mint_fails_is_logged_by_the_sandbox_service_naming_it_and_why(
        run, github_api, credentials_service):
    """LOG-18 (TOK-11): the run's first mint fails (GitHub answers 502): besides the error its user
    sees, the sandbox service logs one error line naming the run's id and why. Its daemon's standard
    error is no journal here: `TIMESTAMP ERROR COMPONENT: MESSAGE` (LOG-10)."""
    github_api.fail = 502
    done = run("--run-id", "7e57a2", config=run.tokens(GH, github=True), PROBE_ASK="")
    assert done.returncode != 0, done.stdout
    sandbox = credentials_service.sandbox if credentials_service is not None else None
    assert sandbox is not None, "SBX: no sandbox service answering for the run"
    errors = [m.groups() for m in map(STAMPED.match, sandbox.said().splitlines()) if m and m.group(2) == "ERROR"]
    about = [e for e in errors if "7e57a2" in e[3]]
    assert len(about) == 1, f"LOG-18: not one error line naming the run 7e57a2:\n{sandbox.said()}"
    assert "502" in about[0][3] or "github-token" in about[0][3], f"LOG-18: the line says no why: {about[0][3]}"
