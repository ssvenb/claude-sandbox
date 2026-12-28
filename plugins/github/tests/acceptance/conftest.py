"""Fixtures of the github plugin's acceptance tests: a run end to end (the driver interface's run, as a
session starts it: runs.command()) against the stand-in docker, with support.plugins' `github` (a
stand-in GitHub API, and a provider of github-app tokens: its token "tok", the
authentication "coder"), and gh and git in the container (support.plugins' `relocated`)."""
import json
import os
import stat
import subprocess
import sys

import pytest
from support.harness import FakeDocker, load
from support.poll import write_whole

from interfaces.driver.host import runs
from acceptance import on_its_own
from acceptance.checkout import BASE, TOK, by_default
from acceptance.entered import of_the_project
from acceptance.services import agents_creates, needs_services, settings_of


# The sandbox's container, stood in for: what the run mounted at /run/credentials (each file's text),
# copied to $SEEN before the "container" ends.
SEEN = r"""
import json, os, stat
[c] = json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")))[-1:]
seen = {}
for b in c["create"]["HostConfig"]["Binds"]:
    source, target, *mode = b.split(":")
    if target == "/run/credentials":
        seen = {f: open(os.path.join(source, f)).read() for f in sorted(os.listdir(source))}
json.dump(seen, open(os.environ["SEEN"], "w"))
"""


@pytest.fixture
def github(github, sb):  # noqa: F811  support.plugins', by name
    """support.plugins' `github`, what the user is to have entered in a directory beside HOME (settings_of())."""
    by_default(github.checkout.root)
    github.key = settings_of(sb) / "auth-files/coder/privateKey"
    return github


@pytest.fixture
def run(sb, short_tmp, github):
    """run(config, *args, **env): a run of the project (group "test", role "test") with `config`: done,
    with .create (the sandbox's create body), .env, .binds, .build_args and .seen (its /run/credentials)."""
    (sb.tmp / "seen.py").write_text(SEEN)
    sb.docker(on_start=f'"{sys.executable}" -I "{sb.tmp / "seen.py"}"\n')
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({**json.loads(auth.read_text()), **TOK}))
    auth.chmod(0o600)
    sb.env.update(TMPDIR=str(short_tmp), SEEN=str(sb.tmp / "seen.json"))

    def go(config, *args, **env):
        needs_services()
        sb.config({**BASE, **config})
        (sb.tmp / "seen.json").unlink(missing_ok=True)
        done = subprocess.run([*runs.command(), *of_the_project(args)], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=120, check=False)
        calls = FakeDocker(sb.tmp / "fake-docker").calls()
        creates = [c[2] for c in agents_creates(calls)]
        builds = [c for c in calls if c[0] == "build"]
        done.create = creates[-1] if creates else None
        done.env = dict(e.split("=", 1) for e in done.create["Env"]) if done.create else {}
        done.binds = done.create["HostConfig"]["Binds"] if done.create else []
        done.build_args = dict(b[i + 1].split("=", 1) for b in builds[-1:] for i, a in enumerate(b) if a == "--build-arg")
        seen = sb.tmp / "seen.json"
        done.seen = json.loads(seen.read_text()) if seen.exists() else None
        return done
    return go


@pytest.fixture
def creds(sb):
    """The container's /run/credentials (here the test's): the run's three GitHub tokens; and a gh
    that records its calls (with what it is handed on stdin for a login)."""
    path = sb.tmp / "creds"
    path.mkdir()
    (path / "github-token").write_text("ghs-repo\n")
    (path / "github-token-all").write_text("ghs-all\n")
    (path / "github-permissions").write_text('{"contents": "write", "metadata": "read", "pull_requests": "write"}')
    sb.stub("gh", 'echo "$*" >>"$HOME/gh-calls"; case "$*" in *--with-token*) cat >>"$HOME/gh-calls" ;; esac')
    sb.stub("sleep", "exit 1")  # no watcher for the next token here
    return path


def gh_calls(sb):
    path = sb.home / "gh-calls"
    return path.read_text().splitlines() if path.exists() else []


def helpers(sb, url):
    """git's credential helpers for `url`, as the container's git would find them."""
    done = subprocess.run(["git", "config", "--global", "--get-all", f"credential.{url}.helper"],
                          env=sb._env({}), capture_output=True, text=True)
    return done.stdout.splitlines()


@pytest.fixture
def container(sb, relocated, creds):
    """container(**env): the github plugin's container stage, as the boot sources it, its
    /run/credentials the test's; .calls() gh's calls, .helpers(url) git's credential helpers."""
    def stage(**env):
        return relocated("github", {"/run/credentials": creds}, **env)
    stage.calls = lambda: gh_calls(sb)
    stage.helpers = lambda url: helpers(sb, url)
    stage.creds = creds
    return stage


@pytest.fixture
def wrapper(sb, creds):
    """wrapper(*args, cwd=…, **env): the github plugin's gh (bin/gh) as the container runs it, its
    /usr/bin/gh a stand-in that says with which token it was called and its arguments."""
    from support.harness import REPO
    real = sb.tmp / "real-gh"
    real.write_text('#!/bin/sh\necho "token=${GH_TOKEN:-login} args=$*"\n')
    real.chmod(0o755)
    script = (REPO / "plugins/github/bin/gh").read_text().replace("/usr/bin/gh", str(real)) \
        .replace("/run/credentials", str(creds))
    gh = sb.tmp / "gh-wrapper"
    gh.write_text(script)
    gh.chmod(stat.S_IMODE(os.stat(REPO / "plugins/github/bin/gh").st_mode) | 0o700)

    def call(*args, cwd=None, **env):
        done = subprocess.run([str(gh), *args], env=sb._env(env), cwd=cwd or sb.tmp, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()
    return call


# --- the forge operations (GH-26..GH-32, PLG-64, PLG-65) ----------------------------------------------
#
# The github plugin's providers of `forge.create-branch` and `forge.merge` (PLG-55), as a driver asks for
# them: the driver interface's `views.provided(project, name, arg)` (PLG-56, PLG-58), which has the
# polling service of HOME (started as its container starts it, from the test's checkout) run the one enabled
# provider as an action; the stand-in provider's minter answering HOST_TOKEN for the group's groupTokens
# entry; and GitHub, a stand-in (RestGitHub) at GITHUB_API_URL, which answers GitHub's REST API,
# these calls and no others (any other: 404 Not Found):
#
#     GET  /repos/{owner}/{repo}                          the repo: {"default_branch": "main", …}
#     GET  /repos/{owner}/{repo}/git/ref/heads/{branch}   a branch: {"ref", "object": {"sha"}}; 404 where there is none
#     POST /repos/{owner}/{repo}/git/refs                 {"ref": "refs/heads/{branch}", "sha"}: creates the branch
#                                                         (201); 422 "Reference already exists" where it is there
#     GET  /repos/{owner}/{repo}/pulls/{number}           a pull request
#     GET  /repos/{owner}/{repo}/pulls/{number}/reviews   its reviews, oldest first
#     GET  /repos/{owner}/{repo}/commits/{sha}/check-runs its check runs
#     GET  /repos/{owner}/{repo}/commits/{sha}/status     its commit statuses
#     PUT  /repos/{owner}/{repo}/pulls/{number}/merge     {"merge_method", "sha"}: merges it (200 {"sha", "merged"});
#                                                         409 where `sha` is not its head; 405 where it is not open

import hashlib  # noqa: E402
import http.server  # noqa: E402
import re  # noqa: E402
import socket  # noqa: E402
import threading  # noqa: E402
import types  # noqa: E402

HOST_TOKEN = "ghs_groupTokensSecret0123456789"
OWNER, NAME = "o", "app"
MAIN_HEAD = "a" * 40
INTEGRATION = "lead/20261210-abc123"  # the base the forge operations are asked about here


def lineage(pid):
    """`pid` and its ancestors: [(pid, its command line)], nearest first."""
    found = []
    while pid and pid > 1:
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
            stat_ = open(f"/proc/{pid}/stat").read()
        except OSError:
            break
        found.append((pid, cmd))
        pid = int(stat_.rsplit(")", 1)[1].split()[1])
    return found


def peer_pid(client, server):
    """The process whose end of the TCP connection from `client` to `server`, both (address, port) over IPv4, is `client`, on this
    machine (/proc): None where it cannot be told. By both ends: another connection may have the same port number at another address or to another peer."""
    ends = [f"{int.from_bytes(socket.inet_aton(ip), sys.byteorder):08X}:{port:04X}" for ip, port in (client, server)]
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = open(table).read().splitlines()[1:]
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


class RestGitHub:
    """The stand-in GitHub (see above). `.branches` {name: sha}, `.pulls`, `.reviews`, `.checks`,
    `.statuses`; `.fail` {(method, path regex): (status, message)}; `.requests`: [(method, path, token,
    body, the asking process's lineage)]; `.log`: each request with its answer (`method`, `path`, `asked`
    its If-None-Match, `status`, `out` what the answer holds, a 304's too). A GET's 200 has an `ETag`, and
    is a `304` where the request's If-None-Match names it. A route may answer (status, out, headers), and a
    status None for no answer at all."""

    def __init__(self):
        self.branches = {"main": MAIN_HEAD}
        self.pulls, self.reviews, self.checks, self.statuses = {}, {}, {}, {}
        self.fail, self.requests, self.log = {}, [], []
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
                status, out, *more = fake.route(self.command, path, body, **fake.takes(self.path))
                if status is None:  # no answer at all: the connection ends
                    fake.log.append(types.SimpleNamespace(method=self.command, path=path, asked=None, status=None, out=None))
                    self.close_connection = True
                    return
                headers, data = dict(more[0]) if more else {}, json.dumps(out).encode()
                asked = self.headers.get("If-None-Match")
                if self.command == "GET" and status == 200:  # a conditional request, as GitHub answers it
                    headers["ETag"] = f'W/"{hashlib.sha256(data).hexdigest()}"'
                    if headers["ETag"].removeprefix("W/") in (asked or ""):
                        status, data = 304, b""
                fake.log.append(types.SimpleNamespace(method=self.command, path=path, asked=asked, status=status, out=out))
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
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

    def takes(self, url) -> dict:
        """What a request's query string is handed to `route` as: nothing, but where a fixture's needs it."""
        return {}

    def pull(self, number, *, base=INTEGRATION, state="open", draft=False, merged=False, head="c" * 40,
             reviews=(("ann", "APPROVED"),), checks=(("ci", "completed", "success"),), statuses=()):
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
                runs_ = self.checks.get(m[1], [])
                return 200, {"total_count": len(runs_), "check_runs": runs_}
            sts = self.statuses.get(m[1], [])
            state = "failure" if any(s["state"] in ("failure", "error") for s in sts) else \
                "pending" if not sts or any(s["state"] == "pending" for s in sts) else "success"
            return 200, {"state": state, "total_count": len(sts), "statuses": sts}
        return 404, {"message": "Not Found"}

    def asked(self, method=None, pattern=".*"):
        return [r for r in self.requests if (method is None or r[0] == method) and re.fullmatch(pattern, r[1])]

    def writes(self):
        """Every call that would change something on GitHub."""
        return [r for r in self.requests if r[0] in ("POST", "PUT", "PATCH", "DELETE") and r[1] != "/graphql"]

    def rest(self):
        """Every call but GraphQL's (the github plugin's sources, which the polling service may call)."""
        return [r for r in self.requests if r[1] != "/graphql"]

    def close(self):
        self.server.shutdown()


def said(answer) -> str:
    """An answer, as text: what a test looks for in it."""
    return answer if isinstance(answer, str) else json.dumps(answer)


@pytest.fixture
def forge(sb, github, short_tmp, monkeypatch, request):
    """The github plugin's forge operations as the driver asks for them (see above): `.provided(name,
    arg)` → (its answer, None) or (None, the error as text); `.github` the stand-in GitHub (project app,
    group work, its repo o/app); `.group` and `.project` the files' settings, `.write()` writes them again."""
    needs_services()
    from interfaces.driver.host import views
    gh = RestGitHub()
    github.mint.write_text(f"#!/bin/sh\necho {HOST_TOKEN}\n")
    settings = settings_of(sb)  # what is entered (entered.py), the authentication "coder" there (the github fixture's)
    home = short_tmp / "forge-home"
    home.mkdir()
    for name, value in (("HOME", str(home)), ("SANDBOX_SETTINGS_DIR", str(settings)), ("GITHUB_API_URL", gh.url),
                        ("CLAUDE_SANDBOX_BROKER", "")):
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        monkeypatch.delenv(name, raising=False)
    from acceptance.services import host_environment
    host_environment(home, os.environ)
    daemon = request.getfixturevalue("credentials_service")
    if daemon is not None:
        daemon.extra.update({n: os.environ[n] for n in ("HOME", "SANDBOX_SETTINGS_DIR", "GITHUB_API_URL")})
        daemon.start(wait=True)

    w = types.SimpleNamespace(tmp=sb.tmp, github=gh, host_token=HOST_TOKEN, main_head=MAIN_HEAD, integration=INTEGRATION)
    w.group = {"plugins": {"github": {"enabled": True},
                           "a-github-provider": {"groupTokens": [{"kind": "github-app", "auth": "coder"}]}}}
    w.project = {"group": "work", "repo": f"https://github.com/{OWNER}/{NAME}"}

    def write():
        (settings / "projects").mkdir(exist_ok=True)
        (settings / "groups").mkdir(exist_ok=True)
        # Each in one step: the services run already when they are written again
        write_whole(settings / "projects/app.json", json.dumps(w.project))
        write_whole(settings / "groups/work.json", json.dumps(w.group))
        write_whole(settings / "roles.json", "{}")
        system = settings / "settings.json"
        known = json.loads(system.read_text()) if system.exists() else {}
        write_whole(system, json.dumps({**known, "groups": ["work"]}))
        if daemon is not None:
            daemon.enter()
    w.write = write
    write()

    def provided(name, arg, project="app"):
        """The driver's ask (PLG-56: `views.provided(project, name, arg)`): (answer, None), or (None, why)
        where it raised or answered an error."""
        client = views.connect()
        ask = getattr(client, "provided", None) or getattr(views, "provided", None)
        assert ask is not None, "PLG-56: the driver interface's views has no provided(project, name, arg)"
        try:
            answer = ask(project, name, arg)
        except Exception as e:  # noqa: BLE001  a failure or a refusal, as the driver gets it
            return None, f"{type(e).__name__}: {e}"
        if isinstance(answer, dict) and set(answer) == {"error"}:
            return None, said(answer["error"])
        return answer, None
    w.provided = provided
    w.said = said
    yield w
    gh.close()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME

hub = load("plugins/github/tests/acceptance/hub.py").hub  # the stand-in world of the plugin's sources
worker = load("plugins/github/tests/acceptance/hub.py").worker  # a source's job worker, its clock the test's

standins = on_its_own.standins("plugins/github")
