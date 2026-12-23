"""drivers/web/domain/plugins.py: what a project's plugins show (its view, the polling service's),
start, publish and are told."""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from domain import plugins, state
from interfaces.service.host.client import Error

GOOD = {"url": "https://x/pr/1", "title": "PR 1", "run_id": "0a1b2c"}


@pytest.fixture(autouse=True)
def nothing_described(monkeypatch):
    monkeypatch.setattr(state, "described", {})
    monkeypatch.setattr(state, "sessions", {})
    monkeypatch.setattr(state, "watch", None)


class Polling:
    """The polling service's client (views.connect()) stood in for: what it was asked, and what it
    answers each (a value, or an exception raised)."""

    def __init__(self, refresh=None, action=None):
        self.asked, self.answers = [], {"refresh": refresh, "action": action or {"done": True, "message": ""}}

    def _answer(self, op, *args):
        self.asked.append((op, *args))
        said = self.answers[op]
        if isinstance(said, Exception):
            raise said
        return said

    def refresh(self, project):
        return self._answer("refresh", project)

    def action(self, project, plugin, name, arg=""):
        return self._answer("action", project, plugin, name, arg)


@pytest.fixture
def polling(monkeypatch):
    p = Polling()
    monkeypatch.setattr(plugins, "client", lambda: p)
    return p


def ran(monkeypatch, returncode=0, stdout="", stderr="", raises=None):
    """subprocess.run stood in for: what it was asked to run, each time."""
    calls = []

    def run(command, **kw):
        calls.append(command)
        if raises:
            raise raises
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)
    monkeypatch.setattr(plugins.subprocess, "run", run)
    return calls


class Now:
    """threading.Thread stood in for: runs its target at once."""
    def __init__(self, target, args, daemon):
        self.run = lambda: target(*args)

    def start(self):
        self.run()


@pytest.mark.parametrize("item, fits", [
    (GOOD, True), ({"url": "u", "title": "t", "port": 3000, "up": True}, True),
    ({"title": "no url"}, False), ({"url": 1, "title": "t"}, False), ("junk", False), ({**GOOD, "port": "x"}, False),
])
def test_an_item_fits_the_page_with_a_url_and_a_title(item, fits):
    assert plugins.fits(item) is fits


def test_an_item_a_plugin_lists_that_the_page_cannot_draw_is_left_out_with_a_note():
    """What plugins describe comes from their shell scripts: leaving out an item that is not the
    page's shape keeps every answer it is in whole."""
    said = {"lists": [{"title": "Pull requests", "items": [GOOD, {"title": "no url"}]}, {"items": "junk"}, "junk"],
            "notes": ["fine", 7], "run_items": [GOOD, "junk", "junk"], "session_items": [{"url": 1, "title": "t"}], "agent": "claude"}
    got = plugins.drawable(said)
    assert got["lists"] == [{"title": "Pull requests", "items": [GOOD]}] and got["run_items"] == [GOOD]
    assert got["session_items"] == [] and got["agent"] == "claude"
    assert got["notes"] == ["fine", "1 item of 'Pull requests' left out: not an item the page can draw (a url and a title)",
                            "2 lists of the project left out: not a list the page can draw (a title and items)",
                            "2 items of the run items left out: not an item the page can draw (a url and a title)",
                            "1 item of the session items left out: not an item the page can draw (a url and a title)"]
    assert plugins.drawable({"notes": "x", "run_items": "junk"})["notes"] == [
        "1 item of the run items left out: not an item the page can draw (a url and a title)"]
    assert plugins.drawable({}) == {"lists": [], "run_items": [], "session_items": [], "notes": []}


def test_branches_are_listed_newest_first_and_why_none_are_is_kept():
    """WEB-149, WEB-152: the start box's branches, newest commit first; one it cannot draw left out."""
    got = plugins.drawable({"branches": [{"branch": "old", "date": "2026-01-01T00:00:00Z"}, {"branch": "nodate"},
                                         {"branch": "new", "date": "2026-12-01T00:00:00Z", "run_id": "abcdef"}, {"date": "x"}]})
    assert [b["branch"] for b in got["branches"]] == ["new", "old", "nodate"]
    assert plugins.drawable({"branches_error": "no token"})["branches_error"] == "no token"
    assert "branches" not in plugins.drawable({})


def test_a_projects_view_is_what_the_polling_service_pushed_fit_for_the_page():
    """WEB-233: answered from the view as it came, nothing run for it; gone with its file."""
    plugins.viewed("p", {"lists": [{"title": "PRs", "items": [GOOD, {"title": "no url"}]}], "notes": [], "described": True})
    got = plugins.view("p")
    assert got is state.described["p"] and got["lists"] == [{"title": "PRs", "items": [GOOD]}]
    assert got["notes"] == ["1 item of 'PRs' left out: not an item the page can draw (a url and a title)"]
    plugins.viewed("p", None)
    assert "p" not in state.described


def test_a_project_with_no_view_yet_is_not_described_yet_and_says_why_the_service_was_not_reached(monkeypatch):
    assert plugins.view("p") == {"lists": [], "notes": [plugins.NOT_DESCRIBED]}
    monkeypatch.setattr(state, "watch", NS(error="the polling service did not start"))
    assert plugins.view("p")["notes"] == [f"{plugins.NOT_DESCRIBED} (the polling service: the polling service did not start)"]


def test_a_refresh_has_the_polling_service_call_the_projects_sources_and_is_its_answer(polling):
    """WEB-234, POLL-17: what the cleanup offers are listed from: the refresh's answer itself, not
    the kept view, which a push of an older view may have overwritten meanwhile (#277 review)."""
    plugins.viewed("p", {"lists": [], "run_items": [], "notes": []})  # older: no pull request yet
    pr = {**GOOD, "branch": "feat/x", "on_delete": {"action": "close"}}
    polling.answers["refresh"] = {"lists": [], "run_items": [pr, {"title": "x"}], "notes": []}
    said = plugins.refresh("p")
    assert said["run_items"] == [pr]  # fit for the page
    assert polling.asked == [("refresh", "p")] and state.described["p"]["run_items"] == []  # the watch's to keep
    s = NS(project="p", run_id="0a1b2c", worked_on=lambda rec: "feat/x")
    state.sessions["a"] = s
    assert plugins.offers(s) == [] and plugins.offers(s, said) == [pr]


@pytest.mark.parametrize("error", [plugins.views.Failed("no polling service answers"), plugins.views.Refused("client refused"),
                                   ValueError("no project 'p'")])
def test_a_refresh_the_polling_service_cannot_do_leaves_the_last_view_standing(polling, error, capsys):
    plugins.viewed("p", {"lists": [], "run_items": [GOOD], "notes": []})
    last = state.described["p"]
    polling.answers["refresh"] = error
    assert plugins.refresh("p") is last
    assert str(error) in capsys.readouterr().err


def test_the_watch_wants_every_project_of_the_directory_and_one_added_too(tmp_path, monkeypatch, polling):
    """WEB-232: every project wanted (naming no interval: Watch.want takes none) while the server
    runs, a project added since within WATCH_EVERY seconds; the views kept as they come."""
    listing = tmp_path / "projects"
    listing.mkdir()
    (listing / "a.json").write_text("{}")
    wanted, stop = [], threading.Event()

    class Watch:
        def __init__(self, client, changed):
            assert client is polling
            self.changed, self.error, self.closed = changed, None, False

        def want(self, projects):
            wanted.append(sorted(projects))
            if len(wanted) == 1:
                (listing / "b.json").write_text("{}")
                self.changed("a", {"lists": [], "notes": []})
            if len(wanted) == 2:
                raise OSError("its directory went")
            if len(wanted) == 3:
                stop.set()

        def close(self):
            self.closed = True
    monkeypatch.setattr(plugins.views, "Watch", Watch)
    monkeypatch.setattr(plugins, "WATCH_EVERY", 0.01)
    plugins.watch(listing, stop)
    assert wanted == [["a"], ["a", "b"], ["a", "b"]]
    assert state.described["a"] == {"lists": [], "notes": [], "run_items": [], "session_items": []}
    assert state.watch.closed and state.watch.error == "its directory went"


def test_on_status_tells_each_change_of_the_status_the_page_shows(monkeypatch):
    """Each change of a session's status, as its dot shows it, runs the project's status
    commands with the change on stdin; a session first seen is not a change, nor one that went."""
    told = []
    monkeypatch.setattr(plugins, "threading", NS(Thread=Now))
    monkeypatch.setattr(plugins, "run_on_status", lambda *run: told.append(run))
    monkeypatch.setattr(state, "page_origin", "http://box:8787")
    status = ["starting"]
    s = NS(id="a", project="/p", run_id="0a1b2c", role="", shown=lambda: status[0])
    other = NS(id="b", project="/q", run_id="ffffff", role="", shown=lambda: status[0])  # its plugins say nothing
    state.sessions.update(a=s, b=other)
    state.described.update({"/p": {"on_status": {"agent-status": ["record"], "bad": "not a command"}}, "/q": {"on_status": []}})
    last = {}
    plugins.on_status(last)
    status[0] = "idle"
    plugins.on_status(last)
    plugins.on_status(last)  # once per change
    assert told == [("agent-status", ["record"], json.dumps({
        "project": "/p", "run_id": "0a1b2c", "session": "a", "url": "http://box:8787/chat#a", "status": "idle", "before": "starting"}))]
    del state.sessions["a"]
    monkeypatch.setattr(state, "page_origin", None)
    status[0] = "working"
    plugins.on_status(last)
    assert last == {"b": "working"} and len(told) == 1


def test_a_session_of_any_role_is_told_by_its_projects_plugins(monkeypatch):
    """A role assigns only authentication methods: whatever role a session runs as, its project's
    view says what is told, and nothing is asked again for the role."""
    told = []
    monkeypatch.setattr(plugins, "threading", NS(Thread=Now))
    monkeypatch.setattr(plugins, "run_on_status", lambda *run: told.append(run[:2]))
    state.described["p"] = {"on_status": {"agent-status": ["hook"]}}
    calls = ran(monkeypatch, stdout="{}")
    status = ["starting"]
    state.sessions.update(a=NS(id="a", project="p", run_id="1", role="coder", shown=lambda: status[0]),
                          b=NS(id="b", project="p", run_id="2", role="reviewer", shown=lambda: status[0]))
    last = {}
    plugins.on_status(last)
    status[0] = "idle"
    plugins.on_status(last)
    assert told == [("agent-status", ["hook"])] * 2 and calls == []


def test_a_status_command_is_given_the_change_on_stdin(monkeypatch):
    given = []
    monkeypatch.setattr(plugins.subprocess, "run", lambda command, **kw: (
        given.append((command, kw["input"])), subprocess.CompletedProcess(command, 0, "", ""))[1])
    plugins.run_on_status("agent-status", ["record"], '{"status": "idle"}')
    assert given == [(["record"], '{"status": "idle"}')]


def test_a_status_command_that_fails_says_so_in_the_log(monkeypatch, capsys):
    ran(monkeypatch, returncode=3, stderr="oops")
    plugins.run_on_status("agent-status", ["record"], "{}")
    err = capsys.readouterr().err  # LOG-24: the command, its exit status, its last lines of stderr
    assert "WARNING web UI server: plugin agent-status: its status command record failed (exit 3):" in err
    assert "WARNING web UI server: oops" in err
    ran(monkeypatch, raises=OSError("no record"))
    plugins.run_on_status("agent-status", ["record"], "{}")
    assert "plugin agent-status: its status command failed: no record" in capsys.readouterr().err
    ran(monkeypatch)
    plugins.run_on_status("agent-status", ["record"], "{}")
    assert capsys.readouterr().err == ""


def test_the_status_watcher_tells_the_changes_every_second(monkeypatch):
    seen = []
    monkeypatch.setattr(plugins, "on_status", seen.append)

    def sleep(seconds):
        assert seconds == 1
        if len(seen) > 1:
            raise StopIteration
    monkeypatch.setattr(plugins, "time", NS(sleep=sleep))
    with pytest.raises(StopIteration):
        plugins.status_watcher()
    assert len(seen) == 2 and seen[0] is seen[1]


def test_what_an_agent_offered_is_kept_for_the_next_chat_of_its_project():
    assert plugins.agent_offers() == {}
    assert plugins.agent_offers({"model": "opus"}, "/p") == {"/p": {"model": "opus"}}
    plugins.agent_offers({"model": "opus"}, "/p")  # the same: not written again
    assert plugins.agent_offers({"effort": "high"}, "/q") == {"/p": {"model": "opus"}, "/q": {"effort": "high"}}
    assert plugins.agent_offers() == {"/p": {"model": "opus"}, "/q": {"effort": "high"}}


def test_offers_that_cannot_be_kept_or_read_are_said_and_none(monkeypatch, records_here, capsys):
    def unanswered(self, *a, **k):
        raise Error("failed", "the sandbox service does not answer")
    monkeypatch.setattr(records_here, "_ask", unanswered)
    assert plugins.agent_offers({"model": "opus"}, "/p") == {} == plugins.agent_offers()
    said = capsys.readouterr().err
    assert "cannot be kept: the sandbox service does not answer" in said and "cannot be read" in said


def test_a_runs_items_are_its_sessions_and_those_on_the_branch_it_works_on_wherever_its_plugins_listed_them():
    """GH-16, PLG-67: a session item naming the run, and run and section items on its branch (its
    record's), each once; an item naming the run but on no branch of its is none of its."""
    said = {"session_items": [{"run_id": "r1", "ref": "s"}, {"run_id": "r2", "ref": "other"}],
            "run_items": [{"branch": "b1", "ref": "r", "url": "u"}, {"run_id": "r1", "ref": "tied"}, {"branch": "b2"}],
            "lists": [{"items": [{"branch": "b1", "ref": "l"}, {"branch": "b1", "ref": "again", "url": "u"}, {"ref": "none"}]}]}
    assert [i["ref"] for i in plugins.run_items(said, "r1", "b1")] == ["r", "l", "s"]
    assert plugins.run_items(said, None, "") == [] and plugins.run_items({}, "r1", "b1") == []
    assert [i["ref"] for i in plugins.run_items(said, "r9", "b1")] == ["r", "l"]


def test_deleting_tidies_up_only_what_a_plugin_offered_for_that_run(polling):
    """offers(): the run's items with an on_delete, none while another session of the run is
    listed; tidy(): has the polling service run the action (POLL-18) for those of them the page's
    user said yes to, and says what failed."""
    close = lambda n: {"plugin": "github-auth", "action": "close-pr", "arg": n}  # noqa: E731
    state.described["/p"] = {"lists": [], "run_items": [
        {"ref": "#3", "url": "u3", "branch": "feat/x", "on_delete": close("3")},
        {"title": "PR 9", "url": "u9", "branch": "feat/x", "on_delete": close("9")},
        {"ref": "#2", "url": "u2", "branch": "feat/x"},                          # merged: nothing to do
        {"ref": "#4", "url": "u4", "branch": "feat/y", "on_delete": close("4")},  # another run's branch
        {"ref": "#5", "url": "u5", "branch": "feat/x", "on_delete": "junk"},
    ]}
    on = lambda rec: "feat/x"  # noqa: E731  the branch its run's record keeps (SET-82)
    s, other = NS(project="/p", run_id="0a1b2c", worked_on=on), NS(project="/p", run_id="0a1b2c", worked_on=on)
    state.sessions.update(a=s, b=other)
    assert plugins.offers(s) == []  # the run goes on in its other session
    del state.sessions["b"]
    offered = plugins.offers(s)
    assert [i["url"] for i in offered] == ["u3", "u9"]
    assert plugins.tidy(s, ["u3", "u4", "u2"], offered) == []  # only #3: u4 is not this run's, u2 offers nothing
    assert polling.asked == [("action", "/p", "github-auth", "close-pr", "3")]
    polling.answers["action"] = {"done": False, "message": "gh pr close: gone"}
    assert plugins.tidy(s, ["u3", "u9"], offered) == ["#3: gh pr close: gone", "PR 9: gh pr close: gone"]
    polling.answers["action"] = {"done": False}
    assert plugins.tidy(s, ["u3"], offered) == ["#3: its action failed"]
    for error in (plugins.views.Failed("the polling service: gone"), ValueError("Plugin 'github-auth' is not enabled for project '/p'.")):
        polling.answers["action"] = error
        assert plugins.tidy(s, ["u3"], offered) == [f"#3: {error}"]


def test_a_plugin_pys_live_items_come_in_the_view():
    """A plugin.py's source returns its live items (PLG-23): the run's alone; a file's path (what a
    bash web.sh's web_live_items named) is read no more."""
    demo = {"run_id": "0a1b2c", "url": "http://{host}:3000/", "title": "Demo"}
    state.described["/p"] = {"lists": [], "live": [demo, {"run_id": "ffffff", "url": "x", "title": "X"}, "/etc/passwd", 3]}
    assert plugins.live_items("/p", "0a1b2c") == [demo]
    assert plugins.live_items("/p", None) == [] and plugins.live_items("/q", "0a1b2c") == []


def test_an_item_may_name_an_icon_the_page_draws(tmp_path):
    """gcp-vm's VM: {"icon": "vm"}; a name the page lacks still fits, drawn without one."""
    assert plugins.fits({"url": "https://console", "title": "VM", "icon": "vm"})
    assert plugins.fits({"url": "u", "title": "t", "icon": "unknown"})
    assert not plugins.fits({"url": "u", "title": "t", "icon": 3})


def test_a_runs_port_is_published_where_its_live_item_says():
    state.described["/p"] = {"live": [{"run_id": "0a1b2c", "port": 5173, "upstream": ["127.0.0.1", 40001]},
                                      {"run_id": "0a1b2c", "port": 8000}]}
    assert plugins.published("0a1b2c", 5173) == ("127.0.0.1", 40001)
    for run_id, port in (("0a1b2c", 8000), ("0a1b2c", 1), ("ffffff", 5173)):
        with pytest.raises(ValueError, match=f"port {port} of {run_id} is not published"):
            plugins.published(run_id, port)


def test_a_demo_is_up_once_its_server_answers_not_once_its_port_is_published(monkeypatch):
    """Docker takes a published port's connections before the server in the container listens, and
    closes them unanswered: the demo's lamp is lit by an HTTP answer, of any status."""
    def until(item, up):
        for _ in range(100):
            if plugins.answering(item)["up"] == up:
                return True
            time.sleep(0.05)
    monkeypatch.setattr(plugins, "UP_EVERY", 0)
    monkeypatch.setattr(plugins, "_up", {})
    published = socket.create_server(("127.0.0.1", 0))  # takes the connection, says nothing

    def mute():
        while True:
            try:
                published.accept()[0].close()
            except OSError:
                return
    threading.Thread(target=mute, daemon=True).start()
    item = {"run_id": "0a1b2c", "port": 5173, "upstream": ["127.0.0.1", published.getsockname()[1]]}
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
    for item in ({"ref": "#3"}, {"upstream": ["h"]}):  # no upstream: nothing to ask
        assert plugins.answering(item) == item


def test_a_servers_answer_is_taken_for_a_while_and_asked_once_at_a_time(monkeypatch):
    asked = []
    monkeypatch.setattr(plugins, "threading", NS(Thread=lambda target, args, daemon: NS(start=lambda: asked.append(args))))
    monkeypatch.setattr(plugins, "_up", {("h", 1): (time.monotonic(), True)})
    assert plugins.answering({"upstream": ["h", 1]})["up"] is True and asked == []  # fresh
    plugins._up[("h", 1)] = (-1, True)  # being asked
    assert plugins.answering({"upstream": ["h", 1]})["up"] is True and asked == []
    plugins._up[("h", 1)] = (time.monotonic() - plugins.UP_EVERY - 1, True)  # old
    plugins.answering({"upstream": ["h", 1]})
    assert asked == [(("h", 1),)] and plugins._up[("h", 1)] == (-1, True)


def test_a_runs_checkout_is_found_where_a_plugin_says_it_is(tmp_path):
    (tmp_path / "proj-20261112-0a1b2c").mkdir()
    state.described["/proj"] = {"checkout": f"{tmp_path}/*-{{run_id}}"}
    assert plugins.checkout("/proj", "0a1b2c") == str(tmp_path / "proj-20261112-0a1b2c")
    assert plugins.checkout("/proj", "ffffff") is None and plugins.checkout("/proj", None) is None
    assert plugins.checkout("/other", "0a1b2c") is None  # no plugin of that project keeps one


def test_a_plugins_command_runs_in_the_runs_checkout(tmp_path, monkeypatch):
    run = tmp_path / "proj-20261112-0a1b2c"
    run.mkdir()
    state.described["/proj"] = {"checkout": f"{tmp_path}/*-{{run_id}}", "commands": {"p": {"list": ["cat", "said"]}}}
    asked = []

    def run_it(command, cwd, env, **kw):
        asked.append((command, cwd, env["WEB_RUN_ID"]))
        return subprocess.CompletedProcess(command, 0, '[{"path": "a.py"}]')
    monkeypatch.setattr(plugins.subprocess, "run", run_it)
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list") == [{"path": "a.py"}]
    assert asked == [(["cat", "said"], str(run), "0a1b2c")]
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list", "--diff") is None  # no {arg}: takes none
    assert len(asked) == 1  # refused, not run
    assert plugins.plugin_command("/proj", "ffffff", "p", "list") is None  # no checkout of that run here
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "other") is None  # no such command
    assert plugins.plugin_command("/proj", "0a1b2c", "q", "list") is None  # nor plugin
    ran(monkeypatch, stdout="not json")
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list") is None
    ran(monkeypatch, raises=subprocess.TimeoutExpired("cat", 20))
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "list") is None


def test_a_plugins_command_takes_the_pages_arg_only_where_it_declares_one(tmp_path, monkeypatch):
    """The arg is data: one argument in place of the command's last, {arg}; a command without one is
    refused it, and one with it is not run without it."""
    (tmp_path / "proj-20261112-0a1b2c").mkdir()
    state.described["/proj"] = {"checkout": f"{tmp_path}/*-{{run_id}}", "commands": {"p": {"diff": ["show", "--x", "{arg}"]}}}
    asked = []
    monkeypatch.setattr(plugins.subprocess, "run",
                        lambda command, **kw: asked.append(command) or subprocess.CompletedProcess(command, 0, "1"))
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "diff", "-rf x") == 1
    assert asked == [["show", "--x", "-rf x"]]
    assert plugins.plugin_command("/proj", "0a1b2c", "p", "diff") is None and len(asked) == 1


def runs(**projects):
    """Listed sessions: run id → its project."""
    state.sessions.update({f"s{n}": NS(project=p, run_id=r, exit=None) for n, (r, p) in enumerate(projects.items())})


def test_a_plugin_no_project_of_the_run_serves_has_no_server():
    state.described.update({"/p": {"servers": {"p": ["serve"]}, "plugins": ["p"]}, "/q": {"servers": {"q": ["serve"]}, "plugins": ["q"]}})
    runs(a0a0a0="/p")
    with pytest.raises(ValueError, match="the plugin q is not enabled for project /p"):
        plugins.plugin_server("q", "a0a0a0")  # another project's plugin
    with pytest.raises(ValueError, match="no session of run ffffff here"):
        plugins.plugin_server("p", "ffffff")  # no such run listed


def test_WEB_252_a_run_whose_sessions_have_all_ended_gets_no_server(monkeypatch):
    """WEB-252: nothing started for it, whether or not one runs still; one of its sessions running is enough."""
    state.described["/p"] = {"servers": {"p": ["serve"]}}
    monkeypatch.setattr(plugins, "servers", {("p", "a0a0a0"): (NS(poll=lambda: None), "/x/socket/socket")})
    monkeypatch.setattr(plugins.os.path, "exists", lambda path: True)
    state.sessions.update(old=NS(project="/p", run_id="a0a0a0", exit=0), older=NS(project="/p", run_id="a0a0a0", exit=1))
    with pytest.raises(ValueError, match="the session of run a0a0a0 has ended"):
        plugins.plugin_server("p", "a0a0a0")
    state.sessions["now"] = NS(project="/p", run_id="a0a0a0", exit=None)
    assert plugins.plugin_server("p", "a0a0a0") == "/x/socket/socket"


def test_SVC_67_a_page_command_and_a_server_are_handed_the_token_of_their_plugin_of_the_run(monkeypatch):
    """In the environment, the run's id on the services in it; what it is, the driver interface says."""
    monkeypatch.setattr(plugins.plugin_data, "handed", lambda env, plugin, run_id: {"SANDBOX_SERVICE_TOKEN": f"{plugin}@{run_id}"})
    env = plugins.run_env("p", "a0a0a0")
    assert env["SANDBOX_SERVICE_TOKEN"] == "p@a0a0a0" and env["WEB_RUN_ID"] == "a0a0a0" and env["PATH"] == os.environ["PATH"]


@pytest.fixture
def spawn(monkeypatch):
    """subprocess.Popen stood in for: a server that listens (makes its socket) unless told to exit with a code and a word."""
    started = []

    def popen(command, env, stdout, **kw):
        exits, said = (command + [None, ""])[1:3]
        if exits is None:
            Path(env["WEB_SOCKET"]).touch()
        else:
            stdout.write(said.encode())
        proc = NS(command=command, env=env, kw=kw, returncode=exits, poll=lambda: exits)
        started.append(proc)
        return proc
    monkeypatch.setattr(plugins.subprocess, "Popen", popen)
    monkeypatch.setattr(plugins, "servers", {})
    yield started
    for proc in started:
        shutil.rmtree(os.path.dirname(os.path.dirname(proc.env["WEB_SOCKET"])), ignore_errors=True)


def test_a_plugins_server_starts_on_first_use_on_a_socket_of_its_own_for_each_run(spawn):
    state.described["/p"] = {"servers": {"p": ["serve"]}}
    runs(a0a0a0="/p", b1b1b1="/p")
    path = plugins.plugin_server("p", "a0a0a0")
    [proc] = spawn
    assert path == proc.env["WEB_SOCKET"] and path.endswith("/socket/socket")
    assert proc.env["WEB_BASE"] == "/plugins/p/a0a0a0" and proc.env["WEB_RUN_ID"] == "a0a0a0"
    assert os.stat(os.path.dirname(os.path.dirname(path))).st_mode & 0o777 == 0o700 and proc.kw["start_new_session"]
    assert plugins.plugin_server("p", "a0a0a0") == path and len(spawn) == 1  # the same server again
    other = plugins.plugin_server("p", "b1b1b1")  # another run: a server, socket and directory of its own
    assert len(spawn) == 2 and os.path.dirname(other) != os.path.dirname(path)
    assert spawn[1].env["WEB_BASE"] == "/plugins/p/b1b1b1"


def test_a_click_before_the_plugins_part_of_the_view_came_waits_for_it(spawn):
    """#277 review: the page's VS Code button is there before vs-code's source answered (its server
    is declared by it); the request waits for the declaration, then starts the server."""
    state.described["/p"] = {"plugins": ["git-workspace", "p"], "described": True}
    runs(a0a0a0="/p")
    threading.Timer(0.3, lambda: state.described.update({"/p": {**state.described["/p"], "servers": {"p": ["serve"]}}})).start()
    started = time.monotonic()
    path = plugins.plugin_server("p", "a0a0a0")
    assert path == spawn[0].env["WEB_SOCKET"] and 0.2 < time.monotonic() - started < 5


@pytest.mark.parametrize("said", [None, {"lists": [], "described": False}, {"plugins": ["p"], "described": True}])
def test_a_server_not_declared_in_time_is_not_ready_saying_to_try_again(spawn, monkeypatch, said):
    """No view yet, one not described yet, or one without the plugin's part yet: NotReady (503)."""
    monkeypatch.setattr(plugins, "SERVER_WAIT", 0.2)
    if said is not None:
        state.described["/p"] = said
    runs(a0a0a0="/p")
    with pytest.raises(plugins.NotReady, match="p's part of project /p's view has not come yet: try again in a moment"):
        plugins.plugin_server("p", "a0a0a0")
    assert spawn == []


def test_a_running_server_is_reused_whatever_the_view_says_meanwhile(spawn, monkeypatch):
    """#277 review: a view without its declaration (a polling service started anew, its sources not
    in yet) stops no VS Code that runs: its tab's requests still reach it."""
    monkeypatch.setattr(plugins, "SERVER_WAIT", 0)
    state.described["/p"] = {"servers": {"p": ["serve"]}, "plugins": ["p"]}
    runs(a0a0a0="/p")
    path = plugins.plugin_server("p", "a0a0a0")
    state.described["/p"] = {"plugins": ["p"], "lists": []}
    assert plugins.plugin_server("p", "a0a0a0") == path and len(spawn) == 1


def test_a_plugins_server_that_will_not_start_says_what_it_printed(spawn):
    state.described["/p"] = {"servers": {"p": ["serve", 2, "starting\nerror: no such option\n"], "q": ["serve", 1, ""]}}
    runs(a0a0a0="/p")
    with pytest.raises(ValueError, match=r"^p's server exited with 2: error: no such option$"):
        plugins.plugin_server("p", "a0a0a0")
    run_dir = os.path.dirname(os.path.dirname(plugins.servers[("p", "a0a0a0")][1]))
    with pytest.raises(ValueError):  # a second try starts afresh, and clears the failed one away
        plugins.plugin_server("p", "a0a0a0")
    assert not os.path.exists(run_dir) and len(spawn) == 2
    with pytest.raises(ValueError, match=r"^q's server exited with 1$"):
        plugins.plugin_server("q", "a0a0a0")


def test_a_plugins_server_that_never_listens_is_given_up(spawn, monkeypatch):
    monkeypatch.setattr(plugins, "time", NS(sleep=lambda _: None))
    state.described["/p"] = {"servers": {"p": ["serve"]}}
    monkeypatch.setattr(plugins.Path, "touch", lambda self: None)
    runs(a0a0a0="/p")
    with pytest.raises(ValueError, match="p's server did not start listening"):
        plugins.plugin_server("p", "a0a0a0")


def test_a_runs_end_stops_its_servers_and_has_each_remove_what_it_kept(monkeypatch, tmp_path):
    """end_servers(): the run's running servers' process groups stopped and their sockets gone, other
    runs' left running; then each of the project's servers run with WEB_DELETE=1, started or not."""
    state.described["/p"] = {"servers": {"p": ["serve", "a"], "q": ["serve", "b"]}}
    killed, dirs = [], {}
    for key in [("p", "a0a0a0"), ("q", "a0a0a0"), ("p", "b1b1b1")]:
        (tmp_path / "-".join(key) / "socket").mkdir(parents=True)
        dirs[key] = tmp_path / "-".join(key)
    procs = {key: NS(pid=n, wait=lambda timeout=None: 0) for n, key in enumerate(dirs, 100)}
    monkeypatch.setattr(plugins, "servers", {key: (procs[key], f"{dirs[key]}/socket/socket") for key in dirs})
    monkeypatch.setattr(plugins.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    asked = []

    def run(command, env, **kw):
        asked.append((command, env["WEB_RUN_ID"], env["WEB_DELETE"]))
        return subprocess.CompletedProcess(command, 1 if command[-1] == "b" else 0, "", "busy\nstill busy\n")
    monkeypatch.setattr(plugins.subprocess, "run", run)
    assert plugins.end_servers("/p", "a0a0a0") == ["q: still busy"]
    assert killed == [(100, plugins.signal.SIGTERM), (101, plugins.signal.SIGTERM)]
    assert list(plugins.servers) == [("p", "b1b1b1")] and dirs[("p", "b1b1b1")].exists()
    assert not dirs[("p", "a0a0a0")].exists() and not dirs[("q", "a0a0a0")].exists()
    assert asked == [(["serve", "a"], "a0a0a0", "1"), (["serve", "b"], "a0a0a0", "1")]
    asked.clear()
    assert plugins.end_servers("/p", "c2c2c2") == ["q: still busy"]  # none running: each still removes its own
    assert [a[1] for a in asked] == ["c2c2c2", "c2c2c2"]


def test_a_runs_server_that_will_not_stop_is_killed(monkeypatch, tmp_path):
    (tmp_path / "socket").mkdir()
    signals = []

    def wait(timeout=None):
        if timeout:
            raise subprocess.TimeoutExpired("serve", timeout)
    monkeypatch.setattr(plugins, "servers", {("p", "a0a0a0"): (NS(pid=7, wait=wait), f"{tmp_path}/socket/socket")})
    monkeypatch.setattr(plugins.os, "killpg", lambda pid, sig: signals.append(sig))
    assert plugins.end_servers("/gone", "a0a0a0") == []  # a project no longer described: nothing more to run
    assert signals == [plugins.signal.SIGTERM, plugins.signal.SIGKILL] and not tmp_path.exists()
