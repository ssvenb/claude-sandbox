"""src/interfaces/driver/host/views.py's Watch: projects' views as the polling service pushes them,
for a driver that reads them while it runs (the web UI server: WEB-232; the delegation service's
wait: ORC-111), on a service of its own process (as its unit starts it) with a job command of the test's own."""
import threading

import pytest
from support.poll import Served, until

from interfaces.driver.host import views


@pytest.fixture
def served(short_tmp, monkeypatch):
    s = Served(short_tmp, monkeypatch)
    yield s
    s.stop()


def watched(served):
    """A Watch on a client of the service, and what it was told, in order: (project, view)."""
    told = []
    w = views.Watch(served.client(), lambda project, view: told.append((project, view)))
    w.told = told
    return w


def listed(view):
    return view is not None and [i["title"] for lst in view["lists"] for i in lst["items"]]


def test_a_project_wanted_is_subscribed_to_and_its_views_come_as_they_change(served):
    """WEB-232, POLL-06, POLL-16: wanted naming no interval, its view at once, then each change."""
    served.world.project("p", sources=(("lister", "pulls", 2),))
    w = watched(served)
    w.want(["p"])
    assert w.told[0][0] == "p" and w.error is None
    until(lambda: listed(w.view("p")) == ["lister/pulls"])
    served.world.answer("p", "lister", "pulls", {"lists": [{"title": "PRs", "items": [{"title": "ok now", "url": "u"}]}]})
    until(lambda: listed(w.view("p")) == ["ok now"], timeout=15)
    assert ("p", w.view("p")) in w.told
    w.close()


def test_a_project_already_watched_is_not_asked_again_and_a_new_one_is(served):
    served.world.project("p")
    served.world.project("q")
    w = watched(served)
    w.want(["p"])
    held, asked = w.held, []
    subscribe = held.subscribe
    held.subscribe = lambda project: asked.append(project) or subscribe(project)
    w.want(["p"])
    assert w.held is held and asked == []
    w.want(["p", "q"])
    assert w.held is held and asked == ["q"] and w.asked == {"p", "q"}
    until(lambda: "q" in [p for p, _ in w.told])  # p may be told again before it: its view is pushed as it changes
    w.close()


def test_a_project_not_of_its_directory_is_left_out_and_the_others_watched(served):
    served.world.project("p")
    w = watched(served)
    w.want(["nope", "p"])
    assert w.asked == {"p"} and w.error is None and w.view("nope") is None
    w.close()


def test_a_project_whose_file_goes_is_told_gone_and_wanted_again_once_it_is_back(served):
    served.world.project("p")
    w = watched(served)
    w.want(["p"])
    until(lambda: listed(w.view("p")))
    (served.world.projects / "p.json").unlink()
    until(lambda: ("p", None) in w.told)
    assert w.view("p") is None and w.asked == set()
    w.close()


def test_a_service_lost_keeps_the_views_says_why_and_is_reached_again_with_every_project(served):
    """A driver goes on while the service is away (it left, or made way for newer code): the views
    as they last came, and once it answers again every project wanted and subscribed to anew. A new
    service has no views (POLL-20): its "not described yet" replaces none of them (#277 review)."""
    served.world.project("p")
    served.world.project("q")
    w = watched(served)
    w.want(["p", "q"])
    until(lambda: listed(w.view("p")) and listed(w.view("q")))
    first, told = w.held, len(w.told)
    served.stop()
    until(lambda: w.held is None)
    assert w.error == "the polling service hung up" and listed(w.view("p")) == ["lister/pulls"]
    served.world.answer("p", "lister", "pulls", {"lists": [{"title": "PRs", "items": [{"title": "again", "url": "u"}]}]},
                        sleep=1)  # the new service's first answer comes a moment after it is asked
    served.start()  # its unit started again (POLL-01: no client starts one)
    w.want(["p", "q"])  # the new service, reached by this ask
    assert w.held is not None and w.held is not first and w.asked == {"p", "q"} and w.error is None
    until(lambda: listed(w.view("p")) == ["again"])
    after = w.told[told:]
    assert after and all(v["described"] is not False and listed(v) for _, v in after)  # never blank in between
    assert listed(w.view("q")) == ["lister/pulls"]
    w.close()


def test_a_not_described_view_replaces_no_described_one_but_one_not_described_yet_and_a_gone_project():
    """kept(): what a project's view is, a view having come after another."""
    good, blank = {"lists": [1], "described": True}, {"lists": [], "described": False}
    assert views.kept(good, blank) is good
    assert views.kept(blank, good) is good and views.kept(None, blank) is blank and views.kept(blank, blank) is blank
    assert views.kept(good, None) is None  # gone
    assert views.kept({"lists": [1]}, blank) == {"lists": [1]}  # no word of it: described


def test_a_view_whose_sources_were_all_called_and_failed_replaces_a_described_one():
    """GH-21, WEB-329, POLL-39: no source has a result (not described, POLL-15), but each says why: the
    driver gets it; while one was not called yet, the last view stays."""
    def view(*calls):
        return {"lists": [], "described": False, "sources": [{"plugin": "p", "source": str(n), "last_call": c} for n, c in enumerate(calls)]}
    good, failed = {"lists": [1], "described": True, "sources": []}, view("failed", "failed")
    assert views.kept(good, failed) is failed
    assert views.kept(good, view("failed", "not yet")) is good


def test_a_watch_starts_from_the_views_it_is_given_and_a_blank_answer_keeps_them(served):
    """A driver's views kept from an earlier Watch (the delegation service's: one a wait) stand
    while a new service has none."""
    served.world.project("p")
    served.world.answer("p", "lister", "pulls", {"lists": []}, sleep=2)
    good = {"lists": [{"title": "PRs", "items": [{"title": "kept", "url": "u"}]}], "notes": [], "described": True}
    told = []
    w = views.Watch(served.client(), lambda project, view: told.append(view), views={"p": good})
    w.want(["p"])
    assert told == [good] and w.view("p") is good
    w.close()


def test_a_service_that_cannot_be_reached_is_an_error_and_no_connection(served, monkeypatch):
    served.world.project("p")
    c = served.client()

    def refuse():
        raise views.Failed("the polling service did not start")
    monkeypatch.setattr(c, "hold", refuse)
    w = views.Watch(c)
    w.want(["p"])
    assert w.error == "the polling service did not start" and w.held is None and w.asked == set()


def test_once_closed_its_wants_end_and_it_asks_nothing_more(served):
    """POLL-07: a want lasts while its connection is open; a wait's ends with it (ORC-111)."""
    served.world.project("p")
    w = watched(served)
    w.want(["p"])
    held = w.held
    w.close()
    assert w.held is None
    assert list(held) == []  # its connection is closed: nothing more comes on it
    w.want(["p"])
    assert w.held is None


def test_a_watch_closed_while_it_connects_closes_that_connection(served, monkeypatch):
    served.world.project("p")
    c = served.client()
    w = views.Watch(c)
    opened, real = [], c.hold

    def hold():
        h = real()
        opened.append(h)
        w.close()  # closed meanwhile, from another thread
        return h
    monkeypatch.setattr(c, "hold", hold)
    w.want(["p"])
    assert w.held is None and list(opened[0]) == []


def test_a_view_pushed_before_the_subscription_is_answered_is_not_overwritten_by_that_older_answer(served):
    """The answer to `subscribe` is the view then; a push read before it is newer."""
    served.world.project("p")
    w = views.Watch(served.client())
    gate = threading.Event()
    with w.lock:
        w.pushes["p"] = 0
    real = views.Watch._open

    def opened(self):
        held = real(self)
        sub = held.subscribe

        def subscribe(project):
            view = sub(project)
            with self.lock:  # a push came meanwhile
                self.pushes[project] += 1
                self.views[project] = {"lists": [], "newer": True}
            gate.set()
            return view
        held.subscribe = subscribe
        return held
    w._open = opened.__get__(w)
    w.want(["p"])
    assert gate.is_set() and w.view("p") == {"lists": [], "newer": True}
    w.close()


def test_the_driver_is_never_told_an_older_view_after_a_newer_one(served):
    """#277 review: the subscription's answer kept, then a push kept and told before that answer
    is told: the driver's last word is the push's, as the Watch's own is."""
    served.world.project("p")
    told = []
    w = views.Watch(served.client(), lambda project, view: told.append(view))
    real = views.Watch._open

    def opened(self):
        held = real(self)
        sub = held.subscribe

        def subscribe(project):
            view = sub(project)
            real_tell = self._tell

            def tell_late(project_):  # the answer is told only after a push came, was kept and told
                self._tell = real_tell
                with self.lock:
                    self.pushes[project_] = self.pushes.get(project_, 0) + 1
                    self.views[project_] = {"lists": [], "newer": True}
                real_tell(project_)
                real_tell(project_)
            self._tell = tell_late
            return view
        held.subscribe = subscribe
        return held
    w._open = opened.__get__(w)
    w.want(["p"])
    assert told and told[-1] == {"lists": [], "newer": True} == w.view("p")
    w.close()


def test_a_projects_events_are_told_to_events_and_no_view_of_them(served):
    """POLL-40, ORC-272: the events the service sends of a project wanted are told `events(project,
    events)`; its view stays what it was."""
    served.world.project("p", sources=(("lister", "pulls", 3600),))
    one = {"name": "x.y", "branch": "b", "fields": {"head": "c0ffee"}}
    served.world.emits("p", "lister", "pulls", events=[one], declared=["x.y"])
    told, views_told = [], []
    w = views.Watch(served.client(), lambda project, view: views_told.append(project),
                    events=lambda project, events: told.append((project, events)))
    w.want(["p"])
    until(lambda: w.view("p") is not None, timeout=15)  # its first result: a baseline, no events (POLL-41)
    until(lambda: served.client().refresh("p") and told, timeout=15)
    assert told[0] == ("p", [one]) and w.view("p") is not None
    w.close()
