"""What the plugins' tests share: a fake GitHub API with a GitHub App, and the web stage's JSON."""
import http.server
import json
import shutil
import threading
import types
from pathlib import Path

import pytest
from services.poll.host import compose
from support.harness import REPO


@pytest.fixture
def github(sb):
    """A fake GitHub API for token-auth's github-app/github.py (GITHUB_API_URL), and a GitHub App whose minter
    (.mint, in a copy of the plugins) says token "tok". Set .open/.merged/.issues/.branches (entries as `gh … --json`
    gives them), .fail (a status to answer with); read .requests: (method, path, token, body)."""
    class Api(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            api.requests.append((self.command, self.path, self.headers["Authorization"].split()[-1], body))
            if api.fail:
                out, status = {"message": "Bad credentials"}, api.fail
            elif self.path == "/graphql":
                pr = lambda p: {**{k: v for k, v in p.items() if k != "statusCheckRollup"}, "commits": {"nodes": [  # noqa: E731
                    {"commit": {"statusCheckRollup": {"contexts": {"nodes": p["statusCheckRollup"]}} if p["statusCheckRollup"] else None}}]}}
                out, status = {"data": {"repository": {"open": {"nodes": [pr(p) for p in api.open]},
                    "merged": {"nodes": api.merged}, "issues": {"nodes": api.issues},
                    "branches": {"nodes": api.branches}}}}, 200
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
    api = types.SimpleNamespace(open=[], merged=[], issues=[], branches=[], fail=None, requests=[])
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
    sb.env.update(PLUGIN_ROOT=str(plugins), GH_AUTH="coder", GH_APP_ID="7", GH_PRIVATE_KEY_FILE="/k.pem")
    yield api
    server.shutdown()


@pytest.fixture
def described(sb):
    """Run the web stage of the given plugins (each web.sh alone, as `run.sh --web` does), composed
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
    """A plugin's container stage (its agent-init.sh, or a part's: "token-auth/github-app") as stage() sources it, but with the container's
    own paths in it (/workspace, /run/credentials, …) swapped for the ones given: {path: instead}."""
    def run(plugin, paths, **env):
        script = (REPO / f"plugins/{plugin}/agent-init.sh").read_text()
        for path, instead in paths.items():
            script = script.replace(path, str(instead))
        copy = sb.tmp / f"{plugin.replace('/', '-')}-agent-init.sh"
        copy.write_text(script)
        return sb.sh(f". {copy}\n{env.pop('after', '')}", **{"PLUGIN_DIR": REPO / "plugins" / plugin, **env})
    return run
