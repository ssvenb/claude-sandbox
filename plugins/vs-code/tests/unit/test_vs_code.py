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

def test_vs_code_has_the_core_mirror_the_runs_workspace(sb, hosted):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    s = hosted("vs-code")
    assert [e for e in s.spec.entries if e.startswith("mount:")] == [
        f"mount:rw:/workspace:{sb.home}/.agent-workspaces/repo-20260102-abc123"]
    assert "settings" not in json.loads((REPO / "plugins/vs-code/plugin.json").read_text())


def test_vs_code_opens_the_runs_mirror_in_vs_code(sb, viewed):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    server, mirrors = viewed()["servers"]["vs-code"]  # VS Code, on its first use
    assert server == str(REPO / "plugins/vs-code/host/vscode.py") and mirrors == f"{sb.home}/.agent-workspaces"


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
    mounts = [(m["source"]["host_path"], m["target"], m["readonly"]) for m in request["mounts"]]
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
    assert request["unprivileged"] and request["user"] == f"{os.getuid()}:{os.getgid()}"
    assert request["args"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert request["env"]["WEB_SOCKET"] == "/tmp/sandbox-x/socket/socket" and request["env"]["WEB_FOLDER"] == mirror
    from orchestration.host import runtime
    runtime.check("workload.run", request)  # a workload the port takes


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
    """vscode.py's execvp, and what it asks of the sandbox service, recorded: .execvp (file, argv), .runs (each
    operation, its fields). `.build` the image's build's answer, `.states` its container's as it is looked at."""
    did = types.SimpleNamespace(runs=[], build={"exit": 0, "output": ""}, states=["running", "ended"])

    def execvp(file, argv):
        did.execvp = (file, argv)
        raise Exec
    monkeypatch.setattr(vscode.os, "execvp", execvp)

    class Sandbox:
        def runtime(self, op, args):
            did.runs.append((op, args))
            if op == "image.build":
                return did.build
            state = did.states.pop(0)
            if isinstance(state, Exception):
                raise state
            return {"state": state}

        def register_container(self, spec):
            did.runs.append(("register_container", spec))
            return spec["name"]
    sys.path.insert(0, str(REPO / "src"))
    from interfaces.service.host.sandbox import RunSandbox
    monkeypatch.setattr(RunSandbox, "own", classmethod(lambda cls, env=None: Sandbox()))
    monkeypatch.setattr(vscode, "LOOK", 0)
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


def test_vscode_builds_its_image_and_has_its_container_tied_to_the_session_lasting_as_long(runs, vscode, execs):
    with pytest.raises(SystemExit) as done:
        vscode.main([str(runs.mirrors)])
    assert (runs.store / "data/data/User/settings.json").read_text() == ""  # made as you, not by docker as root
    assert json.loads((runs.store / "settings.json").read_text())["security.workspace.trust.enabled"] is True
    name = f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    look = ("workload.inspect", {"name": name})
    assert execs.runs == [("image.build", {"name": "claude-sandbox-vscode", "recipe": dockerfile}),
                          ("register_container", vscode.run(str(runs.mirror), runs.store, "0a1b2c")), look, look]
    assert done.value.code == f"vscode.py: the container {name} has ended"  # what the page says where it never listened


@pytest.mark.parametrize("kind, over", [("not_found", True), ("refused", True), ("failed", False)])
def test_vscode_lasts_while_the_sandbox_service_cannot_say_and_ends_with_the_session(vscode, execs, kind, over):
    """A restart of the service ends no VS Code; a run whose session has ended (refused) or whose container
    is gone does."""
    from interfaces.service.host.client import Error
    from interfaces.service.host.sandbox import RunSandbox
    execs.states = [Error(kind, "x")]
    assert vscode.ended(RunSandbox.own(), "c") is over


def test_vscode_whose_image_does_not_build_says_so_and_starts_nothing(runs, vscode, execs, capsys):
    execs.build = {"exit": 3, "output": "no such base"}
    with pytest.raises(SystemExit, match="did not build"):
        vscode.main([str(runs.mirrors)])
    assert "no such base" in capsys.readouterr().err and [op for op, _ in execs.runs] == ["image.build"]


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


def test_vscode_removes_the_runs_data_once_the_run_is_deleted(runs, vscode, execs, monkeypatch):
    other = runs.store.parent / "ffffff"
    (runs.store / "data/data").mkdir(parents=True)
    other.mkdir()
    monkeypatch.setenv("WEB_DELETE", "1")
    with pytest.raises(SystemExit) as done:
        vscode.main([])
    assert done.value.code == 0 and not runs.store.exists() and other.exists()
    assert execs.runs == []  # its container went with the run's session (SBX-14)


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
