"""Fixtures of the delegation service's acceptance tests of an orchestrator's integration branch
(ORC-180..ORC-192): the whole way an orchestrator's `create_branch` and `merge_pull_request` go. The
orchestrator's agent (its MCP server, plugins/orchestrator/bin/orchestrator-mcp) with its container's token,
whose requests the delegation service takes as the run's host stage asks it; the forge operations the
orchestrator driver (drivers/orchestrator) asks for through the driver interface (`views.provided`,
PLG-58), which the polling service of this user runs from a checkout of the test's own as the one enabled provider's action:
either the github plugin's (GH-26), with token-auth's github-app minter answering with HOST_TOKEN (the
project group's `hostTokens` entry, TOK-56) and GitHub a stand-in (FakeGitHub) at GITHUB_API_URL; or
a stand-in provider plugin of the test's own (FORGER, `orchestrator.provider(…)`), which names no
forge at all.

The run was created with its own branch name INTEGRATION kept with it (SET-78), which the driver
hands its host stages as RUN_BRANCH (SET-80) and with it the delegation service's open_run.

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
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import http.server
from pathlib import Path

import pytest
from support.harness import REPO, load

from acceptance.services import (SANDBOX, Daemon, drop_block, drop_holds, host_environment, needs_services, new_block,
                                 prepare, service_daemon, shown)
from acceptance.services import settings_of, until as waiting
from acceptance.delegation_service import DELEGATION, Delegating, Driver, OrchestratorDriver, reaching, run_env, split


MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"

HOST_TOKEN = "ghs_hostTokensSecret0123456789"  # what the minter answers for the group's hostTokens entry
RUN_ID, RUN_DATE = "abc123", "20261210"  # the orchestrator's run: its id, the day it was created
PREFIX = "lead"  # the group's branchPrefix (SET-23) when the run was created
INTEGRATION = f"{PREFIX}/{RUN_DATE}-{RUN_ID}"  # the run's own branch name, kept with it (SET-78): its integration branch (ORC-180)
OWNER, NAME = "o", "app"
MAIN_HEAD = "a" * 40


def orchestrating(*groups):
    """A role that orchestrates `groups` (ORC-222), with the orchestrator plugin's tools (ORC-02)."""
    return {"groupSettings": {g: {"orchestrates": True, "plugins": {"orchestrator": {"enabled": True}}} for g in groups}}


# A provider plugin of the test's own (PLG-56): it provides both forge operations (PLG-55), records each
# call (the operation, its argument, the processes it ran in) in CALLS, and answers what ANSWERS holds
# for the operation: {"raise": message} raises, anything else is its answer ("seconds": given so late).
FORGER = """
import json, os
CALLS, ANSWERS, NAME = {calls!r}, {answers!r}, {name!r}
DEFAULT = {{"forge.create-branch": {{"created": True, "message": "made it"}},
           "forge.merge": {{"merge_commit": "d00d" * 10, "message": "merged it"}}}}

def lineage():
    found, pid = [], os.getpid()
    while pid and pid > 1:
        try:
            cmd = open("/proc/%d/cmdline" % pid, "rb").read().replace(b"\\0", b" ").decode(errors="replace")
            pid_ = int(open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[1])
        except OSError:
            break
        found.append([pid, cmd])
        pid = pid_
    return found

def op(name):
    def fn(view, arg):
        if isinstance(arg, str):
            arg = json.loads(arg)
        with open(CALLS, "a") as f:
            f.write(json.dumps({{"plugin": NAME, "op": name, "arg": arg, "lineage": lineage()}}) + "\\n")
        try:
            said = json.load(open(ANSWERS)).get(name, DEFAULT[name])
        except (OSError, ValueError):
            said = DEFAULT[name]
        if isinstance(said, dict) and "raise" in said:
            raise RuntimeError(said["raise"])
        if isinstance(said, dict) and "seconds" in said:  # answers late: its caller may be gone by then
            import time
            time.sleep(said.pop("seconds"))
        return said
    return fn

def register(api):
    api.provide("forge.create-branch", op("forge.create-branch"))
    api.provide("forge.merge", op("forge.merge"))
"""
PROVIDERS = ("forger", "smith")  # two stand-in providers: a second makes two (PLG-60)
# The forge operations as each provider's manifest declares them (PLG-56, PLG-68: the sandbox declares none).
OPERATIONS = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}},
              "forge.merge": {"takes": {"number": "integer", "base": "string"},
                              "answers": {"merge_commit": "string", "message": "string"}}}


def add_providers(plugins: Path, calls: Path, answers: Path) -> None:
    for name in PROVIDERS:
        (plugins / name).mkdir()
        (plugins / name / "plugin.json").write_text(json.dumps({"name": name, "scope": "group", "priority": 90, "operations": OPERATIONS}))
        (plugins / name / "plugin.py").write_text(FORGER.format(calls=str(calls), answers=str(answers), name=name))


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

    def pull(self, number, *, base=INTEGRATION, state="open", draft=False, merged=False, head="c" * 40,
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


@pytest.fixture
def orchestrator(sb, github, short_tmp, monkeypatch, request):
    """The whole way (the module's docstring): `.agent.tool(name, **args)` → (its answer, whether it
    is an error); `.github` the stand-in GitHub, project app (group work) its repo o/app; `.group`
    the group's file's settings, `.project` app's, `.write()` writes them again; `.answers` every
    answer the agent got (texts)."""
    needs_services()
    from support.poll import leave
    gh = FakeGitHub()
    github.mint.write_text(f"#!/bin/sh\necho {HOST_TOKEN}\n")
    forge_log, answers = sb.tmp / "forge-calls.jsonl", sb.tmp / "forge-answers.json"
    add_providers(sb.tmp / "plugins", forge_log, answers)
    settings = settings_of(sb)  # the settings directory (SET-31), auth.json's "coder" there (the github fixture's)
    home = short_tmp / "orch-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(settings))
    monkeypatch.setenv("GITHUB_API_URL", gh.url)
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")
    monkeypatch.setenv("SANDBOX_POLL_IDLE", "30")
    monkeypatch.setenv("SANDBOX_SESSIONS_IDLE", "30")
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        monkeypatch.delenv(name, raising=False)
    host_environment(home, os.environ)
    daemon = request.getfixturevalue("credentials_service")
    if daemon is not None:  # the credentials daemon (its service key) in the HOME these tests run with
        daemon.extra.update({n: os.environ[n] for n in ("HOME", "SANDBOX_SETTINGS_DIR", "GITHUB_API_URL")})
        # Answering before this fixture connects to HOME's session daemon (the sandbox service's,
        # INST-142), not only once the test's body runs: else the delegation service's first call
        # waits out the client's 10 s for a service that does not answer (SVC-08).
        daemon.start(wait=True)

    w = types.SimpleNamespace(github=gh, answers=[])
    w.group = {"branchPrefix": PREFIX, "plugins": {"github": {"enabled": True},
                                                   "token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}}
    w.project = {"group": "work", "repo": f"https://github.com/{OWNER}/{NAME}"}
    w.roles = {"lead": orchestrating("work"), "coder": {}, "reviewer": {}}

    def write():
        (settings / "projects").mkdir(exist_ok=True)
        (settings / "groups").mkdir(exist_ok=True)
        (settings / "projects/app.json").write_text(json.dumps(w.project))
        (settings / "groups/work.json").write_text(json.dumps(w.group))
        (settings / "roles.json").write_text(json.dumps(w.roles))
        system = settings / "settings.json"
        known = json.loads(system.read_text()) if system.exists() else {}
        system.write_text(json.dumps({**known, "groups": ["work"]}))
    w.write = write
    write()

    def provider(*names):
        """The group's forge providers: these stand-ins switched on, the github plugin off (none: no provider)."""
        w.group["plugins"]["github"] = {"enabled": False}
        for name in PROVIDERS:
            w.group["plugins"][name] = {"enabled": name in names}
        write()
    w.provider = provider

    def forge_calls():
        """Each call a stand-in provider got: {plugin, op, arg, lineage}."""
        return [json.loads(line) for line in forge_log.read_text().splitlines()] if forge_log.exists() else []
    w.forge_calls = forge_calls

    def forge_answer(op, answer):
        """What the stand-in providers answer `op` with from now on ({"raise": message}: they raise)."""
        known = json.loads(answers.read_text()) if answers.exists() else {}
        answers.write_text(json.dumps({**known, op: answer}))
    w.forge_answer = forge_answer

    # The session daemon of HOME (INST-141), which no process of the sandbox starts (INST-142): the sandbox
    # service's, which the autouse fixture starts in this HOME where the checkout declares it.
    service = Delegating(home)
    w.service = service
    # The run's host stage's environment, as its driver opens the run: the run's id and the day it was created among it.
    # ... the run's own branch name, as the sandbox kept it with the run and hands every stage (SET-78, SET-80).
    env = run_env(os.environ, RUN_ID=RUN_ID, RUN_DATE=RUN_DATE, AGENT="claude", RUN_BRANCH=INTEGRATION)
    # A run started on one of the group's projects (ORC-231; indirect parametrization, {"project": p,
    # "branch": b}): every stage gets that project's file and repo and RUN_BRANCH b (SET-80), its own
    # branch name INTEGRATION being kept with the run on the host as the sandbox keeps it (SET-78).
    started_on = getattr(request, "param", None)
    if started_on:
        on = started_on["project"]
        # A second project of the group, web, to see the integration branch on any other project.
        (settings / "projects/web.json").write_text(json.dumps({"group": "work", "repo": f"https://github.com/{OWNER}/web"}))
        kept = home / ".local/state/claude-sandbox/runs" / f"{RUN_ID}.json"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"agent": "claude", "profile": "", "created": RUN_DATE, "branch": INTEGRATION}))
        env = run_env(os.environ, RUN_ID=RUN_ID, RUN_DATE=RUN_DATE, AGENT="claude", RUN_BRANCH=started_on["branch"],
                      PROJECT_CONFIG_FILE=str(settings / f"projects/{on}.json"), SANDBOX_PROJECT=on,
                      REPO_URL=json.loads((settings / f"projects/{on}.json").read_text())["repo"])
    w.container = service.driver.open(RUN_ID, env)
    proc = subprocess.Popen([sys.executable, str(MCP)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            env=w.container.env())
    calls = iter(range(1, 10**6))

    def rpc(method, **params):
        mine = next(calls)
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mine, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        while (reply := json.loads(proc.stdout.readline()))["id"] != mine:
            pass
        return reply

    offered = []

    def tool(name, **arguments):
        """Its answer, as the agent takes it; a refusal of one of this feature's tools counts only
        where the MCP server offers the tool (ORC-55): no "no such tool" passes for a refusal."""
        if not offered:
            offered.extend(t["name"] for t in rpc("tools/list")["result"]["tools"])
            reaching(tool)
            w.answers.clear()
        assert name in offered, f"the orchestrator's MCP server offers no tool {name!r} (ORC-55): {offered}"
        reply = rpc("tools/call", name=name, arguments=arguments)
        if "error" in reply:  # refused by the MCP server itself (an unknown tool, arguments not of its schema)
            w.answers.append(json.dumps(reply["error"]))
            return json.dumps(reply["error"]), True
        result = reply["result"]
        text = result["content"][0]["text"]
        w.answers.append(text)
        if result.get("isError"):
            return text, True
        try:
            return json.loads(text), False
        except ValueError:
            return text, False
    w.agent = types.SimpleNamespace(tool=tool, rpc=rpc)
    w.integration, w.main_head, w.host_token, w.run_id, w.run_date = INTEGRATION, MAIN_HEAD, HOST_TOKEN, RUN_ID, RUN_DATE
    w.said, w.until = said, until

    def restart_polling():
        """HOME's polling daemon started again, as its container starts it, with the environment the test
        has made by now (a GITHUB_API_URL it set, say), and the user's job executor, with whose its actions run (POLL-21)."""
        if daemon is not None and daemon.poll is not None:
            daemon.polling_again(dict(os.environ))
    w.restart_polling = restart_polling
    w.env = env
    yield w
    proc.stdin.close()
    proc.wait(10)
    service.stop()
    leave(dict(os.environ))
    gh.close()


# --- the delegation service as its container starts it (ORC-58, ORC-59) -----------------------------------

class Delegation:
    """The delegation service started as its container starts it, in HOME `home` with `env`: its service.json's
    command (ORC-58, SVC-02), or, in a checkout whose orchestrator driver is the service still, the
    driver's. Its output in a file, its process group ended by stop()."""

    def __init__(self, home: Path, env: dict):
        self.driver = Driver(home)
        self.it = Daemon(home, env, name=DELEGATION[1], folder=DELEGATION[0]) if split() else OrchestratorDriver(home, env)

    @property
    def address(self) -> str:
        return shown(self.driver.address)

    @property
    def proc(self):
        return self.it.proc

    def start(self, **extra) -> "Delegation":
        self.it.start(**({"wait": False} if split() else {}), **extra)
        return self

    def said(self) -> str:
        return self.it.said()

    def answers(self) -> bool:
        return self.driver.answers()

    def ended(self, within: float = 30):
        """Its exit status once it ended within `within` s, else None."""
        waiting(lambda: self.proc.poll() is not None, within, 0.2)
        return self.proc.poll()

    def running(self, within: float = 20) -> bool:
        """Whether it answers at its address within `within` s (False at once once it ended)."""
        waiting(lambda: self.proc.poll() is not None or self.answers(), within, 0.2)
        return self.answers()

    def stop(self) -> None:
        self.it.stop()


@pytest.fixture
def delegation_home(docker_env):  # noqa: F811  the fixture, by name
    """A HOME with a short path, as install.sh leaves it for the services (the environment file, the
    service key), its session daemon (the sandbox service's) answering; everything started in it
    stopped at the end."""
    needs_services()
    block = new_block()
    path = Path(tempfile.mkdtemp(prefix="sbd-", dir="/tmp"))
    env = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME", "SANDBOX_DELEGATION_DIR")}
    env.update(docker_env, HOME=str(path))
    prepare(path, env)
    sandbox = service_daemon(path, SANDBOX, env)
    started = []

    def delegation(**extra):
        d = Delegation(path, env).start(**extra)
        started.append(d)
        return d
    yield type("Home", (), {"path": path, "env": env, "delegation": staticmethod(delegation)})
    for d in started:
        d.stop()
    if sandbox is not None:
        sandbox.stop()
    drop_holds()
    drop_block(block)
    shutil.rmtree(path, ignore_errors=True)


def said(answer) -> str:
    """An answer, as text: what a test looks for in it."""
    return answer if isinstance(answer, str) else json.dumps(answer)


def until(check, within=10.0):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return check()

from acceptance.services import credentials_service, docker_env, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME

# The fixtures of the event triggers' tests (test_triggers_*.py): triggering.py's.
_triggering = load("drivers/orchestrator/tests/acceptance/triggering.py")
hub, lead = _triggering.hub, _triggering.lead
