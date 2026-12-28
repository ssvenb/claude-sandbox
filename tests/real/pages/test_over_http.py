"""The web server's HTTP with the real plugins and agents behind it: the page server of a run's VS Code through the guarded tunnel, an agent's models asked with the group's credential,
and what an agent suggests of the user's own configuration."""
import json
import os
import threading
from pathlib import Path

import docker_beside  # tests/stubs
from acceptance import real_docker
from acceptance.services import AGENT, close_run, service_daemon, until
from support.harness import load
from support.records import put_beside
from support.web import FAKE_DOCKER, api_server, vscode_engine

vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")


def test_a_runs_plugin_server_starts_on_first_use_behind_the_guarded_tunnel_and_ends_with_the_run(ui):
    vscode = "/plugins/vs-code/0a1b2c/"  # vs-code serves VS Code, one for each run
    ui.viewed()  # the project's plugins listed: vs-code's server declared then, or a moment later
    docker = ui.tmp / "bin/docker"
    real_docker.needed()  # VS Code's container is a small real one
    env = {"PATH": f"{ui.tmp}/bin:/usr/bin:/bin", "HOME": str(ui.tmp), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_engine(docker)}
    # A run that runs, open on the sandbox service: what a plugin's server starts is tied to its session (SBX-13).
    run = vscode_run.Running(ui.tmp, env, wait=lambda sid: vscode_run.listed(lambda path: json.load(ui(path)), sid))
    mirror = run.mirror
    s = until(lambda: next((s for s in json.load(ui("/api/state"))["sessions"] if s["id"] == run.id and s["workspace"]), None), 20)  # the service tells of it
    (ui.tmp / ".agent-workspaces/proj-20261112-ffffff").mkdir()  # another run's
    assert s["workspace"] == "workspace/0a1b2c" and "vs-code" in s["plugins"]

    def docker_is(script):
        """For all but the run's own containers, which run on."""
        docker.write_text(script)
        docker_beside.beside(str(docker))
    docker_is("#!/bin/sh\necho 'cannot build' >&2; exit 1\n")
    # Asked as soon as the view lists vs-code: the server waits for its part to declare it.
    failed = ui(vscode + "?folder=/x")
    assert failed.status == 502 and "did not build" in json.load(failed)["error"]  # what the plugin said
    docker_is(FAKE_DOCKER)

    seen = ui(vscode + "?folder=/x").read()  # started afresh, the failed one gone
    assert seen.startswith(b"GET /plugins/vs-code/0a1b2c/?folder=/x HTTP/1.1\r\n")  # its path as it came
    assert ui(vscode, b"body").read().startswith(b"POST /plugins/vs-code/0a1b2c/ ")  # the same server again
    assert ui("/plugins/vs-code/0a1b2c").read().startswith(b"GET /plugins/vs-code/0a1b2c ")
    created = json.loads(Path(f"{docker}.create").read_text())
    networks = {n["Name"]: n for n in json.loads(Path(f"{docker}.own/networks.json").read_text()).values()}
    assert networks[created["HostConfig"]["NetworkMode"]]["Internal"] is True  # one that leads nowhere
    volumes = created["HostConfig"]["Binds"]
    store = ui.tmp / ".local/share/claude-sandbox/plugins/vs-code/0a1b2c"  # the plugin's volumes for the run (SBX-37)
    assert f"{mirror}:/workspace:rw" in volumes and not any("ffffff" in v or v.startswith(f"{mirror.parent}:") for v in volumes)
    assert any(v.startswith(f"{store}/") and v.endswith(":/data:rw") for v in volumes) and any(v.endswith(":/data/data/User:ro") for v in volumes)
    assert ui("/plugins/vs-code/ffffff/").status == 502  # no session of that run here
    assert ui("/plugins/vs-code/").status == 502  # no run named
    # What a plugin serves may be a shell on this machine: our own page only.
    assert ui(vscode, Origin="http://evil.example").status == 403
    assert ui(vscode, Host="evil.example").status == 403
    assert ui("/plugins/token-auth/0a1b2c/").status == 502  # serves nothing
    assert ui("/pluginsx").status == 404
    # The run's session deleted: its container goes with it (what the plugin kept for the run goes as the services are told of
    # the deletion: test_access.py). Its record goes first: not every service answers here to be told of the run (SVC-36).
    put_beside(ui.tmp, "0a1b2c", None)
    assert json.load(ui(f"/api/sessions/{s['id']}", method="DELETE")) == {"failed": []}
    assert "ok" in close_run(ui.tmp, run.service_run, "sandbox")  # as the run's process does, which ends with its session
    assert until(lambda: Path(f"{docker}.gone").exists(), 15)
    assert f"claude-sandbox-vscode-{os.getuid()}-0a1b2c" in Path(f"{docker}.rm").read_text()
    assert ui(vscode).status == 502  # nor is it started again


def test_a_groups_models_are_listed_with_its_credential_which_never_reaches_the_page(ui):
    """WEB-187..WEB-189: the group's agent's own hook (agents/deepseek), its profile's key sent to
    /models under its API URL alone; a claude group without a login says why."""
    import http.server
    asked = []

    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append((self.path, self.headers.get("x-api-key"), self.headers.get("Authorization")))
            body = json.dumps({"object": "list", "data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config = ui.tmp / ".config/claude-sandbox"
    (config / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds-secret"}}))
    (config / "auth.json").chmod(0o600)
    (config / "settings.json").write_text(json.dumps({"groups": ["work", "ds"], "agents": {"deepseek": {"profiles": [
        {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}/gw"}]}}}))
    (config / "groups/ds.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
    try:
        got = ui("/api/groups/ds/models").read().decode()
    finally:
        server.shutdown()
    assert json.loads(got) == {"agent": "deepseek", "models": [{"id": "deepseek-v4-pro", "name": "deepseek-v4-pro"},
                                                               {"id": "deepseek-v4-flash", "name": "deepseek-v4-flash"}]}
    assert asked == [("/gw/models", "sk-ds-secret", "Bearer sk-ds-secret")] and "sk-ds-secret" not in got
    claude = json.load(ui("/api/groups/work/models"))  # this HOME has no Claude login
    assert claude["agent"] == "claude" and "there is no Claude login" in claude["error"] and "models" not in claude
    assert ui("/api/groups/gone/models").status == 404


def test_claudes_suggestions_over_http_are_your_configs_servers_and_why_no_connectors(tmp_path, monkeypatch, request):
    """The claude agent's own `suggest` (host/routes.py --suggest), which the agent service has run with its
    system settings: the Claude config directory one names, which holds no login here."""
    call = api_server(tmp_path, monkeypatch)
    request.addfinalizer(service_daemon(os.environ["HOME"], AGENT).stop)
    claude_dir = tmp_path / "claude-config"
    claude_dir.mkdir()
    (claude_dir / ".claude.json").write_text(json.dumps({"mcpServers": {"linear": {"type": "http", "url": "https://x"}, "fs": {"command": "x"}}}))
    (tmp_path / "settings.json").write_text(json.dumps({"agents": {"claude": {"homeDir": str(claude_dir)}}}))
    try:
        status, got, _ = call("GET", "/api/agents/claude/suggestions")
        assert status == 200 and got["servers"] == ["fs", "linear"]
        assert got["connectors"].startswith(f"no Claude login in {claude_dir}/.credentials.json to list your connectors with")
        assert call("GET", "/api/agents/nope/suggestions")[:2] == (400, {"error": "agent 'nope' has no suggestions"})
    finally:
        call.server.shutdown()
