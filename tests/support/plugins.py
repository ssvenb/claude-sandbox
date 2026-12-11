"""What the plugins' tests share: a fake GitHub API with a GitHub App, a run's host stage over real
plugins, the project's view (the polling service's jobs, composed as it composes them), and a bash
web stage's JSON."""
import http.server
import json
import shutil
import subprocess
import threading
import types
from pathlib import Path

import pytest
from services.poll.host import compose
from services.sandbox.host.stage import Stage
from support.harness import REPO, host_config

from interfaces.driver.host import runs, views
from interfaces.plugin.host import api, plugins as plugin_interface
from services.poll.host import daemon


@pytest.fixture
def github(sb):
    """A fake GitHub API for the github plugin's github.py (GITHUB_API_URL), and a GitHub App whose minter
    (.mint, token-auth's github-app/mint.py in a copy of the plugins, PLUGIN_ROOT) says token "tok":
    the authentication "coder" (auth.json, its key in place), which a role's `tokens` or a group's
    `pollTokens` may name. Set .open/.merged/.issues/.branches (entries as `gh … --json` gives them;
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
    sb.env.update(PLUGIN_ROOT=str(plugins), SANDBOX_AUTH_FILE=str(file))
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
    return {**daemon.Daemon.compose_from(catalog, sources, None), "catalog": catalog}


def view_env(sb, env: dict) -> dict:
    """sb's environment as the polling service's jobs have it for sb's project ("project" of the
    projects directory sb.tmp), with `env`."""
    merged = sb._env({"SANDBOX_PROJECTS_DIR": str(sb.tmp), **env})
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


@pytest.fixture
def hosted(sb):
    """`hosted(names, **env)`: the run's host stage over those plugins (each enabled, from PLUGIN_ROOT,
    else the checkout's), the project's configuration loaded and its settings applied as run.sh
    does first (run.sh's authentications: pass their variables): its Stage, every host stage and
    the first mint done. A refusing stage raises StageFailed, what it said on stderr."""
    stages = []

    def run(names, **env):
        env = sb._env(env)
        root = Path(env.get("PLUGIN_ROOT") or REPO / "plugins")
        project = host_config.load_project(env)
        host_config.apply_settings(env, project)
        enabled = [p for p in plugin_interface.discover(root) if p.name in names.split()]
        agent = sb.tmp / "agent"
        agent.mkdir(exist_ok=True)
        stage_env = runs.environ(env, config=project.config or {"plugins": {}}, agent_dir=agent,
                                 enabled=[p.name for p in enabled], resume="0")
        loaded = {p.name: api.load(p, root) for p in enabled if p.python}
        s = Stage(runs.STAGE_SH, "host", env=stage_env, callbacks=api.host_callbacks(loaded, root, stage_env))
        stages.append(s)
        return s
    yield run
    for s in stages:
        try:
            s.finish()
        except Exception:  # noqa: BLE001 - finished by the test already
            pass


def credentials_of(stage) -> dict:
    """The run's credentials (/run/credentials) as its stage minted them: {name: content}."""
    mounts = [e.rsplit(":", 1)[1] for e in stage.report.spec if e.startswith("mount:ro:/run/credentials:")]
    return {f.name: f.read_text() for m in mounts for f in Path(m).iterdir()}


@pytest.fixture
def described(sb):
    """Run the web stage of the given plugins (each web.sh alone, as the polling service's jobs do), composed
    in their order with their tie and map filters; the JSON they describe the project with."""
    def run(plugins, **env):
        out, parts = sb.tmp / "web.json", []
        root = Path(sb._env(env).get("PLUGIN_ROOT") or REPO / "plugins")
        for name in plugins.split():
            if not (root / name / "web.sh").is_file():
                continue
            sb.staged(f"ENABLED_PLUGINS='{plugins}'\nplugins_web_source {name}\nprintf '%s' \"$WEB_JSON\" >'{out}'",
                      **env).ok()
            view = json.loads(out.read_text())
            parts.append({"owner": name, "view": view, "filters": view.pop("filters")})
        return compose.compose(parts)
    return run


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
    "tier": (20, "web.sh", """web_tie_items 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'
web_list Bash '[{"title": "b", "url": "ub"}]'
web_poll 120
if [ "${WEB_ACTION:-}" = sweep ]; then echo "swept $WEB_ACTION_ARG" >>"$LOG"; web_action_done; fi
"""),
    "broken": (40, "plugin.py", "def register(api):\n    raise RuntimeError('no App key')\n"),
}


@pytest.fixture
def polled(sb):
    """A project, "project" of the projects directory sb.tmp, with plugins of both kinds in priority
    order: lister (plugin.py: a source "pulls", an action "close", a command), tier (web.sh: ties by
    branch, lists a section, asks for 120 s, does the action "sweep"), broken (plugin.py: register
    raises). What the polling service's jobs and service are run with: sb.env, as updated here.
    `.write(name, file, text)` rewrites a plugin's file."""
    root = sb.tmp / "plugins"
    for name, (priority, file, text) in POLLED.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"priority": priority}))
        (root / name / file).write_text(text)
    sb.config({"plugins": {name: {"enabled": True} for name in POLLED} | {"lister": {"enabled": True, "greeting": "hello"}}})
    sb.env.update(PLUGIN_ROOT=str(root), LOG=str(sb.tmp / "log"), SANDBOX_PROJECTS_DIR=str(sb.tmp))
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)

    def write(name, file, text):
        (root / name / file).write_text(text)
    return types.SimpleNamespace(root=root, write=write, file=sb.tmp / "project.json", log=sb.tmp / "log")
