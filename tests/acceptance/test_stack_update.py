"""The update to step 2 of part 4.3b2 of stage 4, as a user makes it: `git pull`, `sudo ./install-host.sh --user NAME`, `./install.sh`, on a host of the test's own (stack_host.py) that has an earlier version installed, that version's own code and installers from this
repository's history, with sessions that run (REQUIREMENTS.md › install-host.sh: INST-155; › The services' containers: STK-12, STK-19, STK-20; › The sandbox service: SBX-49; › Web UI: WEB-37; › Storage: STO-12; ARCHITECTURE.md › The update to part 4.3b2).

From each version the update may come from (stack_host.EARLIER): the first step of the part, whose sandbox service is a user unit that speaks version 2 of the wire; and the default branch's of before stage 4, whose services listen on unix sockets and speak version 1, and whose sessions hang on the Docker
broker: they end as install-host.sh restarts it, which it warns of (INST-155). And from the first with its sandbox service not answering, where the new service alone ends the sessions (SBX-49).

Each update is one test on a host of its own, which says all that is wrong with it at once. In which order it is done, and what when a session does not end: test_migration.py.

What moves an installation over is migrating.py's to say, and no other file depends on this one: the user has decided that a script of its own is to do it, whose requirements are being written."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.installers import EXECUTOR_UNIT, SWEEP_UNITS
from acceptance.migrating import moved_over_there
from acceptance.stack_host import EARLIER, HOME, NAME, STATE, answering
from acceptance.stack_runs import PROJECT, Runs, lay_out, names
from acceptance.stack_stub import EVERY, IN_THE_STACK

FIRST_STEP, DEFAULT = EARLIER
SANDBOX_UNIT = "claude-sandbox-sandbox.service"
UPDATES = {"from the first step": (FIRST_STEP, True), "from the default branch": (DEFAULT, True), "from the first step, its sandbox service not answering": (FIRST_STEP, False)}


@pytest.fixture
def host(request):
    stack_host.needed()
    h = stack_host.Host(of=EARLIER[UPDATES[request.param][0]])
    try:
        yield h
    finally:
        h.close()


@pytest.mark.parametrize("host, answers, hang_on_the_broker", [(name, answers, version == DEFAULT) for name, (version, answers) in UPDATES.items()], ids=list(UPDATES), indirect=["host"])
def test_STK_12_STK_19_STK_20_SBX_49_INST_155_the_update_ends_the_sessions_of_before_which_can_be_resumed(host, answers, hang_on_the_broker):
    """INST-155, STK-19, STK-20, STK-12, SBX-49, STO-12, SVC-01: a chat and a terminal session of the earlier version run. install-host.sh leaves them running and warns of nothing; but those of the default branch's version end then, by themselves, and it warned of it, naming each run: of these install.sh has nothing to say. Then install.sh, asked nothing and answering nothing, ends with status 0. It said, before it ended them, how many sessions end and that what is not pushed from /workspace
    is lost, and then named each, by its id, project and title, as one to resume. Both are over, listed, not lost; the `on_exit` hook of each run ran once, unless the old service did not answer: then none did; no process, unit, agent's container, credential or plan of before is left; the seven services, the user's executor and the sweep run in the
    stack; and each run is resumed with its conversation."""
    prepared = host.install_host()
    assert prepared.status == 0, f"the check itself: the earlier version's install-host.sh: {prepared.said[-2500:]}"
    lay_out(host)
    installed = host.install()
    assert installed.status == 0, f"the check itself: the earlier version's install.sh: {installed.said[-2500:]}"
    runs = Runs(host)
    sessions = [runs.start().up(), runs.start(ui="terminal").up()]
    of_before = {s.run: host.docker("inspect", "--format", "{{.Id}}", s.agent).strip() for s in sessions}

    host.updated()
    lay_out(host)
    prepared = host.install_host()
    assert prepared.status == 0, f"install-host.sh: {prepared.said[-2500:]}"
    warned = [line for line in prepared.said.splitlines() if "⚠️" in line and "sessions" in line and "/workspace" in line]
    if hang_on_the_broker:
        assert len(warned) == 1 and all(s.run in warned[0] for s in sessions), f"INST-155: not warned that the sessions of {[s.run for s in sessions]} end: {prepared.said[-2500:]}"
        # Each run's record goes last, once its exit hooks have run (ARCHITECTURE.md, From which version).
        assert host.until(lambda: not host.sh(f"find {STATE}/sessions/runs -name run.json"), 120, 1), "the check itself: the sessions go on without the broker they hang on"
    else:
        assert not warned, f"INST-155: warned of sessions that go on: {warned}"
        assert all(host.there(cid) for cid in of_before.values()), "ARCHITECTURE.md: between install-host.sh and ./install.sh the sessions of an installation of step 1 go on"
    if not answers:
        host.sh(f"systemctl --user stop {SANDBOX_UNIT}", user=NAME)
    done = moved_over_there(host)

    wrong = []

    def hold(good, what: str) -> None:
        if not good:
            wrong.append(what)
    hold(done.status == 0, f"STK-19: install.sh ended with status {done.status}:\n{done.said[-2500:]}")
    lines = done.said.splitlines()
    before = [i for i, line in enumerate(lines) if "/workspace" in line and re.search(r"\b2\b", line)]
    announced = answers and not hang_on_the_broker
    hold(len(before) == 1 or not announced, f"STK-20: not one line that says that 2 sessions end and that what is not pushed from /workspace is lost: {[lines[i] for i in before]}")
    for s in sessions:
        after = [i for i, line in enumerate(lines) if s.id in line and PROJECT in line]
        hold(not announced or after and before and min(after) > before[0], f"STK-20: the session {s.id} of {PROJECT} is not named after that")
    hold(not announced or "resume" in done.said, "STK-20: it is not said that the sessions can be resumed")
    hold(not hang_on_the_broker or not [line for line in lines if "/workspace" in line], "STK-19, STK-20: it speaks of sessions that it ends, and none ran any more")
    hold(set(host.ids()) == set(EVERY), f"STK-01, SVC-01: in the stack there run {sorted(host.ids())}")
    units = host.run(f"systemctl --user list-units --all --no-legend --plain 'claude-sandbox-*'; systemctl --user list-unit-files --no-legend 'claude-sandbox-*'; find {HOME}/.config/systemd/user", user=NAME).said
    old_units = [*(f"claude-sandbox-{n}.service" for n in IN_THE_STACK), EXECUTOR_UNIT, *SWEEP_UNITS]
    hold(not [u for u in old_units if u in units], f"STK-12: a user unit of a service's, the user's executor's or the sweep's is there still:\n{units}")
    updated = set(host.ids()) == set(EVERY)
    if updated:
        answering(host, 120)

    def once(test, within: float):
        """`test()` as soon as it holds; waited for only where there is a new sandbox service that could bring it about."""
        return host.until(test, within if updated else 5, 1)

    def listed() -> dict:
        try:
            return runs.sessions()
        except AssertionError as e:
            return {"": str(e)}
    kept = once(lambda: (now := listed()) and all(now.get(s.id, {}).get("exit") is not None for s in sessions) and now, 120) or listed()
    for s in sessions:
        summary = kept.get(s.id)
        hold(summary is not None, f"STK-12, STO-12: the session {s.id} is not listed any more: {kept}")
        hold(summary and summary["exit"] is not None and summary["lost"] is False, f"STK-19, SBX-49, WEB-37: the session {s.id} is {summary}")
        hold(s.left() == (1 if answers else 0), f"STK-19: the on_exit hook of {s.run} ran {s.left()} times")
    of_a_run = "holder\\.py|driver/host/(__main__|executor|run_job)\\.py|views\\.py job stage"
    # A holder hangs up its process and gives it 75 s (SBX-29).
    once(lambda: not processes(host, of_a_run), 120)
    hold(not processes(host, of_a_run), f"SBX-49, STK-19: of before there run still: {processes(host, of_a_run)}")
    once(lambda: not [cid for cid in of_before.values() if host.there(cid)], 60)
    hold(not [cid for cid in of_before.values() if host.there(cid)], f"SBX-49: an agent's container of before is there still: {names(host)}")
    left = host.sh(f"find {STATE}/sessions/runs {STATE}/credentials/runs -mindepth 1 -maxdepth 2 \\( -name plan -o -path '*credentials/runs/*' \\) 2>/dev/null; true").split()
    hold(not left, f"SBX-49, SEC-91: a plan or credentials of a run of before are there still: {left}")
    assert not wrong, "\n\n".join(wrong)

    for s, ui in zip(sessions, ("chat", "terminal")):
        again = runs.start(s.run, resume=True, ui=ui).up()
        assert {again.own, again.executor, again.agent} <= set(names(host)), f"SBX-32: {names(host)}"
    runs.end()


def test_STK_12_the_user_units_of_before_go_and_what_they_ran_ends():
    """STK-12, STK-01, STK-30: the user unit of an earlier version of each of the seven services and of the user's executor, each running, and the sweep's timer with its service, planted on a fresh host: moved over, all are stopped, disabled and removed, nothing of them left; and what a service had kept is there."""
    stack_host.needed()
    host = stack_host.Host()
    try:
        units, folder = [*(f"claude-sandbox-{n}.service" for n in IN_THE_STACK), EXECUTOR_UNIT, *sorted(SWEEP_UNITS)], f"{HOME}/.config/systemd/user"
        host.sh(f"mkdir -p {folder} {STATE}/credentials && chmod 700 {STATE} {STATE}/credentials && echo of-before >{STATE}/credentials/kept", user=NAME)
        for unit in units:
            does = "[Timer]\nOnCalendar=hourly\n[Install]\nWantedBy=timers.target\n" if unit.endswith(".timer") else "[Service]\nExecStart=/bin/sleep infinity\n[Install]\nWantedBy=default.target\n"
            host.sh(f"cat >{folder}/{unit}", user=NAME, input=f"[Unit]\nDescription=of an earlier version\n{does}")
        host.sh(f"systemctl --user daemon-reload && systemctl --user enable --now {' '.join(units)} 2>&1", user=NAME)
        prepared = host.install_host()
        assert prepared.status == 0, prepared.said[-2500:]
        done = moved_over_there(host)
        assert done.status == 0, done.said[-2500:]
        left = host.sh(f"systemctl --user list-units --all --no-legend --plain 'claude-sandbox-*'; systemctl --user list-unit-files --no-legend 'claude-sandbox-*'; find {folder}", user=NAME)
        assert not [unit for unit in units if unit in left], f"STK-12: there still:\n{left}"
        assert not host.run(f"pgrep -u {NAME} -x sleep").said.strip(), "STK-12: what a unit of before ran runs on"
        assert host.sh(f"cat {STATE}/credentials/kept", user=NAME) == "of-before\n", "STK-12: what the service had kept is gone"
    finally:
        host.close()


def processes(host, pattern: str) -> list[str]:
    """The processes of the host's own, in no container, whose command line fits: a run's of the version before, or its user's executor's unit's."""
    return json.loads(host.sh(f"python3 -I - {shlex.quote(pattern)}", input=PROCESSES))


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
