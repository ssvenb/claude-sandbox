"""What the plugins' tests share: a fake GitHub API with a GitHub App, a run's host stage over real
plugins, and the project's view (the polling service's jobs, composed as it composes them)."""
import http.server
import json
import shutil
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest
from services.poll.host import compose
from common.host import Die
from services.sandbox.host.stage import Stage
from support.harness import REPO, host_config

from interfaces.agent.host import agents
from interfaces.driver.host import runs, stages as driver_stages, views
from interfaces.plugin.host import api, plugins as plugin_interface
from services.poll.host import daemon
from support import stages as support_stages


@pytest.fixture
def github(sb, request):
    """A fake GitHub API for the github plugin's github.py (GITHUB_API_URL), and a GitHub App whose minter
    (.mint, token-auth's github-app/mint.py in a copy of the plugins, sb.tmp/plugins, the test's
    checkout's: Sandbox.own_checkout) says token "tok":
    the authentication "coder" (auth.json, its key in place), which a role's `tokens` or a group's
    `hostTokens` may name. Set .open/.merged/.issues/.branches (entries as `gh … --json` gives them;
    .branch_pages to page them), .fail (a status to answer with); read .requests: (method, path,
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

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
    api = types.SimpleNamespace(open=[], merged=[], issues=[], branches=[], branch_pages=None, fail=None, requests=[])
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
    file = sb.tmp / "auth.json"
    entries = json.loads(file.read_text()) if file.exists() else {}
    file.write_text(json.dumps({**entries, "coder": {"type": "github-app", "appId": "7"}}))
    file.chmod(0o600)
    key = sb.tmp / "auth-files/coder/privateKey"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    api.key = key
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    api.checkout = sb.own_checkout(plugins_dir=plugins)
    # HOME's services (the polling service's jobs among them) run from the test's checkout, whose
    # token-auth mints the stand-in's token (SEC-28: a job runs plugin code from its daemon's checkout).
    pending = request.getfixturevalue("credentials_service") if "credentials_service" in request.fixturenames else None
    if pending is not None:
        pending.root = api.checkout.root
    yield api
    server.shutdown()


def job(env: dict, *argv: str) -> dict:
    """A job of the driver interface's, as the polling service runs it: a process of its own, with
    `env`; its one line, {"ok": …} or {"error": why}."""
    done = subprocess.run([*views.JOB, *argv], env=env, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr
    [line] = done.stdout.splitlines()
    return json.loads(line)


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
        sources.append((s["plugin"], part, note and f"Plugin '{s['plugin']}': source '{s['name']}': {note}"))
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
        s = Hosted(stage_env)
        real = agents.resolve_agent(env) if agent_home else None
        agent_api = agents.load(real) if agent_home else None
        credentials = s.credentials = support_stages.on_the_service(s, agent_api, loaded)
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
    for s, credentials in stages:
        try:
            support_stages.finished(s, credentials)
        except Exception:  # noqa: BLE001 - finished by the test already
            pass


def credentials_of(stage) -> dict:
    """The run's credentials (/run/credentials) as its stage minted them: {name: content}."""
    mounts = [e.rsplit(":", 1)[1] for e in stage.spec.entries if e.startswith("mount:ro:/run/credentials:")]
    return {f.name: f.read_text() for m in mounts for f in Path(m).iterdir()}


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
    api.tie('if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end')
    api.source("listed", 120, listed)
    api.action("sweep", sweep)
"""),
    "broken": (40, "plugin.py", "def register(api):\n    raise RuntimeError('no App key')\n"),
}


@pytest.fixture
def polled(sb):
    """A project, "project" of the settings directory's projects/ (sb.tmp/projects), with plugins in priority order: lister
    (a source "pulls", an action "close", a command), tier (ties by branch, a source "listed" every
    120 s listing a section, an action "sweep"), broken (register raises). What the polling service's jobs and service are run with: sb.env, as updated here.
    `.write(name, file, text)` rewrites a plugin's file."""
    root = sb.tmp / "plugins"
    for name, (priority, file, text) in POLLED.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"priority": priority}))
        (root / name / file).write_text(text)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # where sb.config writes the sandbox's files (SET-31)
    sb.config({"plugins": {name: {"enabled": True} for name in POLLED} | {"lister": {"enabled": True, "greeting": "hello"}}})
    sb.env.update(LOG=str(sb.tmp / "log"))
    (sb.tmp / "projects").mkdir(exist_ok=True)
    (sb.tmp / "projects/project.json").symlink_to(sb.tmp / "project.json")  # the project "project"
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    sb.own_checkout(plugins_dir=root)

    def write(name, file, text):
        (root / name / file).write_text(text)
    return types.SimpleNamespace(root=root, write=write, file=sb.tmp / "projects/project.json", log=sb.tmp / "log")
