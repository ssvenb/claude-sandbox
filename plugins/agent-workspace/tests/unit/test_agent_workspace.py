"""plugins/agent-workspace: the run's checkout mirror, its cleanup, and VS Code beside it (host/vscode.py)."""
import importlib.util
import json
import os
import sys
import types

import pytest
from support.harness import REPO

# --- agent-workspace -----------------------------------------------------------------------

def test_agent_workspace_mounts_a_fresh_dir_and_removes_it_after(sb):
    mirrors = sb.tmp / "mirrors"
    run = sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=mirrors).ok()
    run_dir = mirrors / "project-20260102-abc123"
    assert run.mounts == [f"{run_dir}:/workspace"]
    assert not run_dir.exists()


def _undeletable_mirror(sb):
    """A run's mirror holding a file your rm cannot delete, as one a container's own user wrote."""
    run_dir = sb.tmp / "mirrors/project-20260102-abc123"
    (run_dir / "neo4j/data").mkdir(parents=True)
    (run_dir / "neo4j/data/store").write_text("x")
    (run_dir / "neo4j/data").chmod(0o555)
    return run_dir


def test_agent_workspace_removes_what_its_containers_wrote_as_root(sb):
    run_dir = _undeletable_mirror(sb)
    # Stands in for root in the throwaway container, who may delete anything under the mount.
    docker = sb.docker(on_start=f'chmod -R u+w "{run_dir}" && find "{run_dir}" -mindepth 1 -delete\n',
                       images=[{"Id": "0123abcd0123", "RepoTags": ["claude-agent:claude-1"]},
                               {"Id": "4567cdef4567", "RepoTags": ["claude-agent:copilot-2"]}])
    run = sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=sb.tmp / "mirrors", AGENT="claude", RESUME=1).ok()
    assert "Clearing" in run.out and "Permission denied" not in run.out + run.err
    assert not run_dir.exists()  # emptied for the run, then removed on exit
    # Any of the sandbox's images (each variant has a tag of its own), with nothing but the mirror.
    assert docker.calls("images")[0][-1] == "claude-agent"
    [create] = docker.created()[:1]
    assert f"{run_dir}:/mirror:rw" in create and create[create.index("--network") + 1] == "none"
    assert create[create.index("--entrypoint") + 1] == "find" and create[create.index("--user") + 1] == "0"
    assert create[create.index("--"):] == ["--", "0123abcd0123", "/mirror", "-mindepth", "1", "-delete"]


def test_agent_workspace_says_how_to_remove_what_it_cannot(sb):
    run_dir = _undeletable_mirror(sb)
    sb.stub("docker", "exit 1")
    run = sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=sb.tmp / "mirrors", RESUME=1).dies("has to be empty")
    assert f"sudo rm -rf '{run_dir}'" in run.err and "Permission denied" not in run.err
    (run_dir / "neo4j/data").chmod(0o755)


def test_agent_workspace_names_a_url_repos_dir_after_the_repo(sb):
    for url in ("https://github.com/acme/widgets.git", "git@github.com:widgets.git"):
        run = sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=sb.tmp / "m", HOST_CWD="", REPO_URL=url).ok()
        assert run.mounts == [f"{sb.tmp}/m/widgets-20260102-abc123:/workspace"]


def test_agent_workspace_cleanup_can_be_turned_off(sb):
    mirrors = sb.tmp / "mirrors"
    sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=mirrors, AGENT_WORKSPACE_CLEANUP=0).ok()
    assert (mirrors / "project-20260102-abc123").is_dir()


def test_agent_workspace_resume_reuses_and_empties_the_runs_dir(sb):
    old = sb.tmp / "mirrors/project-20251231-abc123"
    old.mkdir(parents=True)
    (old / "uncommitted.txt").write_text("x")
    run = sb.plugin("agent-workspace", AGENT_WORKSPACE_DIR=sb.tmp / "mirrors", RESUME=1,
                    AGENT_WORKSPACE_CLEANUP=0).ok()
    assert run.mounts == [f"{old}:/workspace"]
    assert "Clearing" in run.out
    assert list(old.iterdir()) == []


def test_agent_workspace_tells_the_page_where_a_runs_checkout_is(sb, described):
    assert described("agent-workspace")["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    sb.config({"plugins": {"agent-workspace": {"dir": "/srv/mirrors"}}})  # the project's own setting, as for a run
    assert described("agent-workspace")["checkout"] == "/srv/mirrors/*-{run_id}"
    server, mirrors = described("agent-workspace")["servers"]["agent-workspace"]  # VS Code, on its first use
    assert server.endswith("/plugins/agent-workspace/host/vscode.py") and mirrors == "/srv/mirrors"


@pytest.fixture
def vscode():
    """agent-workspace's host/vscode.py, as a module."""
    spec = importlib.util.spec_from_file_location("vscode", REPO / "plugins/agent-workspace/host/vscode.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_vscode_runs_in_a_container_of_its_own_with_only_the_mirrors(monkeypatch, vscode):
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/agent-workspace")
    request = vscode.run("/home/me/.agent-workspaces", "/home/me/.local/share/claude-sandbox/vscode")
    mounts = [(m["source"], m["target"], m.get("readonly", False)) for m in request["mounts"]]
    assert mounts[:3] == [("/home/me/.local/share/claude-sandbox/vscode", "/data", False),
                          ("/home/me/.agent-workspaces", "/home/me/.agent-workspaces", False),
                          ("/tmp/sandbox-x/socket", "/tmp/sandbox-x/socket", False)]  # not the log next to it
    assert mounts[3][1:] == ("/opt/vscode", True) and len(mounts) == 4
    assert request["drop_capabilities"] and request["user"] == f"{os.getuid()}:{os.getgid()}"
    assert request["command"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert request["env"]["WEB_SOCKET"] == "/tmp/sandbox-x/socket/socket"
    sys.path.insert(0, str(REPO / "src/broker"))
    import sandbox_api
    sandbox_api.check("sandbox.create", request)  # a request the broker takes


def test_vscode_settings_are_applied_over_the_ones_already_there(tmp_path, vscode):
    file = tmp_path / "data/Machine/settings.json"
    assert vscode.data(tmp_path) == tmp_path
    assert json.loads(file.read_text()) == {"chat.disableAIFeatures": True}
    file.write_text('{"editor.fontSize": 15, "chat.disableAIFeatures": false}')
    vscode.data(tmp_path)
    assert json.loads(file.read_text()) == {"editor.fontSize": 15, "chat.disableAIFeatures": True}
    file.write_text('{\n  // mine\n  "editor.fontSize": 15\n}')
    vscode.data(tmp_path)  # with comments it is left as it is
    assert "// mine" in file.read_text()
    user = json.loads((tmp_path / "data/User/settings.json").read_text())
    assert user["security.workspace.trust.startupPrompt"] == "never"  # the agent's folders stay restricted


class Exec(Exception):
    """os.execvp, which never returns."""


@pytest.fixture
def execs(monkeypatch, vscode):
    """vscode.py's execvp, and what it asks of the host's Docker (sandbox_docker), recorded:
    .execvp (file, argv), .runs (each Docker method called, its arguments)."""
    did = types.SimpleNamespace(runs=[])

    def execvp(file, argv):
        did.execvp = (file, argv)
        raise Exec
    monkeypatch.setattr(vscode.os, "execvp", execvp)

    class Docker:
        def __getattr__(self, method):
            def call(*args, **kw):
                did.runs.append((method, args, kw))
                return {"create": "cid", "start": 0, "build": 0}.get(method)
            return call
    sys.path.insert(0, str(REPO / "src/contract/host"))
    import sandbox_docker
    monkeypatch.setattr(sandbox_docker, "connect", lambda: Docker())
    return did


def test_vscode_builds_its_image_and_replaces_a_server_before_this_one(monkeypatch, tmp_path, vscode, execs):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    mirrors = tmp_path / "mirrors"
    monkeypatch.setenv("WEB_BASE", "/plugins/agent-workspace")
    with pytest.raises(SystemExit) as done:
        vscode.main([str(mirrors)])
    store = tmp_path / "share/claude-sandbox/vscode"
    assert mirrors.is_dir() and store.is_dir()  # made as you, not by docker as root
    name = f"claude-sandbox-vscode-{os.getuid()}"
    dockerfile = (REPO / "plugins/agent-workspace/vscode.Dockerfile").read_text()
    assert execs.runs == [("build", ("claude-sandbox-vscode",), {"dockerfile": dockerfile, "quiet": True}),
                          ("remove", (name,), {"force": True}),
                          ("create", (), vscode.run(str(mirrors), store)),
                          ("start", ("cid",), {"attach": True})]
    assert done.value.code == 0  # the server's own status


def test_vscode_in_its_container_serves_on_the_socket_with_the_settings_applied(monkeypatch, vscode, execs):
    monkeypatch.setenv("WEB_SOCKET", "/tmp/s/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/agent-workspace")
    monkeypatch.setattr(vscode, "data", lambda d: d / "applied")
    with pytest.raises(Exec):
        vscode.main(["--serve"])
    assert execs.execvp == ("code", ["code", "serve-web", "--socket-path", "/tmp/s/socket", "--without-connection-token",
                                     "--server-base-path", "/plugins/agent-workspace", "--server-data-dir", "/data/applied",
                                     "--cli-data-dir", "/data/cli", "--accept-server-license-terms"])
    assert execs.runs == []
