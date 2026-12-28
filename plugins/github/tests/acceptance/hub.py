"""The stand-in world of the github plugin's sources, for test_events.py, test_polling.py,
test_rate_limit.py and test_polling_service.py (conftest.py hands them the fixtures `hub` and `worker`): conftest's `forge` (project app, group
work, its repo o/app) with a GitHub that answers its sources too, a subscriber of the project on HOME's
polling service (Stream), and a source's job worker run alone, its clock the test's (Worker).

GitHub's GraphQL answers the project's pull requests, issues and branches; its REST the two lists GH-42
names, as GitHub does: GET /repos/o/app/pulls (`state`, `sort`, `direction`, `per_page`, with GitHub's
defaults) and GET /repos/o/app/actions/runs (`per_page`), each answer with an `ETag`, and `304 Not
Modified` where the request's `If-None-Match` names it (conftest's RestGitHub).

A check run says which event started its GitHub Actions workflow run (`checkSuite { workflowRun { event } }`,
`workflowRun` null for another app's check), to a query that asks for it alone; a workflow run in REST always
(`event`)."""
import json
import os
import re
import subprocess
import threading
import time
import types
import urllib.parse

import pytest
from support.harness import REPO
from support.plugins import as_plugin

PROJECT = "app"
PULLS, RUNS, GRAPHQL = "/repos/o/app/pulls", "/repos/o/app/actions/runs", "/graphql"
H1 = "1" * 40


def shaped(x) -> bool:
    return isinstance(x, dict) and {"name", "branch", "fields"} <= set(x)


def events_of(push) -> list:
    """The events a push carries for the project: {name, branch, fields} each."""
    if not isinstance(push, dict) or push.get("project") != PROJECT:
        return []
    if shaped(push):
        return [push]
    found = []
    for key, value in push.items():
        if key not in ("project", "view"):
            found += [x for x in (value if isinstance(value, list) else [value]) if shaped(x)]
    return found


def until(check, timeout=30.0, every=0.2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if last := check():
            return last
        time.sleep(every)
    return None


class Stream:
    """A subscriber of the project (a held connection of the driver interface's client): its events."""

    def __init__(self, client):
        self.client = client
        self.held = client.hold()
        self.pushes = []
        self.held.subscribe(PROJECT)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for push in self.held:
            self.pushes.append(push)

    def events(self) -> list:
        return [e for p in list(self.pushes) for e in events_of(p)]

    def take(self, count, timeout=40.0, quiet=4.0) -> list:
        """The events since the last take, once `count` came and `quiet` s passed without more; fails
        saying what came and what the view's notes said where fewer came within `timeout`."""
        start = getattr(self, "_taken", 0)
        if until(lambda: len(self.events()) - start >= count, timeout) is None:
            notes = self.client.get(PROJECT).get("notes")
            raise AssertionError(f"{len(self.events()) - start} events of {count} came within {timeout:g} s: "
                                 f"{self.events()[start:]}; the view's notes: {notes}")
        time.sleep(quiet)
        got = self.events()[start:]
        self._taken = start + len(got)
        return got

    def close(self):
        self.held.close()


def keys(events) -> list:
    """Each event as (name, branch, number), sorted."""
    return sorted((e["name"], e["branch"], e["fields"].get("number")) for e in events)


def check(event, conclusion="SUCCESS") -> dict:
    """A check run of a GitHub Actions workflow run that `event` started (None: another app's check), finished
    with `conclusion`; None: still running."""
    return {"__typename": "CheckRun", "status": "COMPLETED" if conclusion else "IN_PROGRESS", "conclusion": conclusion,
            "checkSuite": {"workflowRun": {"event": event} if event else None}}


def commit_status(state) -> dict:
    """A commit status: SUCCESS, FAILURE, ERROR or PENDING."""
    return {"__typename": "StatusContext", "state": state}


SUCCESS = [check("push")]
FAILURE = [check("push"), check("push", "FAILURE")]
RUNNING = [check("push", None)]
ASKS_EVENT = re.compile(r"\bcheckSuite\b.*\bworkflowRun\b.*\bevent\b", re.S)


def rollup_state(checks) -> str:
    said = [c.get("state") or c.get("conclusion") or "PENDING" for c in checks]
    return "FAILURE" if {"FAILURE", "ERROR"} & set(said) else "PENDING" if "PENDING" in said else "SUCCESS"


@pytest.fixture
def hub(forge):
    """The `forge` fixture's stand-in GitHub, answering GitHub's GraphQL for the project's pull requests,
    issues and branches and its REST lists as well (see above). `.pr(number, …)` sets a pull request
    (head branch fix/<number>), open, merged or closed, which makes it the one updated last; `.ci(number, ci)`
    its checks alone, which leaves its `updated_at` as it was, as on GitHub; `.runs` the workflow runs,
    newest first; `.issues`, `.branches`; `.stream()` a subscriber of the project.
    `.reply(method, path, body)`, where set, answers instead: (status, answer[, headers]), None to answer
    as usual. `.then(paths, fn)`: `fn()` once, when each of `paths` has been answered from now on, before the
    last of those answers is sent: a change GitHub's answers do not hold yet."""
    gh = forge.github
    h = types.SimpleNamespace(prs={}, runs=[], issues=[], branches=["main"], reply=None, github=gh, forge=forge, streams=[])
    rest, updates, waiting = gh.route, iter(range(1, 10**6)), []
    gh.takes = lambda url: {"params": dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))}

    def node(p, query):
        checks = p["ci"] if ASKS_EVENT.search(query) else [{k: v for k, v in c.items() if k != "checkSuite"} for c in p["ci"]]
        reviews = [{"id": f"PRR_{r['id']}", "databaseId": r["id"], "author": {"login": r["login"]}, "state": r["state"],
                    "submittedAt": "2026-12-20T10:00:00Z", "commit": {"oid": p["head"]}} for r in p["reviews"]]
        rollup = {"state": rollup_state(checks), "contexts": {"nodes": checks}} if checks else None
        return {"number": p["number"], "title": f"PR {p['number']}", "url": f"https://github.com/o/app/pull/{p['number']}",
                "headRefName": f"fix/{p['number']}", "headRefOid": p["head"], "baseRefName": "main",
                "isDraft": p["draft"], "isCrossRepository": p["fork"], "state": "MERGED" if p["merged"] else "OPEN",
                "merged": p["merged"], "mergedAt": "2026-12-20T11:00:00Z" if p["merged"] else None,
                "commits": {"nodes": [{"commit": {"oid": p["head"], "statusCheckRollup": rollup}}]},
                "reviews": {"nodes": reviews}, "latestReviews": {"nodes": reviews}}

    def listed_pulls(params):
        """GitHub's REST list of pull requests, `state` open, newest created first, 30 of them by default."""
        state, key = params.get("state", "open"), "updated" if params.get("sort") == "updated" else "number"
        down = params.get("direction", "desc" if params.get("sort", "created") == "created" else "asc") == "desc"
        found = [p for p in h.prs.values() if state == "all" or state == ("closed" if p["merged"] or p["closed"] else "open")]
        found = sorted(found, key=lambda p: p[key], reverse=down)[:min(int(params.get("per_page", 30)), 100)]
        return [{"id": 1000 + p["number"], "number": p["number"], "title": f"PR {p['number']}", "draft": p["draft"],
                 "state": "closed" if p["merged"] or p["closed"] else "open", "updated_at": stamp(p["updated"]),
                 "merged_at": stamp(p["updated"]) if p["merged"] else None,
                 "html_url": f"https://github.com/o/app/pull/{p['number']}",
                 "head": {"ref": f"fix/{p['number']}", "sha": p["head"]}, "base": {"ref": "main"}} for p in found]

    def stamp(update):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1797760800 + update))

    def route(method, path, body, params):
        said = h.reply(method, path, body) if h.reply else None
        said = said or answer(method, path, body, params)
        for entry in list(waiting):
            entry[0].discard(path)
            if not entry[0]:
                waiting.remove(entry)
                entry[1]()
        return said

    def then(paths, fn):
        waiting.append((set(paths), fn))
    h.then = then

    def answer(method, path, body, params):
        query = (body or {}).get("query") or "" if isinstance(body, dict) else ""
        if method == "POST" and path == "/graphql":
            if "pullRequests" in query:
                listed = sorted(h.prs.values(), key=lambda p: -p["number"])
                return 200, {"data": {"repository": {
                    "open": {"nodes": [node(p, query) for p in listed if not p["merged"] and not p["closed"]]},
                    "merged": {"nodes": [node(p, query) for p in listed if p["merged"]]}}}}
            if "issues(" in query:
                return 200, {"data": {"repository": {"issues": {"nodes": list(h.issues)}}}}
            return 200, {"data": {"repository": {"defaultBranchRef": {"name": "main"}, "branches": {
                "nodes": [{"name": b, "target": {"committedDate": "2026-12-20T09:00:00Z"}} for b in h.branches],
                "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}
        if method == "GET" and path == RUNS:
            return 200, {"total_count": len(h.runs), "workflow_runs": h.runs[:min(int(params.get("per_page", 30)), 100)]}
        if method == "GET" and path == PULLS:
            return 200, listed_pulls(params)
        return rest(method, path, body)
    gh.route = route

    def pr(number, head, *, draft=False, ci=SUCCESS, reviews=(), merged=False, closed=False, fork=False):
        """Pull request `number` (head branch fix/<number>) as GitHub now has it; `reviews`: (id, login, state)."""
        h.prs[number] = {"number": number, "head": head, "draft": draft, "ci": list(ci), "merged": merged, "closed": closed,
                         "fork": fork, "updated": next(updates),
                         "reviews": [{"id": i, "login": who, "state": st} for i, who, st in reviews]}
        gh.pull(number, base="main", state="closed" if closed else "open", draft=draft, merged=merged, head=head, reviews=())
        gh.reviews[number] = [{"id": i, "user": {"login": who}, "state": st, "commit_id": head,
                               "submitted_at": "2026-12-20T10:00:00Z"} for i, who, st in reviews]
    h.pr = pr

    def ci(number, checks):
        h.prs[number] = {**h.prs[number], "ci": list(checks)}
    h.ci = ci

    def run(id_, branch, sha, status="completed", conclusion="success", event="push"):
        return {"id": id_, "name": f"ci {id_}", "head_branch": branch, "head_sha": sha, "status": status,
                "conclusion": conclusion if status == "completed" else None, "event": event,
                "html_url": f"https://github.com/o/app/actions/runs/{id_}",
                "created_at": f"2026-12-20T10:{id_ % 60:02d}:00Z", "updated_at": f"2026-12-20T10:{id_ % 60:02d}:30Z",
                "run_started_at": f"2026-12-20T10:{id_ % 60:02d}:00Z"}
    h.run = run

    def stream():
        from interfaces.driver.host import views
        s = Stream(views.connect())
        h.streams.append(s)
        return s
    h.stream = stream

    def refresh():
        from interfaces.driver.host import views
        views.connect().refresh(PROJECT)
    h.refresh = refresh
    yield h
    for s in h.streams:
        s.close()


def baseline(hub):
    """POLL-41: the project's first poll, `pulls` and `branch-ci` answering with no previous result (a
    baseline, no events function called): waits until GitHub was asked for both, then a little more."""
    hub.refresh()
    until(lambda: {"/graphql", "/repos/o/app/actions/runs"} <= {r[1] for r in hub.github.requests}, timeout=30)
    time.sleep(3)


CLOCKED = REPO / "plugins/github/tests/acceptance/clocked.py"


class Worker:
    """The job worker of project app's github `source` (POLL-10: the driver interface's `views.py job
    worker app github SOURCE`), as the polling service runs it, with the token of `plugin:github` (SVC-45): `.call()` one call, (its result as the
    source returned it, None) or (None, why it failed); `.events(previous, current)` its events function
    on two results (POLL-40). Its clock is `.ahead` seconds ahead of the machine's (clocked.py), its time
    zone nine hours from UTC. `.log` is what its last call asked GitHub (RestGitHub's `.log`)."""

    def __init__(self, hub, source):
        from interfaces.driver.host import views
        self.gh, self.file = hub.github, hub.forge.tmp / f"ahead-{time.monotonic_ns()}"
        self.log = []
        self.ahead = 0
        python, isolated, *job = views.JOB
        self.proc = subprocess.Popen([python, isolated, str(CLOCKED), str(self.file), *job, "worker", PROJECT, "github", source],
                                     env=as_plugin({**os.environ, "TZ": "XYZ-9"}, "github"), cwd=hub.forge.tmp, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        said = json.loads(self.proc.stdout.readline() or "null")
        assert said == {"ready": True}, f"the job worker of {source} did not get ready: {said}"

    @property
    def ahead(self) -> float:
        return self._ahead

    @ahead.setter
    def ahead(self, seconds):
        self._ahead = seconds
        self.file.write_text(str(seconds))

    def now(self) -> float:
        return time.time() + self.ahead

    def at(self, when: float):
        """Its clock moved to `when`, seconds since the epoch."""
        self.ahead = when - time.time()

    def _send(self, request):
        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()
        said = json.loads(self.proc.stdout.readline() or '{"error": "the job worker ended without an answer"}')
        return said.get("ok"), said.get("error")

    def call(self):
        before = len(self.gh.log)
        said, why = self._send({"seconds": 30, "raw": True})
        self.log = self.gh.log[before:]
        return (None, why) if why is not None else (said["raw"], None)

    def events(self, previous, current) -> list:
        said, why = self._send({"events": [previous, current]})
        assert why is None, f"the events function failed: {why}"
        return said

    def asked(self, path) -> list:
        """Its last call's requests of `path`."""
        return [r for r in self.log if r.path == path]

    def close(self):
        self.proc.stdin.close()
        self.proc.kill()
        self.proc.wait(30)
        self.proc.stdout.close()


def shown(log) -> list:
    """Requests, as a failure says them."""
    return [f"{r.method} {r.path}{' (conditional)' if r.asked else ''} -> {r.status}" for r in log]


@pytest.fixture
def worker(hub):
    """worker(source): a new job worker of that source."""
    made = []

    def start(source):
        made.append(Worker(hub, source))
        return made[-1]
    yield start
    for w in made:
        w.close()


def good(w):
    """A call that answers: its result."""
    result, why = w.call()
    assert why is None, f"the call failed: {why}; it asked {shown(w.log)}"
    return result


def item(result, number):
    """Pull request `number` as `pulls` returned it, None where it lists none."""
    return next((i for i in result.get("run_items") or [] if i.get("number") == number), None)


def only_asked_whether(w, *paths):
    """The last call asked each of `paths` once, conditionally, was told 304, and asked nothing more."""
    assert sorted(r.path for r in w.log) == sorted(paths) and all(r.asked and r.status == 304 for r in w.log), \
        f"not one conditional request of each of {paths}, answered 304, alone: {shown(w.log)}"


def world(hub):
    """#3 open, its CI running; #4 merged; #5 closed; a workflow run in progress."""
    hub.pr(3, H1, ci=RUNNING)
    hub.pr(4, "4" * 40, merged=True)
    hub.pr(5, "5" * 40, closed=True)
    hub.runs = [hub.run(20, "fix/3", H1, status="in_progress")]
