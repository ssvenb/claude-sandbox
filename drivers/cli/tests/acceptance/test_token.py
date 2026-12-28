"""run.sh's token (SECURITY.md: SEC-125; REQUIREMENTS.md › Installation and running: INST-162), with a stand-in for the Docker broker that gives it (acceptance/token_broker.py) and the sandbox's services as they are: each of run.sh's commands asks for it, goes by it alone, shows it nowhere, and stops where it gets none.
With the real broker, a real Docker, and what run.sh connects to and opens: tests/real/acceptance/stack/test_stack_run_sh.py."""
import contextlib
import re
import subprocess
from pathlib import Path

import pytest

from acceptance.services import STATE, driver_token, write_tokens

ASKS = {"v": 1, "op": "stack.token", "args": {}}
COMMANDS = {"--list": ["--list"], "--stop": ["--stop", "0a1b2c"], "--sweep-runs": ["--sweep-runs"], "--chat": ["--run-id", "0a1b2c", "--chat"]}
OF_BEFORE = "driver.token"  # where it lay in the home until step 5.11


@contextlib.contextmanager
def nothing_in_the_home(cli):
    """The driver's token file is gone from HOME, as on every installation of now, while the services, which were started with a key there, answer."""
    file = cli.home / STATE / OF_BEFORE
    file.unlink()
    try:
        yield file
    finally:
        write_tokens(cli.home)  # by which the fixtures tidy up


def test_SEC_125_run_sh_has_its_token_of_the_broker_and_asks_for_it_each_time(cli, token_broker):
    """SEC-125: no token lies in the home: `run.sh --list` is answered by the sandbox service; run twice, it asks the broker each time, for `stack.token` and nothing else; and it writes none into the home."""
    with nothing_in_the_home(cli) as file:
        for n in (1, 2):
            done = cli.script("--list")
            assert done.returncode == 0, f"SEC-125: exit status {done.returncode}: {done.stderr}"
            assert token_broker.asked == [ASKS] * n, f"SEC-125: after {n} runs the broker was asked {token_broker.asked}"
        assert not file.exists(), "SEC-125: run.sh keeps the token in the home"


def test_SEC_125_a_run_in_a_terminal_and_one_attached_to_it_go_by_the_brokers_token(cli, token_broker):
    """SEC-125, INST-01, INST-04: a run started in a terminal, and attached to from a second one, each by the token it asked for; the environment and the command line of neither process, nor of one it started, has it, nor does what they show."""
    digits = driver_token(cli.home).rpartition(".")[2]
    with nothing_in_the_home(cli):
        first = cli.terminal("--run-id", "0a1b2c")
        first.until("agent up")
        first.type(b"before\n")
        first.until("you said: before")
        second = cli.terminal("--attach", "0a1b2c")
        second.until("you said: before")  # what it showed, shown again: attached
        second.type(b"hello\n")
        second.until("you said: hello")
    assert [asked == ASKS for asked in token_broker.asked] == [True, True], f"SEC-125: {token_broker.asked}"
    seen = [f"/proc/{pid}/{file}" for t in (first, second) for pid in tree(t.proc.pid) for file in ("environ", "cmdline") if digits in Path(f"/proc/{pid}/{file}").read_text(errors="replace")]
    assert not seen and digits not in first.shown + second.shown, f"SEC-125: the token is in {seen or 'what run.sh shows'}"


def tree(pid: int) -> list[int]:
    """The process and those below it."""
    found = [pid]
    for task in Path(f"/proc/{pid}/task").glob("*/children"):
        for child in task.read_text().split():
            found += tree(int(child))
    return found


@pytest.mark.parametrize("command", COMMANDS)
def test_SEC_125_a_token_that_lies_in_the_home_is_nobodys(cli, token_broker, command):
    """SEC-125, INST-162: the broker refuses, and the driver's token lies in the home as an earlier version left it, a good one: run.sh does not go by it: exit status 1, an error message that names ./install.sh, no session, and nothing of the token shown."""
    assert (cli.home / STATE / OF_BEFORE).is_file(), "the check itself: there is no token in the home"
    token_broker.says = {"error": "refused: not for you", "refused": True}
    stopped(cli, command)
    assert token_broker.asked, "SEC-125: the broker was not asked"


@pytest.mark.parametrize("how", ["no socket", "a socket nobody answers at", "it hangs up", "it fails", "an empty answer"])
def test_SEC_125_without_a_token_run_sh_stops_naming_install_sh(cli, token_broker, how):
    """SEC-125: the broker's socket is not there, nobody listens at it, or the broker hangs up, fails or answers no token: exit status 1, and an error message that names ./install.sh, no trace of Python's."""
    env = {}
    if how == "no socket":
        env = {"CLAUDE_SANDBOX_STACK": str(token_broker.folder / "none.sock")}
    elif how == "a socket nobody answers at":
        token_broker.deaf()
    else:
        token_broker.says = {"it hangs up": None, "it fails": {"error": "docker did not answer"}, "an empty answer": {"result": None}}[how]
    with nothing_in_the_home(cli):
        stopped(cli, "--list", **env)


def stopped(cli, command: str, **env) -> None:
    try:
        done = cli.script(*COMMANDS[command], **env)
    except subprocess.TimeoutExpired as e:
        raise AssertionError(f"SEC-125: run.sh goes on without the broker's token: {e.stdout}") from None
    assert done.returncode == 1, f"SEC-125: exit status {done.returncode}: {done.stdout}{done.stderr}"
    assert re.search(r"^❌ run\.sh: .*\./install\.sh", done.stderr, re.M) and "Traceback" not in done.stderr, f"SEC-125: {done.stderr}"
    assert driver_token(cli.home).rpartition(".")[2] not in done.stdout + done.stderr, "SEC-125: the token is shown"
    sessions = [p.name for p in (cli.home / STATE / "sessions").iterdir() if re.fullmatch("[0-9a-f]{8}", p.name)]
    assert not sessions and cli.starts() == 0, f"SEC-125: a session was started: {sessions}"

