"""plugins/vs-code: the run's checkout mirror, its cleanup, and VS Code beside it (host/vscode.py)."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import types

import pytest
from support.harness import REPO

# --- vs-code -----------------------------------------------------------------------

def test_vs_code_has_the_core_mirror_the_runs_workspace(sb, hosted):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    s = hosted("vs-code")
    assert [e for e in s.spec.entries if e.startswith(("mount:", "volume:", "secret:"))] == ["volume:rw:/workspace:workspace/abc123"]
    assert [p.name for p in (sb.home / ".agent-workspaces").iterdir()] == ["repo-20260102-abc123"]
    assert "settings" not in json.loads((REPO / "plugins/vs-code/plugin.json").read_text())


def test_WEB_114_vs_codes_settings_and_its_program_are_files_for_its_container_alone(sb, hosted):
    """Secrets of the sandbox service's, which the plugin's page server finds in plugin_spec: none in the run's container."""
    from support.stages import handed
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    s = hosted("vs-code")
    found = handed(s.spec.siblings, s.env)
    assert list(found) == ["/data/data/User", "/opt/vscode"]
    assert list(found["/opt/vscode"]) == ["vscode.py"]
    program = found["/opt/vscode"]["vscode.py"]
    assert (program if isinstance(program, str) else program.decode()) == (REPO / "plugins/vs-code/host/vscode.py").read_text()
    files = found["/data/data/User"]
    assert list(files) == ["settings.json"]
    assert json.loads(files["settings.json"]) == {"security.workspace.trust.enabled": True, "security.workspace.trust.startupPrompt": "never",
                                                  "security.workspace.trust.banner": "always"}
    assert not any(e.startswith("secret:") for e in s.spec.entries)


def test_vs_code_opens_the_runs_mirror_in_vs_code(sb, viewed):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    assert viewed()["servers"]["vs-code"] == [str(REPO / "plugins/vs-code/host/vscode.py")]  # VS Code, on its first use; no path of a mirror


@pytest.fixture
def vscode():
    """vs-code's host/vscode.py, as a module."""
    spec = importlib.util.spec_from_file_location("vscode", REPO / "plugins/vs-code/host/vscode.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SETTINGS = "secret:/data/data/User:sandbox/r-1"  # as plugin_spec has what the plugin passed for the containers beside the sandbox
PROGRAM = "secret:/opt/vscode:sandbox/r-2"


class Handing:
    """The sandbox service as the page server asks it for what it mounts: `.spec` plugin_spec's answer."""
    spec = ["volume:ro:/data:data/proj", SETTINGS, PROGRAM, "volume:ro:/x:plugin/vs-code/0a1b2c/x"]

    def plugin_spec(self, names):
        assert names == ["vs-code"]
        return self.spec

    def plugin_volume(self, name):
        return f"plugin/vs-code/0a1b2c/{name}"

    def workspace_mirror(self):
        return "workspace/0a1b2c"


def test_vscode_runs_in_a_container_of_its_own_with_only_its_runs_mirror(monkeypatch, vscode):
    from interfaces.service.host.helpers import workload
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    request = vscode.run(Handing(), "0a1b2c", workload)
    mounts = {m["target"]: ([*m["source"].values()][0], m["readonly"]) for m in request["mounts"]}
    own = "plugin/vs-code/0a1b2c"
    assert mounts == {
        "/data": (f"{own}/data", False),
        "/data/data": (f"{own}/server", False),  # on the way to the settings: a mount of its own can't be moved aside
        "/data/data/User": ("sandbox/r-1", True),  # the settings that keep trust on, nothing of which it can write...
        "/data/data/User/globalStorage": (f"{own}/global-storage", False),  # ...but where it keeps its extensions' data
        "/data/data/User/workspaceStorage": (f"{own}/workspace-storage", False),
        "/data/data/User/History": (f"{own}/history", False),
        "/workspace": ("workspace/0a1b2c", False),  # this run's mirror alone
        "/tmp/sandbox-x/socket": ("/tmp/sandbox-x/socket", False),  # not the log next to it
        "/opt/vscode": ("sandbox/r-2", True)}  # its program, no directory of the checkout's (SBX-50), and not the project's data (WEB-142)
    assert len(request["mounts"]) == len(mounts)
    assert request["name"] == f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"  # one for each run
    assert "networks" not in request and "outbound" not in request  # none (NET-04)
    assert request["unprivileged"] and request["user"] == f"{os.getuid()}:{os.getgid()}"
    assert request["args"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert request["env"]["WEB_SOCKET"] == "/tmp/sandbox-x/socket/socket" and request["env"]["WEB_FOLDER"] == "/workspace"
    from orchestration.host import runtime
    runtime.check("workload.run", request)  # a workload the port takes


def test_vscode_of_a_run_whose_hook_passed_no_program_gets_it_on_its_command_line(monkeypatch, vscode):
    """A session that ran through the update to stage 4's part 4.3b1: its hook ran before, and no path of the host is mounted any more (SBX-50)."""
    from interfaces.service.host.helpers import workload
    monkeypatch.setenv("WEB_SOCKET", "/tmp/s/socket")
    monkeypatch.setenv("WEB_BASE", "/b")
    sandbox = Handing()
    sandbox.spec = [SETTINGS]
    request = vscode.run(sandbox, "0a1b2c", workload)
    assert [m["source"] for m in request["mounts"] if "host_path" in m["source"]] == [{"host_path": "/tmp/s"}]
    assert "/opt/vscode" not in [m["target"] for m in request["mounts"]]
    first, flag, program, serve = request["args"]
    assert (first, flag, serve) == ("python3", "-c", "--serve")
    if os.getuid() == 0:
        return  # it would make /data here
    # What is handed over runs, up to its /data, which is its container's.
    done = subprocess.run([sys.executable, flag, program, serve], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/none", "HOME": "/none", "WEB_SOCKET": "/tmp/s/socket", "WEB_BASE": "/b"})
    assert done.returncode == 1 and re.search(r"PermissionError.*'/data'", done.stderr), done.stderr


def test_the_directory_of_its_socket_is_mounted_where_it_lies_though_it_was_handed_over_by_a_link(monkeypatch, vscode, tmp_path):
    from interfaces.service.host.helpers import workload
    (tmp_path / "long/socket").mkdir(parents=True)
    (tmp_path / "s").symlink_to(tmp_path / "long/socket")
    monkeypatch.setenv("WEB_SOCKET", f"{tmp_path}/s/socket")
    monkeypatch.setenv("WEB_BASE", "/b")
    mounts = vscode.run(Handing(), "0a1b2c", workload)["mounts"]
    assert [m["source"]["host_path"] for m in mounts if "host_path" in m["source"]] == [f"{tmp_path.resolve()}/long/socket"]


@pytest.mark.parametrize("spec", [[], ["volume:ro:/data:data/proj"], ["volume:rw:/data/data/User:plugin/vs-code/0a1b2c/x"]])
def test_vscode_never_starts_without_the_settings_that_keep_trust_on(monkeypatch, vscode, spec):
    from interfaces.service.host.helpers import workload
    monkeypatch.setenv("WEB_SOCKET", "/tmp/s/socket")
    monkeypatch.setenv("WEB_BASE", "/b")
    sandbox = Handing()
    sandbox.spec = spec
    with pytest.raises(SystemExit, match="was not handed VS Code's settings"):
        vscode.run(sandbox, "0a1b2c", workload)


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

    class Sandbox(Handing):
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
def run_env(monkeypatch):
    """vscode.py's environment for the run 0a1b2c."""
    monkeypatch.setenv("WEB_SOCKET", "/tmp/sandbox-x/socket/socket")
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    monkeypatch.setenv("WEB_RUN_ID", "0a1b2c")


def test_vscode_builds_its_image_and_has_its_container_tied_to_the_session_lasting_as_long(run_env, vscode, execs):
    from interfaces.service.host.helpers import workload
    with pytest.raises(SystemExit) as done:
        vscode.main([])
    name = f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    look = ("workload.inspect", {"name": name})
    assert execs.runs == [("image.build", {"name": "claude-sandbox-vscode", "recipe": dockerfile}),
                          ("register_container", vscode.run(Handing(), "0a1b2c", workload)), look, look]
    assert done.value.code == f"vscode.py: the container {name} has ended"  # what the page says where it never listened


@pytest.mark.parametrize("kind, over", [("not_found", True), ("refused", True), ("failed", False)])
def test_vscode_lasts_while_the_sandbox_service_cannot_say_and_ends_with_the_session(vscode, execs, kind, over):
    """A restart of the service ends no VS Code; a run whose session has ended (refused) or whose container
    is gone does."""
    from interfaces.service.host.client import Error
    from interfaces.service.host.sandbox import RunSandbox
    execs.states = [Error(kind, "x")]
    assert vscode.ended(RunSandbox.own(), "c") is over


def test_vscode_whose_image_does_not_build_says_so_and_starts_nothing(run_env, vscode, execs, capsys):
    execs.build = {"exit": 3, "output": "no such base"}
    with pytest.raises(SystemExit, match="did not build"):
        vscode.main([])
    assert "no such base" in capsys.readouterr().err and [op for op, _ in execs.runs] == ["image.build"]


def test_vscode_serves_nothing_that_is_no_run(run_env, vscode, execs, monkeypatch):
    monkeypatch.setenv("WEB_RUN_ID", "../x")
    with pytest.raises(SystemExit, match="no run id"):
        vscode.main([])
    assert execs.runs == []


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
