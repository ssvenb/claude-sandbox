"""Acceptance tests of REQUIREMENTS.md's Plugins › github: the project's view and its events while GitHub
fails or limits the plugin's requests (GH-25, GH-41, GH-44..GH-46) or the project has no token to ask it
with (GH-21), the whole way: HOME's polling service
polls project app, a subscriber gets its events, GitHub is hub.py's stand-in. What each source asks GitHub,
call by call: test_polling.py."""
import re
import time

import pytest
from support.harness import load

_hub = load("plugins/github/tests/acceptance/hub.py")
PROJECT, FAILURE, RUNNING, until, keys = _hub.PROJECT, _hub.FAILURE, _hub.RUNNING, _hub.until, _hub.keys
SOURCES = ("branch-ci", "branches", "issues", "pulls")
H1, H2 = "1" * 40, "2" * 40
FAILS = {"an error": (502, {"message": "Server Error"}, {}), "no answer": (None, None),
         "a rate limit": (429, {"message": "Too many requests"}, {"retry-after": "4"})}


@pytest.fixture
def view(hub):
    """The project's view, each source called once more (a refresh)."""
    from interfaces.driver.host import views
    client = views.connect()
    return lambda: client.refresh(PROJECT)


def lists(view) -> dict:
    return {k: view.get(k) for k in ("run_items", "lists", "branches")}


def failed(view) -> dict:
    """Each of the github plugin's sources whose last call failed: {source: why} (POLL-39)."""
    return {s["source"]: s.get("error") for s in view.get("sources") or [] if s["plugin"] == "github" and s["last_call"] == "failed"}


@pytest.mark.parametrize("fails", FAILS)
def test_GH_25_GH_46_POLL_12_the_last_lists_stay_with_a_note_and_the_events_are_caught_up(hub, view, fails):
    """GH-25, GH-46, POLL-12 (GH-41, GH-44): GitHub fails every request: the view keeps the pull requests,
    the issues and the branches, with a note in one line for each of the four sources, and does not say
    that the branches could not be listed. What changed meanwhile (#3 pushed; a's run finished) gives its
    events once GitHub answers again, each once; the notes go; calls that change nothing give none."""
    hub.pr(3, H1, ci=RUNNING)
    hub.issues = [{"number": 7, "title": "i", "url": "u7"}]
    hub.branches = ["main", "a"]
    hub.runs = [hub.run(20, "a", H1, status="in_progress")]
    stream = hub.stream()
    stream.held.want(PROJECT)  # as the dashboard does: the job workers stay between calls (POLL-37)
    before = until(lambda: (v := view()) and v.get("run_items") and v.get("branches") and v.get("lists") and v, 30)
    assert before and not failed(before), f"the project is not listed: {view()}"
    stream.take(0, quiet=1)

    hub.reply = lambda *a: FAILS[fails]
    hub.pr(3, H2, ci=RUNNING)
    hub.runs = [hub.run(20, "a", H1)]
    during = view()
    assert lists(during) == lists(before), f"GH-25: the last lists did not stay: {lists(during)}"
    assert "branches_error" not in during, during["branches_error"]
    assert sorted(failed(during)) == sorted(SOURCES), failed(during)
    for source in SOURCES:
        notes = [n for n in during["notes"] if f"'{source}'" in n and "'github'" in n]
        assert len(notes) == 1 and "\n" not in notes[0], during["notes"]
        if fails == "a rate limit":
            assert "rate limit" in notes[0].lower() and re.search(r"\b\d\d:\d\d UTC\b", notes[0]), notes
        elif fails == "an error":
            assert "Server Error" in notes[0], notes
    assert stream.take(0, quiet=1) == [], "a failed call gave events"

    hub.reply = None
    after = until(lambda: not failed(v := view()) and v, 30, every=1)
    assert after, f"the sources did not answer again: {failed(view())}"
    assert not [n for n in after["notes"] if "'github'" in n], after["notes"]
    got = stream.take(2, quiet=2)
    assert keys(got) == [("github.branch.ci-passed", "a", None), ("github.pr.pushed", "fix/3", 3)], got
    asked = len(hub.github.log)
    view()
    view()
    time.sleep(1)
    assert stream.take(0, quiet=1) == [], "an event came again"
    lists_asked = [r.status for r in hub.github.log[asked:] if r.path in (_hub.PULLS, _hub.RUNS)]
    assert lists_asked and set(lists_asked) == {304}, f"GH-42, GH-44: not asked conditionally: {lists_asked}"


@pytest.mark.parametrize("lost", ["none configured", "the mint failed"])
def test_GH_21_POLL_12_without_a_token_the_last_lists_stay_with_a_note_and_the_events_are_caught_up(
        hub, view, github, credentials_service, lost):
    """GH-21, POLL-12, POLL-39, POLL-41: the project's github-app token goes, its `groupTokens` entry taken
    away (PLG-35) or its mint failing (PLG-36; the credentials service started anew, so that it keeps no
    earlier token, CRED-12): each of the four sources' calls fails with one line saying that there is none
    and why, and asks GitHub nothing; the view keeps the pull requests, the issues and the branches. What
    changed meanwhile (#3 pushed; a's run finished) gives its events once there is a token again."""
    hub.pr(3, H1, ci=RUNNING)
    hub.issues = [{"number": 7, "title": "i", "url": "u7"}]
    hub.branches = ["main", "a"]
    hub.runs = [hub.run(20, "a", H1, status="in_progress")]
    stream = hub.stream()
    stream.held.want(PROJECT)
    before = until(lambda: (v := view()) and v.get("run_items") and v.get("branches") and v.get("lists") and v, 30)
    assert before and not failed(before), f"the project is not listed: {view()}"
    stream.take(0, quiet=1)

    forge, mint, tokens = hub.forge, github.mint.read_text(), hub.forge.group["plugins"].pop("a-github-provider")
    if lost == "none configured":
        why = "no plugin enabled for the project without a role provides github-app tokens"
        forge.write()
    else:
        why = "mint-gh-token: HTTP 500 try later"
        forge.group["plugins"]["a-github-provider"] = tokens
        github.mint.write_text(f'#!/bin/sh\necho "{why}" >&2\necho "more" >&2\nexit 1\n')
        credentials_service.restart()
    # Until the polling service has noticed: some note says why there is no token.
    assert until(lambda: any(why in n for n in view()["notes"]), 30, every=1), f"the token did not go: {view()['notes']}"
    view()  # each source called once more, a call under way when the token went done
    hub.pr(3, H2, ci=RUNNING)
    hub.runs = [hub.run(20, "a", H1)]
    asked = len(hub.github.log)
    during = view()
    assert lists(during) == lists(before), f"GH-21: the last lists did not stay: {lists(during)}"
    assert "branches_error" not in during, during["branches_error"]
    assert sorted(failed(during)) == sorted(SOURCES), failed(during)
    for source in SOURCES:
        notes = [n for n in during["notes"] if f"'{source}'" in n and "'github'" in n]
        assert len(notes) == 1 and "\n" not in notes[0], during["notes"]
        assert "no github-app token" in notes[0] and why in notes[0], notes
    assert len(hub.github.log) == asked, f"GH-21: GitHub was asked: {_hub.shown(hub.github.log[asked:])}"
    assert stream.take(0, quiet=1) == [], "a failed call gave events"

    forge.group["plugins"]["a-github-provider"] = tokens
    forge.write()
    github.mint.write_text(mint)
    after = until(lambda: not failed(v := view()) and v, 30, every=1)
    assert after, f"the sources did not answer again: {failed(view())}"
    assert not [n for n in after["notes"] if "'github'" in n], after["notes"]
    got = stream.take(2, quiet=2)
    assert keys(got) == [("github.branch.ci-passed", "a", None), ("github.pr.pushed", "fix/3", 3)], got
