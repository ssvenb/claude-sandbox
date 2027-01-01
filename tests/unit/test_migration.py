"""migrate-to-0.1.py, with Docker and systemd stood in for: what it finds of a machine, and what stops it. It goes with the script (MIG-27). On a real machine: tests/real/acceptance/migration/."""
import importlib.util
import os
import types

import pytest
from support.harness import REPO

ME = types.SimpleNamespace(pw_name="nina", pw_uid=os.getuid() or 1000, pw_gid=os.getgid(), pw_dir="/nonexistent")


@pytest.fixture
def script(monkeypatch):
    """The script as a module; `.says[word]` what a command that has the word prints."""
    spec = importlib.util.spec_from_file_location("migration", REPO / "migrate-to-0.1.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr("sys.path", [*__import__("sys").path])
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    spec.loader.exec_module(module)
    module.says = {}
    monkeypatch.setattr(module, "said", lambda *argv, fails=None: next((text for word, text in module.says.items() if word in argv), ""))
    return module


@pytest.fixture
def state(script, tmp_path):
    """The volume's state/, with the home copies where the version before had them."""
    (tmp_path / "state/agent/homes/an-agent").mkdir(parents=True)
    script.says.update({"ls": "claude-sandbox-1\n", "inspect": f"{tmp_path}\n"})
    return tmp_path / "state"


def test_MIG_23_the_home_copies_are_moved_once_also_over_an_empty_directory_and_looking_moves_nothing(script, state):
    (state / "homes").mkdir()
    script.homes(ME)
    assert (state / "agent/homes/an-agent").is_dir()
    script.homes(ME, move=True)
    assert (state / "homes/an-agent").is_dir() and not (state / "agent/homes").exists()
    script.homes(ME, move=True)
    assert (state / "homes/an-agent").is_dir()


def test_MIG_23_without_a_volume_or_home_copies_there_is_nothing_to_move(script, state):
    (state / "agent/homes/an-agent").rmdir(), (state / "agent/homes").rmdir()
    script.homes(ME, move=True)
    script.says["ls"] = ""
    script.homes(ME, move=True)
    assert not (state / "homes").exists()


@pytest.mark.parametrize("link", ["agent/homes", "agent", "homes"])
def test_MIG_25_a_link_on_the_way_stops_it_naming_it(script, state, tmp_path, link):
    if (at := state / link).exists():
        at.rename(tmp_path / "aside")
    at.symlink_to(tmp_path)
    with pytest.raises(script.Stop, match=f"{link} is a link"):
        script.homes(ME, move=True)


def test_MIG_25_home_copies_at_both_places_stop_it_naming_both(script, state):
    (state / "homes/an-agent").mkdir(parents=True)
    with pytest.raises(script.Stop, match="state/agent/homes and state/homes"):
        script.homes(ME, move=True)
    assert (state / "agent/homes/an-agent").is_dir()


def test_MIG_25_whose_sandbox_it_is_not_is_refused(script, monkeypatch, tmp_path):
    file = tmp_path / "compose.yml"
    monkeypatch.setattr(script.stack, "FILE", str(file))
    monkeypatch.setattr(script.os, "getuid", lambda: 0)
    users = {"nina": ME, "root": types.SimpleNamespace(pw_uid=0)}
    monkeypatch.setattr(script.pwd, "getpwnam", users.__getitem__)
    for name, uid, says in (("nobody", 1, "no such user"), ("root", 1, "is root"), ("nina", None, "no sandbox to move over"), ("nina", ME.pw_uid + 1, f"uid {ME.pw_uid + 1}")):
        if uid:
            file.write_text(f'  user: "{uid}:7"\n')
        else:
            file.unlink()
        with pytest.raises(script.Stop, match=says):
            script.the_user(name)
    file.write_text(f'  user: "{ME.pw_uid}:7"\n')
    assert script.the_user("nina") is ME
    monkeypatch.setattr(script.os, "getuid", lambda: 1000)
    with pytest.raises(script.Stop, match="needs root"):
        script.the_user("nina")


def test_MIG_23_the_images_of_a_release_are_those_of_its_minor_and_a_clone_has_none(script, monkeypatch, tmp_path):
    for name in ("src", "drivers"):
        (tmp_path / name).symlink_to(REPO / name)
    monkeypatch.setattr(script, "HERE", tmp_path)
    monkeypatch.setattr(script.stack.Stack, "options", lambda self, user: None)
    assert script.new_images(ME) == []
    (tmp_path / "release").write_text("0.1.0\n")
    assert script.new_images(ME) == [f"ghcr.io/ssvenb/claude-sandbox-{name}:0.1" for name in ("drivers", "runs", "services", "web-server")]


def test_MIG_23_what_is_mounted_there_is_listed_the_last_first(script, monkeypatch):
    lines = "1 0 0:1 / / rw\n2 1 0:1 /a /run/claude-sandbox-stack/agent rw\n3 1 0:1 /b /run/claude-sandbox-stack/a\\040b rw\n4 1 0:1 /c /run/claude-sandbox-stacks rw\n"
    monkeypatch.setattr(script.Path, "read_text", lambda self: lines)
    assert script.mounts() == ["/run/claude-sandbox-stack/a b", "/run/claude-sandbox-stack/agent"]


def test_MIG_26_every_unit_timer_and_drop_in_that_is_left_is_named_but_the_brokers_two(script, tmp_path):
    user = types.SimpleNamespace(**{**vars(ME), "pw_dir": str(tmp_path), "pw_uid": 4_000_000})
    for file in ("user/claude-sandbox-x.service", "user/claude-sandbox-broker.service.d/x.conf", "user/sockets.target.wants/claude-sandbox-broker.socket", "user/other.service"):
        (tmp_path / ".config/systemd" / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ".config/systemd" / file).touch()
    stack, broker = (name.replace("-", r"\x2d") for name in ("claude-sandbox-stack", "claude-sandbox-broker"))  # as systemd writes a path's dash
    script.says["list-units"] = f"run-{stack}-agent.mount loaded\nrun-{broker}-0a-1.mount loaded\nclaude-sandbox-broker.socket loaded\nclaude-sandbox-old.timer loaded\nssh.service loaded\n"
    found = [name for name in script.units(user) if not name.startswith(("/etc", "/run/s", "/usr"))]
    assert [n.removeprefix(f"{tmp_path}/.config/systemd/user/") for n in found] == ["claude-sandbox-broker.service.d/x.conf", "claude-sandbox-x.service", "claude-sandbox-old.timer", "run-claude-sandbox-stack-agent.mount"]
