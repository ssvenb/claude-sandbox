"""SBX-09, DM-04: the project's data directory, as the sandbox service names, makes and mounts it
(spec.py's project_name, Spec.add_data_dir, Helpers.pass_data_dir; the daemon's
pass_data_dir op). How the volume itself is made: src/orchestration's test_volumes.py."""
import threading
from types import SimpleNamespace

import pytest

from services.interface.server import Error
from services.sandbox.host import daemon
from interfaces.service.host.helpers import Helpers, Refused, RemoteSpec, HookSpec as Spec
from services.sandbox.host.spec import bad_project_name, data_volume, project_name


@pytest.mark.parametrize("env, name", [
    ({"PROJECT_CONFIG_FILE": "/p/my-app.json"}, "my-app"),
    ({"PROJECT_CONFIG_FILE": "/p/svc.v2.json", "REPO_URL": "https://x/r.git"}, "svc.v2"),
    ({"PROJECT_CONFIG_FILE": "/p/plain"}, "plain"),
    ({"REPO_URL": "https://github.com/me/my-repo.git"}, "my-repo"),
    ({"REPO_URL": "git@github.com:me/other"}, "other"),
    ({}, "repo"),
    ({"PROJECT_CONFIG_FILE": "/p/.json"}, ""), ({"PROJECT_CONFIG_FILE": "/p/..json"}, "."),
    ({"REPO_URL": "/"}, "/"), ({"REPO_URL": "a/b/"}, "b"),
])
def test_the_project_is_named_after_its_file_else_its_repo_else_repo(env, name):
    assert project_name(env) == name


@pytest.mark.parametrize("name, bad", [("", True), (".", True), ("..", True), ("a/b", True), ("/", True), ("a\0b", True),
                                       ("my-app", False), ("...", False), (".hidden", False)])
def test_a_name_that_is_no_directory_of_its_own_is_bad(name, bad):
    assert bad_project_name(name) is bad


def test_a_projects_data_is_a_volume_named_after_it():
    assert data_volume("my-app") == "data/my-app"


def test_the_data_directory_is_the_run_containers_as_asked_and_every_siblings_read_only(tmp_path):
    spec = Spec()
    with spec.own("data-mounts", "Plugin 'data-mounts'"):  # a sibling plugin that never called sibling_pass
        spec.add("env:A=1")
        spec.add_data_dir("data/proj", "/data", False)
    with spec.own("other", "Plugin 'other'"):
        spec.add_data_dir("data/proj", "/elsewhere", True)
    assert spec.entries == ["env:A=1", "volume:rw:/data:data/proj", "volume:ro:/elsewhere:data/proj"]
    assert spec.spec_of("data-mounts") == ["env:A=1", "volume:ro:/data:data/proj", "volume:ro:/elsewhere:data/proj"]
    assert spec.spec_of() == ["volume:ro:/data:data/proj", "volume:ro:/elsewhere:data/proj"]
    again = Spec.load(spec.dump())
    assert again.spec_of("data-mounts") == spec.spec_of("data-mounts")
    assert Spec.load({**spec.dump(), "data": None, "data_siblings": None}).data == []  # a spec kept before


class Service:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def call(self, op, /, **args):
        self.calls.append((op, args))
        if self.error:
            raise self.error
        return self.answer


class Hook(Helpers):
    def identity(self):
        return "plugin:p@r"


def test_pass_data_dir_asks_the_sandbox_service_and_knows_no_host_path():
    from interfaces.service.host.client import Error as ClientError
    service = Service({"volume": "data/proj"})
    spec = RemoteSpec(lambda identity: service)
    assert Hook(spec, "Plugin 'p'", {}).pass_data_dir("/data", True) == "data/proj"
    assert service.calls == [("pass_data_dir", {"container_dir": "/data", "read_only": True})]
    assert spec.entries == ["volume:ro:/data:data/proj"] and spec.data_siblings == ["volume:ro:/data:data/proj"]
    refusing = RemoteSpec(lambda identity: Service(error=ClientError("refused", "Plugin 'p': cannot name")))
    with pytest.raises(Refused, match="cannot name") as e:
        Hook(refusing, "Plugin 'p'", {}).pass_data_dir("/data")
    assert e.value.kind == "refused" and refusing.entries == []


@pytest.mark.parametrize("target", ["data", "/a:b", ""])
def test_pass_data_dir_takes_an_absolute_path_without_a_colon(target):
    service = Service({"volume": "data/d"})
    with pytest.raises(Refused, match="absolute path"):
        Hook(RemoteSpec(lambda identity: service), "Plugin 'p'", {}).pass_data_dir(target)
    assert service.calls == []


def test_pass_data_dir_needs_the_sandbox_service():
    with pytest.raises(Refused, match="needs the sandbox service"):
        Helpers(Spec(), "Plugin 'p'", {}).pass_data_dir("/data")


def opened(monkeypatch, tmp_path, env):
    """The sandbox service's daemon (not started) with a run open on it, and a plugin's call of that run."""
    sandbox = daemon.Sandbox()
    sandbox.home = tmp_path
    run = SimpleNamespace(id="r", lock=threading.Lock(), args={"env": env}, state={})
    sandbox.specs["r"] = Spec()
    monkeypatch.setattr(sandbox, "save", lambda run: None)
    call = SimpleNamespace(run=run, caller=SimpleNamespace(kind="plugin", name="data-mounts", identity="plugin:data-mounts@r"))
    return sandbox, run, call


def test_the_daemons_pass_data_dir_makes_and_mounts_the_runs_projects_directory(monkeypatch, tmp_path):
    sandbox, run, call = opened(monkeypatch, tmp_path, {"HOME": str(tmp_path), "PROJECT_CONFIG_FILE": "/p/proj.json"})
    data = tmp_path / ".local/share/claude-sandbox/data/proj"
    assert sandbox.pass_data_dir(call, "/data", False) == {"volume": "data/proj"}
    assert data.is_dir() and sandbox.specs["r"].entries == ["volume:rw:/data:data/proj"]
    assert run.state["spec"]["data_siblings"] == ["volume:ro:/data:data/proj"]


@pytest.mark.parametrize("file", ["/p/.json", "/p/..json", "/p/...json"])
def test_the_daemon_refuses_a_bad_project_name_making_nothing(monkeypatch, tmp_path, file):
    sandbox, _, call = opened(monkeypatch, tmp_path, {"HOME": str(tmp_path), "PROJECT_CONFIG_FILE": file})
    with pytest.raises(Error) as e:
        sandbox.pass_data_dir(call, "/data", False)
    assert e.value.kind == "refused" and "DM-04" in e.value.message
    assert not (tmp_path / ".local").exists() and sandbox.specs["r"].entries == []


def test_the_daemon_takes_an_absolute_container_dir_alone(monkeypatch, tmp_path):
    sandbox, _, call = opened(monkeypatch, tmp_path, {"HOME": str(tmp_path)})
    with pytest.raises(Error) as e:
        sandbox.pass_data_dir(call, "data", False)
    assert e.value.kind == "bad_request" and not (tmp_path / ".local").exists()
