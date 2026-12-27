"""The update from an earlier version, as a user makes it: `git pull`, `sudo ./install-host.sh --user NAME`, `./install.sh`, on a host of the test's own (stack_host.py) that has an earlier version installed, that version's own code and installers from this
repository's history, with sessions that run (REQUIREMENTS.md › install-host.sh: INST-155; › The services' containers: STK-12, STK-19, STK-20, STK-21, STK-23; › The sandbox service: SBX-49; › Web UI: WEB-37; › Storage: STO-12; ARCHITECTURE.md › The update to part 4.3b2, The update to stage 5). What the earlier version kept in the home is in the stack's volume after it.

**This file waits for its requirements**, as test_migration.py says: the command that moves the installation is `migrating.migrate` alone, and nothing else depends on this file.

From each version the update may come from (stack_host.EARLIER): the first step of the part, whose sandbox service is a user unit that speaks version 2 of the wire; and the default branch's of before stage 4, whose services listen on unix sockets and speak version 1, and whose sessions hang on the Docker
broker: they end as install-host.sh restarts it, which it warns of (INST-155). And from the first with its sandbox service not answering, where the new service alone ends the sessions (SBX-49).

Each update is one test on a host of its own, which says all that is wrong with it at once. What install.sh does in which order, and what it does when a session does not end: test_stack_install.py."""
import base64
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.migrating import differs, held, listing, migrate, plant
from acceptance.stack_host import EARLIER, HOME, KEPT, NAME, STATE, answering, kept
from acceptance.stack_runs import PROJECT, Runs, lay_out, names
from acceptance.stack_stub import IN_THE_STACK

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
    """INST-155, STK-19, STK-20, STK-12, SBX-49, STK-23, STK-21, STO-12, SVC-01: a chat and a terminal session of the earlier version run. install-host.sh leaves them running and warns of nothing; but those of the default branch's version end then, by themselves, and it warned of it, naming each run: of these install.sh has nothing to say. Then install.sh, asked nothing and answering nothing, ends with status 0. It said, before it ended them, how many sessions end and that what is not pushed from /workspace
    is lost, and then named each, by its id, project and title, as one to resume. Both are over, listed, not lost; the `on_exit` hook of each run ran once, unless the old service did not answer: then none did; no process, unit, agent's container, credential or plan of before is left; the seven services run in the
    stack; and each run is resumed with its conversation. What the earlier version kept in the home, files that a container wrote as root and as another uid and links that lead nowhere among it, is in the stack's volume as it was, copied while no container of the stack ran, those of the earlier version neither."""
    prepared = host.install_host()
    assert prepared.status == 0, f"the check itself: the earlier version's install-host.sh: {prepared.said[-2500:]}"
    lay_out(host)
    installed = host.install()
    assert installed.status == 0, f"the check itself: the earlier version's install.sh: {installed.said[-2500:]}"
    runs = Runs(host)
    sessions = [runs.start().up(), runs.start(ui="terminal").up()]
    assert all(host.until(lambda: printed(s), 60) for s in sessions), f"the check itself: {[s.said()[-800:] for s in sessions]}"  # noqa: B023
    plant(host)
    of_before_home = {path: its for path, its in listing(host, "home").items() if held(path)}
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
    ran_before = set(host.ids().values())  # an earlier version's services that are in the stack already
    host.sh("systemd-run --quiet --collect --unit cs-test-events sh -c \"docker events --filter type=container --filter event=start --filter event=die --format '{{json .}}' >/root/events\"")
    done = migrate(host)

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
    differ = differs(of_before_home, listing(host, "volume"))
    hold(not differ, f"STK-23: {len(differ)} of what the home held are not in the stack's volume as they were: {differ[:8]}")
    beside = while_it_copied(host, ran_before)
    hold(not beside, f"STK-23: while it was copied there ran of the stack: {beside}")
    hold({path: its for path, its in listing(host, "home").items() if held(path)} == of_before_home, "STK-24, STK-26: what the home held is another")
    hold(set(host.ids()) == set(IN_THE_STACK), f"STK-01, SVC-01: in the stack there run {sorted(host.ids())}")
    units = host.run(f"systemctl --user list-units --all --no-legend --plain 'claude-sandbox-*'; systemctl --user list-unit-files --no-legend 'claude-sandbox-*'; find {HOME}/.config/systemd/user", user=NAME).said
    hold(not [n for n in IN_THE_STACK if f"claude-sandbox-{n}.service" in units], f"STK-12: a service's user unit is there still:\n{units}")
    updated = set(host.ids()) == set(IN_THE_STACK)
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
    after = once(lambda: (now := listed()) and all(now.get(s.id, {}).get("exit") is not None for s in sessions) and now, 120) or listed()
    for s in sessions:
        summary = after.get(s.id)
        hold(summary is not None, f"STK-12, STO-12: the session {s.id} is not listed any more: {after}")
        hold(summary and summary["exit"] is not None and summary["lost"] is False, f"STK-19, SBX-49, WEB-37: the session {s.id} is {summary}")
        hold(s.left() == (1 if answers else 0), f"STK-19: the on_exit hook of {s.run} ran {s.left()} times")
        hold(summary and printed(s), f"STK-23, STO-12: the conversation of {s.id} is gone: {s.said()[-800:]}")
    of_a_run = "holder\\.py|driver/host/(__main__|executor|run_job)\\.py|views\\.py job stage"
    # A holder hangs up its process and gives it 75 s (SBX-29).
    once(lambda: not processes(host, of_a_run), 120)
    hold(not processes(host, of_a_run), f"SBX-49, STK-19: of before there run still: {processes(host, of_a_run)}")
    once(lambda: not [cid for cid in of_before.values() if host.there(cid)], 60)
    hold(not [cid for cid in of_before.values() if host.there(cid)], f"SBX-49: an agent's container of before is there still: {names(host)}")
    left = host.sh(f"find {kept(STATE)}/sessions/runs {kept(STATE)}/credentials/runs -mindepth 1 -maxdepth 2 \\( -name plan -o -path '*credentials/runs/*' \\) 2>/dev/null; true").split()
    hold(not left, f"SBX-49, SEC-91: a plan or credentials of a run of before are there still: {left}")
    assert not wrong, "\n\n".join(wrong)

    for s, ui in zip(sessions, ("chat", "terminal")):
        again = runs.start(s.run, resume=True, ui=ui).up()
        assert {again.own, again.executor, again.agent} <= set(names(host)), f"SBX-32: {names(host)}"
    runs.end()


def printed(s) -> bool:
    """Whether the session's conversation has what the run's agent printed (stack_runs.RECIPE); a terminal's is kept as its bytes."""
    said = s.said()
    return any("the agent runs" in text for text in (said, *(base64.b64decode(part).decode(errors="replace") for part in re.findall(r'"([A-Za-z0-9+/]{40,}={0,2})"', said) if len(part) % 4 == 0)))


def while_it_copied(host, before: set) -> list[str]:
    """STK-23: the stack's containers that ran at some moment at which something of HELD was written into the volume, by Docker's own events and the kernel's own time of each file (ctime, which no program sets); `before`: those that ran before the events were listened to."""
    host.sh("systemctl stop cs-test-events")
    ran = {cid: [0, float("inf"), "an earlier version's"] for cid in before}
    for e in map(json.loads, host.sh("cat /root/events").splitlines()):
        its = e["Actor"]["Attributes"]
        if its.get("com.docker.compose.project") == "claude-sandbox":
            its = ran.setdefault(e["Actor"]["ID"], [e["timeNano"], float("inf"), its["name"]])
            if e["Action"] == "die":
                its[1] = e["timeNano"]
    written = [int(t) for t in host.python(WRITTEN, KEPT, user="root").split()]
    return sorted({name for start, end, name in ran.values() if any(start < t < end for t in written)}) if written else ["nothing was copied"]


WRITTEN = """import os, sys
for top in ("state/agent/homes/claude/0a1b2c", "data/data/kept", "workspaces/the-users-own"):
    for at, _, files in os.walk(sys.argv[1] + "/" + top):
        print(*(os.lstat(os.path.join(at, f)).st_ctime_ns for f in files))
"""


def processes(host, pattern: str) -> list[str]:
    """The processes of the host's own, in no container, whose command line fits: a run's of the version before. The user's executor, a unit's, is none."""
    found = json.loads(host.sh(f"python3 -I - {shlex.quote(pattern)}", input=PROCESSES))
    return [p for p in found if "claude-sandbox-jobs.service" not in p]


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
