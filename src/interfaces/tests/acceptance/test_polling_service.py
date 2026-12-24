"""Acceptance tests of REQUIREMENTS.md › Polling service (POLL-03..POLL-30), the polling service's part
of › Plugins › The plugin interface (PLG-14, PLG-17, PLG-24, PLG-26, PLG-31, PLG-32, PLG-40, PLG-50, PLG-51,
PLG-67: no tie filter), POLL-39 (each source's last call said),
› The plugin interface › The provider interface (PLG-55..PLG-62; the operations a provider's manifest
declares, PLG-68), › Services › The client half (SVC-85, as `views.hold()` has it)
and SECURITY.md › Polling service (POLL-22, SEC-44..SEC-46). Part 4's POLL-01, POLL-10, POLL-23 and
POLL-31..POLL-38: src/services/tests/acceptance/test_poll_service.py.

Through the polling service as a driver reaches it: the driver interface's client (views.connect()),
on HOME's daemon started as its unit starts it where the checkout has the unit (POLL-01; else the
client starts it of its own process with the driver interface's job command, as before), and its
requests (`get`, `subscribe`, `want`, `refresh`, `action`); the plugins are plugin.py ones of the
test's own beside the repo's, enabled in project "project"'s configuration. What a plugin's code
did, it writes to a folder of the test's (`marks`)."""
import json
import os
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO
from acceptance.services import address_of, host_environment, needs_services, token

from interfaces.driver.host import views

PRELUDE = '''
import json, os, pathlib, subprocess, time
MARKS = pathlib.Path({marks!r})
def mark(what):
    with open(MARKS / "log", "a") as f:
        f.write(str(what) + "\\n")
def said(name, default=None):
    p = MARKS / name
    return json.loads(p.read_text()) if p.exists() else default
def item(title):
    return {{"lists": [{{"title": "s", "items": [{{"title": title, "url": "https://x/" + title}}]}}]}}
'''

# A plugin whose source `s` (interval 3600 unless said) answers what the file `<plugin>.json` in the
# marks folder holds (an item titled "<plugin>-0" where there is none), and logs each call.
LISTER = '''
def s(view):
    mark("call {name} " + str(os.getpid()))
    answer = said("{name}.json", item("{name}-0"))
    if answer == "fail":
        raise RuntimeError("{name} broke")
    if isinstance(answer, dict) and "sleep" in answer:
        time.sleep(answer["sleep"])
        answer = item("{name}-slept")
    return answer
def register(api):
    api.source("s", {seconds}, s)
'''


def titles(view):
    return [i["title"] for section in view.get("lists", []) for i in section.get("items", [])]


def until(check, timeout=15.0, every=0.1):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = check()
        if last:
            return last
        time.sleep(every)
    raise AssertionError(f"never came to be (last: {last!r})")


def as_unit() -> bool:
    """Whether the checkout has the polling service as a systemd user unit (POLL-01, part 4 of the
    services' redesign): then HOME's daemon, which the services' autouse fixture starts as its unit
    does (acceptance/services.py), serves the driver interface's client, which starts none (SVC-08);
    else the client starts one of its own process, as before."""
    return (REPO / "src/services/poll/service.json").is_file()


@pytest.fixture
def poll(sb, short_tmp, monkeypatch, credentials_service):
    """`.plugin(name, code, priority)` a plugin.py plugin (its code after PRELUDE, formatted with
    `marks`); `.lister(name, seconds)` a LISTER; `.start(plugins=[…], **config)` the project's
    configuration with those plugins enabled and a client of the polling service (started on its
    first ask); `.answer(plugin, part)` what a LISTER answers next; `.calls(plugin)` the pids of its
    source's calls so far; `.log()` every line the plugins' code marked."""
    needs_services()
    # The shipped plugins and the test's, the plugins of a checkout of the test's own: the polling
    # service's jobs run plugin code only from the checkout they run from (SEC-28).
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in (REPO / "plugins").iterdir():
        if (p / "plugin.json").is_file():
            shutil.copytree(p, root / p.name, ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
    made = sb.own_checkout(plugins_dir=root)
    if credentials_service is not None:  # HOME's services run from the test's checkout (SEC-28)
        credentials_service.root = made.root
    marks = sb.tmp / "marks"
    marks.mkdir()
    # The settings directory (SET-31): projects/project.json, auth.json, and where sb.config writes the
    # sandbox's own files; the service's and every client's alike.
    sb.env.update(SANDBOX_SETTINGS_DIR=str(sb.tmp), SANDBOX_POLL_IDLE="30", TMPDIR=str(short_tmp))
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    started = []

    class Poll:
        folder = short_tmp / "poll"
        project = "project"

        @staticmethod
        def plugin(name, code, priority=50, files=None, scope="group"):
            (root / name).mkdir()
            (root / name / "plugin.json").write_text(json.dumps({"title": name, "priority": priority, "scope": scope}))
            (root / name / "plugin.py").write_text(PRELUDE.format(marks=str(marks)) + code)
            for f, text in (files or {}).items():
                (root / name / f).write_text(text)
                (root / name / f).chmod(0o755)

        @staticmethod
        def lister(name, seconds=3600, priority=50, scope="group"):
            Poll.plugin(name, LISTER.format(name=name, seconds=seconds), priority, scope=scope)

        @staticmethod
        def settings():
            """The settings directory the service and its clients are of (SET-31)."""
            return Path(sb.env["SANDBOX_SETTINGS_DIR"])

        @staticmethod
        def project_file():
            """Project "project"'s file: projects/project.json in the settings directory."""
            return Poll.settings() / "projects" / f"{Poll.project}.json"

        @staticmethod
        def configure(plugins=(), **config):
            """`plugins`: names to enable, or the configuration's `plugins` section itself. The
            project's file (as sb.config writes it) in the settings directory's projects/, and an
            empty auth.json beside it."""
            section = plugins if isinstance(plugins, dict) else {p: {"enabled": True} for p in plugins}
            written = sb.config({"plugins": section, **config})
            Poll.project_file().parent.mkdir(parents=True, exist_ok=True)
            Poll.project_file().write_text(written.read_text())
            auth = Poll.settings() / "auth.json"
            if not auth.exists():
                auth.write_text("{}")
                auth.chmod(0o600)
            return Poll.project_file()

        @staticmethod
        def start(plugins=(), **config):
            Poll.configure(plugins, **config)
            for name, value in sb._env({}).items():
                monkeypatch.setenv(name, value)
            host_environment(sb.home, sb._env({}))
            if credentials_service is not None:
                # HOME's polling daemon and the user's job executor started again now, as their units start them: with
                # the environment the test made by now and the environment file just written, whose settings directory
                # they go by (INST-90, POLL-22), and with whose, the executor's, the jobs run (POLL-21).
                credentials_service.polling_again(dict(os.environ))
            c = views.connect()
            started.append(c)
            return c

        @staticmethod
        def answer(plugin, part):
            (marks / f"{plugin}.json").write_text(json.dumps(part))

        @staticmethod
        def log():
            f = marks / "log"
            return f.read_text().splitlines() if f.exists() else []

        @staticmethod
        def calls(plugin):
            return [line.split()[2] for line in Poll.log() if line.startswith(f"call {plugin} ")]

    Poll.marks, Poll.root, Poll.sb = marks, root, sb
    yield Poll  # HOME's daemon, stopped with the test by the services' autouse fixture


def gone(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return True
    return state == "Z"


def ended(reader) -> bool:
    """Whether the service ended the connection: nothing more comes, or it was reset."""
    try:
        return reader.readline() == b""
    except ConnectionResetError:
        return True


# --- POLL-03, POLL-27: what is polled, and until when -----------------------------------------------

@pytest.mark.parametrize("first", ["get", "subscribe", "want", "refresh", "action"])
def test_POLL_03_a_projects_sources_are_called_from_a_clients_first_ask(poll, first):
    """POLL-03: whichever of `get`, `subscribe`, `want`, `refresh`, `action` first asks about the
    project, its catalog is made and its source called once it is in, without any other ask."""
    poll.plugin("a", LISTER.format(name="a", seconds=3600) + '''
def close(view, arg):
    mark("acted")
def register(api, _register=register):
    _register(api)
    api.action("close", close)
''')
    c = poll.start(["a"])
    if first == "get":
        c.get(poll.project)
    elif first == "subscribe":
        c.hold().subscribe(poll.project)
    elif first == "want":
        c.hold().want(poll.project)
    elif first == "refresh":
        c.refresh(poll.project)
    else:
        c.action(poll.project, "a", "close", "x")
    until(lambda: poll.calls("a"))
    assert "a-0" in titles(until(lambda: (v := c.get(poll.project)) and "a-0" in titles(v) and v))


def test_POLL_03_its_sources_are_called_again_at_their_interval_until_its_file_is_gone(poll):
    """POLL-03: from then on at the source's interval (2 s here), until the project's file is gone."""
    poll.lister("a", seconds=2)
    c = poll.start(["a"])
    c.get(poll.project)
    until(lambda: len(poll.calls("a")) >= 3, timeout=12)
    poll.project_file().unlink()
    time.sleep(2)  # a call already started may end
    before = len(poll.calls("a"))
    time.sleep(5)
    assert len(poll.calls("a")) == before, "the project's source is still called after its file is gone"


def test_POLL_27_a_subscriber_is_told_once_the_projects_file_is_gone(poll):
    """POLL-27: the project's view dropped, each subscriber told the project is gone; asked again,
    it is no project of the service's."""
    poll.lister("a")
    c = poll.start(["a"])
    held = c.hold()
    held.subscribe(poll.project)
    poll.project_file().unlink()
    gone_push = None
    for push in held:
        if push.get("project") == poll.project and push.get("gone"):
            gone_push = push
            break
    assert gone_push == {"project": poll.project, "gone": True}
    with pytest.raises(ValueError):
        c.get(poll.project)


# --- POLL-05: the catalog made anew when its files change ---------------------------------------------

@pytest.mark.parametrize("which", ["project", "group", "machine"])
def test_POLL_05_a_change_to_the_projects_group_or_machine_settings_makes_the_catalog_anew(poll, which):
    """POLL-05: plugin b switched on in the project's file, its group's settings or this machine's
    settings after the first view (b's switch of the scope of that file): the next view has b's
    source's part."""
    poll.lister("a")
    poll.lister("b", scope={"project": "project", "group": "group", "machine": "system"}[which])
    c = poll.start(["a"])
    assert "a-0" in titles(c.refresh(poll.project))
    settings = poll.settings()
    file = {"project": poll.project_file(), "group": settings / "groups/test.json", "machine": settings / "settings.json"}[which]
    data = json.loads(file.read_text())
    data.setdefault("plugins", {})["b"] = {"enabled": True}
    file.write_text(json.dumps(data))
    view = until(lambda: (v := c.refresh(poll.project)) and "b" in v.get("plugins", []) and v, timeout=20)
    assert "b-0" in titles(view)


# --- POLL-06: wants -----------------------------------------------------------------------------

def rate(poll, plugin, seconds=5.0):
    """How many calls of `plugin`'s source start within `seconds` from now."""
    before = len(poll.calls(plugin))
    time.sleep(seconds)
    return len(poll.calls(plugin)) - before


def test_POLL_06_a_want_with_an_interval_calls_the_sources_it_names_that_often(poll):
    """POLL-06: a want naming plugin a and 2 s calls a's source (its own interval 3600 s) every 2 s;
    plugin b's source, which the want does not name, keeps its own interval."""
    poll.lister("a")
    poll.lister("b")
    c = poll.start(["a", "b"])
    c.refresh(poll.project)
    held = c.hold()
    held.want(poll.project, plugin="a", seconds=2)
    assert rate(poll, "a", 7) >= 2, poll.log()
    assert rate(poll, "b", 0.1) == 0 and len(poll.calls("b")) == 1, poll.log()


def test_POLL_06_a_want_naming_a_source_alone_names_the_sources_of_that_name(poll):
    """POLL-06: a want naming source `s` alone names every plugin's source `s`; one naming another
    source name, none of them."""
    poll.lister("a")
    poll.lister("b")
    c = poll.start(["a", "b"])
    c.refresh(poll.project)
    held = c.hold()
    held.want(poll.project, source="s", seconds=2)
    time.sleep(7)
    assert len(poll.calls("a")) >= 3 and len(poll.calls("b")) >= 3, poll.log()


def test_POLL_06_a_want_naming_neither_wants_every_source_and_one_without_an_interval_leaves_theirs(poll):
    """POLL-06: a want naming no plugin and no source names all of the project's sources; with no
    interval each keeps its own (a's 2 s, b's 3600 s); with 2 s, both are called every 2 s."""
    poll.lister("a", seconds=2)
    poll.lister("b")
    c = poll.start(["a", "b"])
    c.refresh(poll.project)
    held = c.hold()
    held.want(poll.project)
    assert rate(poll, "a", 5) >= 2 and rate(poll, "b", 0.1) == 0, poll.log()
    other = c.hold()
    other.want(poll.project, seconds=2)
    assert rate(poll, "b", 7) >= 2, poll.log()
    other.close()  # POLL-07: the want ends with its connection
    time.sleep(3)
    assert rate(poll, "b", 5) == 0, poll.log()


# --- POLL-11: killed with what it started (POLL-10's job workers: src/services/tests/acceptance/test_poll_service.py)

def test_POLL_11_a_catalog_past_30_s_is_killed_with_every_process_it_started(poll):
    """POLL-11, POLL-30: a register that started a process and never ends: within 30 s (and the
    service's grace) the catalog's process and the one it started are gone, and the view says why,
    naming the project."""
    poll.plugin("a", '''
def register(api):
    child = subprocess.Popen(["sleep", "300"], start_new_session=True)
    mark("child " + str(child.pid))
    time.sleep(300)
''')
    c = poll.start(["a"])
    c.get(poll.project)
    child = int(until(lambda: next((line.split()[1] for line in poll.log() if line.startswith("child ")), None)))
    view = until(lambda: (v := c.get(poll.project)) and any("project" in n for n in v["notes"] if "not described" not in n.lower()) and v,
                 timeout=60, every=1)
    until(lambda: gone(child), timeout=10)
    assert any("'project'" in n for n in view["notes"]), view["notes"]


# --- POLL-12: a failed call ----------------------------------------------------------------------

@pytest.mark.parametrize("failure, why", [("fail", "a broke"), (42, "int")], ids=["raises", "no-part"])
def test_POLL_12_a_failed_call_keeps_the_last_result_with_a_note_until_a_later_call_answers(poll, failure, why):
    """POLL-12: a source whose call raises, or answers no part of a view (42), keeps its last result
    in the view, with a note naming the plugin, the source and why; the note goes once it answers."""
    poll.lister("a")
    c = poll.start(["a"])
    assert "a-0" in titles(c.refresh(poll.project))
    poll.answer("a", failure)
    view = c.refresh(poll.project)
    assert "a-0" in titles(view), f"the last result is gone: {view}"
    noted = [n for n in view["notes"] if "'a'" in n and "'s'" in n]
    assert noted and why in noted[0], view["notes"]
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-1", "url": "https://x/1"}]}]})
    view = c.refresh(poll.project)
    assert titles(view) == ["a-1"] and not [n for n in view["notes"] if "'a'" in n], view


# --- POLL-13: the view -------------------------------------------------------------------------------

def test_POLL_13_the_view_is_composed_in_priority_order_with_the_projects_agent_plugins_repo_and_declarations(poll):
    """POLL-13: parts in plugin priority order, ties by name (z at 10, then b and c at 20); the
    project's agent, enabled plugins, repo and a plugin's declarations (its page command)."""
    poll.lister("c", priority=20)
    poll.lister("b", priority=20)
    poll.plugin("z", LISTER.format(name="z", seconds=3600) + '''
def register(api, _register=register):
    _register(api)
    api.command("files", ["tool.py"])
''', priority=10)
    c = poll.start(plugins={"b": {"enabled": True}, "c": {"enabled": True}, "z": {"enabled": True}},
                   repo="https://github.com/o/r")  # the project file's own repo (CFG-04)
    view = c.refresh(poll.project)
    assert titles(view) == ["z-0", "b-0", "c-0"], view
    assert [p for p in view["plugins"] if p in ("b", "c", "z")] == ["z", "b", "c"]
    assert view["agent"] == "claude" and view["repo"] == "https://github.com/o/r"
    assert view["commands"]["z"]["files"][0].endswith("tool.py"), view.get("commands")


# --- POLL-15: not described yet ----------------------------------------------------------------------

def test_POLL_15_a_view_says_not_described_yet_until_its_catalog_is_in_and_a_source_answered(poll):
    """POLL-15: while the catalog is being made (register takes 3 s), and while the project's one
    source has not answered (its first call takes 4 s), the view says it is not described yet."""
    poll.plugin("a", LISTER.format(name="a", seconds=3600) + '''
def register(api, _register=register):
    time.sleep(3)
    _register(api)
''')
    poll.answer("a", {"sleep": 4})
    c = poll.start(["a"])
    first = c.get(poll.project)
    assert first.get("described") is False and any("not described" in n.lower() for n in first["notes"]), first
    until(lambda: poll.calls("a"), timeout=15)
    during = c.get(poll.project)
    assert during.get("described") is False and any("not described" in n.lower() for n in during["notes"]), during
    done = until(lambda: (v := c.get(poll.project)) and v.get("described") and v, timeout=15)
    assert not any("not described" in n.lower() for n in done["notes"])


def test_POLL_15_a_project_without_sources_is_described_once_its_catalog_is_in(poll):
    """POLL-15: a project whose plugins have no source is described as soon as its catalog is in."""
    poll.plugin("a", "def register(api):\n    api.command('x', ['tool.py'])\n")
    c = poll.start(["a"])
    view = until(lambda: (v := c.get(poll.project)) and v.get("plugins") and v)
    assert view.get("described") is not False and not any("not described" in n.lower() for n in view["notes"]), view


# --- POLL-16: subscriptions --------------------------------------------------------------------------

def test_POLL_16_a_subscriber_gets_the_view_then_each_change(poll):
    """POLL-16: `subscribe` answers the view as last composed, then each view that changes is sent."""
    poll.lister("a", seconds=2)
    c = poll.start(["a"])
    assert "a-0" in titles(c.refresh(poll.project))
    held = c.hold()
    now = held.subscribe(poll.project)
    assert "a-0" in titles(now)
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-new", "url": "https://x/n"}]}]})
    deadline = time.monotonic() + 15
    for push in held:
        if push.get("project") == poll.project and "a-new" in titles(push.get("view") or {}):
            break
        assert time.monotonic() < deadline, "no change was sent"
    held.close()


# --- POLL-17, POLL-29: refresh -------------------------------------------------------------------------

def test_POLL_17_a_refresh_calls_its_sources_at_once_and_answers_the_view_composed_from_them(poll):
    """POLL-17: sources of interval 3600 s; a refresh naming plugin a calls a's source at once and
    answers with its new result; b's, not named, is not called."""
    poll.lister("a")
    poll.lister("b")
    c = poll.start(["a", "b"])
    c.refresh(poll.project)
    a, b = len(poll.calls("a")), len(poll.calls("b"))
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-new", "url": "https://x/n"}]}]})
    view = c.refresh(poll.project, plugin="a")
    assert "a-new" in titles(view)
    assert len(poll.calls("a")) == a + 1 and len(poll.calls("b")) == b


def test_POLL_29_a_refresh_whose_view_is_still_being_composed_15_s_on_answers_it_as_it_is_with_a_note(poll):
    """POLL-29: five plugins whose map filters each take about 4 s (under PLG-51's 5 s) over a's
    item: the view takes some 20 s to compose; the refresh answers within 15 s of its call's end,
    with a note saying the view is still being composed."""
    poll.lister("a", priority=10)
    slow = '. as $i | (now + 4) as $t | until(now > $t; .) | $i'
    for k in range(5):
        poll.plugin(f"m{k}", f"def register(api):\n    api.map({slow!r})\n", priority=80 + k)
    c = poll.start(["a", *(f"m{k}" for k in range(5))])
    c.get(poll.project)
    until(lambda: c.get(poll.project).get("described"), timeout=60, every=1)
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-new", "url": "https://x/n"}]}]})
    started = time.monotonic()
    view = c.refresh(poll.project, plugin="a")
    took = time.monotonic() - started
    assert took < 18, f"the refresh took {took:.0f} s"
    assert any("still being composed" in n.lower() for n in view["notes"]), view["notes"]


# --- POLL-18, POLL-19: actions, and what is refused -----------------------------------------------------

ACTOR = LISTER.format(name="a", seconds=3600) + '''
def close(view, arg):
    mark("acted " + arg)
    if arg == "bad":
        raise RuntimeError("cannot close bad")
    (MARKS / "a.json").write_text(json.dumps(item("closed-" + arg)))
def register(api, _register=register):
    _register(api)
    api.action("close", close)
'''


def test_POLL_18_an_action_answers_whether_it_succeeded_and_then_its_plugins_sources_are_called(poll):
    """POLL-18: the action runs with its argument, answers done, and a's source (interval 3600 s) is
    called at once: the view has what the action changed, without a refresh."""
    poll.plugin("a", ACTOR)
    c = poll.start(["a"])
    c.refresh(poll.project)
    said = c.action(poll.project, "a", "close", "7")
    assert said["done"] is True, said
    assert "acted 7" in poll.log()
    until(lambda: "closed-7" in titles(c.get(poll.project)), timeout=10)


def test_POLL_18_an_action_that_failed_says_why(poll):
    """POLL-18: an action that raises answers not done, with its message."""
    poll.plugin("a", ACTOR)
    c = poll.start(["a"])
    said = c.action(poll.project, "a", "close", "bad")
    assert said["done"] is False and "cannot close bad" in said["message"], said


@pytest.mark.parametrize("ask, named", [
    (lambda c, p: c.refresh(p, plugin="nope"), "nope"),
    (lambda c, p: c.refresh(p, plugin="a", source="nosuch"), "nosuch"),
    (lambda c, p: c.action(p, "nope", "close", ""), "nope"),
    (lambda c, p: c.action(p, "a", "nosuch", ""), "nosuch"),
    (lambda c, p: c.hold().want(p, plugin="nope"), "nope"),
    (lambda c, p: c.hold().want(p, plugin="a", source="nosuch"), "nosuch"),
    (lambda c, p: c.hold().want(p, source="nosuch"), "nosuch"),
], ids=["refresh-plugin", "refresh-source", "action-plugin", "action-name", "want-plugin", "want-source", "want-source-alone"])
def test_POLL_19_a_request_naming_a_plugin_not_enabled_or_what_it_did_not_register_is_refused_naming_it(poll, ask, named):
    """POLL-19: refused, naming which."""
    poll.plugin("a", ACTOR)
    poll.lister("off")
    c = poll.start(["a"])
    with pytest.raises(ValueError) as refused:
        ask(c, poll.project)
    assert named in str(refused.value)


def test_POLL_19_a_refused_request_leaves_the_connection_serving(poll):
    """POLL-19: on the same connection, after a refused want, the client's next requests are served."""
    poll.plugin("a", ACTOR)
    c = poll.start(["a"])
    held = c.hold()
    with pytest.raises(ValueError):
        held.want(poll.project, plugin="nope")
    assert held.want(poll.project) == {}
    assert "a-0" in titles(until(lambda: (v := held.subscribe(poll.project)) and "a-0" in titles(v) and v))


# --- POLL-21: the environment ----------------------------------------------------------------------

def test_POLL_21_catalogs_sources_and_actions_run_with_the_services_environment_never_a_clients(poll, monkeypatch):
    """POLL-21: a variable of the service's own environment is there for register, the source and
    the action; one only the client had when it asked later is not, nor a sandbox setting's
    (a plugin's setting's variable, POLL_KEY) value from the service's environment."""
    poll.plugin("a", LISTER.format(name="a", seconds=3600) + '''
def look(where):
    mark(where + " " + json.dumps({k: os.environ.get(k) for k in ("POLL_MINE", "POLL_CLIENT", "POLL_KEY")}))
def close(view, arg):
    look("action")
def s2(view):
    look("source")
    return item("x")
def register(api, _register=register):
    look("catalog")
    _register(api)
    api.source("s2", 3600, s2)
    api.action("close", close)
''')
    manifest = json.loads((poll.root / "a/plugin.json").read_text())
    manifest["settings"] = [{"key": "key", "env": "POLL_KEY"}]
    (poll.root / "a/plugin.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("POLL_MINE", "service")
    monkeypatch.setenv("POLL_KEY", "from-the-services-environment")
    c = poll.start(["a"])
    c.get(poll.project)  # the service starts with this environment
    monkeypatch.setenv("POLL_CLIENT", "client")
    c.refresh(poll.project)
    c.action(poll.project, "a", "close", "")
    seen = {line.split(" ", 1)[0]: json.loads(line.split(" ", 1)[1]) for line in poll.log()
            if line.split(" ", 1)[0] in ("catalog", "source", "action")}
    assert set(seen) == {"catalog", "source", "action"}, poll.log()
    wrong = {where: env for where, env in seen.items()
             if env["POLL_MINE"] != "service" or env["POLL_CLIENT"] is not None or env["POLL_KEY"] == "from-the-services-environment"}
    assert not wrong, f"run with a client's variable, or a sandbox setting's (POLL_KEY) from the service's environment: {wrong}"


# --- POLL-22: one settings directory -------------------------------------------------------------------

def test_POLL_22_a_client_of_another_settings_directory_is_refused_naming_both_and_its_connection_ends(poll, monkeypatch):
    """POLL-22: the service started by a client of settings directory A (SANDBOX_SETTINGS_DIR); a
    client of B, its projects directory and authentications file the same as the first's, is
    refused, both paths named, and the connection is ended."""
    sb = poll.sb
    mine, theirs = sb.tmp / "settings-a", sb.tmp / "settings-b"
    for d in (mine, theirs):
        d.mkdir()
    sb.env["SANDBOX_SETTINGS_DIR"] = str(mine)
    poll.lister("a")
    c = poll.start(["a"])
    c.get(poll.project)
    other_env = {**sb._env({}), "SANDBOX_SETTINGS_DIR": str(theirs)}
    with pytest.raises(views.Refused) as refused:
        views.connect(env=other_env).get(poll.project)
    assert str(mine) in str(refused.value) and str(theirs) in str(refused.value), str(refused.value)
    # The connection ends with the refusal: a request after it is answered by no one.
    conn = socket.create_connection(address_of(sb.home, "poll"), timeout=10)
    reader, tok = conn.makefile("rb"), token(poll.sb.home, "driver")
    conn.sendall(json.dumps({"v": 1, "op": "hello", "args": views.identity(other_env)}).encode() + b"\n")
    assert b"Refused" in reader.readline()
    try:
        conn.sendall(json.dumps({"v": 1, "op": "get", "args": {"project": poll.project}, "token": tok}).encode() + b"\n")
    except OSError:
        pass
    assert ended(reader)
    reader.close()  # the socket's descriptor goes once its file is closed too
    conn.close()


def test_POLL_22_a_client_of_the_same_settings_directory_by_another_path_is_served(poll):
    """POLL-22 (its other side): a client whose SANDBOX_SETTINGS_DIR is a link to the service's is served."""
    sb = poll.sb
    mine = sb.tmp / "settings-a"
    mine.mkdir()
    (sb.tmp / "settings-link").symlink_to(mine)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(mine)
    poll.lister("a")
    c = poll.start(["a"])
    c.get(poll.project)
    other_env = {**sb._env({}), "SANDBOX_SETTINGS_DIR": str(sb.tmp / "settings-link")}
    view = views.connect(env=other_env).get(poll.project)
    assert isinstance(view, dict)


# --- SVC-85: a connection is opened with its first request ----------------------------------------------

def connections(port: int) -> int:
    """This process's open connections to `port` of loopback."""
    mine = set()
    for fd in os.listdir("/proc/self/fd"):
        try:
            mine.add(os.readlink(f"/proc/self/fd/{fd}"))
        except OSError:
            continue
    rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    return len([r for r in rows if r[3] == "01" and int(r[2].rsplit(":", 1)[1], 16) == port and f"socket:[{r[9]}]" in mine])


def test_SVC_85_a_hold_on_which_nothing_is_asked_opens_no_connection(poll):
    """SVC-85: views.hold() alone holds no connection to the polling service, where it would have sent no request with its
    token (SEC-102 ends such a one after 10 s): the first want opens it, and it ends with the hold."""
    poll.lister("a")
    c = poll.start(["a"])
    port = address_of(poll.sb.home, "poll")[1]
    held = c.hold()
    try:
        time.sleep(1)  # one opened by a thread of its own would be there by now
        assert connections(port) == 0, "SVC-85: hold() opened a connection with nothing to ask"
        held.want(poll.project)
        assert connections(port) == 1, "POLL-07: no connection holds the want"
    finally:
        held.close()
    until(lambda: connections(port) == 0)


def test_SVC_85_SEC_102_a_hold_with_a_subscription_alone_gets_views_15_s_later(poll):
    """SVC-85, POLL-16: a hold that only subscribes, never wants: 15 s on, past the 10 s after which the service ends a
    connection that has brought no request (SEC-102), it is still open and gets the view as it changes."""
    poll.lister("a")
    c = poll.start(["a"])
    held, pushed, over = c.hold(), [], threading.Event()

    def read():
        for push in held:
            pushed.append(push)
        over.set()
    try:
        held.subscribe(poll.project)
        threading.Thread(target=read, daemon=True).start()
        assert not over.wait(15), "SVC-85: the hold ended, though its subscription lasts"
        poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-late", "url": "https://x/a-late"}]}]})
        assert "a-late" in titles(c.refresh(poll.project))
        until(lambda: any("a-late" in titles(p.get("view") or {}) for p in list(pushed)))
    finally:
        held.close()


# --- POLL-30, PLG-50: a catalog that fails -------------------------------------------------------------

def test_POLL_30_a_failed_catalog_keeps_the_view_with_a_note_and_is_made_again_once_its_file_changes(poll):
    """POLL-30: the project's file broken after a first view: the view keeps a's item, with a note
    naming the project and why; mended, the catalog is made again at once (well within 60 s)."""
    poll.lister("a")
    c = poll.start(["a"])
    assert "a-0" in titles(c.refresh(poll.project))
    file = poll.project_file()
    good = file.read_text()
    file.write_text("{ not json")
    view = until(lambda: (v := c.get(poll.project)) and any("'project'" in n for n in v["notes"]) and v, timeout=15)
    assert "a-0" in titles(view), view
    file.write_text(good)
    until(lambda: not any("'project'" in n for n in c.get(poll.project)["notes"]), timeout=15)


def test_POLL_30_a_failed_catalog_is_made_again_60_s_later(poll):
    """POLL-30 (PLG-50): a's host.sh fails the catalog; removed (no file the catalog was read
    from changes), the catalog is made again within about 60 s and the view has a's item."""
    poll.plugin("a", LISTER.format(name="a", seconds=3600), files={"host.sh": "#!/bin/sh\n"})
    c = poll.start(["a"])
    c.get(poll.project)
    until(lambda: any("host.sh" in n for n in c.get(poll.project)["notes"]), timeout=15)
    (poll.root / "a/host.sh").unlink()
    until(lambda: "a-0" in titles(c.get(poll.project)), timeout=80, every=1)


@pytest.mark.parametrize("bash", ["host.sh", "web.sh"])
def test_PLG_50_a_plugin_with_a_bash_host_side_fails_the_catalog_naming_the_file(poll, bash):
    """PLG-50 (POLL-30): an enabled plugin with a host.sh or web.sh: the catalog fails, the view's
    note naming the file and saying a plugin's host side is its plugin.py; its source is not called."""
    poll.plugin("a", LISTER.format(name="a", seconds=3600), files={bash: "#!/bin/sh\n"})
    c = poll.start(["a"])
    c.get(poll.project)
    view = until(lambda: (v := c.get(poll.project)) and any(bash in n for n in v["notes"]) and v, timeout=15)
    note = next(n for n in view["notes"] if bash in n)
    assert "plugin.py" in note and "'project'" in note, note
    assert not poll.calls("a")


# --- PLG-17, PLG-24, PLG-26: a register that raises --------------------------------------------------

def test_PLG_17_a_register_that_raises_leaves_its_plugin_out_with_a_note_and_shows_the_others(poll):
    """PLG-17: broken registers a source, an action, a map filter and a page command, then raises:
    none of them is in the view (its source is never called, its action refused, a's item unmapped),
    a note names broken and the exception's message, and a's part is shown."""
    poll.lister("a", priority=10)
    poll.plugin("broken", '''
def s(view):
    mark("call broken " + str(os.getpid()))
    return item("broken-0")
def close(view, arg):
    mark("acted")
def register(api):
    api.source("s", 3600, s)
    api.action("close", close)
    api.map('.title = "mapped"')
    api.command("files", ["tool.py"])
    raise RuntimeError("register went wrong")
''', priority=90)
    c = poll.start(["a", "broken"])
    view = c.refresh(poll.project)
    assert titles(view) == ["a-0"], view
    assert any("broken" in n and "register went wrong" in n for n in view["notes"]), view["notes"]
    assert "broken" not in (view.get("commands") or {})
    assert not poll.calls("broken")
    with pytest.raises(ValueError):
        c.action(poll.project, "broken", "close", "")
    assert "acted" not in poll.log()


@pytest.mark.parametrize("seconds, timeout", [(1, 30), (3601, 30), (2.5, 30), ("60", 30), (60, 0), (60, 121), (60, 1.5)],
                         ids=["interval-1", "interval-3601", "interval-2.5", "interval-str", "timeout-0", "timeout-121", "timeout-1.5"])
def test_PLG_24_PLG_26_a_source_out_of_bounds_raises_in_register_naming_the_plugin_and_the_source(poll, seconds, timeout):
    """PLG-24, PLG-26 (PLG-17): a source's interval not a whole 2..3600 s, or its timeout not a whole
    1..120 s: register raises, and the view's note names the plugin and the source; a's part shows."""
    poll.lister("a")
    poll.plugin("bad", f'''
def register(api):
    api.source("odd", {seconds!r}, lambda view: None, timeout={timeout!r})
''')
    c = poll.start(["a", "bad"])
    view = c.refresh(poll.project)
    assert "a-0" in titles(view)
    assert any("bad" in n and "odd" in n for n in view["notes"]), view["notes"]


# --- PLG-31, PLG-51: the filters ---------------------------------------------------------------------

def test_PLG_31_the_filters_apply_each_time_the_view_is_composed_over_the_last_results(poll):
    """PLG-31: m's map filter (m after a in priority order) applies to a's item, and again to a's
    next answer."""
    poll.lister("a", priority=10)
    poll.plugin("m", "def register(api):\n    api.map('.title = (.title + \"!\")')\n", priority=90)
    c = poll.start(["a", "m"])
    assert titles(c.refresh(poll.project)) == ["a-0!"]
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-1", "url": "https://x/1"}]}]})
    assert titles(c.refresh(poll.project)) == ["a-1!"]


@pytest.mark.parametrize("filter_", ['error("no")', '. as $i | (now + 30) as $t | until(now > $t; .) | $i'],
                         ids=["fails", "runs-past-5-s"])
def test_PLG_51_a_filter_that_fails_or_runs_past_5_s_leaves_the_items_with_a_note_naming_its_plugin(poll, filter_):
    """PLG-51: m's map filter fails, or runs 30 s: a's item is as it was, a note names m, and the
    view is had well within the 30 s."""
    poll.lister("a", priority=10)
    poll.plugin("m", f"def register(api):\n    api.map({filter_!r})\n", priority=90)
    c = poll.start(["a", "m"])
    started = time.monotonic()
    view = c.refresh(poll.project)
    assert time.monotonic() - started < 20
    assert titles(view) == ["a-0"], view
    assert any("m" in n.split() or "m'" in n or "'m'" in n for n in view["notes"]), view["notes"]


# --- PLG-32, PLG-40: what is declared -------------------------------------------------------------------

def test_PLG_32_neither_the_polling_service_nor_a_view_runs_a_plugins_page_command_server_or_status_command(poll):
    """PLG-32: a's page command, server and status command (each marking that it ran) are declared
    in the view; the service runs none of them."""
    tool = f"#!/bin/sh\necho \"ran $0\" >> {poll.marks}/log\necho '{{}}'\n"
    poll.plugin("a", LISTER.format(name="a", seconds=3600) + '''
def register(api, _register=register):
    _register(api)
    api.command("files", ["./tool.sh"])
    api.server(["./tool.sh"])
    api.on_status(["./tool.sh"])
''', files={"tool.sh": tool})
    c = poll.start(["a"])
    view = c.refresh(poll.project)
    assert "a" in view.get("commands", {}) and "a" in view.get("servers", {}) and "a" in view.get("on_status", {}), view
    time.sleep(2)
    assert not [line for line in poll.log() if line.startswith("ran ")], poll.log()


def test_PLG_40_a_declared_status_command_is_kept_over_a_sources_with_a_note(poll):
    """PLG-40: a declares a status command and its source returns one too: the view's is the
    declared one, with a note naming the plugin and the source."""
    poll.plugin("a", '''
def s(view):
    return {"on_status": ["./other.sh"], **item("a-0")}
def register(api):
    api.source("s", 3600, s)
    api.on_status(["./declared.sh"])
''', files={"declared.sh": "#!/bin/sh\n", "other.sh": "#!/bin/sh\n"})
    c = poll.start(["a"])
    view = c.refresh(poll.project)
    assert view["on_status"]["a"][0].endswith("declared.sh"), view["on_status"]
    assert any("'a'" in n and "'s'" in n for n in view["notes"]), view["notes"]


# --- SECURITY.md: SEC-44..SEC-46 (POLL-23: src/services/tests/acceptance/test_poll_service.py) ----------------------------------------------------------------

def test_SEC_44_a_request_line_over_1_MiB_is_refused_and_the_connection_ended(poll):
    """SEC-44: a greeted client sends a line of more than 1 MiB: refused, its connection ended."""
    poll.lister("a")
    c = poll.start(["a"])
    c.get(poll.project)
    conn = socket.create_connection(address_of(poll.sb.home, "poll"), timeout=20)
    reader, tok = conn.makefile("rb"), token(poll.sb.home, "driver")
    conn.sendall(json.dumps({"v": 1, "op": "hello", "args": views.identity()}).encode() + b"\n")
    assert b'"ok"' in reader.readline()
    big = json.dumps({"v": 1, "op": "get", "args": {"project": poll.project, "pad": "x" * (1 << 20)}, "token": tok}).encode() + b"\n"
    try:
        conn.sendall(big)
    except OSError:
        pass
    answer = reader.readline()
    assert b"error" in answer and b'"ok"' not in answer, answer[:200]
    try:
        conn.sendall(json.dumps({"v": 1, "op": "get", "args": {"project": poll.project}, "token": tok}).encode() + b"\n")
    except OSError:
        pass
    assert ended(reader)
    reader.close()  # the socket's descriptor goes once its file is closed too
    conn.close()


def test_SEC_45_an_action_argument_over_64_KiB_is_refused(poll):
    """SEC-45: the action is refused and never runs."""
    poll.plugin("a", ACTOR)
    c = poll.start(["a"])
    with pytest.raises(ValueError):
        c.action(poll.project, "a", "close", "x" * ((64 << 10) + 1))
    assert not [line for line in poll.log() if line.startswith("acted")]
    assert c.action(poll.project, "a", "close", "x" * (64 << 10))["done"] is True


def test_SEC_46_a_call_answering_more_than_64_MiB_is_killed_and_taken_as_failed(poll):
    """SEC-46 (POLL-12): a's source answers a note of 65 MiB after its first answer: the call
    fails, the view keeps a's item, with a note naming the plugin and the source."""
    poll.plugin("a", '''
def s(view):
    if said("big"):
        return {"notes": ["x" * (65 << 20)]}
    return item("a-0")
def register(api):
    api.source("s", 3600, s, timeout=60)
''')
    c = poll.start(["a"])
    assert "a-0" in titles(c.refresh(poll.project))
    (poll.marks / "big").write_text("true")
    view = c.refresh(poll.project)
    assert "a-0" in titles(view)
    assert any("'a'" in n and "'s'" in n and len(n) < 10000 for n in view["notes"]), [n[:200] for n in view["notes"]]


# --- PLG-55..PLG-62, POLL-13: the provider interface --------------------------------------------------
#
# A provider plugin's function answers what the file `<plugin>.json` in the marks folder holds (the
# operation's full answer where there is none; "fail" raises; {"sleep": s} sleeps first), and logs
# each call with the argument it was given. `views.provided(project, name, arg)` is asked through
# the driver interface's client (or the module's function, where that is where it lives).

PROVIDER = '''
def _arg(arg):
    return arg if isinstance(arg, dict) else json.loads(arg)
def _answer(default):
    answer = said("{name}.json", default)
    if answer == "fail":
        raise RuntimeError("{name} could not do it")
    if isinstance(answer, dict) and "sleep" in answer:
        time.sleep(answer["sleep"])
    return answer
def make(view, arg):
    a = _arg(arg)
    mark("provided {name} forge.create-branch " + json.dumps(a, sort_keys=True))
    return _answer({{"created": True, "message": "{name} made " + a["name"], "extra": 1}})
def merge(view, arg):
    a = _arg(arg)
    mark("provided {name} forge.merge " + json.dumps(a, sort_keys=True))
    return _answer({{"merge_commit": "abc123", "message": "{name} merged " + str(a["number"]) + " into " + a["base"]}})
def register(api):
    api.provide("forge.create-branch", make)
    api.provide("forge.merge", merge)
'''

DECLARED = {"forge.create-branch": {"created", "message"}, "forge.merge": {"merge_commit", "message"}}
# The forge operations as a provider's manifest declares them (PLG-55, PLG-68: the sandbox declares none).
OPERATIONS = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}},
              "forge.merge": {"takes": {"number": "integer", "base": "string"},
                              "answers": {"merge_commit": "string", "message": "string"}}}


def provider(poll, name, priority=50):
    """A PROVIDER plugin, its manifest declaring the forge operations it provides (PLG-56, PLG-68)."""
    poll.plugin(name, PROVIDER.format(name=name), priority)
    manifest = poll.root / name / "plugin.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "operations": OPERATIONS}))


def provided(c, project, name, arg):
    """("ok", what views.provided answered) or ("error", what it said, raising)."""
    ask = getattr(c, "provided", None) or getattr(views, "provided", None)
    if ask is None:
        return "missing", "the driver interface has no views.provided"
    try:
        return "ok", ask(project, name, arg)
    except Exception as e:  # noqa: BLE001  whatever the driver interface raises with
        return "error", f"{type(e).__name__}: {e}"


def failure(outcome, name) -> str:
    """What a provided() that did not succeed said: what it raised with, or the answer it gave in
    place of the operation's (one without the declared fields)."""
    kind, said = outcome
    assert kind != "missing", said
    if kind == "error":
        return said
    assert not (isinstance(said, dict) and set(said) == DECLARED[name]), f"answered as done: {said}"
    return json.dumps(said)


def runs_of(poll, name):
    return [line for line in poll.log() if line.startswith("provided ") and f" {name} " in line]


def test_PLG_56_PLG_58_views_provided_runs_the_one_enabled_providers_function_with_the_argument(poll):
    """PLG-56, PLG-58: hub provides forge.create-branch (api.provide); `views.provided(project,
    "forge.create-branch", {"name": "lead/x"})` runs hub's function, as the polling service's action,
    with the argument as data, and answers the declared fields of its answer (`extra` left out)."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    outcome = provided(c, poll.project, "forge.create-branch", {"name": "lead/x"})
    assert outcome == ("ok", {"created": True, "message": "hub made lead/x"}), outcome
    assert runs_of(poll, "forge.create-branch") == ['provided hub forge.create-branch {"name": "lead/x"}'], poll.log()


def test_PLG_55_PLG_58_forge_merge_takes_number_and_base_and_answers_merge_commit_and_message(poll):
    """PLG-55, PLG-58: forge.merge with {number, base}: the provider gets both, and its answer's
    merge_commit and message are answered."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    outcome = provided(c, poll.project, "forge.merge", {"number": 7, "base": "lead/x"})
    assert outcome == ("ok", {"merge_commit": "abc123", "message": "hub merged 7 into lead/x"}), outcome
    assert runs_of(poll, "forge.merge") == ['provided hub forge.merge {"base": "lead/x", "number": 7}'], poll.log()


def test_PLG_56_a_provided_operation_is_the_plugins_action_of_that_name(poll):
    """PLG-56: api.provide registers the function as the plugin's action of the operation's name:
    the polling service's `action` runs it (POLL-18)."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    try:
        said = c.action(poll.project, "hub", "forge.create-branch", json.dumps({"name": "lead/y"}))
    except Exception as e:  # noqa: BLE001 - an action the plugin did not register is refused
        pytest.fail(f"PLG-56: the provided operation is no action of the plugin's: {e}")
    assert said["done"] is True, said
    assert runs_of(poll, "forge.create-branch"), poll.log()


def test_POLL_13_PLG_56_the_view_lists_the_operations_each_plugin_provides(poll):
    """POLL-13: the project's view says which operations each of its plugins provides: hub both
    forge operations, a (a lister) none."""
    provider(poll, "hub")
    poll.lister("a")
    c = poll.start(["hub", "a"])
    view = c.refresh(poll.project)

    def listed(value):  # {plugin: [operations]} or {operation: plugin or [plugins]}
        if not isinstance(value, dict):
            return None
        if isinstance(value.get("hub"), list):
            return {p: set(ops) for p, ops in value.items() if isinstance(ops, list)}
        if all(op in value for op in DECLARED):
            by = {}
            for op, who in value.items():
                for p in ([who] if isinstance(who, str) else who or []):
                    by.setdefault(p, set()).add(op)
            return by
        return None
    found = [by for by in map(listed, view.values()) if by]
    assert found, f"no part of the view lists what each plugin provides: {sorted(view)}"
    assert found[0].get("hub") == set(DECLARED) and not found[0].get("a"), found[0]


def test_PLG_57_providing_an_operation_the_sandbox_does_not_declare_raises_in_register(poll):
    """PLG-57 (PLG-17): odd provides `forge.delete-repo`, which its manifest does not declare (nor does
    the sandbox declare any operation, PLG-55): its register raises, the view's note naming odd and the
    operation; a's part shows."""
    poll.lister("a")
    poll.plugin("odd", '''
def register(api):
    api.provide("forge.delete-repo", lambda view, arg: {})
''')
    c = poll.start(["a", "odd"])
    view = c.refresh(poll.project)
    assert titles(view) == ["a-0"], view
    assert any("odd" in n and "forge.delete-repo" in n for n in view["notes"]), view["notes"]


def test_PLG_58_PLG_59_a_provider_not_enabled_for_the_project_is_not_asked(poll):
    """PLG-58: of hub (enabled) and lab (not enabled for the project), both providers, hub alone runs."""
    provider(poll, "hub")
    provider(poll, "lab")
    c = poll.start(["hub"])
    assert provided(c, poll.project, "forge.create-branch", {"name": "b"})[0] == "ok"
    assert [line.split()[1] for line in runs_of(poll, "forge.create-branch")] == ["hub"], poll.log()


def test_PLG_59_no_enabled_provider_answers_that_none_provides_it_running_nothing(poll):
    """PLG-59: lab provides the forge operations but is not enabled for the project; a is, and
    provides nothing: views.provided answers that none provides forge.merge, and runs nothing."""
    provider(poll, "lab")
    poll.lister("a")
    c = poll.start(["a"])
    said = failure(provided(c, poll.project, "forge.merge", {"number": 1, "base": "x"}), "forge.merge")
    assert "forge.merge" in said and "provide" in said.lower(), said
    assert not runs_of(poll, "forge.merge"), poll.log()


def test_PLG_60_two_enabled_providers_are_a_configuration_error_naming_both_running_neither(poll):
    """PLG-60: hub and lab, both enabled, both provide forge.create-branch: a configuration error naming
    the operation and both plugins; neither runs."""
    provider(poll, "hub")
    provider(poll, "lab")
    c = poll.start(["hub", "lab"])
    said = failure(provided(c, poll.project, "forge.create-branch", {"name": "b"}), "forge.create-branch")
    assert "forge.create-branch" in said and "hub" in said and "lab" in said, said
    assert not runs_of(poll, "forge.create-branch"), poll.log()


@pytest.mark.parametrize("answer, field", [
    ({"message": "no created"}, "created"),
    ({"created": "yes", "message": "a string"}, "created"),
    ({"created": True, "message": 5}, "message"),
    ({"created": True}, "message"),
], ids=["created-missing", "created-not-a-boolean", "message-not-a-string", "message-missing"])
def test_PLG_61_an_answer_lacking_a_declared_field_or_of_another_type_is_a_failed_provider(poll, answer, field):
    """PLG-61: hub's answer lacks a declared field of forge.create-branch, or has one of another type:
    views.provided answers that the provider failed, naming hub, the operation and the field."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    poll.answer("hub", answer)
    said = failure(provided(c, poll.project, "forge.create-branch", {"name": "b"}), "forge.create-branch")
    assert "hub" in said and "forge.create-branch" in said and field in said, said


def test_PLG_61_a_merge_commit_that_is_no_string_is_a_failed_provider(poll):
    """PLG-61: forge.merge answered with merge_commit 42 (no id): failed, naming hub, the operation and
    merge_commit."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    poll.answer("hub", {"merge_commit": 42, "message": "m"})
    said = failure(provided(c, poll.project, "forge.merge", {"number": 1, "base": "x"}), "forge.merge")
    assert "hub" in said and "forge.merge" in said and "merge_commit" in said, said


def test_PLG_62_a_provider_that_raises_is_answered_as_failed_with_its_message(poll):
    """PLG-62: hub's function raises: views.provided answers that it failed, with hub's message."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    poll.answer("hub", "fail")
    said = failure(provided(c, poll.project, "forge.create-branch", {"name": "b"}), "forge.create-branch")
    assert "hub could not do it" in said, said


def test_PLG_62_POLL_11_a_provider_killed_at_its_timeout_is_answered_as_failed(poll):
    """PLG-62 (POLL-11): hub's function runs past an action's 30 s: killed, and views.provided answers
    that it failed."""
    provider(poll, "hub")
    c = poll.start(["hub"])
    poll.answer("hub", {"sleep": 60})
    started = time.monotonic()
    outcome = provided(c, poll.project, "forge.create-branch", {"name": "b"})
    failure(outcome, "forge.create-branch")
    assert time.monotonic() - started < 55, "the provider was not killed at its timeout"


# --- PLG-67, PLG-14, POLL-13, PLG-31, PLG-51 (PLG-29 removed), POLL-39 ----------------------------------

# Items and branches a tie would hand to run abc123: a's section item and a's branch.
A_PART = {"lists": [{"title": "s", "items": [{"title": "a-0", "url": "https://x/a-0",
                                              "branch": "claude-code/20261220-abc123"}]}],
          "branches": [{"name": "claude-code/20261220-abc123"}]}


def run_ids(view) -> list:
    """Every run id an item or a branch of the view was handed (what a tie gave: `run_id`)."""
    found = [i.get("run_id") for s in view.get("lists", []) for i in s.get("items", [])]
    found += [i.get("run_id") for i in view.get("run_items", [])]
    found += [b.get("run_id") for b in view.get("branches", [])]
    return [r for r in found if r]


# --- PLG-67 (PLG-14; PLG-29 removed): no tie filter ---------------------------------------------------

def test_PLG_67_PLG_14_register_is_given_no_tie_filter(poll):
    """PLG-67, PLG-14: a plugin's register(api) finds no `api.tie` (it marks whether it has one); it
    still has `api.map` (PLG-30)."""
    poll.plugin("a", f'''
def s(view):
    return json.loads({json.dumps(A_PART)!r})
def register(api):
    mark("tie " + str(hasattr(api, "tie")))
    mark("map " + str(hasattr(api, "map")))
    api.source("s", 3600, s)
''', priority=10)
    c = poll.start(["a"])
    c.refresh(poll.project)
    log = poll.log()
    assert "map True" in log, log
    assert "tie True" not in log and "tie False" in log, f"register was given api.tie: {log}"


def test_PLG_67_POLL_13_PLG_31_a_plugin_calling_api_tie_hands_no_item_or_branch_to_a_run(poll):
    """PLG-67, POLL-13, PLG-31 (PLG-29 removed): t (priority 90) calls `api.tie` naming run abc123 for
    every item and branch of a (priority 10): neither a's item nor a's branch is handed to a run (no
    `run_id` anywhere in the view); which run works on a branch is the run's record's to say (SET-82)."""
    poll.plugin("a", f'''
def s(view):
    return json.loads({json.dumps(A_PART)!r})
def register(api):
    api.source("s", 3600, s)
''', priority=10)
    poll.plugin("t", "def register(api):\n    api.tie('\"abc123\"')\n", priority=90)
    c = poll.start(["a", "t"])
    view = c.refresh(poll.project)
    assert "a-0" in titles(view), view
    assert not run_ids(view), f"a tie filter handed items or branches to a run: {view}"


def test_POLL_13_PLG_31_PLG_51_map_filters_still_apply_beside_a_plugin_calling_api_tie(poll):
    """POLL-13, PLG-31, PLG-51: the view is composed with the map filters alone: m's map (priority 90)
    rewrites a's item, and t's tie (priority 50) hands it to no run."""
    poll.plugin("a", f'''
def s(view):
    return json.loads({json.dumps(A_PART)!r})
def register(api):
    api.source("s", 3600, s)
''', priority=10)
    poll.plugin("t", "def register(api):\n    api.tie('\"abc123\"')\n", priority=50)
    poll.plugin("m", "def register(api):\n    api.map('.title = (.title + \"!\")')\n", priority=90)
    c = poll.start(["a", "t", "m"])
    view = c.refresh(poll.project)
    assert titles(view) == ["a-0!"], view
    assert not run_ids(view), f"a tie filter handed items or branches to a run: {view}"


# --- POLL-39: each source's last call, succeeded or failed ----------------------------------------------

def said_of_sources(view) -> dict:
    """The view but what its items and notes say: where the view says how each source's last call went
    (POLL-39), whatever it calls it."""
    return {k: v for k, v in view.items() if k not in ("lists", "run_items", "session_items", "live", "branches", "notes")}


@pytest.mark.parametrize("failure, why", [("fail", "a broke"), (42, "int")], ids=["raises", "no-part"])
def test_POLL_39_the_view_says_each_sources_last_call_failed_and_why_beside_its_kept_result(poll, failure, why):
    """POLL-39: a's source s answers, then fails (raises "a broke", or answers no part: 42): its kept
    result stays (POLL-12), and the view itself, beyond its notes, says that a's source s failed and
    why (the reason in it); once s answers again, the view says so: what it says of the sources is no
    longer what it said while s failed."""
    poll.lister("a")
    poll.lister("b")
    c = poll.start(["a", "b"])
    fresh = c.refresh(poll.project)
    assert "a-0" in titles(fresh)
    poll.answer("a", failure)
    failed = c.refresh(poll.project)
    assert "a-0" in titles(failed), f"the last result is gone: {failed}"
    told = json.dumps(said_of_sources(failed))
    assert why in told, f"the view (beyond its notes) says nowhere that a's source s failed and why: {told}"
    poll.answer("a", {"lists": [{"title": "s", "items": [{"title": "a-1", "url": "https://x/1"}]}]})
    again = c.refresh(poll.project)
    assert "a-1" in titles(again), again
    told_again = json.dumps(said_of_sources(again))
    assert why not in told_again, f"a's source s answered, but the view still says it failed: {told_again}"
    assert said_of_sources(again) != said_of_sources(failed), "the view says the same of s failed and answered"


def test_POLL_39_a_source_that_succeeded_is_said_to_have_beside_one_that_failed(poll):
    """POLL-39: of a project's two sources, a's fails ("a broke") and b's answers: the view, beyond its
    notes, names b's source as well as a's (each source's last call is said, not the failed one's alone),
    and the failure's reason only once (a's)."""
    poll.lister("a")
    poll.lister("bee")
    c = poll.start(["a", "bee"])
    c.refresh(poll.project)
    poll.answer("a", "fail")
    view = c.refresh(poll.project)
    told = said_of_sources(view)
    dumped = json.dumps(told)
    assert dumped.count("a broke") == 1, f"a's failure not said once beyond the notes: {dumped}"
    # b's source is said of beside a's: told mentions "bee" somewhere other than the plugin list.
    beyond_plugins = json.dumps({k: v for k, v in told.items() if k not in ("plugins", "commands", "servers",
                                                                           "on_status", "provides", "agent", "repo")})
    assert "bee" in beyond_plugins, f"the view says nothing of bee's source's last call: {dumped}"
