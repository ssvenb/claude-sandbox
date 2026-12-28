"""Acceptance tests of REQUIREMENTS.md › Installation and running › Sessions, through run.sh itself:
in a terminal (a pty of the test's own) or from a script, its output and its exit status, and what
`run.sh --list` says the session daemon holds."""
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from acceptance.checkout import BASE
from acceptance.entered import PROJECT, of_the_project
from acceptance.services import agents_creates, started_in, STATE, hand_docker, handed_to_docker, settings_of

DETACH = b"\x10\x11"  # Ctrl-P Ctrl-Q


def web_session(cli, run_id="0a1b2c", key=None):
    """A session as the web UI's server starts one: a chat, not a terminal."""
    return cli.held.start(argv=[sys.executable, "-c", "import time; time.sleep(60)"], **started_in(cli.home, cli.cwd), ui="chat",
                          run_id=run_id, key=key or f"{PROJECT}/{run_id}", meta={"project": PROJECT, "role": "coder"})["session"]


def test_INST_01_a_run_in_a_terminal_starts_a_new_session_with_the_terminal_attached(cli):
    """INST-01: a new session of the session daemon, this terminal attached to it."""
    t = cli.terminal("--run-id", "0a1b2c", "--task", "say hi")
    t.until("agent up")
    [row] = cli.listed()
    assert row[2] == "0a1b2c" and cli.held.get(row[0])["ui"] == "terminal"
    t.type(b"hello\n")
    t.until("you said: hello")  # typed here, read by the session's agent


TAKEN = "the container sandbox-0a1b2c runs already: it is another run's"  # INST-147's words


class First:
    """The run 0a1b2c up in a terminal, and what a refused run of the same id must leave as it is. The image it was built as is taken away, so that another
    run that got so far would build one."""

    def __init__(self, cli, sb):
        self.cli, self.terminal = cli, cli.terminal("--run-id", "0a1b2c")
        self.terminal.until("agent up")
        assert cli.hook in self.terminal.shown, f"no hook of the agent's said a word:\n{self.terminal.shown}"
        [self.session] = [row[0] for row in cli.listed()]
        self.record = sb.home / STATE / "runs/0a1b2c.json"
        (cli.docker.dir / "images.json").write_text("[]")
        projects = settings_of(sb) / "projects"
        (projects / "another.json").write_text((projects / f"{PROJECT}.json").read_text())
        cli.enter()
        self.before = self.kept()

    def kept(self) -> dict:
        """The run's record, what there was built or made of an agent's container, and the first session's containers. (The refused run is a session, with a container of its own, which is made and removed: SBX-32.)"""
        containers = json.loads((self.cli.docker.dir / "containers.json").read_text())
        calls = self.cli.docker.calls()
        return {"record": self.record.read_bytes(), "asked": [c[:2] for c in calls if c[0] == "build"] + [c[:2] for c in agents_creates(calls)],
                "containers": [(c["Id"], c["Name"], c["State"]["Running"]) for c in containers if c["Name"] == "/sandbox-0a1b2c" or self.session in c["Name"]]}

    def untouched(self, for_: float = 0) -> None:
        """INST-147: no image was built, no container asked for (whatever Docker would have said to it), none removed, and the record is as it was, now and
        for so many seconds: what the refused run's end leaves to be done may come after it."""
        end = time.monotonic() + for_
        while True:
            now = self.kept()
            for what, was in self.before.items():
                assert now[what] == was, f"INST-147: the refused run changed the first's {what}: {was} is now {now[what]}"
            if time.monotonic() >= end:
                return
            time.sleep(0.2)

    def goes_on(self) -> None:
        self.untouched(3)
        assert self.session in [row[0] for row in self.cli.listed()], "INST-147: the first run's session is gone"
        self.terminal.type(b"still there\n")
        self.terminal.until("you said: still there")


def refused(said: str, hook: str) -> None:
    assert TAKEN in said, f"INST-147: the refused run does not say so:\n{said}"
    assert "running already" not in said, f"INST-01: it was attached to the other run's session:\n{said}"
    assert hook not in said and "agent up" not in said, f"INST-147: a hook, or its container, of the refused run ran:\n{said}"


@pytest.mark.parametrize("how", ["--run-id", "--resume"])
def test_INST_01_INST_147_the_same_run_id_of_another_project_is_another_run_refused_while_the_first_runs(cli, sb, how):
    """INST-01, INST-147: a run is its run id and its project or project group: started, or resumed, of another project while the
    first runs, it is not attached to the first's session but refused, saying whose container runs, with status 1, before a hook of it ran, an image was built
    or the run's record changed; the first goes on. Once the first has ended, the other starts."""
    first = First(cli, sb)
    other = cli.terminal("--project", "another", how, "0a1b2c")
    other.until(TAKEN)
    status = other.ended()
    refused(other.shown, cli.hook)
    assert status == 1, f"INST-147: exit {status}:\n{other.shown}"
    first.goes_on()
    first.terminal.type(b"bye\n")
    assert first.terminal.ended() == 5
    again = cli.terminal("--project", "another", how, "0a1b2c")
    again.until("agent up")
    assert "running already" not in again.shown


def test_INST_147_a_refused_chat_is_a_session_of_its_own_whose_stop_leaves_the_first_run_running(cli, sb):
    """INST-147, INST-111: with --chat too: the refused run is a session of its own, ends with status 1 and says why; it is stopped, and removed: the first run's
    container runs on, and its session answers."""
    first = First(cli, sb)
    try:
        done = cli.script("--project", "another", "--run-id", "0a1b2c", "--chat", timeout=40)
    except subprocess.TimeoutExpired as e:
        raise AssertionError(f"INST-147: the second run goes on beside the first, and is not refused: {e.stdout}") from None
    refused(done.stdout + done.stderr, cli.hook)
    assert done.returncode == 1, f"INST-147: exit {done.returncode}:\n{done.stdout}\n{done.stderr}"
    [sid] = [s["id"] for s in cli.held.list() if s["id"] != first.session]
    assert sid in done.stdout.split() and cli.held.get(sid)["exit"] == 1, done.stdout
    cli.script("--stop", sid)  # ended already: whatever it says to that, the first is not its to stop
    first.untouched(2)
    with contextlib.suppress(cli.held.NotFound):
        cli.held.remove(sid)
    first.goes_on()


def test_INST_116_a_running_terminal_session_of_the_run_is_attached_to_saying_so_and_no_second_started(cli):
    """INST-116."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    again = cli.terminal("--resume", "0a1b2c")
    again.until("running already")  # it says so
    again.type(b"bye\n")
    # INST-44: each run.sh attached to it exits with the session's status, the first terminal's too.
    assert (again.ended(), t.ended()) == (5, 5), again.shown + t.shown
    assert cli.starts() == 1


def test_INST_02_closing_the_terminal_keeps_the_session_running(cli):
    """INST-02: the terminal closed."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.close()
    [row] = cli.listed()
    assert row[2] == "0a1b2c" and cli.held.get(row[0])["exit"] is None


def test_INST_02_INST_115_detaching_keeps_it_running_and_prints_how_to_attach_and_stop_with_status_0(cli):
    """INST-02, INST-115: Ctrl-P Ctrl-Q."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.type(DETACH)
    assert t.ended() == 0
    [row] = cli.listed()
    sid = row[0]
    assert cli.held.get(sid)["exit"] is None
    assert f"run.sh --attach {sid}" in t.shown and f"run.sh --stop {sid}" in t.shown


def test_INST_03_attach_by_session_id_or_run_id_from_another_terminal(cli):
    """INST-03."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.type(b"before\n")
    t.until("you said: before")
    t.close()
    sid = cli.listed()[0][0]
    for name in (sid, "0a1b2c"):
        back = cli.terminal("--attach", name)
        back.until("you said: before")  # what it showed, shown again: attached
        back.type(b"again\n")
        back.until("you said: again")
        back.type(DETACH)
        assert back.ended() == 0
    assert cli.starts() == 1


def test_INST_05_INST_44_INST_114_the_agent_ending_ends_the_session_run_sh_exits_with_its_status_and_removes_it(cli):
    """INST-05, INST-44, INST-114: attached when it ends."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.type(b"bye\n")
    assert t.ended() == 5
    assert cli.listed() == []


def test_INST_05_INST_44_INST_114_a_session_that_ended_meanwhile_is_attached_to_its_status_and_it_removed(cli, sb):
    """INST-05, INST-44, INST-114: ended already when --attach attaches to it."""
    sb.docker(on_start="echo agent up; sleep 2; exit 5")  # an agent that ends on its own
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.type(DETACH)
    assert t.ended() == 0
    sid = cli.listed()[0][0]
    for _ in range(100):
        if cli.held.get(sid)["exit"] is not None:
            break
        time.sleep(0.1)
    assert cli.held.get(sid)["exit"] == 5  # INST-05: the run's status is the session's
    back = cli.terminal("--attach", "0a1b2c")
    assert back.ended() == 5
    assert cli.listed() == []


def test_INST_05_a_run_that_stops_before_its_agent_starts_ends_the_session_with_its_status(cli, sb):
    """INST-05: the run stopped before its agent started (a plugin's hook refuses it)."""
    refuses = cli.root / "plugins/refuses"
    refuses.mkdir()
    (refuses / "plugin.json").write_text(json.dumps({"title": "refuses", "priority": 50, "scope": "project"}))
    (refuses / "plugin.py").write_text("def register(api):\n    api.on_start(lambda run: run.die('not today'))\n")
    sb.config({**BASE, "plugins": {"refuses": {"enabled": True}}})
    t = cli.terminal("--run-id", "0a1b2c")
    code = t.ended()
    assert code != 0
    assert "agent up" not in t.shown
    assert cli.starts() == 0
    assert cli.listed() == []  # it ended, and run.sh, attached, removed it


def test_INST_06_stop_without_a_terminal_ends_the_session_and_its_container_and_removes_it(cli):
    """INST-06."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    t.close()

    def there():  # whether Docker has the session's container
        return "/sandbox-0a1b2c" in [c["Name"] for c in json.loads((cli.docker.dir / "containers.json").read_text())]
    assert there(), "the check itself: the session has no container"
    stopped = cli.script("--stop", "0a1b2c")
    assert stopped.returncode == 0, stopped.stderr
    assert cli.listed() == []
    assert not there(), "INST-06: the session's container is still there"


def test_INST_06_stop_by_session_id_of_a_web_started_session(cli):
    """INST-06: any session the daemon holds, by its id."""
    s = web_session(cli)
    stopped = cli.script("--stop", s["id"])
    assert stopped.returncode == 0, stopped.stderr
    assert cli.listed() == []


def test_INST_110_list_prints_every_session_whoever_started_it_a_line_each(cli):
    """INST-110: without a terminal; No sessions. when none; a row each with its columns."""
    empty = cli.script("--list")
    assert (empty.returncode, empty.stdout) == (0, "No sessions.\n")
    web = web_session(cli, run_id="ffffff", key="app/ffffff")
    t = cli.terminal("--run-id", "0a1b2c", "--task", "Fix the board")
    t.until("agent up")
    done = cli.script("--list")
    assert done.returncode == 0
    head, *rows = done.stdout.splitlines()
    assert head.split() == ["SESSION", "PROJECT", "RUN", "ROLE", "PARENT", "STATUS", "STARTED", "TITLE"]
    by_run = {r.split()[2]: r.split() for r in rows}
    assert set(by_run) == {"0a1b2c", "ffffff"}
    assert by_run["ffffff"][0] == web["id"] and by_run["ffffff"][3] == "coder"
    assert by_run["0a1b2c"][-3:] == ["Fix", "the", "board"]


HELD = 'while [ ! -e "$HOLD" ]; do sleep 0.05; done; exit 5\n'  # the agent's container: until the test lets it go


def chat_started(cli, proc, run_id="0a1b2c") -> str:
    """The id run.sh printed, among what it says as it starts the run, of the one session there is of that run: a chat, which runs."""
    printed = []
    for line in proc.stdout:
        printed += line.split()
        rows = [r for r in cli.listed() if r[2] == run_id]
        if rows and rows[0][0] in printed:
            found = cli.held.get(rows[0][0])
            assert found["ui"] == "chat" and found["exit"] is None, f"INST-111: not a running chat session: {found}"
            return rows[0][0]
    raise AssertionError(f"INST-111: run.sh ended without having printed the id of a session of the run: {printed}")


def test_INST_111_chat_from_a_script_starts_a_chat_session_prints_its_id_and_exits_with_the_runs_status(cli, sb):
    """INST-111: without a terminal: the run is a chat session of the session daemon, whose id run.sh prints as it is started; run.sh goes on while the session
    does, and exits with the run's exit status once it has ended."""
    (cli.docker.dir / "on-start").write_text(handed_to_docker(sb) + HELD)
    hold = sb.tmp / "hold"
    hand_docker(sb, {"HOLD": hold})
    proc = subprocess.Popen([cli.root / "run.sh", *of_the_project(["--run-id", "0a1b2c", "--chat"])], env=cli.env(), cwd=cli.cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

    def killed():
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    stuck = threading.Timer(30, killed)  # nothing printed, nothing ended: the test is to say so
    stuck.start()
    try:
        sid = chat_started(cli, proc)
        stuck.cancel()
        end = time.monotonic() + 60
        while cli.starts() == 0 and time.monotonic() < end:
            time.sleep(0.1)
        assert cli.starts() == 1 and proc.poll() is None, f"INST-111: run.sh ended ({proc.poll()}) while the session runs"
        hold.touch()
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 5, f"INST-111: exit {proc.returncode}, the run's 5:\n{out}\n{err}"
        left = [s for s in cli.held.list() if s["id"] == sid]
        assert not left or left[0]["exit"] == 5, left
    finally:
        stuck.cancel()
        hold.touch()
        killed()
        proc.communicate()


def test_INST_111_chat_in_a_terminal_does_the_same(cli, sb):
    """INST-111: in a terminal, too: a chat session, which the terminal is not attached to; its id printed; the run's exit status."""
    (cli.docker.dir / "on-start").write_text(handed_to_docker(sb) + HELD)
    hold = sb.tmp / "hold"
    hand_docker(sb, {"HOLD": hold})
    t = cli.terminal("--run-id", "0a1b2c", "--chat")
    try:
        end = time.monotonic() + 60
        while not cli.listed() and t.proc.poll() is None and time.monotonic() < end:
            time.sleep(0.1)
        rows = cli.listed()
        assert rows, f"INST-111: no session of the run is listed:\n{t.shown}"
        t.until(rows[0][0])
        assert cli.held.get(rows[0][0])["ui"] == "chat"
        hold.touch()
        assert t.ended(60) == 5, f"INST-111: exit {t.proc.returncode}, the run's 5:\n{t.shown}"
    finally:
        hold.touch()


def test_INST_111_a_chat_whose_run_fails_prints_why_after_its_id(cli):
    """INST-111: the run ends before its agent is up (its image's build fails): run.sh, which printed the session's id as it started, prints once it has ended what the run said outside its conversation,
    the build's own words among it, and exits with the run's status."""
    (cli.docker.dir / "on-build").write_text("echo 'no space left on the test device' >&2; exit 17\n")
    done = cli.script("--run-id", "0a1b2c", "--chat")
    said = done.stdout + done.stderr
    assert done.returncode not in (0, None), f"INST-111: exit {done.returncode}:\n{said}"
    first = done.stdout.split()[0]
    assert cli.held.get(first)["exit"] == done.returncode, f"INST-111: the first word is no session's id, or the status is not the run's: {said}"
    assert "no space left on the test device" in done.stdout[done.stdout.index(first):], f"INST-111: it does not print why:\n{said}"


def test_INST_07_a_run_without_a_terminal_is_refused_with_status_1(cli):
    """INST-07: a run's arguments without --chat, from a script."""
    done = cli.script("--run-id", "0a1b2c")
    assert done.returncode == 1 and done.stderr.strip()
    assert cli.starts() == 0


@pytest.mark.parametrize("where", ["a project's checkout", "an empty directory"])
@pytest.mark.parametrize("how", ["--chat", "in a terminal"])
def test_CFG_20_a_session_of_neither_a_project_nor_a_project_group_is_refused_wherever_it_is_started(cli, sb, how, where):
    """CFG-20: `run.sh` with neither `--project` nor `--group`, from a script with `--chat` or in a terminal, in a directory with a checkout or an empty one, and with the variables that named a file or a directory of settings before set (SET-31): an error message that names both options, exit status 1, no session."""
    there = sb.cwd if where == "a project's checkout" else sb.tmp / "empty"
    there.mkdir(exist_ok=True)
    if where == "a project's checkout":
        subprocess.run(["git", "init", "-q", "-b", "main", str(there)], check=True)
    named = {"PROJECT_CONFIG_FILE": str(settings_of(sb) / f"projects/{PROJECT}.json"), "SANDBOX_SETTINGS_DIR": str(settings_of(sb))}
    try:
        if how == "--chat":
            done = cli.script("--run-id", "0a1b2c", "--chat", as_it_is=True, cwd=there, timeout=30, **named)
            status, said = done.returncode, done.stderr
        else:
            t = cli.terminal("--run-id", "0a1b2c", as_it_is=True, cwd=there, **named)
            status, said = t.ended(30), t.shown
    except subprocess.TimeoutExpired:
        raise AssertionError(f"CFG-20: a session was started, and goes on: {cli.listed()}") from None
    assert status == 1 and "--project" in said and "--group" in said, f"CFG-20: exit status {status}: {said}"
    assert cli.listed() == [] and cli.starts() == 0, "CFG-20: a session was started"


@pytest.mark.parametrize("name", ["nosuch", "a/b", ".hidden", ".."])
def test_CFG_21_a_project_there_is_not_is_refused_naming_its_file(cli, name):
    """CFG-21: `run.sh --project NAME` of a project there is not, or of a name that is none: an error message that names the file `NAME.json`, exit status 1, no session."""
    done = cli.script("--project", name, "--chat")
    assert done.returncode == 1 and f"{name}.json" in done.stderr, f"CFG-21: exit status {done.returncode}: {done.stderr}"
    assert cli.listed() == [] and cli.starts() == 0, "CFG-21: a session was started"


def test_INST_07_attach_without_a_terminal_is_refused_with_status_1(cli):
    """INST-07: --attach <id> from a script, to a session that is there."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    done = cli.script("--attach", "0a1b2c")
    assert done.returncode == 1 and "terminal" in done.stderr


def test_INST_112_an_unknown_id_is_refused_with_status_1(cli):
    """INST-112: --attach (in a terminal) and --stop."""
    stopped = cli.script("--stop", "abcdef")
    assert stopped.returncode == 1 and stopped.stderr.strip()
    attach = cli.terminal("--attach", "abcdef")
    assert attach.ended() == 1 and "abcdef" in attach.shown


def test_INST_113_attaching_to_a_web_started_session_is_refused_naming_the_web_ui(cli):
    """INST-113: named by --attach <id>, by its session id and its run id."""
    s = web_session(cli)
    for name in (s["id"], "0a1b2c"):
        t = cli.terminal("--attach", name)
        assert t.ended() == 1
        assert "web UI" in t.shown


def test_INST_113_a_run_whose_running_session_the_web_ui_started_is_refused_naming_the_web_ui(cli):
    """INST-113: a running session of the run the arguments name; no second one started."""
    web_session(cli)
    t = cli.terminal("--run-id", "0a1b2c")
    assert t.ended() == 1
    assert "web UI" in t.shown
    assert cli.starts() == 0 and len(cli.listed()) == 1


# --- SBX-52: a run whose chat ended with a prompt not delivered ----------------------------------------------------

@pytest.mark.parametrize("times", [1, 2], ids=["once", "twice"])
def test_SBX_52_run_sh_resume_in_a_terminal_loses_no_prompt_that_was_not_delivered(cli, tmp_path, times):
    """SBX-52: a run's chat, as the web UI has one, ends with a prompt its agent has not had; `run.sh --resume` takes the run up in this terminal, once or twice, whose agent is told nothing of it, and forgets each session as its end was seen (so what the service keeps of the prompt has to outlive the terminal's session); resumed as a chat, the run's conversation has the prompt first, marked as not
    delivered, and its agent is not given it."""
    from acceptance import bridge
    first = cli.terminal("--run-id", "0a1b2c")
    first.until("agent up")
    first.type(b"bye\n")
    assert first.ended() == 5

    def chat(name):
        """A chat of the run, its process the stand-in bridge: (its session's id, its notes)."""
        notes = tmp_path / f"{name}.notes"
        said = cli.held.start(argv=bridge.argv(notes), **started_in(cli.home, cli.cwd), ui="chat", run_id="0a1b2c", key=f"{PROJECT}/0a1b2c", meta={"project": PROJECT, "role": ""})
        assert said["new"], said
        wait(lambda: cli.held.snapshot(said["session"]["id"])["ready"], "the chat's agent is ready")
        return said["session"]["id"], notes

    def wait(test, what, within=30):
        end = time.monotonic() + within
        while not test():
            assert time.monotonic() < end, f"not within {within} s: {what}"
            time.sleep(0.05)
    sid, notes = chat("one")
    (tmp_path / "one.notes.hold").touch()
    cli.held.prompt(sid, "please do this")
    cli.held.stop(sid)
    wait(lambda: cli.held.get(sid)["exit"] is not None, "the chat ended")
    for _ in range(times):
        t = cli.terminal("--resume", "0a1b2c")
        t.until("agent up")
        t.type(b"bye\n")
        assert t.ended() == 5 and "please do this" not in t.shown, f"SBX-52: the terminal's agent, or its user, is shown it:\n{t.shown}"
        assert cli.listed() == [], "the check itself: run.sh forgets a session whose end it saw"
    sid, notes = chat("two")
    time.sleep(1)
    users = [(e["text"], bool(e.get("undelivered")), bool(e.get("queued"))) for e in cli.held.snapshot(sid)["events"] if e["type"] == "user"]
    assert users == [("please do this", True, False)], f"SBX-52: the chat's conversation has {users}"
    assert bridge.took(notes) == [], f"SBX-52: its agent was given {bridge.took(notes)}"
