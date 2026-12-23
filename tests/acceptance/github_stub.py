"""A stand-in for GitHub's REST API over HTTP, as far as the auto-merge asks it (test_ci_auto_merge.py):
pull requests with their files, reviews and changes of base, the pushes to a branch, a commit's workflow
runs (with their jobs), check runs and statuses, a user's permission, and the merge. Lists come in pages (30 entries unless `per_page` says, 100 at most) with
GitHub's `Link` header, and a pull request's files end at 3000, as GitHub's do."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

REPO = "o/r"
READ, MERGE = "the-read-token", "the-merge-token"  # GITHUB_TOKEN's stand-in, and the reviewer app's for the merge
REVIEWER = "agent-sandbox-reviewer-app[bot]"
FILES_CAP = 3000


class GitHub:
    def __init__(self):
        self.pulls, self.files, self.reviews = {}, {}, {}
        self.runs, self.checks, self.statuses, self.jobs = [], [], [], {}
        self.events, self.activity = {}, []  # each pull request's issue events; the pushes, each branch's
        self.permissions = {}  # login: admin, write, read
        self.merged, self.writes = [], []  # merges done, and every request that is no GET: (token, path, body)
        self.refuse = {}  # number: (status, message), or a function called at the merge
        self.fail = None  # a pattern of the paths answered 502
        self.short = None  # a list's key whose last entry the pages leave out, its total_count kept
        self.ids = iter(range(1000, 10**6))
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, status, body, link=None):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                if link:
                    self.send_header("Link", link)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                stub.get(self)

            def do_PUT(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                stub.put(self, body)

            do_POST = do_PATCH = do_DELETE = do_PUT

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # --- what is there ---------------------------------------------------------------------------------

    def now(self) -> tuple[int, str]:
        """A new id and its time, each later than the one before."""
        at = next(self.ids)
        return at, f"2026-12-23T{at // 3600 % 24:02}:{at // 60 % 60:02}:{at % 60:02}Z"

    def pull(self, number, sha, files=("plugins/github/plugin.py",), base="main", title="a change", **more):
        """An open pull request of a branch of the repository; its files' names, or whole entries."""
        self.files[number] = [{"filename": f, "status": "modified"} if isinstance(f, str) else f for f in files]
        self.reviews.setdefault(number, [])
        self.events.setdefault(number, [])
        branch = more.pop("branch", f"feature-{number}")
        if not any((a["ref"], a["after"]) == (f"refs/heads/{branch}", sha) for a in self.activity):
            at, time = self.now()
            self.activity.append({"id": at, "ref": f"refs/heads/{branch}", "after": sha, "timestamp": time,
                                  "activity_type": "push"})
        repo = {"full_name": REPO, "default_branch": "main", "fork": False, "id": 1}
        self.pulls[number] = {"number": number, "state": "open", "draft": False, "title": title, "merged": False,
                              "closed_at": None,
                              "user": {"login": "agent-sandbox-app[bot]", "type": "Bot"},
                              "changed_files": len(self.files[number]),
                              "head": {"sha": sha, "ref": branch, "repo": repo},
                              "base": {"sha": "b" * 40, "ref": base, "repo": repo}, **more}

    def retarget(self, number, base="main", event="base_ref_changed"):
        at, time = self.now()
        self.events[number].append({"id": at, "event": event, "created_at": time})
        self.pulls[number]["base"]["ref"] = base

    def close_pull(self, number):
        self.pulls[number].update(state="closed", closed_at=self.now()[1])

    def review(self, number, login=REVIEWER, state="APPROVED", sha=None, kind=None):
        at, time = self.now()
        self.reviews[number].append({
            "id": at, "state": state, "commit_id": sha or self.pulls[number]["head"]["sha"],
            "user": {"login": login, "type": kind or ("Bot" if login.endswith("[bot]") else "User")},
            "submitted_at": time})

    def run(self, sha, title, path="tests.yml", event="pull_request", conclusion="success", jobs=("Unit tests",),
            status="completed", branch="feature-1", repo=REPO):
        """A workflow run on `sha`, its jobs each with a check run of its conclusion (or a dict of theirs)."""
        suite, number = next(self.ids), next(self.ids)
        done = status == "completed"
        self.runs.append({"id": number, "name": path.removesuffix(".yml"), "path": f".github/workflows/{path}",
                          "event": event, "display_title": title, "head_sha": sha, "head_branch": branch,
                          "head_repository": {"full_name": repo}, "created_at": self.now()[1],
                          "status": status, "conclusion": conclusion if done else None, "check_suite_id": suite,
                          "run_attempt": 1, "pull_requests": []})
        self.jobs[number] = jobs = (jobs if isinstance(jobs, dict) else dict.fromkeys(jobs, conclusion if done else None))
        for job, result in jobs.items():
            self.check(sha, job, result, suite=suite)

    def check(self, sha, name, conclusion="success", suite=None, app="github-actions"):
        at, time = self.now()
        self.checks.append({"id": at, "name": name, "head_sha": sha, "conclusion": conclusion,
                            "status": "completed" if conclusion else "in_progress",
                            "started_at": time,
                            "app": {"slug": app, "id": 15368 if app == "github-actions" else 7},
                            "check_suite": {"id": suite or next(self.ids)}})

    # --- what it answers -------------------------------------------------------------------------------

    def get(self, handler):
        url = urlsplit(handler.path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if self.fail and re.search(self.fail, url.path):
            return handler.answer(502, {"message": "Bad Gateway"})
        path = url.path.removeprefix(f"/repos/{REPO}")
        if m := re.fullmatch(r"/pulls/(\d+)", path):
            return handler.answer(200, self.pulls[int(m[1])])
        if m := re.fullmatch(r"/collaborators/([^/]+)/permission", path):
            return handler.answer(200, {"permission": self.permissions.get(m[1], "read")})
        key = None
        if path == "":
            return handler.answer(200, {"full_name": REPO, "default_branch": "main"})
        if path == "/pulls":
            found = [{k: v for k, v in p.items() if k not in ("changed_files", "merged")} for p in self.pulls.values()
                     if query.get("state", "open") in (p["state"], "all")
                     and query.get("base", p["base"]["ref"]) == p["base"]["ref"]
                     and query.get("head", f"o:{p['head']['ref']}") == f"o:{p['head']['ref']}"]
        elif m := re.fullmatch(r"/issues/(\d+)/events", path):
            found = self.events[int(m[1])]
        elif path == "/activity":
            found = [a for a in reversed(self.activity) if query.get("ref", a["ref"]) == a["ref"]]
        elif m := re.fullmatch(r"/actions/runs/(\d+)/jobs", path):
            key, found = "jobs", [{"name": n, "conclusion": c, "status": "completed" if c else "in_progress"}
                                  for n, c in self.jobs[int(m[1])].items()]
        elif m := re.fullmatch(r"/pulls/(\d+)/files", path):
            found = self.files[int(m[1])][:FILES_CAP]
        elif m := re.fullmatch(r"/pulls/(\d+)/reviews", path):
            found = self.reviews[int(m[1])]
        elif path == "/actions/runs":
            key, found = "workflow_runs", [r for r in reversed(self.runs)
                                           if query.get("head_sha", r["head_sha"]) == r["head_sha"]]
        elif m := re.fullmatch(r"/commits/(\w+)/check-runs", path):
            key, found = "check_runs", [c for c in reversed(self.checks) if c["head_sha"] == m[1]]
        elif m := re.fullmatch(r"/commits/(\w+)/status", path):
            key, found = "statuses", [s for s in self.statuses if s["sha"] == m[1]]
        else:
            return handler.answer(404, {"message": "Not Found"})
        size, page = min(int(query.get("per_page", 30)), 100), int(query.get("page", 1))
        total, found = len(found), found[:-1] if self.short and key == self.short else found
        shown = found[(page - 1) * size:page * size]
        link = None
        if page * size < len(found):
            rest = "&".join(f"{k}={v}" for k, v in query.items() if k != "page")
            link = f'<{self.url}{url.path}?{rest}{"&" if rest else ""}page={page + 1}>; rel="next"'
        return handler.answer(200, {"total_count": total, key: shown} if key else shown, link)

    def put(self, handler, body):
        token = (handler.headers.get("Authorization") or "").split(" ")[-1]
        self.writes.append((token, handler.path, body))
        m = re.fullmatch(rf"/repos/{REPO}/pulls/(\d+)/merge", handler.path)
        if handler.command != "PUT" or not m:
            return handler.answer(404, {"message": "Not Found"})
        if token != MERGE:
            return handler.answer(403, {"message": "Resource not accessible by integration"})
        number = int(m[1])
        refused = self.refuse.get(number)
        if callable(refused):
            refused = refused()
        if refused:
            return handler.answer(refused[0], {"message": refused[1]})
        pull = self.pulls[number]
        if pull["state"] != "open":
            return handler.answer(405, {"message": "Pull Request is not mergeable"})
        if body.get("sha", pull["head"]["sha"]) != pull["head"]["sha"]:
            return handler.answer(409, {"message": "Head branch was modified. Review and try the merge again."})
        pull.update(state="closed", merged=True)
        self.merged.append((number, body))
        return handler.answer(200, {"sha": "f" * 40, "merged": True, "message": "Pull Request successfully merged"})
