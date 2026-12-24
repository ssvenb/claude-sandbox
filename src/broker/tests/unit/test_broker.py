"""src/broker/broker.py (#154, #156): what the broker holds beyond a request's own fields (its
schema is sandbox_api's, tests/unit/test_sandbox_api.py): the caller's own containers, the images
it runs, the mounts it stages. Docker is stood in for: each test sees the argv it would get."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "broker.py"
spec = importlib.util.spec_from_file_location("broker", SRC)
broker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(broker)
api = broker.api

ME = os.getuid()
CID = "c" * 64
MINE = {"Id": "a" * 64, "Name": "/sandbox-abc123", "Image": "sha256:" + "1" * 64,
        "Config": {"Tty": False, "Labels": {"claude-sandbox.owner": str(ME)}}}
THEIRS = {"Id": "b" * 64, "Name": "/sandbox-def456", "Image": "sha256:" + "2" * 64, "Config": {"Labels": {"claude-sandbox.owner": str(ME + 1)}}}


class Recorded(broker.Connection):
    """A connection whose docker calls are recorded, not run: `ps` lists MINE as the caller's,
    `image inspect` answers from `images`."""

    def __init__(self, roots, images=None, read_only=()):
        b = broker.Broker({ME}, broker.Sources(roots, read_only), docker="docker", stage_dir="/nonexistent",
                          binding=False)
        super().__init__(b, None, ME)
        self.calls, self.streams, self.images, self.bodies = [], [], images or {}, []

    def run(self, argv):
        self.calls.append(argv)
        if argv[0] == "ps":
            return MINE["Id"] + "\n" if f"label={api.OWNER}={ME}" in argv else ""
        if argv[:3] == api.INSPECT_CONTAINERS:
            found = [c for ref in argv[3:] for c in (MINE, THEIRS) if ref in (c["Id"], c["Name"][1:]) or c["Id"].startswith(ref)]
            if len(found) < len(argv[3:]):
                raise api.NoSuchContainer("No such container")
            return json.dumps(found)
        if argv[:2] == api.INSPECT_IMAGES:
            if argv[2] not in self.images:
                raise api.DockerFailed("No such image")
            return json.dumps([self.images[argv[2]]])
        return ""

    def engine_socket(self):
        return "/nonexistent/docker.sock"

    def engine_create(self, name, body):
        self.bodies.append((name, body))
        return CID

    def stream(self, argv, tty, interactive, started=None):
        self.streams.append((argv, tty, interactive))
        return 0

    def ran(self):
        return [c for c in self.calls if c[0] not in ("ps", "inspect", "image")]


def create(tmp_path, **args):
    r = Recorded([str(tmp_path)])
    r.execute("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:claude", **args})
    return r


# --- whose containers ----------------------------------------------------------------------------

def test_a_container_is_created_with_the_callers_uid_as_its_owner(tmp_path):
    (tmp_path / "w").mkdir()
    r = create(tmp_path, mounts=[{"source": f"{tmp_path}/w", "target": "/workspace"}], features=["tun"])
    assert r.ran() == []
    [(name, body)] = r.bodies
    assert name == "sandbox-abc123" and body["Labels"] == {"claude-sandbox.owner": str(ME)}
    assert body["HostConfig"]["Binds"] == [f"{tmp_path}/w:/workspace:rw"]


def test_a_creates_env_values_reach_dockers_api_never_a_command_line(tmp_path):
    """#84: a docker argv is in /proc/<pid>/cmdline, which every user on the host may read."""
    r = create(tmp_path, env={"NB_SETUP_KEY": "s3cret", "SSH_PRIVATE_KEY": "-----BEGIN\nkey\n-----END"})
    assert not any("s3cret" in a or "BEGIN" in a for argv in r.calls for a in argv)
    [(_, body)] = r.bodies
    assert body["Env"] == ["NB_SETUP_KEY=s3cret", "SSH_PRIVATE_KEY=-----BEGIN\nkey\n-----END"]


def test_ops_on_the_callers_own_containers_go_by_their_id(tmp_path):
    r = Recorded([str(tmp_path)])
    r.execute("sandbox.remove", {"id": "sandbox-abc123", "force": True})
    r.execute("sandbox.stop", {"id": "a" * 12})
    r.execute("sandbox.exec", {"id": "sandbox-abc123", "command": ["sh"], "user": "0"})
    r.execute("sandbox.start", {"id": "sandbox-abc123", "attach": True, "interactive": True})
    assert r.ran() == [["rm", "--force", "a" * 64], ["stop", "a" * 64]]
    assert [s[0] for s in r.streams] == [["exec", "--user", "0", "a" * 64, "sh"],
                                         ["start", "--attach", "--interactive", "a" * 64]]
    assert r.execute("sandbox.inspect", {"id": "sandbox-abc123"})["name"] == "sandbox-abc123"
    assert [c["name"] for c in r.execute("sandbox.list", {})] == ["sandbox-abc123"]


@pytest.mark.parametrize("op, args", [
    ("sandbox.remove", {"id": "sandbox-def456", "force": True}), ("sandbox.stop", {"id": "b" * 64}),
    ("sandbox.exec", {"id": "sandbox-def456", "command": ["sh"]}), ("sandbox.inspect", {"id": "sandbox-def456"}),
    ("sandbox.logs", {"id": "sandbox-def456"}), ("sandbox.start", {"id": "sandbox-def456"}),
    ("sandbox.inspect", {"id": "aaa"}),  # an id prefix too short to say whose
])
def test_another_users_container_is_no_such_container(tmp_path, op, args):
    r = Recorded([str(tmp_path)])
    with pytest.raises(broker.NoSuchContainer):
        r.execute(op, args)
    assert r.ran() == [] and r.streams == []


# --- which images ----------------------------------------------------------------------------------

def test_an_image_is_claude_sandboxs_by_its_tag_or_an_image_of_the_callers_containers(tmp_path):
    images = {"d" * 12: {"Id": "sha256:" + "d" * 64, "RepoTags": ["claude-agent:claude-x"]},
              MINE["Image"]: {"Id": MINE["Image"], "RepoTags": []},  # dangling, but the run's own
              THEIRS["Image"]: {"Id": THEIRS["Image"], "RepoTags": ["alpine:latest"]}}
    r = Recorded([str(tmp_path)], images)
    for image in ("claude-agent:claude-x", "claude-sandbox-vscode", "d" * 12, MINE["Image"]):
        r.allow_image(image)
    for image in (THEIRS["Image"], "e" * 12):
        with pytest.raises(broker.Refused):
            r.allow_image(image)


# --- mounts --------------------------------------------------------------------------------------

def test_a_read_only_source_is_mounted_read_only_whatever_was_asked(tmp_path):
    certs = tmp_path / "certs"
    certs.mkdir()
    r = Recorded([], read_only=[str(certs)])
    r.execute("sandbox.create", {"name": "x", "image": "claude-agent:c", "mounts": [{"source": str(certs), "target": "/c"}]})
    assert r.bodies[0][1]["HostConfig"]["Binds"] == [f"{certs}:/c:ro"]


def refused(argv, tmp_path, match=None):
    """A sandbox.create with these -v-like SOURCE:TARGET mounts, refused."""
    mounts = [{"source": v.split(":")[0], "target": v.split(":")[1]} for v in argv if ":" in v]
    r = Recorded([str(tmp_path)])
    with pytest.raises(broker.Refused, match=match):
        r.execute("sandbox.create", {"name": "x", "image": "claude-agent:c", "mounts": mounts})
    assert r.ran() == [] and r.bodies == []


def test_a_mount_from_outside_the_roots_is_refused(tmp_path):
    refused(["/etc:/etc"], tmp_path, "outside the directories")
    refused(["/:/host"], tmp_path, "outside the directories")


@pytest.mark.parametrize("source", ["w/../w", "w//x", "w/."])
def test_a_relative_or_unnormalized_source_is_refused(tmp_path, source):
    (tmp_path / "w/x").mkdir(parents=True)
    refused([f"{tmp_path}/{source}:/w"], tmp_path)


def test_a_symlinked_source_or_a_symlink_on_its_way_is_refused(tmp_path):
    (tmp_path / "real/sub").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "etc").symlink_to("/etc")
    refused([f"{tmp_path}/link:/w"], tmp_path, "symlink")
    refused([f"{tmp_path}/link/sub:/w"], tmp_path, "symlink")
    refused([f"{tmp_path}/etc:/w"], tmp_path, "symlink")


def test_a_source_not_the_callers_is_refused():
    # The roots themselves are root's: /tmp is, and so is what root owns under it.
    if os.stat("/tmp").st_uid == ME:
        pytest.skip("this user owns /tmp")
    r = Recorded(["/tmp"])
    with pytest.raises(broker.Refused, match="not yours"):
        r.execute("sandbox.create", {"name": "x", "image": "claude-agent:c", "mounts": [{"source": "/tmp", "target": "/w"}]})


def test_a_missing_source_is_refused(tmp_path):
    refused([f"{tmp_path}/nope:/w"], tmp_path, "No such file")


def test_the_source_checked_is_the_one_staged_whatever_is_swapped_in_after(tmp_path):
    """open_nofollow's descriptor is the directory that was checked: renamed away and replaced by
    a symlink to /etc, it is still that directory."""
    (tmp_path / "w").mkdir()
    (tmp_path / "w/mine").write_text("mine")
    fd, _ = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", ME)
    try:
        os.rename(tmp_path / "w", tmp_path / "away")
        (tmp_path / "w").symlink_to("/etc")
        assert os.listdir(f"/proc/self/fd/{fd}") == ["mine"]
    finally:
        os.close(fd)


# --- the stage directory ------------------------------------------------------------------------

def test_the_stage_directory_is_made_root_only_and_emptied(tmp_path):
    stage = tmp_path / "stage"
    (stage / "old").mkdir(parents=True)
    stage.chmod(0o755)
    broker.Broker({ME}, broker.Sources([]), stage_dir=str(stage)).prepare()
    assert os.listdir(stage) == [] and stage.stat().st_mode & 0o777 == 0o700


def test_a_mount_that_would_not_go_is_left_there_never_emptied(tmp_path, monkeypatch):
    """Should unmounting fail, the staged path is still the caller's directory: removing it as a
    tree would delete their files through it. Only empty directories and files are removed."""
    stage = tmp_path / "stage"
    (stage / "req/1").mkdir(parents=True)
    (stage / "req/1/the-users-file").write_text("keep me")  # as if 1 were still their directory, mounted
    (stage / "req/2").mkdir()
    monkeypatch.setattr(broker, "unbind", lambda target: None)  # the unmount failing
    broker.release(str(stage / "req"))
    assert (stage / "req/1/the-users-file").read_text() == "keep me"
    assert not (stage / "req/2").exists()


def test_releasing_twice_at_once_is_harmless(tmp_path):
    st = broker.Stage(str(tmp_path))
    st.dir = str(tmp_path / "req")
    os.mkdir(st.dir)
    st.release()
    st.release()
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(os.getuid() != 0, reason="bind mounts need root")
def test_a_staged_mount_is_the_checked_directory_and_goes_with_the_request(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w/mine").write_text("mine")
    stage = broker.Stage(str(tmp_path / "stage"))
    os.mkdir(tmp_path / "stage", 0o700)
    fd, _ = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", 0)
    target = stage.add(fd, f"{tmp_path}/w")
    os.close(fd)
    assert os.listdir(target) == ["mine"]
    stage.release()
    assert os.listdir(tmp_path / "stage") == []
