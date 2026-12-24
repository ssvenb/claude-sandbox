"""Acceptance tests of REQUIREMENTS.md › Installation and running › Sessions, through run.sh itself:
in a terminal (a pty of the test's own) or from a script, its output and its exit status, and what
`run.sh --list` says the session daemon holds."""
import json
import sys
import time

DETACH = b"\x10\x11"  # Ctrl-P Ctrl-Q


def web_session(cli, run_id="0a1b2c", key=None):
    """A session as the web UI's server starts one: a chat, not a terminal."""
    return cli.held.start(argv=[sys.executable, "-c", "import time; time.sleep(60)"], cwd=cli.cwd, ui="chat",
                          run_id=run_id, key=key or f"{cli.cwd}/{run_id}", meta={"project": "", "role": "coder"})["session"]


def test_INST_01_a_run_in_a_terminal_starts_a_new_session_with_the_terminal_attached(cli):
    """INST-01: a new session of the session daemon, this terminal attached to it."""
    t = cli.terminal("--run-id", "0a1b2c", "--task", "say hi")
    t.until("agent up")
    [row] = cli.listed()
    assert row[2] == "0a1b2c" and cli.held.get(row[0])["ui"] == "terminal"
    t.type(b"hello\n")
    t.until("you said: hello")  # typed here, read by the session's agent


def test_INST_01_the_same_run_id_from_another_directory_is_another_run_and_another_session(cli, sb):
    """INST-01: a run is its run id and its project, project group or (without either) directory."""
    t = cli.terminal("--run-id", "0a1b2c")
    t.until("agent up")
    elsewhere = sb.tmp / "elsewhere"
    elsewhere.mkdir()
    other = cli.terminal("--run-id", "0a1b2c", cwd=elsewhere)
    other.until("agent up")
    assert "running already" not in other.shown
    assert len(cli.listed()) == 2 and cli.starts() == 2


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
    """INST-05: the run stopped before its agent started (its project's file names no agent it knows)."""
    sb.config({"agents": {"nope": {}}, "agent": "nope"})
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


def test_INST_111_chat_runs_the_run_in_its_own_process_without_a_terminal_with_its_status(cli):
    """INST-111: no session of the daemon; the run's exit status is run.sh's."""
    done = cli.script("--run-id", "0a1b2c", "--chat", input="bye\n")
    assert done.returncode == 5, done.stderr
    assert "agent up" in done.stdout
    assert cli.listed() == []


def test_INST_07_a_run_without_a_terminal_is_refused_with_status_1(cli):
    """INST-07: a run's arguments without --chat, from a script."""
    done = cli.script("--run-id", "0a1b2c")
    assert done.returncode == 1 and done.stderr.strip()
    assert cli.starts() == 0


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
