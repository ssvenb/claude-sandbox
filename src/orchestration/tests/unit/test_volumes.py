"""src/orchestration/host/volumes.py: where the Docker adapter keeps volumes and secrets (RTM-13), and what a name, a path in a
volume, a link on the way and another user's files make of them. What containers see of them is the port's contract
(test_runtime_contract.py); here no Docker is asked, `cleared` stands in for the throwaway container."""
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from orchestration.host import Failed, NotFound, Refused, docker
from orchestration.host.volumes import DATE, REPO, Secrets, Volumes

SHARE, STATE = ".local/share/claude-sandbox", ".local/state/claude-sandbox"


def mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.fixture
def volumes(tmp_path):
    made = Volumes({"HOME": str(tmp_path)}, lambda folder: made.asked.append(folder), lambda folder: f"rm it-{folder}")
    made.asked = []
    return made


@pytest.fixture
def secrets(tmp_path):
    return Secrets({"HOME": str(tmp_path)})


# --- volumes ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, place", [
    ("home/an-agent/0a1b2c", f"{STATE}/agent/homes/an-agent/0a1b2c"), ("data/My project", f"{SHARE}/data/My project"),
    ("plugin/a-plugin/0a1b2c/data", f"{SHARE}/plugins/a-plugin/0a1b2c/data")])
def test_a_volume_is_made_at_its_place_closed_to_others_and_one_there_is_left_as_it_is(volumes, tmp_path, name, place):
    volumes.create(name, {})
    assert volumes.within(name) == str(tmp_path / place) and mode(tmp_path / place) == mode((tmp_path / place).parent) == 0o700
    (tmp_path / place / "kept").write_text("x")
    os.chmod(tmp_path / place, 0o750)
    volumes.create(name, {"claude-sandbox.x": "1"})
    assert os.listdir(tmp_path / place) == ["kept"] and mode(tmp_path / place) == 0o750
    assert volumes.list({}) == [{"name": name, "labels": {}}]  # as one from before there were volumes
    assert volumes.remove(name) is True and volumes.remove(name) is False and volumes.list({}) == []


@pytest.mark.parametrize("name", ["home/an-agent/../x", "home/an-agent/0a1b2", "home/An-agent/0a1b2c", "data/..", "data/a/b", "data/a\0b", "plugin/p/0a1b2c",
                                  "plugin/p/0a1b2c/.x", "plugin/p/0a1b2c/" + "x" * 65, "workspace/x", "etc/passwd", "sandbox/x"])
def test_a_name_of_no_kind_is_refused_and_makes_nothing(volumes, tmp_path, name):
    for ask in (lambda: volumes.create(name, {}), lambda: volumes.within(name), lambda: volumes.remove(name)):
        with pytest.raises(Refused, match="no volume's name"):
            ask()
    assert list(tmp_path.iterdir()) == []


def test_labels_are_found_again_and_go_with_the_volume(volumes, tmp_path):
    for n in ("a", "b"):
        volumes.create(f"plugin/p/0a1b2c/{n}", {"claude-sandbox.x": n})
    file = tmp_path / STATE / "volumes/plugin+p+0a1b2c+a.json"
    assert json.loads(file.read_text()) == {"claude-sandbox.x": "a"} and mode(file) == 0o600
    assert [v["name"] for v in volumes.list({"claude-sandbox.x": "b"})] == ["plugin/p/0a1b2c/b"] and volumes.list({"claude-sandbox.y": "b"}) == []
    volumes.remove("plugin/p/0a1b2c/a")
    volumes.create("plugin/p/0a1b2c/a", {})
    assert not file.exists() and volumes.list({})[0] == {"name": "plugin/p/0a1b2c/a", "labels": {}}


def test_MIR_01_MIR_03_a_mirror_is_named_after_its_labels_and_found_by_its_run(volumes, tmp_path):
    volumes.create("workspace/0a1b2c", {REPO: "widget", DATE: "20260102", "claude-sandbox.x": "1"})
    assert os.listdir(tmp_path / ".agent-workspaces") == ["widget-20260102-0a1b2c"]
    volumes.create("workspace/0a1b2c", {REPO: "other", DATE: "20270101"})  # one there wins
    [found] = volumes.list({})
    assert found == {"name": "workspace/0a1b2c", "labels": {REPO: "widget", DATE: "20260102", "claude-sandbox.x": "1"}}
    volumes.remove("workspace/0a1b2c")
    assert os.listdir(tmp_path / ".agent-workspaces") == []
    volumes.create("workspace/0a1b2c", found["labels"])
    assert volumes.within("workspace/0a1b2c").endswith("/widget-20260102-0a1b2c")


def test_a_mirror_of_an_earlier_day_and_a_second_one_of_the_run_go_and_what_is_no_mirror_stays(volumes, tmp_path):
    for n in ("a-20200101-0a1b2c", "my-repo-20200102-0a1b2c", "b-20200101-ffffff", "the-users-own"):
        (tmp_path / ".agent-workspaces" / n).mkdir(parents=True)
    assert [(v["name"], v["labels"][REPO]) for v in volumes.list({})] == [("workspace/0a1b2c", "a"), ("workspace/ffffff", "b")]
    volumes.remove("workspace/0a1b2c")
    assert sorted(os.listdir(tmp_path / ".agent-workspaces")) == ["b-20200101-ffffff", "the-users-own"]


def test_a_mirrors_labels_that_are_no_part_of_a_folders_name_are_refused(volumes, tmp_path):
    for labels in ({REPO: "../x"}, {REPO: "a:b"}, {DATE: "1/2"}):
        with pytest.raises(Refused, match="part of a folder's name"):
            volumes.create("workspace/0a1b2c", labels)
    assert not (tmp_path / ".agent-workspaces").exists()


@pytest.mark.parametrize("link", ["claude-sandbox", "claude-sandbox/data", "claude-sandbox/data/proj"])
def test_a_link_on_the_way_is_refused_and_nothing_made_through_it(volumes, tmp_path, link):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    at = tmp_path / ".local/share" / link
    at.parent.mkdir(parents=True)
    at.symlink_to(elsewhere)
    with pytest.raises(Refused, match="symbolic link"):
        volumes.create("data/proj", {})
    assert os.listdir(elsewhere) == []
    if link != "claude-sandbox/data/proj":
        (elsewhere / "data/proj").mkdir(parents=True) if link == "claude-sandbox" else (elsewhere / "proj").mkdir()
    for ask in (volumes.within, volumes.remove):
        with pytest.raises(Refused):
            ask("data/proj")
    assert elsewhere.exists()


def test_the_users_own_link_above_the_sandboxs_folders_is_followed(volumes, tmp_path):
    (tmp_path / "disk").mkdir()
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/share").symlink_to(tmp_path / "disk")
    volumes.create("data/proj", {})
    assert (tmp_path / "disk/claude-sandbox/data/proj").is_dir()


@pytest.mark.parametrize("path, ok", [("sub", True), ("sub/deep", True), ("file", True), ("/sub", False), ("..", False), ("sub/../sub", False), ("", False),
                                      ("sub/", False), ("none", False), ("sub/none", False), ("link", False), ("link/x", False), ("sub/link", False),
                                      ("file/x", False), (".", False)])
def test_RTM_12_a_path_in_a_volume_is_plainly_there_or_refused(volumes, tmp_path, path, ok):
    volumes.create("data/p", {})
    root = tmp_path / SHARE / "data/p"
    (root / "sub/deep").mkdir(parents=True)
    (root / "file").write_text("x")
    (root / "link").symlink_to("/etc")
    (root / "sub/link").symlink_to("deep")
    before = len(os.listdir("/proc/self/fd"))
    if ok:
        assert volumes.within("data/p", path) == str(root / path)
    else:
        with pytest.raises(Refused) as e:
            volumes.within("data/p", path)
        assert "data/p" in str(e.value) and f"'{path}'" in str(e.value)
    assert len(os.listdir("/proc/self/fd")) == before


def test_a_volume_that_is_not_there_is_not_found(volumes):
    for name in ("data/p", "workspace/0a1b2c"):
        with pytest.raises(NotFound, match=f"no volume {name}"):
            volumes.within(name)


def locked(tmp_path, name="d"):
    """A volume that holds what its user cannot remove, as what a container's root wrote."""
    folder = tmp_path / SHARE / "data/p" / name
    folder.mkdir(parents=True)
    (folder / "f").write_text("x")
    folder.chmod(0o500)
    return folder


def test_RTM_11_what_the_user_cannot_remove_is_cleared_and_the_folder_goes(volumes, tmp_path):
    folder = locked(tmp_path)

    def cleared(at):
        folder.chmod(0o700)
        shutil.rmtree(folder)
        volumes.asked.append(at)
    volumes.cleared = cleared
    assert volumes.remove("data/p") is True and volumes.asked == [str(folder.parent)] and not folder.parent.exists()


def test_MIR_05_what_nobody_could_remove_is_named_with_how_to_and_is_still_a_volume(volumes, tmp_path):
    folder = locked(tmp_path)

    def cleared(at):
        raise Failed("there is no image")
    volumes.cleared = cleared
    try:
        with pytest.raises(Failed) as e:
            volumes.remove("data/p")
        assert "there is no image" in str(e.value) and str(e.value).endswith(f"remove it with: rm it-{folder.parent}")
        assert volumes.list({}) == [{"name": "data/p", "labels": {}}]
    finally:
        folder.chmod(0o700)


# --- secrets ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, place", [("credentials/0a1b2c-1", f"{STATE}/credentials/runs/0a1b2c-1/credentials"),
                                         ("sandbox/x", f"{STATE}/sessions/secrets/x"), ("credproxy/x", f"{STATE}/credproxy/secrets/x")])
def test_a_secrets_values_are_files_of_the_users_alone_replaced_in_one_step(secrets, tmp_path, name, place):
    folder = tmp_path / place
    secrets.put(name, "k", b"one")
    inode = (folder / "k").stat().st_ino
    with open(folder / "k", "rb") as f:
        secrets.put(name, "k", b"\xff\0")
        assert f.read() == b"one"  # who had it open has the whole of the one before
    assert (folder / "k").read_bytes() == b"\xff\0" and (folder / "k").stat().st_ino != inode
    assert mode(folder / "k") == 0o600 and mode(folder) == 0o700 and secrets.mounted(name) == str(folder)
    assert [p.name for p in folder.parent.iterdir()] == [folder.name]  # nothing half-written, there or beside
    assert (secrets.remove(name, "k"), secrets.remove(name, "k"), secrets.remove(name), secrets.remove(name)) == (True, False, True, False)
    assert not folder.exists()


def test_a_secret_no_value_was_put_in_is_an_empty_one_and_a_name_that_is_none_refused(secrets, tmp_path):
    assert os.listdir(secrets.mounted("sandbox/x")) == []
    for name in ("nobody/x", "sandbox/../x", "sandbox", "poll/x"):
        with pytest.raises(Refused, match="no secret's name"):
            secrets.put(name, "k", b"v")


def test_a_mount_of_some_keys_is_none_of_a_secret_whose_name_begins_the_same(secrets):
    """Regression: `run1`'s value was put into the mount of `run1-token`'s, in place of its own, and removing `run1` emptied it."""
    secrets.put("sandbox/run1-token", "k", b"its own")
    view = Path(secrets.mounted("sandbox/run1-token", ["k"]))
    secrets.put("sandbox/run1", "k", b"run1's")
    assert (view / "k").read_bytes() == b"its own"
    secrets.remove("sandbox/run1", "k")
    secrets.put("sandbox/run1", "k", b"again")
    secrets.remove("sandbox/run1")
    assert (view / "k").read_bytes() == b"its own"
    secrets.put("sandbox/run1-token", "k", b"a later one")
    assert (view / "k").read_bytes() == b"a later one"


def test_a_mount_of_some_of_its_keys_has_those_alone_and_what_is_put_and_removed_later(secrets, tmp_path):
    for key in ("a", "b"):
        secrets.put("sandbox/x", key, key.encode())
    some = secrets.mounted("sandbox/x", ["a", "later"])
    assert os.listdir(some) == ["a"] and secrets.mounted("sandbox/x", ["later", "a"]) == some != secrets.mounted("sandbox/x")
    for key, value in (("later", b"1"), ("a", b"new"), ("b", b"not for it")):
        secrets.put("sandbox/x", key, value)
    assert {k: open(f"{some}/{k}", "rb").read() for k in os.listdir(some)} == {"a": b"new", "later": b"1"}
    secrets.remove("sandbox/x", "a")
    assert os.listdir(some) == ["later"]
    secrets.remove("sandbox/x")
    assert os.listdir(tmp_path / STATE / "sessions/secrets") == []


def test_a_secrets_folder_that_is_a_link_is_not_written_through(secrets, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / STATE / "sessions/secrets").mkdir(parents=True)
    (tmp_path / STATE / "sessions/secrets/x").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(Refused, match="symbolic link"):
        secrets.put("sandbox/x", "k", b"v")
    assert os.listdir(tmp_path / "elsewhere") == []


# --- a mount inside another ------------------------------------------------------------------------------------------

def test_the_place_of_a_mount_inside_another_is_made_as_the_user_and_goes_with_the_secret(tmp_path):
    """Docker would make it as root, and cannot where the outer one is read-only."""
    adapter = docker.Adapter({"HOME": str(tmp_path)})
    adapter.secrets.put("sandbox/x", "settings.json", b"{}")
    for name in ("a", "b"):
        adapter.volume_create({"name": f"plugin/p/0a1b2c/{name}"})
    found = adapter._mounts({"mounts": [
        {"source": {"volume": "plugin/p/0a1b2c/b"}, "target": "/data/User/deep/er"}, {"source": {"secret": "sandbox/x"}, "target": "/data/User"},
        {"source": {"volume": "plugin/p/0a1b2c/a"}, "target": "/data/"},
        {"source": {"volume": "plugin/p/0a1b2c/b"}, "target": "/etc/x"}]})
    assert [m["readonly"] for m in found] == [False, True, False, False]
    assert os.path.isdir(f"{found[1]['source']}/deep/er") and os.path.isdir(f"{found[2]['source']}/User") and not os.path.exists("/etc/x")
    os.symlink("/etc", f"{found[2]['source']}/planted")
    with pytest.raises(Refused, match="symbolic link"):
        adapter._mounts({"mounts": [{"source": {"volume": "plugin/p/0a1b2c/a"}, "target": "/data"},
                                    {"source": {"volume": "plugin/p/0a1b2c/b"}, "target": "/data/planted/x"}]})
    assert adapter.secrets.remove("sandbox/x") is True


def test_a_mount_of_a_secret_of_a_service_whose_directory_is_not_there_is_of_its_place_and_makes_nothing(secrets, tmp_path):
    """In a service's container the other services' directories are not there: whoever mounts it finds it on the host. Of some of its keys there has to be a folder of their own."""
    (tmp_path / STATE).mkdir(parents=True)
    secrets.put("sandbox/0a1b2c3d-run", "token", b"x")
    assert secrets.mounted("credproxy/x") == str(tmp_path / STATE / "credproxy/secrets/x")
    assert [p.name for p in (tmp_path / STATE).iterdir()] == ["sessions"]
