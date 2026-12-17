"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth: a run's tokens refreshed while it lasts
(TOK-14, TOK-15, TOK-16, TOK-17, TOK-19), by the credentials service (CRED-06). The run's process, and
the credentials service's daemon that mints its tokens, run under libfaketime (conftest.py's
`faketime`), whose clock the test moves forward as a host that slept finds it on waking. The run's
"container" lasts until the test is done with it; the test reads the run's directory of tokens and
its refresh log on this machine meanwhile."""
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

GH = {"kind": "github-app", "auth": "coder"}
TICK = 60  # seconds: the deadline is looked at once a minute (TOK-15)
MINTING = 30  # seconds a look may take besides, minting the run's three tokens on a slow machine
WAIT = 2 * TICK + 30  # how long this test waits for what the next look does
NAMES = ("github-token", "github-token-all", "github-permissions")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)$")


def until(test, within, every=0.2):
    end = time.monotonic() + within
    while time.monotonic() < end:
        found = test()
        if found:
            return found
        time.sleep(every)
    return test()


class Watched:
    """The run's token file, read every few milliseconds on this machine: each content it held, and
    whether it was ever seen empty or missing (a file replaced in place would be)."""

    def __init__(self, file: Path):
        self.file, self.seen, self.torn, self.stop = file, [], [], threading.Event()
        threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        while not self.stop.is_set():
            try:
                text = self.file.read_text()
                inode = self.file.stat().st_ino
            except FileNotFoundError:
                if self.file.parent.exists():
                    self.torn.append("missing")
                continue
            if not text:
                self.torn.append("empty")
            elif not self.seen or self.seen[-1][0] != text:
                self.seen.append((text, inode))
            time.sleep(0.003)


def refresh_log(directory: Path, home: Path):
    """The run's refresh log: beside its directory of tokens, or in the credentials service's directory."""
    beside = directory.parent / "refresh.log"
    if beside.exists():
        return beside
    found = sorted((home / ".local/state/claude-sandbox/credentials").rglob("refresh.log"))
    return found[0] if found else None


def test_TOK_14_TOK_15_TOK_16_TOK_17_TOK_19_a_runs_tokens_are_minted_again_every_40_minutes_while_it_lasts(
        run, sb, github_api, faketime, credentials_service):
    if credentials_service is not None:
        credentials_service.restart(**faketime.env)  # its mints' deadlines are its clock's
    done_file = sb.tmp / "container-done"
    sb.docker(on_start=f'while [ ! -e "{done_file}" ]; do sleep 1; done\n')
    proc = run(config=run.tokens(GH, github=True), popen=True, PROBE_ASK="", **faketime.env)
    try:
        def tokens_dir():
            path = sb.tmp / "fake-docker/containers.json"
            if not path.exists():
                return None
            for c in json.loads(path.read_text()):
                for b in c.get("create", {}).get("HostConfig", {}).get("Binds", []):
                    source, target = b.split(":")[:2]
                    if target == "/run/credentials" and Path(source, "github-token").exists():
                        return Path(source)
            return None
        directory = until(tokens_dir, 60)
        assert directory, f"the run never started its container:\n{proc.poll()}"
        log = until(lambda: refresh_log(directory, sb.home), 30)
        assert log, "TOK-17: no refresh log"
        watched = Watched(directory / "github-token")
        until(lambda: watched.seen, 5)
        first = watched.seen[0][0]
        posts = lambda: [r for r in github_api.minted() if r["body"].get("repositories")]  # noqa: E731  github-token's
        assert len(posts()) == 1
        lines = lambda: [STAMP.match(line).groups() for line in log.read_text().splitlines() if STAMP.match(line)]  # noqa: E731
        when = lambda stamp: datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()  # noqa: E731
        said = lambda what: [t for t, line in lines() if line == what]  # noqa: E731

        def why():
            return f"refresh log:\n{log.read_text()}\nGitHub was asked: {[(r['method'], r['path']) for r in github_api.requests]}"

        # The deadlines are the run's own clock's: what is asserted of time is in the refresh log's
        # stamps (that clock's), never in how long this test waited, which a slow machine stretches.
        # A look at the deadlines comes once a minute plus what minting takes then: WAIT bounds that.

        # 36 minutes on (the host slept), and two looks since: not yet (the first mint was under a
        # minute ago, so the second look is still before 40 minutes).
        faketime.set("+36m")
        time.sleep(2 * TICK + 10)
        assert len(posts()) == 1 and watched.seen[-1][0] == first, "minted again before 40 minutes\n" + why()

        # 41 minutes on: minted again at the first look after waking (TOK-14, TOK-15), the file
        # replaced whole (TOK-19), each attempt in the refresh log (TOK-17).
        woke = time.time() + 41 * 60
        faketime.set("+41m")
        assert until(lambda: len(posts()) == 2, WAIT), "not minted again 41 minutes on\n" + why()
        assert until(lambda: len(watched.seen) == 2, 10), watched.seen
        (second, inode2), (_, inode1) = watched.seen[-1], watched.seen[0]
        assert second != first and inode2 != inode1 and watched.torn == []
        assert until(lambda: all(said(f"refreshed {n}") for n in NAMES), WAIT), why()
        refreshed = said("refreshed github-token")
        assert when(refreshed[0]) - woke <= TICK + MINTING, why()

        # 82 minutes on, GitHub failing: the previous token kept, tried again a minute later (TOK-16).
        github_api.fail = 502
        faketime.set("+82m")
        failed = until(lambda: [t for t, line in lines() if line.startswith("could not refresh github-token;")], WAIT)
        assert failed, why()
        assert watched.seen[-1][0] == second and (directory / "github-token").read_text() == second
        github_api.fail = None
        again = until(lambda: said("refreshed github-token")[1:], WAIT)
        assert again, why()
        gap = when(again[0]) - when(failed[0])
        assert TICK - 10 <= gap <= TICK + MINTING, (failed, again, why())
        assert until(lambda: watched.seen[-1][0] not in (first, second), 10) and watched.torn == []
    finally:
        done_file.touch()
        try:
            out, err = proc.communicate(timeout=60)
        except Exception:  # noqa: BLE001
            proc.kill()
            out, err = proc.communicate()
        watched_stop = locals().get("watched")
        if watched_stop:
            watched_stop.stop.set()
    # Nothing of the refreshes on the run's terminal, which the agent's shares (TOK-17).
    assert "refreshed" not in out + err and "could not refresh" not in out + err
    assert os.path.basename(str(log)) == "refresh.log" and str(log) in out
