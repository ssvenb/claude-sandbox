"""src/services/poll/host/daemon.py and client.py: the polling service, with a job command of the
test's own standing for the driver interface's (the service knows no plugin): its API, its
scheduling, its views and its directory (POLL-02..POLL-20, POLL-22, POLL-23, POLL-25)."""
import json
import os
import stat
import sys
import threading
import time

import pytest

from services.poll.host import client as poll_client
from services.poll.host import daemon

# The job command: what it answers is the world file's, each call logged as "kind args… start|end".
FAKE_JOB = r'''
import json, os, sys, time
world = json.load(open(os.environ["FAKE_WORLD"]))
kind, args = sys.argv[1], sys.argv[2:]
log = open(os.environ["FAKE_LOG"], "a")
log.write(" ".join([kind, *args[:3], "start"]) + "\n"); log.flush()
key = "/".join(args[:3]) if kind in ("source", "action") else (args[0] if args else "")
said = world.get(kind, {}) if kind == "paths" else world.get(kind, {}).get(key, {"error": "nothing for " + key})
time.sleep(said.pop("sleep", 0) if isinstance(said, dict) else 0)
if kind == "action" and "ok" in said:
    log.write(f"arg {args[3]}\n")
log.write(" ".join([kind, *args[:3], "end"]) + "\n"); log.flush()
print(json.dumps(said if kind != "paths" else {"ok": said}))
'''


class World:
    """What the fake job answers, and what it was asked."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.file, self.log = tmp / "world.json", tmp / "calls.log"
        self.projects = tmp / "projects"
        self.projects.mkdir()
        self.data = {"paths": {"projects_dir": str(self.projects), "auth_file": str(tmp / "auth.json")},
                     "catalog": {}, "source": {}, "action": {}}
        self.save()

    def save(self):
        self.file.write_text(json.dumps(self.data))

    def project(self, name="p", sources=(("lister", "pulls", 3600),), plugins=None, **more):
        """Project `name`: its file, a catalog with `sources` ((plugin, name, seconds), each answering
        a list item), the plugins listed in `plugins` (default: those of the sources)."""
        (self.projects / f"{name}.json").write_text("{}")
        names = plugins or list(dict.fromkeys(s[0] for s in sources))
        catalog = {"agent": "claude", "repo": "https://x/r", "checkout": "/m/*-{run_id}",
                   "plugins": [{"name": n, "declarations": {}, "filters": [], "notes": [], "actions": ["close"]} for n in names],
                   "sources": [{"plugin": pl, "name": nm, "seconds": sec, "timeout": 2} for pl, nm, sec in sources],
                   "files": {str(self.projects / f"{name}.json"): daemon.signature(str(self.projects / f"{name}.json"))}, **more}
        self.data["catalog"][name] = {"ok": catalog}
        for pl, nm, _ in sources:
            self.answer(name, pl, nm, {"lists": [{"title": nm, "items": [{"title": f"{pl}/{nm}", "url": "u"}]}]})
        self.save()
        return catalog

    def answer(self, project, plugin, source, part=None, error=None, sleep=0):
        said = {"ok": part} if error is None else {"error": error}
        self.data["source"][f"{project}/{plugin}/{source}"] = {**said, "sleep": sleep}
        self.save()

    def calls(self, kind="source", what="start"):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [line for line in lines if line.startswith(kind + " ") and line.endswith(" " + what)]


@pytest.fixture
def world(short_tmp, monkeypatch):
    w = World(short_tmp)
    job = short_tmp / "job.py"
    job.write_text(FAKE_JOB)
    monkeypatch.setenv("FAKE_WORLD", str(w.file))
    monkeypatch.setenv("FAKE_LOG", str(w.log))
    w.job = [sys.executable, str(job)]
    return w


@pytest.fixture
def service(world, monkeypatch):
    """`service(idle=None)`: the service in this process, serving world's projects; .client() a
    client of it."""
    monkeypatch.setattr(daemon, "GRACE", 0.5)
    monkeypatch.setattr(daemon, "TICK", 0.1)
    started = []

    def start(idle=None):
        folder = world.tmp / "poll"
        fd = daemon.open_dir(folder, create=True)
        try:
            d = daemon.Daemon(folder, fd, daemon.Jobs(world.job), world.data["paths"], idle=idle)
        finally:
            os.close(fd)
        d.thread = threading.Thread(target=d.serve, daemon=True)
        d.thread.start()
        d.client = lambda **hello: poll_client.Client(folder, spawn=False, hello={**world.data["paths"], **hello})
        started.append(d)
        return d
    yield start
    for d in started:
        d.close()


def until(check, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (value := check()):
            return value
        time.sleep(0.05)
    raise AssertionError("never came to be")


# --- hello ----------------------------------------------------------------------------------------

def test_a_client_of_another_projects_directory_or_authentications_file_is_refused_naming_both(service, world):
    """POLL-22."""
    d = service()
    with pytest.raises(daemon.Refused, match=f"its projects directory is /elsewhere, this polling service's {world.projects}"):
        d.client(projects_dir="/elsewhere").get("p")
    with pytest.raises(daemon.Refused, match=f"its authentications file is /a.json, this polling service's {world.tmp}/auth.json"):
        d.client(auth_file="/a.json").get("p")


def test_a_connection_says_hello_first(service, world):
    import socket
    d = service()
    world.project()
    conn = socket.socket(socket.AF_UNIX)
    conn.connect(str(world.tmp / "poll" / daemon.SOCKET))
    conn.sendall(b'{"v": 1, "op": "get", "args": {"project": "p"}}\n')
    reader = conn.makefile("rb")
    assert json.loads(reader.readline())["error"]["kind"] == "Refused" and reader.readline() == b""
    conn.close()
    assert world.calls("catalog") == []


# --- views ----------------------------------------------------------------------------------------

def test_a_project_is_not_described_until_a_source_answers_and_get_never_waits(service, world):
    """POLL-03, POLL-14, POLL-15: the first ask starts its polling; the view as it is is answered at once."""
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=1.5)
    began = time.monotonic()
    view = d.client().get("p")
    assert time.monotonic() - began < 1
    assert view["described"] is False and view["notes"] == [daemon.NOT_DESCRIBED]
    view = until(lambda: (v := d.client().get("p"))["described"] and v)
    assert view["notes"] == [] and view["plugins"] == ["lister"] and view["agent"] == "claude"
    assert view["repo"] == "https://x/r" and view["checkout"] == "/m/*-{run_id}"


def test_the_view_is_composed_in_the_catalogs_order_with_its_filters_and_pushed_to_subscribers(service, world):
    """POLL-13, POLL-16: each plugin's part in the catalog's order, a later plugin's map applied to
    the earlier's items alone (compose.py); a bash part's recorded filters too; every change pushed."""
    d = service()
    catalog = world.project(sources=(("a", "s", 3600), ("b", "web.sh", 3600)))
    catalog["plugins"][1]["declarations"] = {"commands": {"b": {"c": ["x"]}}}
    world.data["catalog"]["p"] = {"ok": catalog}
    world.answer("p", "b", "web.sh", {"lists": [{"title": "B", "items": [{"title": "t", "url": "u"}]}],
                                      "filters": [["map", ". + {mapped: true}"]]})
    held = d.client().hold()
    first = held.subscribe("p")
    assert first["described"] is False
    pushes = iter(held)
    view = until(lambda: (m := next(pushes))["view"]["described"] and len(m["view"]["lists"]) == 2 and m["view"])
    assert view["lists"] == [{"title": "s", "items": [{"title": "a/s", "url": "u", "mapped": True}]},
                             {"title": "B", "items": [{"title": "t", "url": "u"}]}]
    assert view["commands"] == {"b": {"c": ["x"]}}
    held.close()


def test_a_failed_call_keeps_the_last_result_and_says_why(service, world):
    """POLL-12."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    assert c.get("p")["lists"][0]["title"] == "pulls"
    world.answer("p", "lister", "pulls", error="rate limited")
    c.refresh("p")
    view = c.get("p")
    assert view["lists"][0]["title"] == "pulls" and view["described"] is True
    assert view["notes"] == ["Plugin 'lister': source 'pulls': rate limited"]
    world.answer("p", "lister", "pulls", {"lists": []})
    c.refresh("p")
    assert c.get("p")["notes"] == [] and c.get("p")["lists"] == []


def test_a_call_past_its_timeout_is_killed_and_said(service, world):
    """POLL-11, POLL-12: the job held to its source's timeout (2 s), killed here GRACE after."""
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=30)
    began = time.monotonic()
    d.client().refresh("p")
    assert time.monotonic() - began < 6
    assert d.client().get("p")["notes"][0] == "Plugin 'lister': source 'pulls': timed out after 2 s"
    assert world.calls("source", "end") == []


def test_a_catalog_that_fails_is_said_and_tried_again_once_its_file_changes(service, world):
    d = service()
    world.project()
    world.data["catalog"]["p"] = {"error": "Project config is not JSON"}
    world.save()
    c = d.client()
    with pytest.raises(ValueError, match="Project 'p': Project config is not JSON"):
        c.refresh("p")
    assert c.get("p")["notes"] == ["Project 'p': Project config is not JSON"]
    time.sleep(0.05)
    world.project()  # its file written anew, its catalog fine again
    until(lambda: c.get("p")["described"])


# --- scheduling -----------------------------------------------------------------------------------

def test_one_call_of_a_source_at_a_time_and_refresh_answers_once_its_call_ended(service, world):
    """POLL-09, POLL-17: refreshes asked together each wait for a call that started after they
    asked, and no two calls of the source overlap."""
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=0.5)
    c = d.client()
    c.get("p")
    threads = [threading.Thread(target=d.client().refresh, args=("p",)) for _ in range(3)]
    began = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert time.monotonic() - began >= 0.5
    calls = [line for line in world.log.read_text().splitlines() if line.startswith("source ")]
    assert calls == ["source p lister pulls start", "source p lister pulls end"] * (len(calls) // 2)
    assert 2 <= len(calls) // 2 <= 3


def test_a_want_runs_a_source_more_often_while_its_connection_is_open(service, world):
    """POLL-06..POLL-08: the shortest of the source's interval and the open wants'; below 2 s is 2 s."""
    assert daemon.clamp(0.1) == 2 and daemon.clamp(10 ** 6) == 3600 and daemon.clamp(5) == 5
    with pytest.raises(ValueError):
        daemon.clamp("5")
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    held = d.client().hold()
    assert held.want("p", seconds=0.1) == {}
    until(lambda: len(world.calls()) >= 2, timeout=8)
    began = time.monotonic()
    until(lambda: len(world.calls()) >= 3, timeout=8)
    assert time.monotonic() - began >= 1.7  # 2 s apart, not 0.1 s (give or take a job's start)
    held.close()
    time.sleep(0.3)
    n = len(world.calls())
    time.sleep(2.5)
    assert len(world.calls()) == n  # the want went with its connection: 3600 s again


def test_a_want_of_a_source_alone_and_one_of_no_interval(service, world):
    d = service()
    world.project(sources=(("lister", "pulls", 3600), ("lister", "issues", 3600)))
    c = d.client()
    c.refresh("p")
    held = d.client().hold()
    held.want("p", plugin="lister", source="issues", seconds=2)
    held.want("p")  # the sources' own intervals: changes nothing
    until(lambda: len([x for x in world.calls() if "issues" in x]) >= 2, timeout=6)
    assert len([x for x in world.calls() if "pulls" in x]) == 1
    with pytest.raises(ValueError, match="No source 'nope' of plugin 'lister' in project 'p'"):
        held.want("p", plugin="lister", source="nope")
    with pytest.raises(ValueError, match="Plugin 'other' is not enabled for project 'p'"):
        held.want("p", plugin="other")
    held.close()


def test_the_catalog_is_run_again_before_the_next_call_once_the_projects_file_changed(service, world):
    """POLL-05: a source added to the project is called; one gone is out of the view."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    assert len(world.calls("catalog")) == 1
    time.sleep(0.05)
    world.project(sources=(("other", "branches", 3600),))  # its file rewritten, its catalog another
    c.refresh("p")
    assert len(world.calls("catalog")) == 2
    assert [s["title"] for s in c.get("p")["lists"]] == ["branches"] and c.get("p")["plugins"] == ["other"]


def test_a_project_whose_file_is_gone_is_no_longer_polled(service, world):
    """POLL-03: its subscribers are told; it is no project to ask about any more."""
    d = service()
    world.project()
    held = d.client().hold()
    held.subscribe("p")
    (world.projects / "p.json").unlink()
    assert until(lambda: next(m for m in held if "gone" in m)) == {"project": "p", "gone": True}
    with pytest.raises(ValueError, match=f"no project 'p' in {world.projects}"):
        d.client().get("p")
    held.close()


@pytest.mark.parametrize("name", ["../p", ".hidden", "", "a/b", 7])
def test_only_a_project_of_its_projects_directory_is_taken(service, world, name):
    """POLL-25."""
    d = service()
    (world.tmp / "p.json").write_text("{}")
    with pytest.raises(ValueError):
        d.client().get(name)


# --- actions --------------------------------------------------------------------------------------

def test_an_action_is_run_answered_and_its_plugins_sources_refreshed(service, world):
    """POLL-18, POLL-19, POLL-25: the argument goes to the job as it is."""
    d = service()
    world.project(sources=(("lister", "pulls", 3600), ("other", "s", 3600)))
    world.data["catalog"]["p"]["ok"]["plugins"][1]["actions"] = None  # a bash web.sh: whatever it says
    world.data["action"] = {"p/lister/close": {"ok": {}}, "p/other/sweep": {"error": "it did not"}}
    world.save()
    c = d.client()
    c.refresh("p")
    assert c.action("p", "lister", "close", "--7 $(x)") == {"done": True, "message": ""}
    assert "arg --7 $(x)" in world.log.read_text()
    until(lambda: len([x for x in world.calls() if "lister" in x]) == 2)
    assert c.action("p", "other", "sweep", "") == {"done": False, "message": "it did not"}
    with pytest.raises(ValueError, match="Plugin 'lister' registered no action 'merge'."):
        c.action("p", "lister", "merge", "7")
    with pytest.raises(ValueError, match="Plugin 'nope' is not enabled for project 'p'."):
        c.action("p", "nope", "close", "7")
    with pytest.raises(ValueError, match="an action's argument is a string"):
        c.call("action", project="p", plugin="lister", name="close", arg=["-rf"])


# --- the service ----------------------------------------------------------------------------------

def test_it_leaves_once_no_client_was_connected_for_its_idle_time(service, world):
    """POLL-02: a held connection keeps it; its closing starts the count."""
    d = service(idle=0.5)
    world.project()
    held = d.client().hold()
    time.sleep(1.5)
    assert d.thread.is_alive()
    held.close()
    d.thread.join(5)
    assert not d.thread.is_alive() and not (world.tmp / "poll" / daemon.SOCKET).exists()


def test_a_service_started_anew_knows_no_view(service, world):
    """POLL-20."""
    d = service()
    world.project()
    d.client().refresh("p")
    d.close()
    d = service()
    assert d.client().get("p")["described"] is False


@pytest.mark.parametrize("make, message", [
    (lambda f: (f.parent / "real").mkdir(mode=0o700) or f.symlink_to(f.parent / "real"), "is a symbolic link"),
    (lambda f: f.mkdir(mode=0o755) or f.chmod(0o755), "is open to others \\(mode 0755\\)"),
    (lambda f: f.mkdir(mode=0o700) or f.chmod(0o710), "is open to others \\(mode 0710\\)"),
    (lambda f: f.write_text(""), "is not a directory"),
])
def test_its_directory_is_refused_unless_only_the_user_can_reach_it(short_tmp, make, message):
    """POLL-23."""
    folder = short_tmp / "poll"
    make(folder)
    with pytest.raises(daemon.Refused, match=message):
        daemon.open_dir(folder, create=True)


def test_a_directory_not_the_users_own_is_refused(short_tmp, monkeypatch):
    folder = short_tmp / "poll"
    folder.mkdir(mode=0o700)
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(daemon.Refused, match=f"{folder} is not yours"):
        daemon.open_dir(folder)


def test_a_missing_directory_is_made_for_the_user_alone(short_tmp):
    folder = short_tmp / "state/claude-sandbox/poll"
    os.close(daemon.open_dir(folder, create=True))
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert daemon.state_dir({"HOME": "/h"}) == daemon.Path("/h/.local/state/claude-sandbox/poll")
