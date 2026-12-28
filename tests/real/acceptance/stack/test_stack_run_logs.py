"""The logs of a run's own containers on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd), for step 6.3 of stage 6 (REQUIREMENTS.md › The services' containers: STK-11; the sandbox service's: SBX-60, SBX-33, SBX-38; run.sh's: INST-163): what the run's container, its executor's and a plugin's
process's print is in Docker's own log of them while they are there, and the end of it with the session once they are gone, whatever was started anew meanwhile; `run.sh --log <id>` prints it. The one run of the file has a plugin whose process prints 2 MiB and a last word; the tests go in the file's order, from the run that is up to the session
that was deleted."""
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import NAME, Up, answering
from real.acceptance.stack.stack_runs import PROBE, Runs, container, ended, lay_out

MIB = 1 << 20
TALKS = '''#!/usr/bin/env python3
import signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
for n in range(2 * 8192):
    print(f"talks {n:07d} " + "x" * 114)
print("the talker's last word", flush=True)
while True:
    time.sleep(3600)
'''


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        place = f"{shlex.quote(h.checkout)}/plugins/probe"
        h.sh(f"cat >{place}/talks.py && chmod +x {place}/talks.py", user=NAME, input=TALKS)
        h.sh(f"cat >{place}/plugin.py", user=NAME, input=PROBE.replace("def start(run):\n", 'def start(run):\n    run.start_process("talker", ["./talks.py"])\n'))
        h.committed("a plugin whose process talks")
        h.installed = h.install()
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()


@pytest.fixture
def one(host):
    """`one()`: the session of the file; its first use starts it."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.one = host.runs.start()
            host.one.up()
        return host.one
    return go


def printed(host, name: str) -> stack_host.Done:
    return host.run(f"cd / && {shlex.quote(host.checkout)}/run.sh --log {name}", user=NAME)


def talker(s) -> str:
    return f"claude-sandbox-plugin-{s.id}-probe-talker"


def parts(said: str, s) -> dict:
    """{container: what is printed under the line that names it}."""
    found, under = {}, None
    for line in said.splitlines():
        if (name := next((n for n in (s.own, s.executor, talker(s)) if n in line and n not in found), None)):
            under, found[name] = name, []
        elif under:
            found[under].append(line)
    return {name: "\n".join(lines) for name, lines in found.items()}


def whole(host, s) -> None:
    """SBX-60: of the talker's 2 MiB the last 1 MiB is there, up to its last word, without a gap."""
    done = printed(host, s.id)
    assert done.status == 0, f"INST-163: exit status {done.status}: {done.said[-800:]}"
    its = parts(done.said, s)
    assert set(its) == {s.own, s.executor, talker(s)}, f"INST-163: the containers that are named: {sorted(its)}"
    said = its[talker(s)]
    numbers = [int(line.split()[1]) for line in said.splitlines() if line.startswith("talks ") and line.split()[1].isdigit()]
    assert "the talker's last word" in said and numbers and numbers == list(range(numbers[0], 2 * 8192)), f"SBX-60: of the talker's log there is {len(said)} characters: {said[-300:]!r}"
    assert len(said) >= MIB - 4096, f"SBX-60: {len(said)} characters of it"


def test_STK_11_each_of_a_runs_containers_logs_with_docker_and_nothing_of_it_is_in_the_journal(host, one):
    """STK-11, SBX-38: the run's container, its executor's and the plugin's process's have Docker's own log; the talker's lines are in it, and in the journal under no identifier."""
    s = one()
    for name in (s.own, s.executor, talker(s)):
        assert container(host, name)["HostConfig"]["LogConfig"]["Type"] in ("local", "json-file"), f"STK-11: {name}: {container(host, name)['HostConfig']['LogConfig']}"
    assert host.until(lambda: "the talker's last word" in host.docker("logs", "--tail", "1", talker(s)), 60), "the check itself: the talker does not come to its end"
    assert host.sh("journalctl --no-pager -o cat | grep -c 'talks 0000' ; true").strip() == "0", "STK-11: its lines are in the journal"


def test_INST_163_SBX_60_run_sh_prints_the_logs_of_a_run_that_is_up(host, one):
    """INST-163, SBX-60: by the session's id and by its run's, without a terminal: each container's log as it is then, under a line that names it; the run goes on."""
    s = one()
    assert host.until(lambda: "the talker's last word" in host.docker("logs", "--tail", "1", talker(s)), 60)
    by_run = printed(host, s.run)
    assert by_run.status == 0 and "the talker's last word" in by_run.said, f"INST-163: by its run's id: {by_run.status}: {by_run.said[-500:]}"
    assert "the talker's last word" in parts(printed(host, s.id).said, s).get(talker(s), ""), "INST-163: under another container's line"
    assert s.get()["exit"] is None


@pytest.mark.parametrize("after", ["the containers were removed", "the sandbox service was made anew", "Docker was restarted", "the machine booted"])
def test_SBX_60_the_end_of_the_logs_is_kept_with_the_session(host, one, after):
    """SBX-60, SBX-33 ("whichever service or runtime was restarted meanwhile"): the session has ended and nothing of its containers is left: the last 1 MiB of each log is there, and after each of these."""
    s = one()
    if s.get()["exit"] is None:
        s.stop(), s.over()
    assert host.until(lambda: not ended(host, s) and talker(s) not in host.docker("ps", "--all", "--format", "{{.Names}}"), 90), f"SBX-33: {ended(host, s)}"
    if after == "the sandbox service was made anew":
        assert "result" in host.ask("stack.restart", container="sandbox")
    elif after == "Docker was restarted":
        host.sh("systemctl restart docker claude-sandbox-stack.service", timeout=300)
    elif after == "the machine booted":
        host.reboot()
    answering(host, 120)
    whole(host, s)


def test_SBX_60_INST_163_a_deleted_sessions_logs_are_gone(host, one):
    """SBX-60 ("until the session is deleted"), INST-163, INST-112: exit status 1, and none of it lies in the stack's volume."""
    s = one()
    if s.get()["exit"] is None:
        s.stop(), s.over()
    host.runs.ask("remove", args=[s.id])
    done = printed(host, s.id)
    assert done.status == 1 and s.id in done.said and "talks" not in done.said, f"INST-163: {done.status}: {done.said[-500:]}"
    assert host.run(f"grep -rqs 'the talker.s last word' {stack_host.KEPT}/state/sessions").status != 0, "SBX-60: it is kept beyond the session"
