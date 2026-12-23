"""plugins/github: what its sources ask GitHub and remember between two calls (GH-25, GH-41..GH-46), run
in-process with github.py's calls faked and the clock the test's."""
import types

import pytest
from support.harness import load

A, B = ("p1", "r1"), ("p2", "r1")  # the two lists' ETags
START = 1_000_020  # 13:47:00 UTC


@pytest.fixture
def hub(monkeypatch):
    """The plugin (`.plugin`) with a GitHub whose functions answer `.says[name]` (raised, where an
    exception), `.asked` what was asked, (name, its own arguments); `.now` the clock."""
    plugin = load("plugins/github/plugin.py")
    h = types.SimpleNamespace(plugin=plugin, asked=[], now=START, view=types.SimpleNamespace(config=lambda *a: "", repo="https://github.com/o/r"), says={
        "changed": (True, A), "pulls": {"open": [], "merged": []}, "runs": ([], "r1"), "issues": [],
        "branches": {"branches": [], "more": False, "default": None}})
    h.Error = plugin._github().GitHubError

    def fake(name):
        def answer(api, token, owner, repo, *args):
            assert (api, token, owner, repo) == ("api", "t", "o", "r")
            h.asked.append((name, *args))
            if isinstance(h.says[name], Exception):
                raise h.says[name]
            return h.says[name]
        return answer
    github = types.SimpleNamespace(GitHubError=h.Error, **{name: fake(name) for name in h.says})

    class Project:
        ask = plugin.Project.ask

        def __init__(self, view):
            self.token, self.slug, self.github, self.api, self.view = "t", ("o", "r"), github, "api", view
    monkeypatch.setattr(plugin, "Project", Project)
    monkeypatch.setattr(plugin.time, "time", lambda: h.now)

    def call(source):
        h.asked.clear()
        return getattr(plugin, source)(h.view)
    h.call = call
    return h


def merged(number):
    return {"open": [], "merged": [{"number": number, "title": "t", "url": "u", "headRefName": "b"}]}


def test_pulls_asks_in_full_first_where_a_list_changed_and_after_5_minutes(hub):
    """GH-42, GH-43: else it gives its result again; the 5 minutes count from the last full request."""
    first = hub.call("pulls")
    assert first == {"run_items": []} and hub.asked == [("changed", (None, None)), ("pulls",)]
    hub.says.update(changed=(False, A), pulls=merged(1))
    hub.now += 299
    assert hub.call("pulls") == first and hub.asked == [("changed", A)]
    hub.now += 1
    second = hub.call("pulls")
    assert [i["number"] for i in second["run_items"]] == [1] and hub.asked == [("changed", A), ("pulls",)]
    hub.says.update(changed=(True, B), pulls=merged(2))
    hub.now += 10
    assert [i["number"] for i in hub.call("pulls")["run_items"]] == [2]
    hub.says["changed"] = (False, B)
    hub.now += 299
    hub.call("pulls")
    assert hub.asked == [("changed", B)]


def test_pulls_forgets_no_change_where_the_full_request_fails(hub):
    """GH-42, GH-43: the lists' new ETags are kept only once the full request was answered."""
    hub.call("pulls")
    hub.says.update(changed=(True, B), pulls=hub.Error("HTTP 502", 502))
    with pytest.raises(RuntimeError, match="^HTTP 502$"):
        hub.call("pulls")
    hub.says["pulls"] = merged(1)
    assert hub.call("pulls")["run_items"] and hub.asked == [("changed", A), ("pulls",)]


def test_branch_ci_returns_the_runs_it_read_in_one_request_without_a_forks(hub):
    """GH-41, GH-44: the runs' fields its events function takes, whatever event started them; a fork's run is no branch of the
    repo's; not changed since, the same result again."""
    run = {"id": 2, "head_branch": "a", "head_sha": "a1", "status": "completed", "conclusion": "success", "html_url": "r2",
           "event": "schedule"}
    hub.says["runs"] = ([{**run, "head_repository": {"full_name": "o/r"}, "extra": 1},
                         {**run, "id": 1, "head_repository": {"full_name": "fork/r"}}], "r1")
    assert hub.call("branch_ci") == {"workflow_runs": [run]} and hub.asked == [("runs", None)]
    hub.says["runs"] = (None, "r1")
    assert hub.call("branch_ci") == {"workflow_runs": [run]} and hub.asked == [("runs", "r1")]


SOURCES = [("pulls", "changed"), ("pulls", "pulls"), ("branch_ci", "runs"), ("issues", "issues"), ("branches", "branches")]


@pytest.mark.parametrize("source, what", SOURCES)
def test_a_rate_limit_pauses_the_source_until_its_time(hub, source, what):
    """GH-45, GH-46: nothing more is asked, in that call and until then; each call fails saying until when."""
    good, hub.says[what] = hub.says[what], hub.Error("HTTP 429 id 7F", 429, START + 90)
    said = "^GitHub's rate limit is reached, until 13:49 UTC$"  # 13:48:30, rounded up
    with pytest.raises(RuntimeError, match=said):
        hub.call(source)
    assert hub.asked[-1][0] == what
    hub.says[what] = good
    hub.now += 89
    with pytest.raises(RuntimeError, match=said):
        hub.call(source)
    assert hub.asked == []
    hub.now += 1
    hub.call(source)
    assert hub.asked


@pytest.mark.parametrize("source, what", SOURCES)
def test_any_other_error_fails_the_call_and_the_next_one_asks_again(hub, source, what):
    """GH-25: with GitHub's answer, or that it did not answer."""
    good = hub.says[what]
    for error, said in ((hub.Error("GET u: HTTP 502 Server Error", 502), "^GET u: HTTP 502 Server Error$"),
                        (hub.Error("GET u: refused"), "^GitHub did not answer: GET u: refused$")):
        hub.says[what] = error
        with pytest.raises(RuntimeError, match=said):
            hub.call(source)
    hub.says[what] = good
    hub.call(source)
    assert hub.asked


def test_pulls_timeout_covers_its_three_requests_at_their_own_limit():
    """PLG-25, POLL-11: a slow GitHub gets no job worker killed, and with it what it remembers; more than
    the three requests, as the token's mint comes before them."""
    plugin, timeouts = load("plugins/github/plugin.py"), {}
    skip = lambda *a, **k: None  # noqa: E731
    plugin.register(types.SimpleNamespace(
        source=lambda name, seconds, fn, timeout=30: timeouts.update({name: timeout}),
        on_start=skip, credential=skip, events=skip, action=skip, provide=skip))
    assert 3 * plugin._github().TIMEOUT < timeouts["pulls"] <= 120
