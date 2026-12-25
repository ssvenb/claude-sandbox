"""Acceptance tests of event triggers for sessions, part 1: REQUIREMENTS.md › Plugins › The plugin
interface (PLG-14, PLG-17, PLG-23, PLG-55, PLG-56, PLG-57, PLG-61, PLG-68, PLG-69) and › Polling
service (POLL-40..POLL-43).

Through the polling service as a driver reaches it (the driver interface's client: `get`, `refresh`,
`subscribe`, and `views.provided`), on HOME's daemon, with plugins of the test's own (test_polling_service's
`poll` fixture: each plugin's code after its PRELUDE, its marks in a folder of the test's). A plugin's
manifest (plugin.json) declares its `operations` and `events` in the shape the user agreed to:

    "operations": {"<name>": {"takes": {"<field>": "<type>"}, "answers": {"<field>": "<type>"}}}
    "events":     {"<source>": ["<event name>", …]}

the types JSON's names (string, boolean, number, integer, object, array). An event a subscriber gets is
recognised wherever its push carries it: an object of `name`, `branch` and `fields` in a push of the
project (beside its `project`), alone or in a list."""
import importlib.util
import json
import re
import threading
import time
from pathlib import Path

import pytest

# The polling service's fixture and helpers (test_polling_service.py), loaded by path: a test module is
# no package of its own here (pytest's importlib mode), and its tests are not collected again from here.
_spec = importlib.util.spec_from_file_location("_events_polling_service", Path(__file__).with_name("test_polling_service.py"))
_ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ps)
poll = _ps.poll  # the fixture, by name
until, titles, LISTER, as_unit, provided = _ps.until, _ps.titles, _ps.LISTER, _ps.as_unit, _ps.provided

PROJECT = "project"

# A plugin whose source `pulse` answers what `<name>.json` in the marks folder holds (an item titled
# "<name>-0" where there is none; "fail" raises), and whose events function on it marks the pid it runs
# in and what it was given ("events <name> <pid> <json [previous, current]>"), then returns what
# `<name>-events.json` holds: "raise" raises, {"sleep": s} sleeps first, anything else is returned.
EMITTER = '''
def pulse(view):
    mark("call {name} " + str(os.getpid()))
    answer = said("{name}.json", item("{name}-0"))
    if answer == "fail":
        raise RuntimeError("{name} broke")
    return answer
def found(previous, current):
    mark("events {name} " + str(os.getpid()) + " " + json.dumps([previous, current], sort_keys=True))
    out = said("{name}-events.json", [])
    if out == "raise":
        raise RuntimeError("{name}'s events went wrong")
    if isinstance(out, dict) and "sleep" in out:
        time.sleep(out["sleep"])
        return []
    return out
def register(api):
    api.source("pulse", 3600, pulse, timeout={timeout})
    api.events("pulse", found)
'''


def manifest(poll, name, priority=50, **keys):
    """`name`'s plugin.json written again, with `keys` (operations, events) beside what poll.plugin wrote."""
    path = poll.root / name / "plugin.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "priority": priority, **keys}))


def emitter(poll, name="emitter", events=("t.ping",), priority=50, timeout=30, declared=None):
    """An EMITTER plugin, its manifest declaring `events` for its source `pulse` (`declared`: the manifest's
    whole `events` instead)."""
    poll.plugin(name, EMITTER.format(name=name, timeout=timeout), priority)
    manifest(poll, name, priority, events=declared if declared is not None else {"pulse": list(events)})


def emit(poll, name, events):
    """What `name`'s events function returns from its next call on."""
    (poll.marks / f"{name}-events.json").write_text(json.dumps(events))


def event(name="t.ping", branch="feat/x", **fields):
    return {"name": name, "branch": branch, "fields": {"head": "c0ffee", **fields}}


def calls_of(poll, name="emitter"):
    """Each call of `name`'s events function so far: (pid, previous, current)."""
    out = []
    for line in poll.log():
        if line.startswith(f"events {name} "):
            _, _, pid, given = line.split(" ", 3)
            previous, current = json.loads(given)
            out.append((pid, previous, current))
    return out


def called(poll, client, count=1, timeout=20, name="emitter"):
    """The events function's calls once `count` were made; else fails saying what the view's notes said."""
    try:
        return until(lambda: len(k := calls_of(poll, name)) >= count and k, timeout=timeout)
    except AssertionError:
        notes = client.get(PROJECT).get("notes")
        raise AssertionError(f"{name}'s events function was called {len(calls_of(poll, name))} times, not {count}, "
                             f"within {timeout} s; the view's notes: {notes}") from None


def baseline(poll, client, name="emitter"):
    """POLL-41: the project's first poll, `name`'s source answering with no previous result: a baseline,
    its events function not called. Waits until the source has answered once."""
    client.refresh(PROJECT)
    until(lambda: len(poll.calls(name)) >= 1, timeout=20)
    settle(1)


def switched_on(poll, client, name):
    """Plugin `name` switched on in the project's file, and its source's first result in the view. No refresh is asked
    for meanwhile: the service is told of the file up to 2 s later (USR-05), and a refresh until then goes by the
    catalog before, or overlaps the new source's first call and has it called again (POLL-17). The source is called
    without one, once the new catalog is in (POLL-03, POLL-05)."""
    data = json.loads(poll.project_file().read_text())
    data.setdefault("plugins", {})[name] = {"enabled": True}
    poll.project_file().write_text(json.dumps(data))
    until(lambda: f"{name}-0" in titles(client.get(PROJECT)), timeout=40)


def result(title) -> dict:
    """What a source answers with one item titled so (PRELUDE's `item`)."""
    return {"lists": [{"title": "s", "items": [{"title": title, "url": "https://x/" + title}]}]}


def shaped(x) -> bool:
    return isinstance(x, dict) and {"name", "branch", "fields"} <= set(x)


def events_of(push, project=PROJECT) -> list:
    """The events a push carries for `project`: {name, branch, fields} each."""
    if not isinstance(push, dict) or push.get("project") != project:
        return []
    if shaped(push):
        return [{k: push[k] for k in ("name", "branch", "fields")}]
    found = []
    for key, value in push.items():
        if key in ("project", "view"):
            continue
        for x in value if isinstance(value, list) else [value]:
            if shaped(x):
                found.append({k: x[k] for k in ("name", "branch", "fields")})
    return found


class Stream:
    """A subscriber of the project: a connection of its own (c.hold()), its pushes read as they come."""

    def __init__(self, client, project=PROJECT):
        self.held = client.hold()
        self.project = project
        self.pushes: list = []
        self.view = self.held.subscribe(project)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for push in self.held:
            self.pushes.append(push)

    def events(self) -> list:
        return [e for p in list(self.pushes) for e in events_of(p, self.project)]

    def wait(self, client, count=1, timeout=20):
        """The events once `count` came; else fails saying what the view's notes said meanwhile."""
        try:
            return until(lambda: len(self.events()) >= count and self.events(), timeout=timeout)
        except AssertionError:
            notes = client.get(self.project).get("notes")
            raise AssertionError(f"no event was sent to the subscriber within {timeout} s (got {self.events()}); "
                                 f"the view's notes: {notes}") from None

    def close(self):
        self.held.close()


def settle(seconds=3.0):
    """Time for what is still on its way to come."""
    time.sleep(seconds)


def notes_naming(view, *names):
    return [n for n in view.get("notes", []) if all(x in n for x in names)]


# --- PLG-69, POLL-40: an events function, and its events sent to the subscribers -----------------------

def test_PLG_69_POLL_40_an_events_functions_events_reach_a_subscriber_with_the_projects_name(poll):
    """PLG-69, POLL-40: emitter attaches an events function to its source `pulse` (api.events), its
    manifest declaring t.ping for it (PLG-68); once the source answers, the event it returns, {name,
    branch, fields}, is sent to the project's subscriber, as it returned it."""
    emitter(poll)
    sent = event(number=7, url="https://x/7")
    emit(poll, "emitter", [sent])
    c = poll.start(["emitter"])
    baseline(poll, c)
    stream = Stream(c)
    try:
        c.refresh(PROJECT)
        got = stream.wait(c)
        assert got[0] == sent, got
        pushed = next(p for p in stream.pushes if events_of(p))
        assert pushed.get("project") == PROJECT, pushed
    finally:
        stream.close()


def test_POLL_40_POLL_41_the_first_call_runs_no_events_function_and_each_later_one_gets_the_last_result(poll):
    """POLL-40, POLL-41, PLG-69: the project's first poll is a baseline: the source answers, its events
    function is not called and no event is sent; the next call that answers calls it as
    fn(previous, current), with the first call's result and the new one."""
    emitter(poll)
    emit(poll, "emitter", [event(marker="baseline-4712")])
    c = poll.start(["emitter"])
    stream = Stream(c)
    try:
        baseline(poll, c)
        settle(2)
        assert calls_of(poll) == [], f"POLL-41: the events function ran with no previous result: {calls_of(poll)}"
        assert stream.events() == [], f"POLL-41: the first poll sent events: {stream.events()}"
    finally:
        stream.close()
    first = {"lists": [{"title": "s", "items": [{"title": "emitter-0", "url": "https://x/emitter-0"}]}]}
    newer = {"lists": [{"title": "s", "items": [{"title": "emitter-1", "url": "https://x/emitter-1"}]}]}
    poll.answer("emitter", newer)
    c.refresh(PROJECT)
    calls = called(poll, c, 1, timeout=20)
    assert calls[0][1:] == (first, newer), calls


def test_POLL_40_previous_and_current_are_as_the_source_returned_them_before_any_map_filter(poll):
    """POLL-40: m's map filter (priority 90) rewrites the emitter's items in the view; the events
    function is given the source's results as it returned them, unmapped."""
    emitter(poll, priority=10)
    poll.plugin("m", "def register(api):\n    api.map('.title = \"mapped\"')\n", priority=90)
    c = poll.start(["emitter", "m"])
    baseline(poll, c)
    c.refresh(PROJECT)
    calls = called(poll, c)
    assert titles(c.get(PROJECT)) == ["mapped"], c.get(PROJECT)  # the filter applies to the view
    assert "emitter-0" in json.dumps(calls[-1][2]) and "mapped" not in json.dumps(calls), calls


def test_POLL_40_the_events_function_runs_in_its_sources_job_worker(poll):
    """POLL-40 (POLL-10): the events function runs in the process the source's call ran in."""
    emitter(poll)
    c = poll.start(["emitter"])
    baseline(poll, c)
    c.refresh(PROJECT)
    calls = called(poll, c)
    assert calls[-1][0] in poll.calls("emitter"), (calls, poll.log())


def test_POLL_40_POLL_41_a_call_that_fails_runs_no_events_function_and_previous_is_the_last_that_answered(poll):
    """POLL-40, POLL-41: a call of the source that fails runs no events function; the next that
    answers is given, as previous, the result of the last call that answered."""
    emitter(poll)
    c = poll.start(["emitter"])
    baseline(poll, c)
    c.refresh(PROJECT)
    first = called(poll, c)
    poll.answer("emitter", "fail")
    c.refresh(PROJECT)
    until(lambda: len(poll.calls("emitter")) >= 2, timeout=20)
    settle(2)
    assert len(calls_of(poll)) == len(first), f"POLL-40: the events function ran after a failed call: {poll.log()}"
    newer = {"lists": [{"title": "s", "items": [{"title": "emitter-2", "url": "https://x/2"}]}]}
    poll.answer("emitter", newer)
    c.refresh(PROJECT)
    calls = called(poll, c, len(first) + 1, timeout=20)
    assert calls[-1][1:] == (first[-1][2], newer), calls


def test_POLL_40_each_event_goes_once_to_every_subscriber_and_none_is_kept(poll):
    """POLL-40: two subscribers each get the call's event once; one that subscribes after it was sent
    gets none of it, and the view holds none of it."""
    emitter(poll)
    c = poll.start(["emitter"])
    baseline(poll, c)
    c.refresh(PROJECT)
    called(poll, c)
    one, two = Stream(c), Stream(c)
    try:
        sent = event(marker="sent-once-4711")
        emit(poll, "emitter", [sent])
        c.refresh(PROJECT)
        one.wait(c)
        two.wait(c)
        emit(poll, "emitter", [])
        settle()
        assert one.events() == [sent] and two.events() == [sent], (one.events(), two.events())
        late = Stream(c)
        try:
            settle()
            assert late.events() == [], late.events()
            assert "sent-once-4711" not in json.dumps(late.view) and "sent-once-4711" not in json.dumps(c.get(PROJECT))
        finally:
            late.close()
    finally:
        one.close()
        two.close()


def test_POLL_41_a_catalog_made_anew_keeps_the_sources_previous_result_and_replays_nothing(poll):
    """POLL-41 (POLL-05): once the project's catalog is made anew (plugin b switched on in its file),
    the source, still in the catalog, keeps its previous result: its first call since, which answers
    another one, has its events function given the result of before as previous."""
    emitter(poll)
    poll.lister("b", scope="project")  # switched on in the project's own file
    c = poll.start(["emitter"])
    baseline(poll, c)
    c.refresh(PROJECT)
    before = called(poll, c, 1)
    assert before[-1][2] == result("emitter-0"), before
    switched_on(poll, c, "b")
    poll.answer("emitter", result("emitter-1"))
    c.refresh(PROJECT)  # the first call since: with its previous result lost, it would call no events function
    calls = calls_of(poll)[len(before):]
    assert [k[1:] for k in calls] == [(result("emitter-0"), result("emitter-1"))], \
        f"POLL-41: the remade catalog lost the previous result, or replayed it: {calls}"


def test_POLL_41_a_source_new_to_the_catalog_has_no_previous_result_and_sends_no_event(poll):
    """POLL-41 (POLL-05): a plugin switched on later (its source new to the catalog): its first call that
    answers calls no events function and sends no event; its next one is given that result as previous,
    and its event is the first that the subscriber gets."""
    emitter(poll)
    poll.plugin("late", EMITTER.format(name="late", timeout=30), scope="project")
    manifest(poll, "late", events={"pulse": ["t.ping"]})
    emit(poll, "late", [event(marker="of-the-first-call")])
    c = poll.start(["emitter"])
    baseline(poll, c)
    stream = Stream(c)
    try:
        switched_on(poll, c, "late")
        emit(poll, "late", [event(marker="of-the-next-call")])
        poll.answer("late", result("late-1"))
        c.refresh(PROJECT, plugin="late")
        # In order, so that what the first call wrongly gave stands before the next one's, however late it came.
        calls = called(poll, c, 1, name="late")
        assert calls[0][1:] == (result("late-0"), result("late-1")), \
            f"POLL-41: the new source's first call ran its events function: {poll.log()}"
        assert stream.wait(c)[0] == event(marker="of-the-next-call"), \
            f"POLL-41: the new source's first call sent events: {stream.events()}"
    finally:
        stream.close()


def test_POLL_41_a_restarted_polling_service_calls_no_events_function_on_its_first_poll(poll):
    """POLL-41 (POLL-20): the polling service started anew has no previous result: the source's first
    call that answers calls no events function; the next is given that call's result as previous."""
    if not as_unit():
        pytest.skip("the polling service is no unit of this checkout's")
    emitter(poll)
    c = poll.start(["emitter"])
    baseline(poll, c)
    c.refresh(PROJECT)
    called(poll, c, 1)
    before, answered = len(calls_of(poll)), len(poll.calls("emitter"))
    restarted = {"lists": [{"title": "s", "items": [{"title": "emitter-r", "url": "https://x/r"}]}]}
    poll.answer("emitter", restarted)
    c = poll.start(["emitter"])  # HOME's daemon stopped and started again
    c.refresh(PROJECT)
    until(lambda: len(poll.calls("emitter")) > answered, timeout=30)
    settle(2)
    assert len(calls_of(poll)) == before, f"POLL-41: the restarted service ran the events function: {calls_of(poll)}"
    c.refresh(PROJECT)
    calls = called(poll, c, before + 1, timeout=30)
    assert calls[-1][1] == restarted, calls


# --- POLL-42: an event its manifest does not declare -------------------------------------------------

def test_POLL_42_an_undeclared_event_is_dropped_and_logged_and_the_others_sent(poll, credentials_service):
    """POLL-42: the manifest declares t.ping for pulse and t.other for another source alone; the events
    function returns t.ping, t.secret (declared nowhere) and t.other: the subscriber gets t.ping alone,
    and the service's log names the plugin, the source and each name it dropped."""
    poll.plugin("emitter", EMITTER.format(name="emitter", timeout=30).replace(
        'api.events("pulse", found)',
        'api.events("pulse", found)\n    api.source("other", 3600, lambda view: {})\n    api.events("other", lambda p, c: [])'))
    manifest(poll, "emitter", events={"pulse": ["t.ping"], "other": ["t.other"]})
    emit(poll, "emitter", [event("t.ping"), event("t.secret"), event("t.other")])
    c = poll.start(["emitter"])
    baseline(poll, c)
    stream = Stream(c)
    try:
        c.refresh(PROJECT)
        stream.wait(c)
        settle()
        assert [e["name"] for e in stream.events()] == ["t.ping"], stream.events()
    finally:
        stream.close()
    if credentials_service is None or getattr(credentials_service, "poll", None) is None:
        pytest.skip("the polling service's log is not this test's to read")
    log = credentials_service.poll.said()
    for name in ("t.secret", "t.other"):
        lines = [line for line in log.splitlines() if name in line]
        assert lines and any("emitter" in line and "pulse" in line for line in lines), \
            f"POLL-42: no line of the service's log names emitter, pulse and {name}: {log[-3000:]}"


# --- POLL-43: an events function that fails ------------------------------------------------------------

@pytest.mark.parametrize("returns, why", [
    ("raise", "emitter's events went wrong"),
    ({"sleep": 6}, None),
    ({"name": "t.ping", "branch": "feat/x", "fields": {"head": "c0ffee"}}, None),
    ([{"name": "", "branch": "feat/x", "fields": {"head": "c0ffee"}}], None),
    ([{"name": "t.ping", "fields": {"head": "c0ffee"}}], None),
    ([{"name": "t.ping", "branch": 7, "fields": {"head": "c0ffee"}}], None),
    ([{"name": "t.ping", "branch": "feat/x", "fields": "head c0ffee"}], None),
], ids=["raises", "past-its-timeout", "not-a-list", "name-empty", "branch-missing", "branch-not-a-string", "fields-not-an-object"])
def test_POLL_43_an_events_function_that_fails_sends_no_event_of_the_call_and_notes_why_until_one_returns(poll, returns, why):
    """POLL-43: the events function raises, runs past its source's timeout (2 s here), or returns what is
    not a list of PLG-69's events (beside a good event, where it is a list): none of that call's events
    is sent, and the view has a note naming the plugin, the source (and the exception's message) until a
    later call returns, whose event is sent then."""
    emitter(poll, timeout=2)
    good = event(marker="good")
    emit(poll, "emitter", returns if returns in ("raise",) or isinstance(returns, dict) else [good, *returns])
    c = poll.start(["emitter"])
    baseline(poll, c)
    stream = Stream(c)
    try:
        c.refresh(PROJECT)
        try:
            view = until(lambda: (v := c.get(PROJECT)) and notes_naming(v, "emitter", "pulse") and v, timeout=30)
        except AssertionError:
            raise AssertionError(f"POLL-43: no note names emitter and its source pulse: {c.get(PROJECT).get('notes')}") from None
        if why:
            assert notes_naming(view, "emitter", "pulse", why), view["notes"]
        settle(2)
        assert stream.events() == [], f"POLL-43: an event of the failed call was sent: {stream.events()}"
        emit(poll, "emitter", [good])
        c.refresh(PROJECT)
        stream.wait(c, timeout=30)
        assert stream.events() == [good], stream.events()
        until(lambda: not notes_naming(c.get(PROJECT), "emitter", "pulse"), timeout=20)
    finally:
        stream.close()


# --- PLG-14, PLG-17: what register registered alone ----------------------------------------------------

def test_PLG_14_PLG_17_a_register_that_raises_leaves_its_events_function_out_and_the_others_events_go(poll):
    """PLG-17, PLG-14: broken attaches an events function to its source, then raises: its source and its
    events function are left out (neither runs, no event of it is sent), with a note; emitter's event is sent."""
    emitter(poll, priority=10)
    emit(poll, "emitter", [event(marker="from-emitter")])
    poll.plugin("broken", EMITTER.format(name="broken", timeout=30) + '''
def register(api, _register=register):
    _register(api)
    raise RuntimeError("register went wrong")
''', priority=90)
    manifest(poll, "broken", 90, events={"pulse": ["t.ping"]})
    emit(poll, "broken", [event(marker="from-broken")])
    c = poll.start(["emitter", "broken"])
    baseline(poll, c)
    stream = Stream(c)
    try:
        c.refresh(PROJECT)
        stream.wait(c)
        settle()
        assert [e["fields"].get("marker") for e in stream.events()] == ["from-emitter"], stream.events()
        assert not calls_of(poll, "broken") and not poll.calls("broken"), poll.log()
        assert notes_naming(c.get(PROJECT), "broken", "register went wrong")
    finally:
        stream.close()


# --- PLG-57: what the manifest does not declare -----------------------------------------------------------

@pytest.mark.parametrize("code, declares, named", [
    ('api.provide("forge.create-branch", lambda view, arg: {})', {}, "forge.create-branch"),
    ('api.source("pulse", 3600, lambda view: {})\n    api.events("pulse", lambda p, c: [])', {"events": {"other": ["t.x"]}}, "pulse"),
    ('api.source("pulse", 3600, lambda view: {})\n    api.events("pulse", lambda p, c: [])', {}, "pulse"),
    ('api.source("pulse", 3600, lambda view: {})\n    api.events("ghost", lambda p, c: [])', {"events": {"pulse": ["t.x"], "ghost": ["t.y"]}}, "ghost"),
], ids=["operation-not-in-its-manifest", "events-source-not-in-its-manifest", "no-events-in-its-manifest", "events-on-a-source-it-does-not-register"])
def test_PLG_57_providing_or_attaching_what_its_manifest_does_not_declare_raises_in_register(poll, code, declares, named):
    """PLG-57 (PLG-17): odd provides an operation its manifest's `operations` does not declare (the
    sandbox declaring none itself, PLG-55: forge.create-branch included), or attaches an events function
    to a source its manifest's `events` does not declare, or to one it does not register: register
    raises, the view's note naming odd and the operation or the source; a's part shows."""
    poll.lister("a")
    poll.plugin("odd", f"def register(api):\n    {code}\n")
    manifest(poll, "odd", **declares)
    c = poll.start(["a", "odd"])
    view = c.refresh(PROJECT)
    assert titles(view) == ["a-0"], view
    assert notes_naming(view, "odd", named), view["notes"]


# --- PLG-55, PLG-56, PLG-61, PLG-68: operations its manifest declares ----------------------------------

STAMPER = '''
def stamp(view, arg):
    arg = arg if isinstance(arg, dict) else json.loads(arg)
    mark("provided kit kit.stamp " + json.dumps(arg, sort_keys=True))
    return said("kit.json", {"id": 4, "ok": True, "extra": "left out"})
def register(api):
    api.provide("kit.stamp", stamp)
'''
STAMP = {"kit.stamp": {"takes": {"text": "string"}, "answers": {"id": "integer", "ok": "boolean"}}}


def test_PLG_55_PLG_56_PLG_68_an_operation_its_manifest_declares_is_provided_and_answered_as_declared(poll):
    """PLG-55, PLG-56, PLG-68: kit's manifest declares kit.stamp (the sandbox declaring no operation
    itself), taking {text} and answering {id, ok}; kit provides it: `views.provided(project, "kit.stamp",
    {"text": "hi"})` runs kit's function with the argument and answers the declared fields alone."""
    poll.plugin("kit", STAMPER)
    manifest(poll, "kit", operations=STAMP)
    c = poll.start(["kit"])
    outcome = provided(c, PROJECT, "kit.stamp", {"text": "hi"})
    assert outcome == ("ok", {"id": 4, "ok": True}), outcome
    assert 'provided kit kit.stamp {"text": "hi"}' in poll.log(), poll.log()


@pytest.mark.parametrize("answer, field", [
    ({"id": "4", "ok": True}, "id"),
    ({"id": 4}, "ok"),
    ({"id": 4, "ok": "yes"}, "ok"),
], ids=["id-not-an-integer", "ok-missing", "ok-not-a-boolean"])
def test_PLG_61_an_answer_not_of_the_fields_its_manifest_declares_is_a_failed_provider(poll, answer, field):
    """PLG-61: kit's answer lacks a field its manifest declares for kit.stamp, or has one of another
    type than declared: views.provided answers that the provider failed, naming kit, the operation and
    the field."""
    poll.plugin("kit", STAMPER)
    manifest(poll, "kit", operations=STAMP)
    poll.answer("kit", answer)
    c = poll.start(["kit"])
    kind, said = provided(c, PROJECT, "kit.stamp", {"text": "hi"})
    assert kind != "missing", said
    text = said if kind == "error" else json.dumps(said)
    assert not (kind == "ok" and isinstance(said, dict) and set(said) == {"id", "ok"}), f"answered as done: {said}"
    assert [line for line in poll.log() if line.startswith("provided kit kit.stamp")], \
        f"PLG-61: kit's provider never ran (refused before it): {text}"
    assert "kit" in text and "kit.stamp" in text and re.search(rf"\b{field}\b", text.replace("kit.stamp", "")), text


def test_PLG_68_a_forge_operations_answer_is_what_its_providers_manifest_declares_not_the_cores(poll):
    """PLG-68, PLG-55: hub's manifest declares forge.create-branch answering {created, message, url}:
    the answer views.provided gives has the url hub answered, a field no core declaration has."""
    poll.plugin("hub", '''
def make(view, arg):
    return {"created": True, "message": "made", "url": "https://forge/branch", "extra": 1}
def register(api):
    api.provide("forge.create-branch", make)
''')
    manifest(poll, "hub", operations={"forge.create-branch": {
        "takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string", "url": "string"}}})
    c = poll.start(["hub"])
    outcome = provided(c, PROJECT, "forge.create-branch", {"name": "lead/x"})
    assert outcome == ("ok", {"created": True, "message": "made", "url": "https://forge/branch"}), outcome


# --- PLG-23: other keys, and items with other fields, kept -----------------------------------------------

def test_PLG_23_the_view_keeps_other_keys_and_item_fields_a_source_returns_without_a_note(poll):
    """PLG-23: wide's source returns, beside its list, a key no part has (`raw`) and an item with fields
    no item has (`sha`, `reviews`): the view keeps them as returned, with no note on wide."""
    poll.plugin("wide", '''
def s(view):
    return {"lists": [{"title": "s", "items": [{"title": "w", "url": "https://x/w", "sha": "abc123",
                                                  "reviews": [{"id": 9, "login": "rita"}]}]}],
            "raw": {"kept": "raw-marker-31"}}
def register(api):
    api.source("s", 3600, s)
''')
    c = poll.start(["wide"])
    view = c.refresh(PROJECT)
    assert not notes_naming(view, "wide"), view["notes"]
    [found] = [i for s in view.get("lists", []) for i in s.get("items", []) if i.get("title") == "w"] or [None]
    assert found is not None, f"wide's item is not in the view: {view}"
    assert found.get("sha") == "abc123" and found.get("reviews") == [{"id": 9, "login": "rita"}], found
    assert "raw-marker-31" in json.dumps(view), f"PLG-23: wide's `raw` is not kept in the view: {sorted(view)}"
