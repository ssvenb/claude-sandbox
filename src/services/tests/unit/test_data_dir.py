"""SBX-09, DM-04: the project's data directory, as the sandbox service names, makes and mounts it
(spec.py's project_name, project_data_dir, Spec.add_data_dir, Helpers.pass_data_dir; the daemon's
pass_data_dir op and make_data_dir)."""
import os
import stat
import threading
from types import SimpleNamespace

import pytest

from services.interface.server import Error
from services.sandbox.host import daemon
from services.sandbox.host.spec import Helpers, Refused, RemoteSpec, Spec, bad_project_name, data_home, \
    project_data_dir, project_name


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


def test_the_data_home_is_xdg_data_home_where_absolute_else_under_home():
    assert data_home({"XDG_DATA_HOME": "/x", "HOME": "/h"}) == data_home({"XDG_DATA_HOME": "/x"})
    assert str(data_home({"XDG_DATA_HOME": "/x", "HOME": "/h"})) == "/x"
    assert str(data_home({"XDG_DATA_HOME": "rel", "HOME": "/h"})) == "/h/.local/share"


def test_make_data_dir_makes_it_and_its_missing_parents_0700_and_leaves_one_there_alone(tmp_path):
    home = tmp_path / "xdg/deeper"
    path = daemon.make_data_dir(home, "proj")
    assert path == str(home / "claude-sandbox/data/proj")
    for p in (tmp_path / "xdg", home, home / "claude-sandbox", home / "claude-sandbox/data", home / "claude-sandbox/data/proj"):
        assert stat.S_IMODE(p.stat().st_mode) == 0o700, p
    os.chmod(path, 0o750)
    (home / "claude-sandbox/data/proj/kept").write_text("x")
    assert daemon.make_data_dir(home, "proj") == path
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o750 and os.listdir(path) == ["kept"]


@pytest.mark.parametrize("link", ["claude-sandbox", "claude-sandbox/data", "claude-sandbox/data/proj"])
def test_make_data_dir_refuses_a_symbolic_link_on_the_way_making_nothing_through_it(tmp_path, link):
    home, elsewhere = tmp_path / "share", tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / link).parent.mkdir(parents=True, exist_ok=True)
    (home / link).symlink_to(elsewhere)
    with pytest.raises(Error) as e:
        daemon.make_data_dir(home, "proj")
    assert e.value.kind == "refused" and os.listdir(elsewhere) == []


def test_make_data_dir_leaves_no_descriptor_open(tmp_path):
    before = len(os.listdir("/proc/self/fd"))
    daemon.make_data_dir(tmp_path, "p")
    (tmp_path / "q").mkdir()
    (tmp_path / "claude-sandbox/data/q").symlink_to(tmp_path / "q")
    with pytest.raises(Error):
        daemon.make_data_dir(tmp_path, "q")
    assert len(os.listdir("/proc/self/fd")) == before


def test_project_data_dir_names_one_that_is_there_and_makes_nothing(tmp_path):
    env = {"HOME": str(tmp_path), "PROJECT_CONFIG_FILE": "/p/proj.json"}
    data = tmp_path / ".local/share/claude-sandbox/data/proj"
    assert project_data_dir(env) is None and not (tmp_path / ".local").exists()
    data.mkdir(parents=True)
    assert project_data_dir(env) == str(data)
    assert project_data_dir({**env, "PROJECT_CONFIG_FILE": "/p/.json"}) is None  # DM-04
    data.rmdir()
    data.symlink_to(tmp_path)
    assert project_data_dir(env) is None


def test_the_data_directory_is_the_run_containers_as_asked_and_every_siblings_read_only(tmp_path):
    spec = Spec()
    with spec.own("data-mounts", "Plugin 'data-mounts'"):  # a sibling plugin that never called sibling_pass
        spec.add("env:A=1")
        spec.add_data_dir("/d/proj", "/data", False)
    with spec.own("other", "Plugin 'other'"):
        spec.add_data_dir("/d/proj", "/elsewhere", True)
    assert spec.entries == ["env:A=1", "mount:rw:/data:/d/proj", "mount:ro:/elsewhere:/d/proj"]
    assert spec.spec_of("data-mounts") == ["env:A=1", "mount:ro:/data:/d/proj", "mount:ro:/elsewhere:/d/proj"]
    assert spec.spec_of() == ["mount:ro:/data:/d/proj", "mount:ro:/elsewhere:/d/proj"]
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


def test_pass_data_dir_asks_the_sandbox_service_and_hands_no_host_path():
    from services.interface.client import Error as ClientError
    service = Service({"dir": "/d/proj"})
    spec = RemoteSpec(lambda identity: service)
    assert Hook(spec, "Plugin 'p'", {}).pass_data_dir("/data", True) == "/d/proj"
    assert service.calls == [("pass_data_dir", {"container_dir": "/data", "read_only": True})]
    assert spec.entries == ["mount:ro:/data:/d/proj"] and spec.data_siblings == ["mount:ro:/data:/d/proj"]
    refusing = RemoteSpec(lambda identity: Service(error=ClientError("refused", "Plugin 'p': cannot name")))
    with pytest.raises(Refused, match="cannot name") as e:
        Hook(refusing, "Plugin 'p'", {}).pass_data_dir("/data")
    assert e.value.kind == "refused" and refusing.entries == []


@pytest.mark.parametrize("target", ["data", "/a:b", ""])
def test_pass_data_dir_takes_an_absolute_path_without_a_colon(target):
    service = Service({"dir": "/d"})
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
    assert sandbox.pass_data_dir(call, "/data", False) == {"dir": str(data)}
    assert data.is_dir() and sandbox.specs["r"].entries == [f"mount:rw:/data:{data}"]
    assert run.state["spec"]["data_siblings"] == [f"mount:ro:/data:{data}"]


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
