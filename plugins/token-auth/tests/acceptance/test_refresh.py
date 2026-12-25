"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth: a run's tokens refreshed while it lasts
(TOK-14, TOK-15, TOK-16, TOK-17, TOK-19, TOK-74), by the credentials service (CRED-06), and logged as
REQUIREMENTS.md › Logging says (LOG-22, LOG-34..LOG-37) with no token in the lines (SECURITY.md's
SEC-86). The run's process, and the credentials service's daemon that mints its tokens, run under
libfaketime (conftest.py's `faketime`), whose clock the test moves forward as a host that slept finds
it on waking. The run's "container" lasts until the test is done with it; the test reads the run's
directory of tokens and the credentials service's diagnostics meanwhile: its daemon's standard error,
which is no journal's stream here, so each line is `TIMESTAMP LEVEL credentials: MESSAGE` (LOG-10),
with debug on through the environment file (CLAUDE_SANDBOX_LOG=debug, INST-88, INST-90)."""
import json
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from acceptance.services import ENVIRONMENT

GH = {"kind": "github-app", "auth": "coder"}
RUN_ID = "7e57a1"
TICK = 60  # seconds: the deadline is looked at once a minute (TOK-15)
MINTING = 30  # seconds a look may take besides, minting the run's three tokens on a slow machine
WAIT = 2 * TICK + 30  # how long this test waits for what the next look does
NAMES = ("github-token", "github-token-all", "github-permissions")
STAMPED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d) (ERROR|WARNING|INFO|DEBUG) credentials: (.*)$")
JOURNAL = "sudo journalctl -t claude-sandbox-credentials"  # STK-11: the service runs in the stack, its lines in the host's journal


def until(test, within, every=0.2):
    end = time.monotonic() + within
    while time.monotonic() < end:
        found = test()
        if found:
            return found
        time.sleep(every)
    return test()


def naming(name: str):
    """Whether a message names the credential `name` (github-token, not github-token-all)."""
    pattern = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    return lambda message: bool(pattern.search(message))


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


def deadline_named(line) -> bool:
    """Whether a diagnostic line (timestamp, LEVEL, message) names the refresh deadline: a time 40
    minutes (TOK-14) after its own timestamp, give or take 2 minutes, as an ISO 8601 time or HH:MM."""
    stamp = datetime.fromisoformat(line[0])
    due = stamp + timedelta(minutes=40)
    for found in re.findall(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:[+-]\d\d:\d\d|Z)?", line[2]):
        when = datetime.fromisoformat(found.replace(" ", "T").replace("Z", "+00:00"))
        when = when if when.tzinfo else when.replace(tzinfo=stamp.tzinfo)
        if abs((when - due).total_seconds()) <= 120:
            return True
    for hh, mm in re.findall(r"(?<![\d:-])(\d\d):(\d\d)(?![\d])", line[2]):
        for day in (-1, 0, 1):
            when = (stamp + timedelta(days=day)).replace(hour=int(hh), minute=int(mm), second=0)
            if abs((when - due).total_seconds()) <= 120:
                return True
    return False


def test_TOK_14_TOK_15_TOK_16_TOK_17_TOK_19_TOK_74_LOG_22_LOG_34_LOG_35_LOG_36_LOG_37_SEC_86_a_runs_tokens_are_minted_again_every_40_minutes_and_logged(
        run, sb, github_api, faketime, credentials_service):
    assert credentials_service is not None, "CRED-06: the credentials service refreshes a run's tokens"
    env_file = sb.home / ENVIRONMENT
    env_file.write_text(env_file.read_text() + "CLAUDE_SANDBOX_LOG=debug\n")  # INST-88: install.sh's line
    credentials_service.restart(**faketime.env)  # its mints' deadlines are its clock's
    daemon = credentials_service.daemon
    done_file = sb.tmp / "container-done"
    sb.docker(on_start=f'while [ ! -e "{done_file}" ]; do sleep 1; done\n')
    proc = run("--run-id", RUN_ID, config=run.tokens(GH, github=True), popen=True, PROBE_ASK="", **faketime.env)
    seen_tokens = []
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
        watched = Watched(directory / "github-token")
        until(lambda: watched.seen, 5)
        first = watched.seen[0][0]
        posts = lambda: [r for r in github_api.minted() if r["body"].get("repositories")]  # noqa: E731  github-token's
        assert len(posts()) == 1

        def lines(level=None, since=0, name=None):
            """The daemon's diagnostic lines (LOG-10) from the `since`th on: [(timestamp, LEVEL, message)]."""
            found = [m.groups() for m in map(STAMPED.match, daemon.said().splitlines()) if m][since:]
            return [f for f in found if (level is None or f[1] == level) and (name is None or naming(name)(f[2]))]

        def count():
            return len(lines())
        when = lambda stamp: datetime.fromisoformat(stamp).timestamp()  # noqa: E731

        def why():
            return (f"the credentials service's diagnostics:\n{daemon.said()}\n"
                    f"GitHub was asked: {[(r['method'], r['path']) for r in github_api.requests]}")

        # The first mint (TOK-09): one info line for each credential, naming the run (LOG-22).
        for name in NAMES:
            assert until(lambda: [i for i in lines("INFO", name=name) if RUN_ID in i[2]], 30), \
                f"LOG-22: no info line naming {RUN_ID} and {name} once it was minted\n" + why()

        # The deadlines are the run's own clock's: what is asserted of time is in the diagnostics'
        # stamps (that clock's), never in how long this test waited, which a slow machine stretches.
        # A look at the deadlines comes once a minute plus what minting takes then: WAIT bounds that.

        # 36 minutes on (the host slept), and two looks since: not yet (the first mint was under a
        # minute ago, so the second look is still before 40 minutes).
        faketime.set("+36m")
        time.sleep(2 * TICK + 10)
        assert len(posts()) == 1 and watched.seen[-1][0] == first, "minted again before 40 minutes\n" + why()

        # 41 minutes on: minted again at the first look after waking (TOK-14, TOK-15), the file
        # replaced whole (TOK-19), each refresh on one info line naming the run, the credential and
        # when it is minted again, its refresh deadline 40 minutes on (TOK-74, LOG-22, TOK-14).
        mark = count()
        woke = time.time() + 41 * 60
        faketime.set("+41m")
        assert until(lambda: len(posts()) == 2, WAIT), "not minted again 41 minutes on\n" + why()
        assert until(lambda: len(watched.seen) == 2, 10), watched.seen
        (second, inode2), (_, inode1) = watched.seen[-1], watched.seen[0]
        assert second != first and inode2 != inode1 and watched.torn == []
        for name in NAMES:
            assert until(lambda: [i for i in lines("INFO", mark, name) if RUN_ID in i[2]], WAIT), \
                f"TOK-74: no info line naming {RUN_ID} and {name} once it was refreshed\n" + why()
        [refreshed] = [i for i in lines("INFO", mark, "github-token") if RUN_ID in i[2]]
        assert deadline_named(refreshed), f"TOK-74, LOG-22: the line names no refresh deadline 40 minutes on: {refreshed}"
        assert when(refreshed[0]) - woke <= TICK + MINTING, why()

        # 82 minutes on, GitHub failing (502): the previous token kept, tried again a minute later
        # (TOK-16); the first failure one warning line naming the run, the credential and that it
        # retries in a minute (TOK-74, LOG-34).
        mark = count()
        github_api.fail = 502
        faketime.set("+82m")
        failed = until(lambda: lines("WARNING", mark, "github-token"), WAIT)
        assert failed, "TOK-74: no warning line naming github-token once its refresh failed\n" + why()
        assert RUN_ID in failed[0][2] and "minute" in failed[0][2], f"TOK-74: {failed[0][2]}"
        assert watched.seen[-1][0] == second and (directory / "github-token").read_text() == second

        # Failing the same way a minute later: on a debug line alone (TOK-74, LOG-34).
        start = when(failed[0][0])
        retried = until(lambda: [i for i in lines("DEBUG", mark, "github-token") if when(i[0]) >= start + TICK - 10], WAIT)
        assert retried, "TOK-74: no debug line of github-token's retry a minute later\n" + why()
        gap = when(retried[0][0]) - start
        assert gap <= TICK + MINTING, (failed, retried, why())  # TOK-16: a minute later
        assert len(lines("WARNING", mark, "github-token")) == 1, \
            "LOG-34: a refresh that failed the same way again warned again\n" + why()

        # Failing for another reason (503): a warning again, naming the new reason (LOG-35).
        middle = count()
        github_api.fail = 503
        changed = until(lambda: lines("WARNING", middle, "github-token"), WAIT)
        assert changed, "LOG-35: no warning once github-token's refresh failed for another reason\n" + why()
        assert "503" in changed[0][2], f"LOG-35: the warning names no new reason: {changed[0][2]}"

        # GitHub answering again: refreshed, on one info line saying how long it failed, in seconds from
        # its first failed attempt (LOG-36, LOG-37).
        later = count()
        github_api.fail = None
        recovered = until(lambda: [i for i in lines("INFO", later, "github-token")
                                   if "fail" in i[2].lower() and re.search(r"\d+ ?s\b", i[2])], WAIT)
        assert recovered, "LOG-36: no info line saying how long github-token's refresh failed\n" + why()
        took = when(recovered[0][0]) - start
        said = min((int(n) for n in re.findall(r"(\d+) ?s\b", recovered[0][2])), key=lambda n: abs(n - took))
        assert abs(said - took) <= 15, f"LOG-36: it says {said} s, its first failure was {took:.0f} s before: {recovered[0][2]}"
        assert until(lambda: watched.seen[-1][0] not in (first, second), 10) and watched.torn == []
        seen_tokens = [text for text, _ in watched.seen]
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
    # SEC-86: no token's value in the diagnostics, debug included.
    leaked = [t for t in seen_tokens if t.strip() and t.strip() in daemon.said()]
    assert not leaked, "SEC-86: a token's value in the credentials service's diagnostics"
    # Nothing of the refreshes on the run's terminal, which the agent's shares (TOK-17); the line the
    # run showed when it first minted names where they are logged.
    refreshes = [m for _, level, m in (STAMPED.match(line).groups() for line in daemon.said().splitlines() if STAMPED.match(line))
                 if level in ("WARNING", "DEBUG") or "github-token" in m]
    assert not [m for m in refreshes if m in out + err], f"TOK-17: refreshes on the run's terminal:\n{out}{err}"
    assert "could not refresh" not in out + err and "refresh log" not in out + err
    assert JOURNAL in out, f"TOK-17: the run's start names no `{JOURNAL}`:\n{out}"
