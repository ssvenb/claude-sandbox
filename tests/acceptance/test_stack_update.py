"""The update from the version before, as a user makes it: `git pull`, `sudo ./migrate-to-stack.py --user NAME`, `sudo ./install-host.sh --user NAME`, `./install.sh`, on a host of the test's own (stack_host.py) that has that version installed, its own code and installers from this repository's history, with sessions that run (REQUIREMENTS.md › Installation and running › The migration script:
MIG-02, MIG-03, MIG-08 to MIG-11, MIG-13 to MIG-15; › The sandbox service: SBX-49; › Web UI: WEB-37; › Storage: STO-12). Those sessions run on the real sandbox service of that version; what is asked of it in which order: test_migration.py.

Each update is one test on a host of its own, which says all that is wrong with it at once. What the script does alone is in migrating.py, and this file goes with it (MIG-16)."""
import base64
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.migrating import ORCHESTRATOR, SANDBOX_UNIT, SCRIPT, STAYS, UNITS, WEB, at_home, differ, differs, in_volume, installed, left, migrate, plant, snapshot
from acceptance.stack_host import BEFORE, NAME, STATE, answering
from acceptance.stack_runs import PROJECT, Runs, lay_out, names
from acceptance.stack_stub import EVERY, OF_DRIVERS


@pytest.fixture
def host():
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    try:
        yield h
    finally:
        h.close()


def refused(done) -> bool:
    return done.status == 1 and f"/{SCRIPT} --user {NAME}" in done.said


@pytest.mark.parametrize("answers", [True, False], ids=["its sandbox service answering", "its sandbox service stopped"])
def test_MIG_02_MIG_03_MIG_14_SBX_49_STO_12_the_three_commands_move_it_and_its_sessions_can_be_resumed(host, answers):
    """MIG-02, MIG-03, MIG-08 to MIG-10, MIG-13 to MIG-15, SBX-49, STO-12, WEB-37: a chat and a terminal session of the version before run. install-host.sh and ./install.sh are refused, naming the script, and the sessions run on. The script ends them and says so: how many, and what is lost, first (where the sandbox service of before is stopped: that it cannot tell), then each by its id, project and title; the
    `on_exit` hook of each run has run once, no process, container, unit or credential of before is left. Then install-host.sh and ./install.sh go on, with exit status 0: the seven services, the user's executor and the sweep run in the stack (STK-30), the orchestrator driver's unit runs again, and of the units that the script removed none is registered anew but a driver's; both sessions are listed as ended, not lost, with their conversations (MIG-11), and each is resumed; what else the home held is in the stack's volume as it was. The script run once more, with those
    running, changes nothing, says so and ends with status 0."""
    installed(host, lay_out=lambda: lay_out(host), update=False)
    runs = Runs(host)
    sessions = [runs.start().up(), runs.start(ui="terminal").up()]
    before = {s.run: host.docker("inspect", "--format", "{{.Id}}", s.agent).strip() for s in sessions}
    titles = {s.id: s.get()["title"] for s in sessions}
    assert all(host.until(lambda: printed(s), 60) for s in sessions), f"the check itself: {[s.said()[-800:] for s in sessions]}"  # noqa: B023
    plant(host)
    home = at_home(host)
    host.updated()
    lay_out(host)
    if not answers:
        host.sh(f"systemctl --user stop {SANDBOX_UNIT}", user=NAME)

    for command, done in (("MIG-02: install-host.sh", host.install_host()), ("MIG-03: ./install.sh", host.install())):
        assert refused(done), f"{command} is not refused with the script's command: exit status {done.status}:\n{done.said[-2000:]}"
    assert all(host.there(cid) for cid in before.values()), "MIG-02, MIG-03: a refused installer ended a session"

    done, wrong = migrate(host), []

    def hold(good, what: str) -> None:
        if not good:
            wrong.append(what)
    assert done.status == 0, f"MIG-15: the script ended with status {done.status}:\n{done.said[-3000:]}"
    lines = done.said.splitlines()
    lost = [i for i, line in enumerate(lines) if "/workspace" in line]
    hold(len(lost) == 1 and "lost" in lines[lost[0]] and (re.search(r"\b2\b", lines[lost[0]]) if answers else re.search(r"\b(cannot|can't|not)\b.*\b(tell|say|know|told|known)\b", lines[lost[0]])), f"MIG-08: what it said of the sessions that end: {[lines[i] for i in lost]}")
    for s in sessions:
        named = [i for i, line in enumerate(lines) if s.id in line and PROJECT in line and (titles[s.id] or "") in line]
        hold(not answers or lost and named and min(named) > lost[0], f"MIG-15: the session {s.id} of {PROJECT}, {titles[s.id]!r}, is not named after that:\n{done.said[-2000:]}")
        hold(not answers or s.left() == 1, f"MIG-09: the on_exit hook of {s.run} ran {s.left()} times")
    hold(not differs(home, in_volume(host)), f"MIG-11: of what the home held these are not in the volume as they were: {differs(home, in_volume(host))[:8]}")
    hold(not left(host), f"MIG-10, MIG-13: there is still {left(host)}")
    # A holder hangs up its process and gives it 75 s: with its service gone nobody but itself ends it.
    host.until(lambda: not processes(host), 120, 1)
    hold(not processes(host), f"MIG-10: of the runs of before there run still: {processes(host)}")
    credentials = host.sh(f"find {STATE}/credentials/runs -mindepth 2 -path '*credentials/*' -type f ! -name run.json 2>/dev/null; true").split()
    credentials = [path for path in credentials if path not in STAYS]  # what plant() put there is no run's
    hold(not answers or not credentials, f"MIG-09, SEC-91: credentials of a run that was ended in order are there still: {credentials}")
    assert not wrong, "\n\n".join(wrong)

    for command, done in (("MIG-02: install-host.sh", host.install_host()), ("MIG-03: ./install.sh", host.install())):
        assert done.status == 0, f"{command} after the migration: exit status {done.status}:\n{done.said[-3000:]}"
    assert set(host.ids()) == set(EVERY) - set(OF_DRIVERS["web"]), f"STK-01, STK-30: in the stack there run {sorted(host.ids())}"
    answering(host, 120)
    unit = host.sh(f"systemctl --user is-active {ORCHESTRATOR}; true", user=NAME).strip()
    assert unit == "active", f"MIG-13: after ./install.sh the orchestrator driver's unit is {unit}: what the script leaves of it stands in install.sh's way"
    units = {name.removesuffix(".d") for name in host.sh(f"find {UNITS} -name 'claude-sandbox-*' -printf '%f\\n'", user=NAME).split()}
    assert units <= {ORCHESTRATOR, WEB}, f"STK-30, JOB-03, SVC-63: ./install.sh registered {sorted(units - {ORCHESTRATOR, WEB})}"
    listed = host.until(lambda: (now := runs.sessions()) and all(now.get(s.id, {}).get("exit") is not None for s in sessions) and now, 120, 1) or runs.sessions()
    for s in sessions:
        summary = listed.get(s.id)
        assert summary is not None, f"STO-12: the session {s.id} is not listed any more: {listed}"
        assert summary["exit"] is not None and summary["lost"] is False, f"SBX-49, WEB-37: the session {s.id} is {summary}"
        assert printed(s), f"MIG-11, STO-12: the conversation of {s.id} is gone: {s.said()[-800:]}"
    for s, ui in zip(sessions, ("chat", "terminal")):
        again = runs.start(s.run, resume=True, ui=ui).up()
        assert {again.own, again.executor, again.agent} <= set(names(host)), f"SBX-32: {names(host)}"

    was = snapshot(host)
    done = migrate(host)
    assert done.status == 0 and re.search(r"\bnothing\b", done.said, re.I), f"MIG-14: on what it had been run for: exit status {done.status}:\n{done.said[-1500:]}"
    assert not differ(was, snapshot(host)), f"MIG-14: run again with the stack up it changed {differ(was, snapshot(host))}"
    runs.end()


def printed(s) -> bool:
    """Whether the session's conversation has what the run's agent printed (stack_runs.RECIPE); a terminal's is kept as its bytes."""
    said = s.said()
    return any("the agent runs" in text for text in (said, *(base64.b64decode(part).decode(errors="replace") for part in re.findall(r'"([A-Za-z0-9+/]{40,}={0,2})"', said) if len(part) % 4 == 0)))


def processes(host) -> list[str]:
    """The processes of a run of the version before, which ran on the host itself, in no container (whose command lines may be alike)."""
    return json.loads(host.sh(f"python3 -I - {shlex.quote(OF_A_RUN)}", input=PROCESSES))


OF_A_RUN = r"holder\.py|driver/host/(__main__|run_job)\.py|views\.py job stage"
PROCESSES = """import json, os, re, sys
found = []
for pid in filter(str.isdigit, os.listdir("/proc")):
    try:
        line = open(f"/proc/{pid}/cmdline").read().replace("\\0", " ")
        group = open(f"/proc/{pid}/cgroup").read().strip()
    except OSError:
        continue
    if re.search(sys.argv[1], line) and "/user.slice/" in group:
        found.append(line[:200] + " in " + group[-80:])
print(json.dumps(found))
"""
