"""Acceptance tests of `run.sh --log <id>` (REQUIREMENTS.md: INST-163, INST-112; the sandbox service's SBX-60), for step 6.3 of stage 6, through run.sh itself, from a script and in a terminal, over a session daemon and a stand-in docker of the test's own: into whose logs of the run's containers the test writes. The lines of each container
follow one that has its name. What the sandbox service keeps: src/services/sandbox/tests/acceptance/test_session_logs.py."""
import json
import time

import pytest

DETACH = b"\x10\x11"  # Ctrl-P Ctrl-Q


def containers(cli, sid: str) -> dict:
    """{name: id} of the run's own containers."""
    return {c["Name"].lstrip("/"): c["Id"] for c in json.loads((cli.docker.dir / "containers.json").read_text()) if sid in c["Name"]}


def prints(cli, sid: str) -> dict:
    """Each of the run's own containers has printed a word of its own: {name: that word}."""
    its = containers(cli, sid)
    assert {f"claude-sandbox-run-{sid}", f"claude-sandbox-executor-{sid}"} <= set(its), f"the check itself: {its}"
    for name, cid in its.items():
        with (cli.docker.dir / f"log-{cid}").open("a") as log:
            log.write(f"a word of {name}'s\n")
    return {name: f"a word of {name}'s" for name in its}


def held(cli, detached=True) -> tuple[str, object]:
    """A run up in a terminal, which was detached: its session's id."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    if detached:
        t.type(DETACH)
        assert t.ended() == 0
    return cli.listed()[0][0], t


def right(shown: str, words: dict) -> None:
    """INST-163: each container's log under a line that names it."""
    lines, under = shown.replace("\r\n", "\n").splitlines(), None
    found = {}
    for line in lines:
        if (named := next((name for name in words if name in line and words[name] not in line), None)):
            under = named
        found.update({name: under for name, word in words.items() if word in line})
    assert found == {name: name for name in words}, f"INST-163: under which container's line each log stands: {found}\n{shown[-1500:]}"


@pytest.mark.parametrize("by", ["the session's id", "its run's id"])
def test_INST_163_a_running_sessions_log_is_printed_from_a_script_each_container_under_its_name(cli, by):
    """INST-163: exit status 0, and the session runs on, nobody attached to it."""
    sid, _ = held(cli)
    words = prints(cli, sid)
    done = cli.script("--log", sid if by == "the session's id" else "0a1b2c")
    assert done.returncode == 0, f"INST-163: exit status {done.returncode}: {done.stderr}"
    right(done.stdout, words)
    assert cli.held.get(sid)["exit"] is None and cli.starts() == 1


def test_INST_163_in_a_terminal_it_is_printed_too(cli):
    """INST-163 ("with or without a terminal"): printed, and run.sh ends by itself with status 0."""
    sid, _ = held(cli)
    words = prints(cli, sid)
    t = cli.terminal("--log", "0a1b2c")
    assert t.ended() == 0, t.shown
    right(t.shown, words)


def test_INST_163_SBX_60_an_ended_sessions_log_is_there_until_the_session_is_deleted(cli):
    """INST-163, SBX-60: the agent has ended and the run's containers are gone: the log is printed as before; after `--stop`, which deletes the session, there is none (INST-112)."""
    sid, _ = held(cli)
    words = prints(cli, sid)
    cli.held.stop(sid)
    end = time.monotonic() + 60
    while (cli.held.get(sid)["exit"] is None or containers(cli, sid)) and time.monotonic() < end:
        time.sleep(0.1)
    assert not containers(cli, sid), "the check itself: the run's containers are there still"
    done = cli.script("--log", sid)
    assert done.returncode == 0, done.stderr
    right(done.stdout, words)
    assert cli.script("--stop", sid).returncode == 0
    assert cli.script("--log", sid).returncode == 1


def test_INST_163_INST_112_an_id_of_no_session_is_refused_with_status_1(cli):
    """INST-163 ("it shall stop as INST-112 says"): an error message that names it, as `--stop` gives; nothing on standard output."""
    done = cli.script("--log", "abcdef")
    assert done.returncode == 1 and "abcdef" in done.stderr and not done.stdout, f"INST-163: exit status {done.returncode}: {done.stdout}{done.stderr}"
    assert "no session" in done.stderr.lower() or done.stderr.replace("--log", "--stop") == cli.script("--stop", "abcdef").stderr, f"INST-163: another message than INST-112's: {done.stderr}"
