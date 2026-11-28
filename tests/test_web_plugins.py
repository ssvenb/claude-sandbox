"""What the web server does with plugins, projects and sign-ins (src/server/domain): what plugins
describe and serve, what they are told, the poller, an agent's sign-in.
"""
import base64
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import pytest
from conftest import REPO
sys.path.insert(0, str(REPO / "src/server"))
from domain import plugins  # noqa: E402
from domain import projects  # noqa: E402
from domain import sessions  # noqa: E402
from domain import signin  # noqa: E402
from domain import state  # noqa: E402
from infra import paths  # noqa: E402
from infra import processes  # noqa: E402
from web_support import api_server, chat, configured, session_folders, signing_agent  # noqa: E402,F401 (fixtures among them)


def test_the_projects_are_the_files_in_their_directory(tmp_path):
    listing = tmp_path / "projects"
    listing.mkdir()
    for name in ("beta", "alpha"):
        (listing / f"{name}.json").write_text("{}")
    (listing / ".alpha.json.x1").write_text("")  # a save in progress
    (listing / "notes.txt").write_text("")
    assert projects.projects(listing) == ["alpha", "beta"]
    assert projects.projects(tmp_path / "none") == []


def test_a_plugins_server_is_reached_on_its_socket_never_through_a_planted_link(tmp_path):
    real = socket.socket(socket.AF_UNIX)
    real.bind(str(tmp_path / "real"))
    real.listen()
    processes.connect(str(tmp_path / "real")).close()
    (tmp_path / "planted").symlink_to(tmp_path / "real")  # this machine's docker.sock, say
    with pytest.raises(OSError):
        processes.connect(str(tmp_path / "planted"))
    (tmp_path / "file").write_text("")
    with pytest.raises(OSError, match="not a socket"):
        processes.connect(str(tmp_path / "file"))


def test_a_runs_checkout_is_found_where_a_plugin_says_it_is(tmp_path, monkeypatch):
    (tmp_path / "proj-20261112-0a1b2c").mkdir()
    monkeypatch.setitem(state.described, "/proj", {"checkout": f"{tmp_path}/*-{{run_id}}"})
    assert plugins.checkout("/proj", "0a1b2c") == str(tmp_path / "proj-20261112-0a1b2c")
    assert plugins.checkout("/proj", "ffffff") is None and plugins.checkout("/proj", None) is None
    assert plugins.checkout("/other", "0a1b2c") is None  # no plugin of that project keeps one


def test_a_plugins_command_runs_in_the_runs_checkout(tmp_path, monkeypatch):
    run = tmp_path / "proj-20261112-0a1b2c"
    run.mkdir()
    (run / "said").write_text('[{"path": "a.py"}]')
    monkeypatch.setitem(state.described, "/proj", {"checkout": f"{tmp_path}/*-{{run_id}}",
                                                 "commands": {"p": {"list": ["cat", "said"]}}})
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list") == [{"path": "a.py"}]
    assert plugins.plugin_command("/proj", "ffffff", "p", "list") is None  # no checkout of that run here
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "other") is None  # no such command
    assert plugins.plugin_command("/proj", "0a1b2c", "q", "list") is None  # nor plugin
    (run / "said").write_text("not json")
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list") is None


def test_a_project_run_sh_cannot_describe_says_why(tmp_path, monkeypatch):
    configured(tmp_path, monkeypatch, "bad")
    (tmp_path / "projects/bad.json").write_text("{not json")
    [note] = plugins.describe("bad")["notes"]
    assert "bad.json" in note
    configured(tmp_path, monkeypatch, "gone", tmp_path / "gone")
    [note] = plugins.describe("gone")["notes"]
    assert "is not a directory" in note


def test_a_plugins_server_that_will_not_start_says_what_it_printed(tmp_path, monkeypatch):
    monkeypatch.setitem(state.described, "/proj", {"servers": {"p": [
        "sh", "-c", "echo starting; echo \"error: no such option, base $WEB_BASE\" >&2; exit 2"]}})
    monkeypatch.setattr(plugins, "servers", {})
    with pytest.raises(ValueError, match=r"p's server exited with 2: error: no such option, base /plugins/p"):
        plugins.plugin_server("p")
    run_dir = os.path.dirname(plugins.servers["p"][1])
    with pytest.raises(ValueError):  # a second try starts afresh, and clears the failed one away
        plugins.plugin_server("p")
    assert not os.path.exists(run_dir)
    with pytest.raises(ValueError, match="no project here has a server of the plugin q"):
        plugins.plugin_server("q")


@pytest.mark.parametrize("event, said", [
    ({"hook_event_name": "UserPromptSubmit"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"}, b"question"),
    ({"hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion"}, b"working"),
    ({"hook_event_name": "Notification", "notification_type": "permission_prompt"}, b"question"),
    ({"hook_event_name": "Notification", "notification_type": "idle_prompt"}, b"idle"),
    ({"hook_event_name": "Stop"}, b"idle"),
    ({"hook_event_name": "SessionStart"}, b""),
])
def test_the_agent_status_hook_writes_its_state_to_the_agents_terminal(event, said):
    """The hook finds the terminal through its parent (here, the shell holding the pty) and writes
    its marker (an iTerm2-style user var, for the terminal run.sh runs in); it never prints anything
    or fails the agent's tool call."""
    import pty
    hook = REPO / "plugins/agent-status/bin/agent-status.py"
    pid, fd = pty.fork()
    if pid == 0:  # a shell on the pty, running the hook with pipes for stdio, as Claude Code does
        os.execv("/bin/sh", ["sh", "-c", f"echo '{json.dumps(event)}' | {hook} >/dev/null 2>&1 </dev/stdin;"
                                         " echo rc=$?"])
    got = b""
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        got += chunk
    os.waitpid(pid, 0)
    found = re.findall(rb"\x1b\]1337;SetUserVar=agent_status=([A-Za-z0-9+/=]*)(?:\x07|\x1b\\)", got)
    assert [base64.b64decode(f) for f in found] == ([said] if said else [])
    assert got.endswith(b"rc=0\r\n")


def test_on_status_tells_each_change_of_the_status_the_page_shows(chat, monkeypatch):
    """on_status(): each change of a session's status, as its dot shows it (idle with background
    tasks running is working), runs the project's web_on_status commands with the change on stdin;
    a session first seen is not a change."""
    told = chat.tmp / "told"
    record = [sys.executable, "-c", f"import sys; open({str(told)!r}, 'a').write(sys.stdin.read() + '\\n')"]
    monkeypatch.setattr(state, "page_origin", "http://box:8787")
    monkeypatch.setitem(state.described, str(chat.tmp), {"on_status": {"agent-status": record}})
    last = {}

    def changes(n):
        for _ in range(100):  # each command runs on a thread of its own
            said = told.read_text().splitlines() if told.exists() else []
            if len(said) >= n:
                time.sleep(0.1)
                return [(e["before"], e["status"]) for e in map(json.loads, told.read_text().splitlines())]
            time.sleep(0.05)
        raise AssertionError(f"told {said}")

    s = chat()
    plugins.on_status(last)  # first seen: starting
    chat.until(s, lambda s: s.ready)
    plugins.on_status(last)
    changes(1)  # told before the next change is, or the two threads may write in either order
    s.prompt("run it in the background")
    chat.until(s, lambda s: s.status() == "working")
    plugins.on_status(last)
    chat.until(s, lambda s: s.status() == "idle" and len(s.tasks) == 2)
    plugins.on_status(last)  # its turn is over, but two tasks run on: still working
    assert changes(2) == [("starting", "idle"), ("idle", "working")]
    for task in ("bg1a", "bg1b"):
        s.tell({"type": "task", "id": task})
    chat.until(s, lambda s: not s.tasks)
    plugins.on_status(last)
    plugins.on_status(last)  # once per change
    assert changes(3)[2:] == [("working", "idle")]
    event = json.loads(told.read_text().splitlines()[-1])
    assert event == {"project": str(chat.tmp), "run_id": s.run_id, "session": s.id, "url": f"http://box:8787/chat#{s.id}",
                     "status": "idle", "before": "working"}


@pytest.mark.parametrize("kind", ["generic", "google-chat"])
def test_agent_status_posts_idle_and_question_to_its_webhook_but_not_the_boot(tmp_path, kind):
    """plugins/agent-status/host/notify.py, the web_on_status command: idle and question are
    posted with a link to the session's page, the boot that ends in idle and working are not;
    to Google Chat as its text alone."""
    import http.server
    got = []

    class Hook(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hook = [str(REPO / "plugins/agent-status/host/notify.py"), f"http://127.0.0.1:{server.server_port}/", kind]
    page = "http://box:8787/chat#ab12cd34"
    try:
        for before, status in [("starting", "idle"), ("idle", "working"), ("working", "idle"), ("idle", "question")]:
            event = {"project": "/home/me/projects/demo", "run_id": "0a1b2c", "session": "ab12cd34", "url": page,
                     "status": status, "before": before}
            done = subprocess.run(hook, input=json.dumps(event), text=True, capture_output=True)
            assert (done.returncode, done.stderr) == (0, "")
    finally:
        server.shutdown()
    texts = [f"demo (0a1b2c): idle, waiting for its next task\n{page}", f"demo (0a1b2c): needs you\n{page}"]
    if kind == "google-chat":
        assert got == [{"text": t} for t in texts]
    else:
        assert got == [{"text": t, "content": t, "project": "demo", "run_id": "0a1b2c", "status": s, "url": page}
                       for t, s in zip(texts, ["idle", "question"])]


def test_deleting_tidies_up_only_what_a_plugin_offered_for_that_run(tmp_path, monkeypatch):
    """offers(): the run's items with an on_delete, none while another session of the run is
    listed; tidy(): runs `run.sh --web-action` for those of them the page's user said yes to."""
    from types import SimpleNamespace as NS
    log = tmp_path / "actions"
    run_sh = tmp_path / "run.sh"
    run_sh.write_text(f'#!/bin/sh\necho "$*" >>"{log}"\n[ "$6" != 9 ] || {{ echo "❌ gh pr close: gone" >&2; exit 1; }}\n')
    run_sh.chmod(0o755)
    monkeypatch.setattr(paths, "RUN_SH", run_sh)
    close = lambda n: {"plugin": "github-auth", "action": "close-pr", "arg": n, "ask": f"Close #{n}?"}  # noqa: E731
    monkeypatch.setitem(state.described, str(tmp_path), {"lists": [], "run_items": [
        {"ref": "#3", "url": "u3", "run_id": "0a1b2c", "on_delete": close("3")},
        {"ref": "#9", "url": "u9", "run_id": "0a1b2c", "on_delete": close("9")},
        {"ref": "#2", "url": "u2", "run_id": "0a1b2c"},                          # merged: nothing to do
        {"ref": "#4", "url": "u4", "run_id": "ffffff", "on_delete": close("4")},  # another run's
    ]})
    s = NS(id="a", project=str(tmp_path), run_id="0a1b2c")
    other = NS(id="b", project=str(tmp_path), run_id="0a1b2c")
    monkeypatch.setattr(state, "sessions", {"a": s, "b": other})
    assert plugins.offers(s) == []  # the run goes on in its other session
    monkeypatch.setattr(state, "sessions", {"a": s})
    offered = plugins.offers(s)
    assert [i["ref"] for i in offered] == ["#3", "#9"]
    assert plugins.tidy(s, ["u3", "u4", "u2"], offered) == []  # only #3: u4 is not this run's, u2 offers nothing
    assert log.read_text() == f"--project {tmp_path} --web-action github-auth close-pr 3\n"
    assert plugins.tidy(s, ["u9"], offered) == ["#9: ❌ gh pr close: gone"]


def test_a_demo_is_up_once_its_server_answers_not_once_its_port_is_published(monkeypatch):
    """Docker takes a published port's connections before the server in the container listens, and
    closes them unanswered: the demo's lamp is lit by an HTTP answer, of any status."""
    def until(item, up):
        for _ in range(100):
            if plugins.answering(item)["up"] == up:
                return True
            time.sleep(0.05)
    monkeypatch.setattr(plugins, "UP_EVERY", 0)
    published = socket.create_server(("127.0.0.1", 0))  # takes the connection, says nothing
    item = {"run_id": "0a1b2c", "port": 5173, "upstream": ["127.0.0.1", published.getsockname()[1]]}

    def mute():
        while True:
            try:
                published.accept()[0].close()
            except OSError:
                return
    threading.Thread(target=mute, daemon=True).start()
    assert plugins.answering(item) == {**item, "up": False}  # asked in the background: not up until it said so
    time.sleep(0.3)
    assert plugins.answering(item)["up"] is False
    published.close()
    with socket.create_server(("127.0.0.1", 0)) as app:
        item = {**item, "upstream": ["127.0.0.1", app.getsockname()[1]]}

        def answer():
            c = app.accept()[0]
            c.recv(1024)
            c.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
            c.close()
        threading.Thread(target=answer, daemon=True).start()
        assert until(item, True)
    assert plugins.answering({"ref": "#3"}) == {"ref": "#3"}  # no upstream: nothing to ask


def test_a_running_sessions_live_items_are_read_afresh_on_every_poll(tmp_path, monkeypatch):
    """web_live_items: a file a plugin keeps current (the central port proxy's published ports),
    re-read for each running session; an ended session shows none."""
    from types import SimpleNamespace as NS
    live = tmp_path / "items.json"
    monkeypatch.setitem(state.described, str(tmp_path), {"lists": [], "live": [str(live), str(tmp_path / "none")]})
    assert plugins.live_items(str(tmp_path), "0a1b2c") == []  # nothing published yet
    port = {"run_id": "0a1b2c", "ref": ":3000", "url": "http://{host}:3000/", "title": "Port 3000"}
    live.write_text(json.dumps([port, {"run_id": "ffffff", "ref": ":3000", "url": "x"}, "junk"]))
    assert plugins.live_items(str(tmp_path), "0a1b2c") == [port]
    assert plugins.live_items(str(tmp_path), None) == []
    s = NS(project=str(tmp_path), run_id="0a1b2c", exit=None, kind="resume", id="a", started=0, shown=lambda: None,
           title="", activity="", said="", info={}, cost=None, context=None, waiting=[], todos=[])
    assert sessions.Session.json(s)["items"] == [port]
    s.exit = 0
    assert sessions.Session.json(s)["items"] == []


def test_the_poller_describes_each_project_as_often_as_its_plugins_asked(tmp_path, monkeypatch):
    """poller(): a project is described again once the shortest web_poll of its plugins has
    passed (never under 10 s), and one whose plugins asked for none every IDLE_POLL."""
    from types import SimpleNamespace as NS
    watched, quiet = tmp_path / "watched", tmp_path / "quiet"
    listing = tmp_path / "projects"
    listing.mkdir()
    for d in (watched, quiet):
        (listing / f"{d.name}.json").write_text("{}")
    now, seen = [1000.0], []

    def sleep(seconds):
        now[0] += seconds
        if now[0] > 1000 + plugins.IDLE_POLL + 6:
            raise StopIteration

    monkeypatch.setattr(plugins, "time", NS(time=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(plugins, "describe", lambda project, keep=False: (
        seen.append((project, now[0] - 1000)), {"poll": 60} if project == "watched" else {"poll": None})[1])
    with pytest.raises(StopIteration):
        plugins.poller(listing)
    assert [at for p, at in seen if p == "watched"] == [0, 60, 120, 180, 240, 300]
    assert [at for p, at in seen if p == "quiet"] == [0, 300]


def test_an_agents_sign_in_gives_the_link_and_takes_back_its_code(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    with pytest.raises(ValueError, match="Bad code"):
        signin.sign_in_code("a", "bad")
    with pytest.raises(ValueError, match="no sign-in under way"):
        signin.sign_in_code("a", "good")
    signin.sign_in("a")
    signin.sign_in_code("a", " good ")
    for agent in ("b", "nope", "../a"):
        with pytest.raises(ValueError, match="has no sign-in"):
            signin.sign_in(agent)


def test_an_item_a_plugin_lists_that_the_page_cannot_draw_is_left_out_with_a_note(tmp_path, monkeypatch):
    """What plugins describe comes from their shell scripts: an item without a url (or a live one
    without a title) is not the page's shape, and leaving it out keeps every answer it is in whole."""
    good = {"url": "https://x/pr/1", "title": "PR 1", "run_id": "0a1b2c"}
    live = tmp_path / "live.json"
    live.write_text(json.dumps([{**good, "url": "http://{host}:3000/"}, {"run_id": "0a1b2c", "url": "http://x"}]))
    said = {"lists": [{"title": "Pull requests", "items": [good, {"title": "no url"}]}, {"items": "junk"}],
            "notes": ["fine", 7], "run_items": [good, "junk"], "session_items": [{"url": 1, "title": "t"}],
            "agent": "claude", "plugins": ["git-workspace"], "live": [str(live)], "commands": {"x": {"y": ["rm", "-rf"]}}}
    stub = tmp_path / "run.sh"
    stub.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(said)}\nEOF\n")
    stub.chmod(0o755)
    monkeypatch.setattr(paths, "RUN_SH", stub)
    call = api_server(tmp_path, monkeypatch)
    try:
        status, info, _ = call("GET", "/api/projects/proj")
        assert status == 200
        assert info["lists"] == [{"title": "Pull requests", "items": [good]}] and info["run_items"] == [good]
        assert info["session_items"] == [] and info["agent"] == "claude" and info["plugins"] == ["git-workspace"]
        assert info["notes"][0] == "fine" and len(info["notes"]) == 5 and all("left out" in n for n in info["notes"][1:])
        assert "1 list of the project left out" in " ".join(info["notes"])
        assert "commands" not in info and "live" not in info  # what the server runs is not the page's
        from types import SimpleNamespace as NS
        s = NS(project="proj", run_id="0a1b2c", exit=None, kind="run", id="a", started=0, shown=lambda: None,
               title="", activity="", said="", info={}, cost=None, context=None, waiting=[], todos=[])
        assert len(plugins.live_items("proj", "0a1b2c")) == 2  # the server's own, the relay's: as they are
        assert sessions.Session.json(s)["items"] == [{**good, "url": "http://{host}:3000/"}]  # the page's
    finally:
        call.server.shutdown()


def test_an_agents_sign_in_runs_its_after_sign_in_sh_once_signed_in(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    (tmp_path / "agents/a/after-sign-in.sh").write_text('echo "$0" >> "${0%/*}/ran"\n')
    signin.sign_in("a")
    with pytest.raises(ValueError, match="Bad code"):
        signin.sign_in_code("a", "bad")
    assert not (tmp_path / "agents/a/ran").exists()
    signin.sign_in("a")
    signin.sign_in_code("a", "good")
    assert (tmp_path / "agents/a/ran").read_text() == f"{tmp_path}/agents/a/after-sign-in.sh\n"


def test_an_agents_sign_in_check_is_its_signed_in_command_exiting_0(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signedIn": ["cli", "status"]}))
    signing_agent.write_text('#!/bin/sh\n[ -e "$0.in" ]\n')
    assert signin.signed_in("a") is False
    (tmp_path / "cli.in").touch()
    assert signin.signed_in("a") is True
    with pytest.raises(ValueError, match="has no sign-in check"):
        signin.signed_in("b")


def test_an_agents_sign_in_finds_its_cli_in_local_bin_off_the_path(signing_agent, tmp_path, monkeypatch):
    (tmp_path / ".local/bin").mkdir(parents=True)
    signing_agent.rename(tmp_path / ".local/bin/cli")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    monkeypatch.setenv("HOME", str(tmp_path / "none"))
    with pytest.raises(ValueError, match="cli is not installed on the server"):
        signin.sign_in("a")
