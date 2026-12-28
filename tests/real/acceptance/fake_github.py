"""A stand-in GitHub for the orchestrator's integration branch (test_integration_branch.py).

The stand-in GitHub answers GitHub's REST API, these calls and no others (any other: 404 Not Found):

    GET  /repos/{owner}/{repo}                          the repo: {"default_branch": "main", …}
    GET  /repos/{owner}/{repo}/git/ref/heads/{branch}   a branch: {"ref", "object": {"sha"}}; 404 where there is none
    POST /repos/{owner}/{repo}/git/refs                 {"ref": "refs/heads/{branch}", "sha"}: creates the branch
                                                        (201); 422 "Reference already exists" where it is there
    GET  /repos/{owner}/{repo}/pulls/{number}           a pull request: {"number", "state" (open, closed),
                                                        "draft", "merged", "merge_commit_sha", "base": {"ref"},
                                                        "head": {"ref", "sha"}}
    GET  /repos/{owner}/{repo}/pulls/{number}/reviews   its reviews, oldest first: [{"user": {"login"}, "state"
                                                        (APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED),
                                                        "commit_id", "submitted_at"}]
    GET  /repos/{owner}/{repo}/commits/{sha}/check-runs {"total_count", "check_runs": [{"name", "status",
                                                        "conclusion"}]}
    GET  /repos/{owner}/{repo}/commits/{sha}/status     {"state", "total_count", "statuses": [{"context", "state"}]}
    PUT  /repos/{owner}/{repo}/pulls/{number}/merge     {"merge_method": "merge", "sha": the head commit it
                                                        checked}: merges it (200 {"sha": the merge commit,
                                                        "merged": true}); 409 "Head branch was modified" where
                                                        `sha` is not its head; 405 where it is not open

A query string is ignored. GraphQL (POST /graphql: the github plugin's sources, which the polling
service calls after an action, POLL-18) is answered 404 too.
"""
import http.server
import json
import os
import re
import socket
import sys
import threading
from pathlib import Path

OWNER, NAME = "o", "app"
MAIN_HEAD = "a" * 40


def peer_pid(client, server):
    """The process whose end of the TCP connection from `client` to `server`, both (address, port) over IPv4, is `client`, on this
    machine (/proc): None where it cannot be told. By both ends: another connection may have the same port number at another address or to another peer."""
    ends = [f"{int.from_bytes(socket.inet_aton(ip), sys.byteorder):08X}:{port:04X}" for ip, port in (client, server)]
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in lines:
            fields = row.split()
            if fields[1].endswith(ends[0]) and fields[2].endswith(ends[1]):  # a client's IPv6 socket ends with them too
                inodes.add(fields[9])
    wanted = {f"socket:[{i}]" for i in inodes}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if os.readlink(f"/proc/{pid}/fd/{fd}") in wanted:
                    return int(pid)
        except OSError:
            continue
    return None


def lineage(pid):
    """`pid` and its ancestors: [(pid, its command line)], nearest first."""
    found = []
    while pid and pid > 1:
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            break
        found.append((pid, cmd))
        pid = int(stat.rsplit(")", 1)[1].split()[1])
    return found


class FakeGitHub:
    """The stand-in GitHub (the module's docstring says what it answers). `.branches` {name: sha},
    `.pulls` {number: pull request}, `.reviews` {number: [review]}, `.checks` {sha: [check run]},
    `.statuses` {sha: [status]}; `.fail` {(method, path regex): (status, message)} answers a call
    so instead; `.requests`: [(method, path, token, body, the process that asked: [(pid, cmdline)])]."""

    def __init__(self):
        self.branches = {"main": MAIN_HEAD}
        self.pulls, self.reviews, self.checks, self.statuses = {}, {}, {}, {}
        self.fail, self.requests = {}, []
        self.merges = iter(f"{n:040x}" for n in range(0xd00d, 0xd00d + 1000))
        fake = self

        class Api(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = raw.decode(errors="replace")
                token = (self.headers.get("Authorization") or "").split()[-1:] or [""]
                path = self.path.split("?", 1)[0]
                fake.requests.append((self.command, path, token[0], body, lineage(peer_pid(self.client_address, self.connection.getsockname()))))
                status, out = fake.route(self.command, path, body)
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _answer

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def pull(self, number, *, base, state="open", draft=False, merged=False, head="c" * 40,
             reviews=(("ann", "APPROVED"),), checks=(("ci", "completed", "success"),), statuses=()):
        """Pull request `number` of o/app into `base`, its head `head`: `reviews` (login, state),
        oldest first, `checks` (name, status, conclusion) and `statuses` (context, state) on its head."""
        self.pulls[number] = {"number": number, "state": "closed" if merged else state, "draft": draft, "merged": merged,
                              "merge_commit_sha": ("e" * 40) if merged else None,
                              "base": {"ref": base}, "head": {"ref": f"fix/{number}", "sha": head},
                              "html_url": f"https://github.com/{OWNER}/{NAME}/pull/{number}"}
        self.reviews[number] = [{"id": i + 1, "user": {"login": who}, "state": st, "commit_id": head,
                                 "submitted_at": f"2026-12-1{i % 10}T10:00:00Z"} for i, (who, st) in enumerate(reviews)]
        self.checks[head] = [{"name": n, "status": s, "conclusion": c} for n, s, c in checks]
        self.statuses[head] = [{"context": n, "state": s} for n, s in statuses]
        return self.pulls[number]

    def route(self, method, path, body):
        for (m, pattern), (status, message) in self.fail.items():
            if m == method and re.fullmatch(pattern, path):
                return status, {"message": message}
        repo = f"/repos/{OWNER}/{NAME}"
        if method == "GET" and path == repo:
            return 200, {"name": NAME, "full_name": f"{OWNER}/{NAME}", "default_branch": "main"}
        if method == "GET" and path.startswith(repo + "/git/ref/heads/"):
            branch = path[len(repo + "/git/ref/heads/"):]
            if branch in self.branches:
                return 200, {"ref": f"refs/heads/{branch}", "object": {"type": "commit", "sha": self.branches[branch]}}
            return 404, {"message": "Not Found"}
        if method == "POST" and path == repo + "/git/refs":
            ref, sha = (body or {}).get("ref", ""), (body or {}).get("sha", "")
            if not ref.startswith("refs/heads/") or not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
                return 422, {"message": "Invalid request"}
            branch = ref[len("refs/heads/"):]
            if branch in self.branches:
                return 422, {"message": "Reference already exists"}
            self.branches[branch] = sha
            return 201, {"ref": ref, "object": {"type": "commit", "sha": sha}}
        m = re.fullmatch(re.escape(repo) + r"/pulls/(\d+)(/reviews|/merge)?", path)
        if m and int(m[1]) in self.pulls:
            n, pr = int(m[1]), self.pulls[int(m[1])]
            if method == "GET" and not m[2]:
                return 200, pr
            if method == "GET" and m[2] == "/reviews":
                return 200, self.reviews.get(n, [])
            if method == "PUT" and m[2] == "/merge":
                if pr["state"] != "open":
                    return 405, {"message": "Pull Request is not mergeable"}
                if (body or {}).get("sha") != pr["head"]["sha"]:
                    return 409, {"message": "Head branch was modified. Review and try the merge again."}
                sha = next(self.merges)
                pr.update(state="closed", merged=True, merge_commit_sha=sha)
                self.branches[pr["base"]["ref"]] = sha
                return 200, {"sha": sha, "merged": True, "message": "Pull Request successfully merged"}
        m = re.fullmatch(re.escape(repo) + r"/commits/([0-9a-f]{40})/(check-runs|status)", path)
        if method == "GET" and m:
            if m[2] == "check-runs":
                runs = self.checks.get(m[1], [])
                return 200, {"total_count": len(runs), "check_runs": runs}
            sts = self.statuses.get(m[1], [])
            state = "failure" if any(s["state"] in ("failure", "error") for s in sts) else \
                "pending" if not sts or any(s["state"] == "pending" for s in sts) else "success"
            return 200, {"state": state, "total_count": len(sts), "statuses": sts}
        return 404, {"message": "Not Found"}

    # --- what was asked ---------------------------------------------------------------------------

    def asked(self, method=None, pattern=".*"):
        return [r for r in self.requests if (method is None or r[0] == method) and re.fullmatch(pattern, r[1])]

    def writes(self):
        """Every call that would change something on GitHub."""
        return [r for r in self.requests if r[0] in ("POST", "PUT", "PATCH", "DELETE") and r[1] != "/graphql"]

    def close(self):
        self.server.shutdown()
