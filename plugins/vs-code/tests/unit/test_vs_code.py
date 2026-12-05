"""plugins/vs-code: the run's checkout mirror, its cleanup, and VS Code beside it (host/vscode.py)."""
import importlib.util
import json
import os
import re
import sys
import types

import pytest
from support.harness import REPO

# --- vs-code -----------------------------------------------------------------------

def test_vs_code_mounts_a_fresh_dir_and_removes_it_after(sb):
    mirrors = sb.home / ".agent-workspaces"
    run = sb.plugin("vs-code").ok()
    run_dir = mirrors / "project-20260102-abc123"
    assert run.mounts == [f"{run_dir}:/workspace"]
    assert not run_dir.exists()


def _undeletable_mirror(sb):
    """A run's mirror holding a file your rm cannot delete, as one a container's own user wrote."""
    run_dir = sb.home / ".agent-workspaces/project-20260102-abc123"
    (run_dir / "neo4j/data").mkdir(parents=True)
    (run_dir / "neo4j/data/store").write_text("x")
    (run_dir / "neo4j/data").chmod(0o555)
    return run_dir


def test_vs_code_removes_what_its_containers_wrote_as_root(sb):
    run_dir = _undeletable_mirror(sb)
    # Stands in for root in the throwaway container, who may delete anything under the mount.
    docker = sb.docker(on_start=f'chmod -R u+w "{run_dir}" && find "{run_dir}" -mindepth 1 -delete\n',
                       images=[{"Id": "0123abcd0123", "RepoTags": ["claude-agent:claude-1"]},
                               {"Id": "4567cdef4567", "RepoTags": ["claude-agent:copilot-2"]}])
    run = sb.plugin("vs-code", AGENT="claude", RESUME=1).ok()
    assert "Clearing" in run.out and "Permission denied" not in run.out + run.err
    assert not run_dir.exists()  # emptied for the run, then removed on exit
    # Any of the sandbox's images (each variant has a tag of its own), with nothing but the mirror.
    assert docker.calls("images")[0][-1] == "claude-agent"
    [create] = docker.created()[:1]
    assert create["HostConfig"]["Binds"] == [f"{run_dir}:/mirror:rw"] and create["HostConfig"]["NetworkMode"] == "none"
    assert create["Entrypoint"] == ["find"] and create["User"] == "0"
    assert (create["Image"], create["Cmd"]) == ("0123abcd0123", ["/mirror", "-mindepth", "1", "-delete"])


def test_vs_code_says_how_to_remove_what_it_cannot(sb):
    run_dir = _undeletable_mirror(sb)
    sb.stub("docker", "exit 1")
    run = sb.plugin("vs-code", RESUME=1).dies("has to be empty")
    assert f"sudo rm -rf '{run_dir}'" in run.err and "Permission denied" not in run.err
    (run_dir / "neo4j/data").chmod(0o755)


def test_vs_code_names_a_url_repos_dir_after_the_repo(sb):
    for url in ("https://github.com/acme/widgets.git", "git@github.com:widgets.git"):
        run = sb.plugin("vs-code", HOST_CWD="", REPO_URL=url).ok()
        assert run.mounts == [f"{sb.home}/.agent-workspaces/widgets-20260102-abc123:/workspace"]


def test_vs_code_always_removes_the_mirror_on_exit(sb):
    """#86: no setting keeps it, so mirrors cannot pile up on this machine run after run; nor does a
    VS_CODE_CLEANUP=0 from before, in the project's file or your environment."""
    mirrors = sb.home / ".agent-workspaces"
    sb.config({"plugins": {"vs-code": {"cleanup": False}}})
    run = sb.plugin("vs-code", VS_CODE_CLEANUP=0).ok()
    assert "Removing" in run.out and not (mirrors / "project-20260102-abc123").exists()


def test_vs_code_resume_reuses_and_empties_the_runs_dir(sb):
    old = sb.home / ".agent-workspaces/project-20251231-abc123"
    old.mkdir(parents=True)
    (old / "uncommitted.txt").write_text("x")
    (old / ".git").mkdir()
    (old / ".git/config").write_text("x")
    # What the container gets is looked at once the stage is done, before the exit hooks remove the mirror.
    run = sb.staged(f"ENABLED_PLUGINS=vs-code\nplugins_host_stage\nls -A {old} > {sb.tmp}/mounted", RESUME=1).ok()
    assert run.mounts == [f"{old}:/workspace"]
    assert "Clearing" in run.out
    assert (sb.tmp / "mounted").read_text() == ""  # emptied: git clone needs it so
    assert not old.exists()  # and removed on exit, as every run's


def test_vs_code_tells_the_page_where_a_runs_checkout_is(sb, described):
    assert described("vs-code")["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    server, mirrors = described("vs-code")["servers"]["vs-code"]  # VS Code, on its first use
    assert server.endswith("/plugins/vs-code/host/vscode.py") and mirrors == f"{sb.home}/.agent-workspaces"


def test_vs_code_mirrors_into_one_place_that_nothing_moves(sb):
    """Its directory is no setting, nor anything else: ~/.agent-workspaces, whatever your environment exports."""
    assert "settings" not in json.loads((REPO / "plugins/vs-code/plugin.json").read_text())
    run = sb.plugin("vs-code", AGENT_WORKSPACE_DIR=sb.tmp / "elsewhere", VS_CODE_DIR=sb.tmp / "elsewhere").ok()
    assert run.mounts == [f"{sb.home}/.agent-workspaces/project-20260102-abc123:/workspace"]


@pytest.fixture
def vscode():
    """vs-code's host/vscode.py, as a module."""
    spec = importlib.util.spec_from_file_location("vscode", REPO / "plugins/vs-code/host/vscode.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_vscode_runs_in_a_container_of_its_own_with_only_its_runs_mirror(monkeypatch, vscode):
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    mirror = "/home/me/.agent-workspaces/proj-20261112-0a1b2c"
    request = vscode.run(mirror, "/home/me/.local/share/claude-sandbox/vscode/0a1b2c", "0a1b2c")
    mounts = [(m["source"], m["target"], m.get("readonly", False)) for m in request["mounts"]]
    store = "/home/me/.local/share/claude-sandbox/vscode/0a1b2c"
    assert mounts[:6] == [(f"{store}/data", "/data", False),
                          # every directory on the way to the trust settings a mount point: none can be moved aside
                          (f"{store}/data/data", "/data/data", False),
                          (f"{store}/data/data/User", "/data/data/User", False),
                          # the trust settings: written on this machine, read-only in there
                          (f"{store}/settings.json", "/data/data/User/settings.json", True),
                          (mirror, mirror, False),  # this run's alone, not every run's
                          ("/tmp/sandbox-x/socket", "/tmp/sandbox-x/socket", False)]  # not the log next to it
    assert mounts[6][1:] == ("/opt/vscode", True) and len(mounts) == 7
    assert request["name"] == f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"  # one for each run
    assert request["network"] == "none"
    assert request["drop_capabilities"] and request["user"] == f"{os.getuid()}:{os.getgid()}"
    assert request["command"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert request["env"]["WEB_SOCKET"] == "/tmp/sandbox-x/socket/socket" and request["env"]["WEB_FOLDER"] == mirror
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


@pytest.mark.parametrize("planted", ['{\n  // mine\n  "chat.disableAIFeatures": false\n}', "[]", ""])
def test_vscode_settings_it_cannot_read_are_replaced_not_skipped(tmp_path, vscode, planted):
    file = tmp_path / "data/Machine/settings.json"
    file.parent.mkdir(parents=True)
    file.write_text(planted)
    vscode.data(tmp_path)
    assert json.loads(file.read_text()) == {"chat.disableAIFeatures": True}


def test_vscode_makes_the_mount_point_without_following_what_the_container_planted(tmp_path, vscode):
    root = tmp_path / "data"
    root.mkdir()
    vscode.mount_point(root, "data/User/settings.json")
    assert (root / "data/User/settings.json").read_text() == ""
    vscode.mount_point(root, "data/User/settings.json")  # again, as on a restart: there already
    (tmp_path / "elsewhere").mkdir()
    (root / "data/User/settings.json").unlink()
    (root / "data/User/settings.json").symlink_to(tmp_path / "elsewhere/file")
    with pytest.raises(OSError):
        vscode.mount_point(root, "data/User/settings.json")
    os.rename(root / "data/User", root / "data/old")
    (root / "data/User").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        vscode.mount_point(root, "data/User/settings.json")
    assert list((tmp_path / "elsewhere").iterdir()) == []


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
    sys.path.insert(0, str(REPO / "src"))
    from services.sandbox.host import docker as sandbox_docker
    monkeypatch.setattr(sandbox_docker, "connect", lambda: Docker())
    return did


@pytest.fixture
def runs(monkeypatch, tmp_path):
    """A run 0a1b2c with a mirror in tmp_path/mirrors, and vscode.py's environment for it."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    monkeypatch.setenv("WEB_RUN_ID", "0a1b2c")
    monkeypatch.delenv("WEB_DELETE", raising=False)
    mirrors = tmp_path / "mirrors"
    (mirrors / "proj-20261112-0a1b2c").mkdir(parents=True)
    (mirrors / "proj-20261112-ffffff").mkdir()  # another run's
    return types.SimpleNamespace(mirrors=mirrors, mirror=mirrors / "proj-20261112-0a1b2c",
                                 store=tmp_path / "share/claude-sandbox/vscode/0a1b2c")


def test_vscode_builds_its_image_and_replaces_a_server_of_the_run_before_this_one(runs, vscode, execs):
    with pytest.raises(SystemExit) as done:
        vscode.main([str(runs.mirrors)])
    assert (runs.store / "data/data/User/settings.json").read_text() == ""  # made as you, not by docker as root
    assert json.loads((runs.store / "settings.json").read_text())["security.workspace.trust.enabled"] is True
    name = f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    assert execs.runs == [("build", ("claude-sandbox-vscode",), {"dockerfile": dockerfile, "quiet": True}),
                          ("remove", (name,), {"force": True}),
                          ("create", (), vscode.run(str(runs.mirror), runs.store, "0a1b2c")),
                          ("start", ("cid",), {"attach": True})]
    assert done.value.code == 0  # the server's own status


def test_vscode_puts_the_trust_settings_back_on_every_start(runs, vscode, execs):
    runs.store.mkdir(parents=True)
    (runs.store / "settings.json").write_text('{"security.workspace.trust.enabled": false}')
    with pytest.raises(SystemExit):
        vscode.main([str(runs.mirrors)])
    assert json.loads((runs.store / "settings.json").read_text()) == vscode.USER


def test_vscode_serves_no_run_without_a_mirror(runs, vscode, execs, monkeypatch):
    monkeypatch.setenv("WEB_RUN_ID", "123456")
    with pytest.raises(SystemExit, match="run 123456 has no mirror"):
        vscode.main([str(runs.mirrors)])
    monkeypatch.setenv("WEB_RUN_ID", "../x")
    with pytest.raises(SystemExit, match="no run id"):
        vscode.main([str(runs.mirrors)])
    assert execs.runs == []


def test_vscode_removes_the_runs_container_and_data_once_the_run_is_deleted(runs, vscode, execs, monkeypatch):
    other = runs.store.parent / "ffffff"
    (runs.store / "data/data").mkdir(parents=True)
    other.mkdir()
    monkeypatch.setenv("WEB_DELETE", "1")
    with pytest.raises(SystemExit) as done:
        vscode.main([])
    assert done.value.code == 0 and not runs.store.exists() and other.exists()
    assert execs.runs == [("remove", (f"claude-sandbox-vscode-{os.getuid()}-0a1b2c",), {"force": True})]


def test_vscode_in_its_container_serves_on_the_socket_offline_with_the_settings_applied(monkeypatch, vscode, execs):
    monkeypatch.setenv("WEB_SOCKET", "/tmp/s/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    monkeypatch.setenv("WEB_FOLDER", "/m/proj-0a1b2c")
    monkeypatch.setenv("VSCODE_COMMIT", "abc")
    monkeypatch.setattr(vscode, "data", lambda d: d / "applied")
    with pytest.raises(Exec):
        vscode.main(["--serve"])
    assert execs.execvp == ("code", ["code", "serve-web", "--socket-path", "/tmp/s/socket", "--without-connection-token",
                                     "--server-base-path", "/plugins/vs-code/0a1b2c", "--server-data-dir", "/data/applied",
                                     "--cli-data-dir", "/opt/vscode-cli", "--commit-id", "abc",
                                     "--default-folder", "/m/proj-0a1b2c", "--accept-server-license-terms"])
    assert execs.runs == []


def test_vscode_image_pins_and_checks_the_cli_and_its_server():
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    assert "build=stable" not in dockerfile and "latest" not in dockerfile  # no moving release
    assert re.search(r"ENV VSCODE_COMMIT=[0-9a-f]{40}\n", dockerfile)
    assert "sha256sum -c" in dockerfile and len(re.findall(r"_sha=[0-9a-f]{64}", dockerfile)) == 4
    assert "/opt/vscode-cli/serve-web/$VSCODE_COMMIT" in dockerfile  # where serve-web finds it, offline
