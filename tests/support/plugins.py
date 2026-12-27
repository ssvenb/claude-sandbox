"""What the plugins' tests share: a fake GitHub API with a GitHub App, a run's host stage over real
plugins, and the project's view (the polling service's jobs, composed as it composes them)."""
import http.server
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from services.poll.host import compose
from common.host import Die
from interfaces.driver.host.stage import Stage
from acceptance.services import settings_of
from support.harness import REPO, host_config

from interfaces.agent.host import agents
from interfaces.driver.host import runs, stages as driver_stages, views
from interfaces.plugin.host import api, plugins as plugin_interface
from interfaces.service.host import helpers
from interfaces.service.host.helpers import RemoteSpec
from services.poll.host import daemon
from support import stages as support_stages


@pytest.fixture
def github(sb, request):
    """A fake GitHub API for the github plugin's github.py (GITHUB_API_URL), and a GitHub App whose minter
    (.mint, token-auth's github-app/mint.py in a copy of the plugins, sb.tmp/plugins, the test's
    checkout's: Sandbox.own_checkout) says token "tok":
    the authentication "coder" (auth.json, its key in place), which a role's `tokens` or a group's
    `hostTokens` may name. Set .open/.merged/.issues/.branches (entries as `gh … --json` gives them;
    .branch_pages to page them), .runs (the repo's workflow runs, as GitHub's REST list gives them), .fail (a status to answer with); read .requests: (method, path,
    token, body)."""
    class Api(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            api.requests.append((self.command, self.path, self.headers["Authorization"].split()[-1], body))
            query = (body or {}).get("query") or ""
            if api.fail:
                out, status = {"message": "Bad credentials"}, api.fail
            elif self.path == "/graphql" and "pullRequests" in query:
                pr = lambda p: {**{k: v for k, v in p.items() if k != "statusCheckRollup"}, "commits": {"nodes": [  # noqa: E731
                    {"commit": {"statusCheckRollup": {"contexts": {"nodes": p["statusCheckRollup"]}} if p["statusCheckRollup"] else None}}]}}
                out, status = {"data": {"repository": {"open": {"nodes": [pr(p) for p in api.open]},
                                                       "merged": {"nodes": api.merged}}}}, 200
            elif self.path == "/graphql" and "issues(" in query:
                out, status = {"data": {"repository": {"issues": {"nodes": api.issues}}}}, 200
            elif self.path == "/graphql":
                pages = api.branch_pages or [api.branches]
                after = body["variables"].get("after")
                k = int(after) if after else 0
                info = {"hasNextPage": k + 1 < len(pages), "endCursor": str(k + 1)}
                out, status = {"data": {"repository": {"branches": {"nodes": pages[k], "pageInfo": info}}}}, 200
            else:
                out, status = {}, 200
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_PATCH = do_POST

        def do_GET(self):
            api.requests.append((self.command, self.path, self.headers["Authorization"].split()[-1], None))
            if api.fail:
                out, status = {"message": "Bad credentials"}, api.fail
            elif self.path.split("?")[0].endswith("/actions/runs"):  # the repo's workflow runs (GH-41)
                out, status = {"total_count": len(api.runs), "workflow_runs": api.runs}, 200
            elif re.fullmatch(r"/repos/[^/]+/[^/]+/pulls", self.path.split("?")[0]):  # whether they changed (GH-42)
                out, status = [], 200
            else:
                out, status = {"message": "Not Found"}, 404
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
    api = types.SimpleNamespace(open=[], merged=[], issues=[], branches=[], branch_pages=None, runs=[], fail=None, requests=[])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sb.env["GITHUB_API_URL"] = f"http://127.0.0.1:{server.server_port}"
    plugins = sb.tmp / "plugins"
    plugins.mkdir()
    for p in (REPO / "plugins").iterdir():
        (plugins / p.name).symlink_to(p)
    (plugins / "token-auth").unlink()
    shutil.copytree(REPO / "plugins/token-auth", plugins / "token-auth")
    api.mint = plugins / "token-auth/github-app/mint.py"
    api.mint.write_text("#!/bin/sh\necho tok\n")
    (plugins / "token-auth/gcp-service-account/mint.py").write_text("#!/bin/sh\necho ya29\n")
    settings = settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    file = settings / "auth.json"
    entries = json.loads(file.read_text()) if file.exists() else {}
    file.write_text(json.dumps({**entries, "coder": {"type": "github-app", "appId": "7"}}))
    file.chmod(0o600)
    key = settings / "auth-files/coder/privateKey"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    api.key = key
    api.checkout = sb.own_checkout(plugins_dir=plugins)
    # HOME's services (the polling service's jobs among them) run from the test's checkout, whose
    # token-auth mints the stand-in's token (SEC-28: a job runs plugin code from its daemon's checkout).
    pending = request.getfixturevalue("credentials_service") if "credentials_service" in request.fixturenames else None
    if pending is not None:
        pending.root = api.checkout.root
    yield api
    server.shutdown()


def as_plugin(env: dict, plugin: str) -> dict:
    """`env` with the token a job of the plugin's is handed (SVC-45), where its HOME has a service key."""
    try:
        return {**env, "SANDBOX_SERVICE_TOKEN": support_stages.signed(f"plugin:{plugin}", env)}
    except OSError:
        return env


def job(env: dict, *argv: str) -> dict:
    """A job of the driver interface's, as the polling service runs it: a process of its own, with
    `env`; its one line, {"ok": …} or {"error": why}. `source P PLUGIN NAME SECONDS` is one call of
    that source's job worker (POLL-10: worker_call)."""
    if argv[:1] == ("source",) and len(argv) == 5:
        return worker_call(env, *argv[1:4], float(argv[4]))
    done = subprocess.run([*views.JOB, *argv], env=as_plugin(env, argv[2]) if argv[0] == "action" else env, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr
    [line] = done.stdout.splitlines()
    return json.loads(line)


def worker_call(env: dict, project: str, plugin: str, source: str, timeout: float = 30) -> dict:
    """One call of the source's job worker (`views.py job worker P PLUGIN NAME`), as the polling
    service sends it: its answer, {"ok": its part of the view} or {"error": why}; the worker's own
    error where it could not load the plugin or its source; {"error": "timed out after N s"} where
    the call took longer than `timeout`, the worker and what it started killed then (POLL-11)."""
    proc = subprocess.Popen([*views.JOB, "worker", project, plugin, source], env=as_plugin(env, plugin), stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    lines = selectors.DefaultSelector()
    lines.register(proc.stdout, selectors.EVENT_READ)
    buffer = bytearray()

    def said(within):
        """Its next line, or None once `within` seconds passed without one."""
        end = time.monotonic() + within
        while b"\n" not in buffer:
            if time.monotonic() >= end or not lines.select(end - time.monotonic()):
                return None
            chunk = os.read(proc.stdout.fileno(), 1 << 16)
            if not chunk:
                return {"error": "the worker ended without an answer"}
            buffer.extend(chunk)
        line, _, rest = bytes(buffer).partition(b"\n")
        buffer[:] = rest
        return json.loads(line)

    try:
        ready = said(180)
        if ready is None or "ready" not in ready:
            return ready or {"error": "the worker did not get ready"}
        proc.stdin.write(b"{}\n")
        proc.stdin.flush()
        answer = said(timeout)
        return answer if answer is not None else {"error": f"timed out after {timeout:g} s"}
    finally:
        lines.close()
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(30)
        proc.stdin.close()
        proc.stdout.close()


def view_of(env: dict, project: str = "project") -> dict:
    """Project `project`'s view as the polling service composes it, every source called once: its
    catalog, each source's job (an answer held to a part's shape: compose.check; a failure is a
    note, as the service says it: POLL-12), laid together by the service's own compose_from. The
    catalog goes along as `catalog` (its sources' intervals: what was `poll`)."""
    said = job(env, "catalog", project)
    assert "ok" in said, said
    catalog, sources = said["ok"], []
    for s in catalog["sources"]:
        answer = job(env, "source", project, s["plugin"], s["name"], f"{s['timeout']:g}")
        try:
            part = compose.check(answer["ok"], s["plugin"]) if "ok" in answer else None
            note = None if "ok" in answer else answer["error"]
        except ValueError as e:
            part, note = None, str(e)
        sources.append((s["plugin"], part, note and f"Plugin '{s['plugin']}': source '{s['name']}': {note}", s["name"], None, True, None))
    return {**daemon.Poll.compose_from(catalog, sources, None), "catalog": catalog}


def view_env(sb, env: dict) -> dict:
    """sb's environment as the polling service's jobs have it for sb's project ("project" of the
    settings directory's projects/: the project file sb.config wrote), with `env`."""
    merged = sb._env(env)
    projects = host_config.projects_dir(merged)
    if "PROJECT_CONFIG_FILE" in merged and not (projects / "project.json").exists():
        projects.mkdir(parents=True, exist_ok=True)
        (projects / "project.json").symlink_to(merged["PROJECT_CONFIG_FILE"])
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        merged.pop(name, None)
    return merged


@pytest.fixture
def viewed(sb):
    """`viewed(**env)`: the project's view as the polling service composes it from the driver
    interface's jobs (its configuration without a role, every enabled plugin's sources: view_of);
    `viewed.act(plugin, action, arg)`: its action job, {"ok": {}} or {"error": what failed}."""
    def view(**env):
        return view_of(view_env(sb, env))
    view.act = lambda plugin, action, arg, **env: job(view_env(sb, env), "action", "project", plugin, action, arg)  # noqa: E731
    return view


class Hosted(Stage):
    """A run's stage as `hosted` runs it: its finish() runs its exit hooks, then closes the run on the
    services, as runs.py closes it once its job's exit hooks ran (SBX-04: its sockets go)."""
    credentials = None

    def finish(self):
        try:
            super().finish()
        finally:
            support_stages.closed(self.credentials)


@pytest.fixture
def hosted(sb):
    """`hosted(names, **env)`: the run's host stage over those plugins (each enabled, from the
    checkout's plugins, or the test's: Sandbox.roots), the project's configuration loaded and its settings applied as run.sh
    does first (run.sh's authentications: pass their variables): its Stage, every host stage and
    the first mint done. A refusing stage raises Die, its exit hooks run, what it said on stderr as
    run.sh says it. `agent_home=True`: the run's agent's home stage first (its agent.py's on_home)."""
    stages = []

    def run(names, agent_home=False, **env):
        env = sb._env(env)
        root = plugin_interface.plugin_root()
        project = host_config.load_project(env)
        host_config.apply_settings(env, project)
        enabled = [p for p in plugin_interface.discover(root) if p.name in names.split()]
        agent = sb.tmp / "agent"
        agent.mkdir(exist_ok=True)
        stage_env = runs.environ(env, config=project.config or {"plugins": {}}, agent_dir=agent,
                                 enabled=[p.name for p in enabled], resume="0")
        loaded = {p.name: api.load(p, root) for p in enabled if p.python}
        # A demo mounts what the plugins before it handed over, which it is to have been answered by the service (SBX-42): the spec
        # is the service's too then, as a run's is; the others' stages open the run there only where a hook needs it.
        demo = stage_env.get("SANDBOX_DEMO") == "1"
        s = Hosted(stage_env, RemoteSpec(lambda identity: s.spec.state[helpers.SANDBOX](
            identity or f"agent:{stage_env.get('AGENT') or 'claude'}@{credentials.run}"))) if demo else Hosted(stage_env)
        real = agents.resolve_agent(env) if agent_home else None
        agent_api = agents.load(real) if agent_home else None
        credentials = s.credentials = support_stages.on_the_service(s, agent_api, loaded)
        if demo:
            credentials.sandbox.plugins = [{"name": p.name, "sibling": p.sibling} for p in enabled]
        stages.append((s, credentials))
        try:
            if agent_home:
                agents.home_stage(agent_api, s.spec, driver_stages.AgentRun(s.spec, real, dict(s.env), enabled))
            api.plugins_host_stage(s.spec, enabled, loaded, root, s.env)
            s.after_host_stages()
            if credentials.opened is not None:  # the first mints, as runs.py has them (TOK-09)
                credentials.mint()
            support_stages.minted(s, credentials)
        except Die as e:
            print(f"❌ {e}", file=sys.stderr, flush=True)
            support_stages.finished(s, credentials)
            raise
        s.credentials = credentials
        return s
    yield run
    for s, credentials in reversed(stages):  # the last first: the first started the daemons the others use
        try:
            support_stages.finished(s, credentials)
        except Exception:  # noqa: BLE001 - finished by the test already
            pass


def credentials_of(stage) -> dict:
    """The run's credentials (/run/credentials) as its stage minted them: {name: content}."""
    runs = [e.rpartition("/")[2] for e in stage.spec.entries if e.startswith("secret:/run/credentials:credentials/")]
    folders = [Path(stage.env["HOME"]) / ".local/state/claude-sandbox/credentials/runs" / run / "credentials" for run in runs]
    return {f.name: f.read_text() for folder in folders if folder.is_dir() for f in folder.iterdir()}


@pytest.fixture
def relocated(sb):
    """A plugin's container stage (its agent-init.sh, or a part's: "token-auth/gcp-service-account") as stage() sources it, but with the container's
    own paths in it (/workspace, /run/credentials, …) swapped for the ones given: {path: instead}."""
    def run(plugin, paths, **env):
        script = (REPO / f"plugins/{plugin}/agent-init.sh").read_text()
        for path, instead in paths.items():
            script = script.replace(path, str(instead))
        copy = sb.tmp / f"{plugin.replace('/', '-')}-agent-init.sh"
        copy.write_text(script)
        return sb.sh(f". {copy}\n{env.pop('after', '')}", **{"PLUGIN_DIR": REPO / "plugins" / plugin, **env})
    return run


POLLED = {
    "lister": (10, "plugin.py", """
import json, os
def pulls(view):
    close = {"action": "close", "arg": "7", "ask": "Close #7?"}
    return {"run_items": [{"title": "pr", "url": "u7", "branch": "claude-code/20261112-09fc4c", "on_delete": close}],
            "notes": [view.config(".greeting", "hi"), "env: " + ",".join(sorted(k for k in ("CLIENT_ONLY", "RUN_ID", "TARGET_BRANCH") if k in view.env))]}
def close(view, arg):
    if arg != "7":
        raise RuntimeError(f"no pull request {arg}")
    open(view.env["LOG"], "a").write(f"closed {arg}\\n")
def register(api):
    api.source("pulls", 60, pulls)
    api.action("close", close)
    api.command("changes", ["host/changes.py", "{arg}"])
"""),
    "tier": (20, "plugin.py", """
def listed(view):
    return {"lists": [{"title": "Tier", "items": [{"title": "b", "url": "ub"}]}]}
def sweep(view, arg):
    open(view.env["LOG"], "a").write(f"swept {arg}\\n")
    return {"swept": arg}
def register(api):
    api.map('.')
    api.source("listed", 120, listed)
    api.action("sweep", sweep)
"""),
    "broken": (40, "plugin.py", "def register(api):\n    raise RuntimeError('no App key')\n"),
}


@pytest.fixture
def polled(sb, request):
    """A project, "project" of the settings directory's projects/, with plugins in priority order: lister
    (a source "pulls", an action "close", a command), tier (a map that leaves the items be, a source "listed" every
    120 s listing a section, an action "sweep"), broken (register raises). What the polling service's jobs and service are run with: sb.env, as updated here.
    `.write(name, file, text)` rewrites a plugin's file."""
    root = sb.tmp / "plugins"
    for name, (priority, file, text) in POLLED.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"priority": priority}))
        (root / name / file).write_text(text)
    settings = settings_of(sb)  # where sb.config writes the sandbox's files (SET-31)
    sb.config({"plugins": {name: {"enabled": True} for name in POLLED} | {"lister": {"enabled": True, "greeting": "hello"}}})
    sb.env.update(LOG=str(sb.tmp / "log"))
    (settings / "projects").mkdir(exist_ok=True)
    (settings / "projects/project.json").symlink_to(sb.tmp / "project.json")  # the project "project"
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    made = sb.own_checkout(plugins_dir=root)
    # HOME's services (the polling service's jobs among them) run from the test's checkout (SEC-28).
    pending = request.getfixturevalue("credentials_service") if "credentials_service" in request.fixturenames else None
    if pending is not None:
        pending.root = made.root

    def write(name, file, text):
        (root / name / file).write_text(text)
    return types.SimpleNamespace(root=root, write=write, file=settings / "projects/project.json", log=sb.tmp / "log")
