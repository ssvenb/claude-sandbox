"""Acceptance tests: REQUIREMENTS.md › Web UI › Settings menu › General, WEB-335, as the web UI server answers it
(`GET /api/server`, the resource `server` of ARCHITECTURE.md: the commit it runs and the commands that update it), and that
it updates and restarts nothing itself any more. The server is a process of its own, run from a checkout of the test's own, a
git repository whose commits the test makes. What the page shows of it: web/tests/e2e/acceptance/test_web_settings.py."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO, checkout

from acceptance.services import SANDBOX, drop_block, host_environment, needs_services, new_block, service_daemon

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

LOGGED = '#!/bin/sh\necho "$(basename "$0") $*" >> "{log}"\n'
CHANGES = re.compile(r"sync|updat|upgrad|restart|install|pull")  # what an address that updates or restarts would say


class Its:
    """The checkout (`.root`), its git and install.sh logging their calls (`.calls()`), and the servers started from it."""

    def __init__(self, home: Path):
        self.home, self.root, self.log, self.started = home, home / "checkout", home / "calls.log", []
        checkout(self.root)
        shutil.copytree(REPO / "drivers/web", self.root / "drivers/web", symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "tests"))
        (home / "bin").mkdir()
        for path, then in ((home / "bin/git", f'exec {shutil.which("git")} "$@"\n'), (home / "bin/systemctl", ""), (self.root / "install.sh", "")):
            path.write_text(LOGGED.format(log=self.log) + then)
            path.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("SANDBOX_", "XDG_", "GIT_"))}
        self.env.update(HOME=str(home), PATH=f"{home}/bin:{os.environ['PATH']}", CLAUDE_SANDBOX_BROKER="",
                        DOCKER_HOST=f"unix://{home}/engine.sock",  # none, and never this machine's
                        INVOCATION_ID="x", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")  # as systemd starts it
        host_environment(home, self.env)

    def git(self, *args) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        return subprocess.run(["git", "-C", str(self.root), *who, *args], env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self) -> str:
        """Another commit of the checkout, its HEAD from now on (as `git pull` brings one)."""
        if not (self.root / ".git").exists():
            self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", f"commit {len(self.started)}")
        return self.git("rev-parse", "HEAD")

    def serve(self):
        """The server, listening: `ask(path, method)` answers (status, JSON)."""
        proc = subprocess.Popen([sys.executable, str(self.root / "drivers/web/main.py"), "--port", "0"], env=self.env, cwd=self.home,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=(self.home / "stderr").open("a"), text=True)
        self.started.append(proc)
        line = proc.stdout.readline()
        assert line.startswith("Sandboxes: http://"), f"the check itself: the server did not start: {line}{(self.home / 'stderr').read_text()[-2000:]}"
        base = line.split()[1].rstrip("/")

        def ask(path, method="GET"):
            request = urllib.request.Request(base + path, b"" if method != "GET" else None, {"Content-Type": "application/json"}, method=method)
            try:
                got = urllib.request.urlopen(request, timeout=60)
            except urllib.error.HTTPError as e:
                got = e
            with got:
                raw = got.read().decode(errors="replace")
            try:
                return got.status, json.loads(raw)
            except ValueError:
                return got.status, raw
        return ask

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def its(own_services):
    needs_services()
    block = new_block()
    home = Path(tempfile.mkdtemp(prefix="sbv-", dir="/tmp"))
    made = Its(home)
    sandbox = service_daemon(home, SANDBOX, made.env)  # it answers as the server starts, which waits for it
    yield made
    for proc in made.started:
        proc.terminate()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    if sandbox is not None:
        sandbox.stop()
    drop_block(block)
    shutil.rmtree(home, ignore_errors=True)


def about(ask) -> str:
    """What GET /api/server answers, as text."""
    status, said = ask("/api/server")
    assert status == 200 and isinstance(said, dict), f"WEB-335: GET /api/server, which says the commit the server runs and the commands that update it: {status}: {said}"
    return json.dumps(said)


def names(said: str, commit: str) -> bool:
    """Whether `said` names the commit, in full or by 7 digits and more of it."""
    return any(commit.startswith(found) for found in re.findall(r"(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])", said))


def test_WEB_335_the_server_says_the_commit_it_runs_and_the_commands_that_update_it(its):
    """WEB-335: a server run from a checkout says that checkout's commit, and `git pull` and `./install.sh`, in that order."""
    commit = its.commit()
    said = about(its.serve())
    assert names(said, commit), f"WEB-335: it runs {commit}: {said}"
    assert re.search(r"git pull.*\./install\.sh", said, re.DOTALL), f"WEB-335: not the commands that update it: {said}"


def test_WEB_335_a_pull_without_a_restart_leaves_the_commit_the_server_runs(its):
    """WEB-335, "the commit that the web UI runs": `git pull` alone brought the checkout another commit: the server that runs, asked
    for the first time only now, says the one it was started from; the next server, started from the new one, says that."""
    old = its.commit()
    runs = its.serve()
    new = its.commit()
    said = about(runs)
    assert names(said, old) and not names(said, new), f"WEB-335: it runs {old}, not the {new} that lies in the checkout by now: {said}"
    said = about(its.serve())
    assert names(said, new) and not names(said, old), f"WEB-335: started again it runs {new}: {said}"


def test_WEB_335_STK_05_code_with_its_commit_beside_it_as_the_image_has_it_says_that_one(its):
    """WEB-335, STK-05: the code as the host image has it: no git repository, the commit it was built from beside it in
    `<code>.commit` (ARCHITECTURE.md, The host image): that is the one the server says."""
    built = "0123456789abcdef0123456789abcdef01234567"
    Path(f"{its.root}.commit").write_text(built + "\n")
    said = about(its.serve())
    assert names(said, built), f"WEB-335: the image was built from {built}: {said}"


def test_WEB_335_the_server_has_nothing_that_updates_or_restarts(its):
    """WEB-335 ("shall offer no button that updates or restarts anything"; WEB-64 and what served it are removed): what the button
    asked for (POST /api/server/sync) is no address of the server's any more, under systemd as elsewhere; no other of its addresses
    is one that updates or restarts; and main was not pulled, install.sh not run, no unit restarted."""
    its.commit()
    ask = its.serve()
    status, said = ask("/api/server/sync", "POST")
    assert status in (404, 405), f"WEB-335: POST /api/server/sync is still served: {status}: {said}"
    status, api = ask("/api/openapi.json")
    assert status == 200 and "/api/state" in api["paths"], f"the check itself: {status}"
    left = [f"{method} {path}" for path, methods in api["paths"].items() for method in methods
            if method != "get" and (path.startswith("/api/server") or CHANGES.search(path))]
    assert not left, f"WEB-335: {left}"
    asked = [c for c in its.calls() if c.startswith("install.sh") or re.search(r"\b(pull|fetch|merge)\b", c) or (c.startswith("systemctl") and "restart" in c)]
    assert not asked, f"WEB-335: {asked}"
