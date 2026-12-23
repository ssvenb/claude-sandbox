"""Acceptance tests of REQUIREMENTS.md's Plugins › github: what the plugin's sources do where GitHub
answers that a rate limit is exceeded (GH-45, GH-46), with any other error, or not at all (GH-25), call by
call: each source in its job worker as the polling service runs it (hub.py's Worker), whose clock the test
moves. The same on the polling service: test_polling_service.py."""
import re
import time
from datetime import datetime, timezone

import pytest
from support.harness import load

_hub = load("plugins/github/tests/acceptance/hub.py")
shown, PULLS, RUNS, GRAPHQL = _hub.shown, _hub.PULLS, _hub.RUNS, _hub.GRAPHQL
good, only_asked_whether, world = _hub.good, _hub.only_asked_whether, _hub.world


# --- a rate limit: GH-45, GH-46 -----------------------------------------------------------------------------

MARK = "7F3A:99"  # in each of GitHub's answers: none of it is in the note (GH-46)
SECONDARY = "You have exceeded a secondary rate limit. Please wait a few minutes before you try again."
RESET = "the reset time"  # what a form's pause lasts until, where not a number of seconds after the answer
RESET_IN = 1800


def left(remaining):
    return {"x-ratelimit-remaining": str(remaining), "x-ratelimit-reset": RESET}


# Each form GH-45 names: (HTTP status, GitHub's answer, its headers, until when nothing is asked)
REST = {
    "429 with retry-after": (429, "Too many requests", {"retry-after": "120"}, 120),
    "429 with no header": (429, "Too many requests", {}, 60),
    "429 with a reset and no remaining": (429, "Too many requests", {"x-ratelimit-reset": RESET}, RESET),
    "429 with retry-after and a reset": (429, "Too many requests", {"retry-after": "120", **left(0)}, 120),
    "403 with retry-after": (403, "Forbidden", {"retry-after": "90", **left(4000)}, 90),
    "403 with nothing remaining": (403, "Forbidden", left(0), RESET),
    "403 naming a rate limit, some remaining": (403, SECONDARY, left(4000), 60),
    "403 naming a rate limit, no header": (403, "API rate limit exceeded for installation ID 1.", {}, 60),
}


def errors(message, type_=None):
    return {"data": {"repository": None}, "errors": [{**({"type": type_} if type_ else {}), "message": f"{message} ({MARK})"}]}


QUERY = {
    "200 RATE_LIMITED": (200, errors("Sorry", "RATE_LIMITED"), left(0), RESET),
    "200 RATE_LIMIT with no header": (200, errors("Sorry", "RATE_LIMIT"), {}, 60),
    "400 RATE_LIMITED": (400, errors("Sorry", "RATE_LIMITED"), {"retry-after": "120"}, 120),
    "200 an error with nothing remaining": (200, errors("Sorry"), left(0), RESET),
    "200 an error with retry-after": (200, errors("Sorry"), {"retry-after": "90", **left(4000)}, 90),
    "200 an error naming a rate limit, some remaining": (200, errors("API rate limit exceeded for installation ID 1."), left(4000), 60),
    "403 naming a rate limit": (403, {"message": f"{SECONDARY} ({MARK})"}, {}, 60),
    "429 with no header": (429, {"message": f"Too many requests ({MARK})"}, {}, 60),
}


def times(when) -> set:
    """`when` as the note may give it: its minute, or the next one where it is within a minute."""
    return {datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M UTC") for t in (when, when + 59)}


def named(error) -> set:
    return set(re.findall(r"\b\d\d:\d\d UTC\b", error))


def limited(hub, w, path, form) -> list:
    """What is wrong with the source where GitHub answers its request of `path` in `form`: the call
    fails, saying until when, and sends nothing after that answer; so does one 5 s before that time,
    which sends nothing at all; one after it asks again and answers."""
    status, said, headers, until = form
    said = said if isinstance(said, dict) else {"message": f"{said} ({MARK})"}
    wrong, reset = [], int(w.now()) + RESET_IN
    hub.reply = lambda method, at, body: (status, said, {k: str(reset) if v == RESET else v for k, v in headers.items()}) \
        if at == path else None
    before = w.now()
    result, error = w.call()
    after = w.now()
    hub.reply = None
    first, last = (reset, reset) if until == RESET else (before + until, after + until)

    def note(which, error):
        if error is None:
            wrong.append(f"{which} did not fail (GH-46)")
        elif "rate limit" not in error.lower() or "\n" in error or MARK in error or not named(error) \
                or not named(error) <= times(first) | times(last):
            wrong.append(f"{which}'s line is not one that GitHub's rate limit is reached until {sorted(times(first))} (GH-46): {error!r}")
    note("the call", error)
    if not w.log or w.log[-1].path != path or len(w.asked(path)) != 1:
        wrong.append(f"it went on asking after that answer (GH-45): {shown(w.log)}")
    w.at(first - 5)
    result, error = w.call()
    if w.log:
        wrong.append(f"it asked GitHub 5 s before the pause's end (GH-45): {shown(w.log)}")
    note("a call in the pause", error)
    w.at(last + 2)
    result, error = w.call()
    if error is not None or not w.log:
        wrong.append(f"2 s after the pause's end it did not ask again (GH-45): {error}")
    return wrong


@pytest.mark.parametrize("source, path, forms", [
    ("branch-ci", RUNS, REST), ("issues", GRAPHQL, QUERY), ("branches", GRAPHQL, QUERY),
    ("pulls", PULLS, REST), ("pulls", RUNS, REST), ("pulls", GRAPHQL, QUERY),
], ids=["branch-ci", "issues", "branches", "pulls-its-pull-requests", "pulls-its-runs", "pulls-in-full"])
def test_GH_45_GH_46_a_rate_limit_pauses_the_source_until_the_time_github_gave(hub, worker, source, path, forms):
    """GH-45, GH-46: each form of a rate limit answer: no request until `retry-after`'s seconds have passed,
    else, unless some are left, until `x-ratelimit-reset`, else for 60 s; the calls until then fail with
    one line saying so and until when, in UTC."""
    world(hub)
    w = worker(source)
    good(w)
    wrong = {}
    for name, form in forms.items():
        w.ahead += 400  # pulls: a full request is due (GH-43)
        if found := limited(hub, w, path, form):
            wrong[name] = found
    assert not wrong, "\n".join(f"{name}: {'; '.join(found)}" for name, found in wrong.items())


def test_GH_45_a_page_of_the_branches_answered_with_a_rate_limit_is_the_last_asked_for(hub, worker):
    """GH-45, GH-46: the second page of the branches is refused: no third request, and the call fails."""
    page = {"data": {"repository": {"defaultBranchRef": {"name": "main"}, "branches": {
        "nodes": [{"name": "main", "target": {"committedDate": None}}], "pageInfo": {"hasNextPage": True, "endCursor": "1"}}}}}
    hub.reply = lambda method, path, body: (200, errors("Sorry", "RATE_LIMITED"), {"retry-after": "120"}) \
        if body["variables"].get("after") else (200, page)
    w = worker("branches")
    result, error = w.call()
    assert error and "rate limit" in error.lower() and len(w.log) == 2, f"{error}: {shown(w.log)}: {result}"
    result, error = w.call()
    assert error and "rate limit" in error.lower() and not w.log, f"{error}: {shown(w.log)}"


@pytest.mark.parametrize("source, path", [("branch-ci", RUNS), ("pulls", PULLS), ("issues", GRAPHQL), ("branches", GRAPHQL)])
def test_GH_45_the_pause_ends_with_its_job_worker_and_a_new_one_refused_pauses_anew(hub, worker, source, path):
    """GH-45 (POLL-10): while a source's job worker is paused, a new one of that source asks GitHub, and,
    refused, pauses itself; the first one's pause stays its own."""
    world(hub)
    hub.reply = lambda method, at, body: (429, {"message": "Too many requests"}, {"retry-after": "120"}) if at == path else None
    for w in (worker(source), worker(source)):
        result, error = w.call()
        assert w.asked(path) and error and "rate limit" in error.lower(), f"{error}: {shown(w.log)}: {result}"
        result, error = w.call()
        assert not w.log and error and "rate limit" in error.lower(), f"{error}: {shown(w.log)}: {result}"


def test_GH_45_pulls_paused_within_the_5_minutes_gives_its_earlier_result_after_it(hub, worker):
    """GH-45, GH-42: a list is refused with a rate limit; the pause over, nothing changed since the last
    full request: the lists alone are asked for, and the earlier result comes again."""
    world(hub)
    w = worker("pulls")
    first = good(w)
    w.ahead = 10
    assert limited(hub, w, PULLS, REST["429 with no header"]) == []
    assert good(w) == first
    only_asked_whether(w, PULLS, RUNS)


@pytest.mark.parametrize("source, path", [("branch-ci", RUNS), ("issues", GRAPHQL)])
def test_GH_45_an_error_that_is_no_rate_limit_and_an_answer_with_none_left_pause_nothing(hub, worker, source, path):
    """GH-45 (the other way round), GH-25: a 403 for a missing permission and a 502, requests remaining,
    are GitHub's answers, not a rate limit, and the next call asks again; so it does after a good answer
    that says none remain."""
    world(hub)
    w = worker(source)
    for status, message in ((403, "Resource not accessible by integration"), (502, "Server Error")):
        hub.reply = lambda *a: (status, {"message": message}, {"x-ratelimit-remaining": "4000", "x-ratelimit-reset": str(int(time.time()) + 1800)})
        result, error = w.call()
        assert error and message in error and "rate limit" not in error.lower(), f"{status}: {error!r}, {result}"
        hub.reply = None
        good(w)
        assert w.log, f"it paused after a {status}"
    hub.reply = lambda *a: (200, {"workflow_runs": []} if path == RUNS else {"data": {"repository": {"issues": {"nodes": []}}}},
                            {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 1800)})
    good(w)
    good(w)
    assert w.log, "it paused after an answer that was no rate limit's"


# --- any other error: GH-25 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("source, path", [("pulls", PULLS), ("pulls", RUNS), ("pulls", GRAPHQL), ("branch-ci", RUNS),
                                          ("issues", GRAPHQL), ("branches", GRAPHQL)])
def test_GH_25_a_sources_call_fails_with_githubs_answer_in_one_line_or_that_it_did_not_answer(hub, worker, source, path):
    """GH-25: each request a source makes, answered with an error, or not at all: the call fails, saying
    so in one line; a GraphQL error in a 200 is one too."""
    world(hub)
    w = worker(source)
    answers = {"a 502": (502, {"message": "Server Error\nnode 12"}), "no answer": (None, None)}
    if path == GRAPHQL:
        answers["errors in a 200"] = (200, {"data": None, "errors": [{"type": "NOT_FOUND", "message": "Server Error\nnode 12"}]})
    for name, reply in answers.items():
        hub.reply = lambda method, at, body: reply if at == path else None
        result, error = w.call()
        assert error is not None, f"{name}: the call did not fail: {result}; it asked {shown(w.log)}"
        assert "\n" not in error, f"{name}: {error!r}"
        if name == "no answer":
            assert re.search(r"github.*\b(not|no|never)\b.*\banswer", error, re.I), f"it does not say that GitHub did not answer: {error!r}"
        else:
            assert "Server Error" in error and "node 12" in error, f"{name}: {error!r}"
    hub.reply = None
    good(w)
