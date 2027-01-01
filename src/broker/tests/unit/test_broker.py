"""src/broker/broker.py (#154, #156): what the broker holds beyond a request's own fields (its
schema is sandbox_api's, tests/unit/test_sandbox_api.py): the caller's own containers, the images
it runs, the mounts it stages. Docker is stood in for: each test sees the argv it would get."""
import time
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
AGENTS = {"Id": "sha256:" + "9" * 64, "RepoTags": ["claude-agent:an-agent"], "Config": {"Labels": {"claude-sandbox.kind": "project"}}}  # an image as `docker image inspect` has it
THEIRS = {"Id": "b" * 64, "Name": "/sandbox-def456", "Image": "sha256:" + "2" * 64, "Config": {"Labels": {"claude-sandbox.owner": str(ME + 1)}}}


class Recorded(broker.Connection):
    """A connection whose docker calls are recorded, not run: `ps` lists MINE as the caller's,
    `image inspect` answers from `images`."""

    def __init__(self, roots, images=None):
        b = broker.Broker({ME}, broker.Sources(roots), docker="docker", stage_dir="/nonexistent",
                          binding=False)
        super().__init__(b, None, ME)
        self.calls, self.streams, self.images, self.bodies = [], [], {"claude-agent:an-agent": AGENTS, **(images or {})}, []
        self.jobs = None  # the image that the stack's executor runs, by its ID

    def run(self, argv):
        self.calls.append(argv)
        if argv[0] == "ps":
            return MINE["Id"] + "\n" if f"label={api.OWNER}={ME}" in argv else ""
        if argv == ["inspect", "--type", "container", "claude-sandbox-jobs-1"] and self.jobs:
            return json.dumps([{"Image": self.jobs}])
        if argv[:3] == api.INSPECT_CONTAINERS:
            found = [c for ref in argv[3:] for c in (MINE, THEIRS) if ref in (c["Id"], c["Name"][1:]) or c["Id"].startswith(ref)]
            if len(found) < len(argv[3:]):
                raise api.NoSuchContainer("No such container")
            return json.dumps(found)
        if argv[:2] == api.INSPECT_IMAGES:
            if argv[2].startswith("claude-agent:"):
                self.images.setdefault(argv[2], AGENTS)
            if argv[2] not in self.images:
                raise api.DockerFailed("No such image")
            return json.dumps([self.images[argv[2]]])
        return ""

    def engine_socket(self):
        return "/nonexistent/docker.sock"

    def engine_create(self, name, body):
        self.bodies.append((name, body))
        return CID

    def stream(self, argv, tty, interactive):
        self.streams.append((argv, tty, interactive))
        return 0

    def ran(self):
        return [c for c in self.calls if c[0] not in ("ps", "inspect", "image")]


def create(tmp_path, **args):
    r = Recorded([str(tmp_path)])
    r.execute("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:an-agent", **args})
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
    r.execute("sandbox.start", {"id": "sandbox-abc123"})
    assert r.ran() == [["rm", "--force", "a" * 64], ["stop", "a" * 64], ["start", "a" * 64]]
    assert [s[0] for s in r.streams] == [["exec", "--user", "0", "a" * 64, "sh"]]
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
    images = {"d" * 12: {"Id": "sha256:" + "d" * 64, "RepoTags": ["claude-agent:an-agent-x"]}, "claude-agent:an-agent-x": {"Id": "sha256:" + "d" * 64}, "claude-sandbox-vscode": {"Id": "sha256:" + "e" * 64},
              MINE["Image"]: {"Id": MINE["Image"], "RepoTags": []},  # dangling, but the run's own
              THEIRS["Image"]: {"Id": THEIRS["Image"], "RepoTags": ["alpine:latest"]}}
    r = Recorded([str(tmp_path)], images)
    for image in ("claude-agent:an-agent-x", "claude-sandbox-vscode", "d" * 12, MINE["Image"]):
        assert r.allow_image(image) == r.images[image]
    for image in (THEIRS["Image"], "e" * 12):
        with pytest.raises(broker.Refused):
            r.allow_image(image)
    with pytest.raises(broker.DockerFailed):  # Docker's own word, as ever: there is none of that name
        r.allow_image("claude-sandbox-none")


# --- the services' containers (SEC-119) --------------------------------------------------------------

def test_SEC_119_a_container_is_made_of_the_image_that_was_looked_at_by_its_id(tmp_path):
    [(_, body)] = create(tmp_path).bodies
    assert body["Image"] == AGENTS["Id"]


@pytest.mark.parametrize("labels, more, taken", [
    ({"claude-sandbox.service": "agent"}, {}, True), ({"claude-sandbox.service": ""}, {}, True), ({}, {"claude-sandbox.service": "x"}, True), ({"claude-sandbox.kind": "service"}, {}, True), ({}, {"claude-sandbox.kind": "service"}, True),
    ({"claude-sandbox.kind": "service"}, {"claude-sandbox.kind": "x"}, False),  # over the image's the request's: what the container would have counts
    ({"com.docker.compose.project": "claude-sandbox"}, {}, True), ({"com.docker.compose.project": "claude-sandbox-x", "com.docker.compose.service": "agent"}, {}, False), ({"claude-sandbox.kind": "group"}, {"claude-sandbox.services": "x"}, False),
    (None, {}, False)])
def test_SEC_119_no_container_has_a_label_by_which_the_services_are_known_whoever_brings_it(tmp_path, labels, more, taken):
    r = Recorded([str(tmp_path)], {"claude-sandbox-x": {"Id": "sha256:" + "7" * 64, "Config": {"Labels": labels}}})
    asked = {"name": "claude-sandbox-mine", "image": "claude-sandbox-x", "labels": more, "mounts": [{"source": "/nowhere", "target": "/x"}] if taken else []}
    if not taken:
        assert r.execute("sandbox.create", asked) == {"id": CID}
        return
    with pytest.raises(broker.Refused, match="^label "):  # before a mount is looked at, or staged
        r.execute("sandbox.create", asked)
    assert r.bodies == [] and r.stage_ is None


@pytest.mark.parametrize("name, taken", [
    *((f"claude-sandbox-{service}-1", True) for service in api.SERVICES), ("claude-sandbox-agent-4711", True), ("claude-sandbox-agent-01", True),
    ("0123456789ab_claude-sandbox-agent-1", True),  # as Compose calls the new one while it makes a service's anew, which fails where another has the name
    ("claude-sandbox-agent-1x", False), ("claude-sandbox-agents-1", False), ("claude-sandbox-agent", False), ("x-claude-sandbox-agent-1", False), ("claude-sandbox-agent-1-2", False)])
def test_SEC_119_no_container_has_a_name_of_a_services_and_no_image_is_looked_at_for_it(tmp_path, name, taken):
    r = Recorded([str(tmp_path)])
    asked = {"name": name, "image": "claude-agent:an-agent"}
    if not taken:
        assert r.execute("sandbox.create", asked) == {"id": CID}
        return
    with pytest.raises(broker.Refused, match="^name "):
        r.execute("sandbox.create", asked)
    assert r.calls == [] and r.bodies == []


def test_SEC_119_a_name_of_another_form_is_none_to_docker_either():
    """What Docker would take for a service's name though the rule does not see it: with a slash in front, say."""
    for name in ("/claude-sandbox-agent-1", "claude-sandbox-agent-1\n", " claude-sandbox-agent-1", "claude-sandbox-agent-\u0661"):
        with pytest.raises(broker.Refused):
            api.check("sandbox.create", {"name": name, "image": "claude-agent:an-agent"})


@pytest.mark.parametrize("labels", [{"com.docker.compose.service": "agent"}, {}], ids=["a service's", "one with the project's label alone"])
def test_SEC_119_a_container_of_the_stack_is_as_none_but_to_be_looked_at_and_put_on_a_network(tmp_path, monkeypatch, labels):
    """Though it has the caller's label, as the services' have, and whichever way it is named."""
    its = {"Id": "e" * 64, "Name": "/claude-sandbox-agent-1", "Config": {"Labels": {"claude-sandbox.owner": str(ME), "com.docker.compose.project": "claude-sandbox", **labels}}}
    monkeypatch.setitem(globals(), "THEIRS", its)
    for name in ("claude-sandbox-agent-1", "e" * 64, "e" * 12):
        for op, more in (("sandbox.start", {}), ("sandbox.stop", {}), ("sandbox.remove", {"force": True}), ("sandbox.exec", {"command": ["sh"]}), ("sandbox.logs", {}), ("sandbox.attach", {})):
            r = Recorded([str(tmp_path)])
            with pytest.raises(broker.NoSuchContainer) as e:
                r.execute(op, {"id": name, **more})
            assert str(e.value) == f"no such container: {name}" and r.ran() == [] and r.streams == []
        r = Recorded([str(tmp_path)])
        assert r.execute("sandbox.inspect", {"id": name})["id"] == its["Id"]
        monkeypatch.setattr(r, "network", lambda name: {"Id": "n1"})
        monkeypatch.setattr(r, "engine", lambda *a, **k: (200, None))
        r.execute("network.connect", {"network": "n", "id": name})
        r.execute("network.disconnect", {"network": "n", "id": name})
        assert r.ran() == [["network", "disconnect", "--force", "n1", its["Id"]]]


def test_the_services_are_those_the_wire_and_the_storage_port_name():
    from orchestration.host import storage
    from services.interface import wire
    assert set(api.SERVICES) == set(wire.SERVICES) == set(storage.SERVICES)


# --- the containers of a run's own processes (SEC-110) ------------------------------------------------

RUNS = {"Id": "sha256:" + "5" * 64, "RepoTags": [f"{api.RUNS_IMAGE}:latest"], "Config": {"Labels": {"claude-sandbox.host-image": api.RUNS_IMAGE}}}


def runs_own(tmp_path, images, image, kind="run", kept=None, **more):
    r = Recorded([str(tmp_path)], {RUNS["Id"]: RUNS, **images})
    r.broker.kept, r.jobs = str(kept or tmp_path / "nothing"), RUNS["Id"]
    r.inspected = lambda ids: [{"Image": image} for image in r.images if image.startswith("sha256:")]  # the caller has containers of each
    r.execute("sandbox.create", {"name": "claude-sandbox-run-x", "image": image, "user": f"{ME}:7", "drop_capabilities": True, "labels": {api.KIND: kind}, **more})
    return r.bodies


@pytest.mark.parametrize("kind", api.OWN_KINDS)
@pytest.mark.parametrize("image", [api.RUNS_IMAGE, RUNS["Id"]], ids=["its name", "its ID"])
def test_SEC_110_a_runs_own_container_is_of_the_runs_image(tmp_path, kind, image):
    [(_, body)] = runs_own(tmp_path, {}, image, kind)
    assert body["Image"] == RUNS["Id"] and body["HostConfig"]["ReadonlyRootfs"] is True


@pytest.mark.parametrize("its", [{"RepoTags": ["claude-sandbox-services:latest"], "Config": {"Labels": {"claude-sandbox.host-image": "claude-sandbox-services"}}}, {"RepoTags": ["claude-sandbox-x:latest"], "Config": RUNS["Config"]},
                                 {"RepoTags": [], "Config": RUNS["Config"]}, {"RepoTags": None, "Config": None}], ids=["the services'", "built on the runs'", "the runs' of before", "one without a word"])
def test_SEC_110_a_runs_own_container_of_another_image_is_refused(tmp_path, its):
    image = "sha256:" + "6" * 64
    with pytest.raises(broker.Refused, match="of the runs' image, claude-sandbox-runs, alone"):
        runs_own(tmp_path, {image: {"Id": image, **its}}, image)


def test_SEC_110_without_an_image_of_the_runs_no_other_passes_for_it(tmp_path):
    assert Recorded([str(tmp_path)]).runs_image() is None


def test_STK_07_a_runs_own_container_is_of_the_image_that_the_stacks_executor_runs_whatever_the_name_leads_to(tmp_path):
    """Regression: an older image of that name, which a clone had built, or a newer one not yet in use."""
    other = {**RUNS, "Id": "sha256:" + "7" * 64}
    [(_, body)] = runs_own(tmp_path, {api.RUNS_IMAGE: other}, api.RUNS_IMAGE)
    assert body["Image"] == RUNS["Id"]
    with pytest.raises(broker.Refused, match="of the runs' image"):
        runs_own(tmp_path, {api.RUNS_IMAGE: other, other["Id"]: other}, other["Id"])


@pytest.mark.parametrize("kind", [*api.OWN_KINDS, "project"])
@pytest.mark.parametrize("store", ["the authorities\n", ""], ids=["a store", "none"])
def test_STK_40_STK_16_a_runs_own_container_is_handed_its_account_and_the_hosts_authorities_and_no_other_is(tmp_path, kind, store):
    """Where the host has no store, Debian's of the image hold."""
    folder = tmp_path / "kept" / str(ME)
    folder.mkdir(parents=True)
    (folder / "passwd").write_text("sandbox:x:7:7::/home/sandbox:/bin/sh\n")
    (folder / "authorities.crt").write_text(store)
    [(_, body)] = runs_own(tmp_path, {}, api.RUNS_IMAGE, kind, kept=tmp_path / "kept")
    wanted = [f"{folder}/passwd:/etc/passwd:ro", *([f"{folder}/authorities.crt:/etc/ssl/certs/ca-certificates.crt:ro"] if store else [])]
    assert body["HostConfig"]["Binds"] == (wanted if kind in api.OWN_KINDS else [])


def test_SEC_110_no_image_makes_its_containers_a_runs_own(tmp_path):
    """The kind would be the container's, and nothing of what one of it has to be was looked at."""
    image = {**RUNS, "Config": {"Labels": {**RUNS["Config"]["Labels"], api.KIND: "executor"}}}
    with pytest.raises(broker.Refused, match="by its request alone"):
        runs_own(tmp_path, {RUNS["Id"]: image}, api.RUNS_IMAGE, labels={})


# --- mounts --------------------------------------------------------------------------------------

STATE = ".local/state/claude-sandbox"


@pytest.fixture
def kept(tmp_path):
    """The stack's volume, in which the user has `state`, `workspaces` and `data`; `kept.open(path)` what the broker does of a mount's source of that path, below the user's home;
    `kept.asked` how often it looked where the volume lies."""
    class Kept:
        top, home, asked = tmp_path / "volume", tmp_path / "home", 0

        def lies(self):
            self.asked += 1
            return str(self.top)

        def open(self, path):
            fd = broker.Sources([], home=f"{self.home}/", inside=broker.MOUNTED).open(f"{self.home}/{path}".rstrip("/"), ME, self.lies)
            try:
                return os.readlink(f"/proc/self/fd/{fd}")
            finally:
                os.close(fd)
    for part in ("home", "volume/state", "volume/workspaces", "volume/data"):
        (tmp_path / part).mkdir(parents=True)
    return Kept()


@pytest.mark.parametrize("place, part", zip(broker.MOUNTED, ("workspaces", "data", "state/sessions", "state/homes", "state/credentials/runs"), strict=True))
def test_SEC_118_a_mount_comes_from_below_the_sandboxs_own_directories_in_the_stacks_volume(kept, place, part):
    (kept.home / place / "x").mkdir(parents=True)  # what lies in the home is nothing to it
    with pytest.raises(broker.Refused, match="No such file") as e:
        kept.open(f"{place}/x")
    assert repr(f"{kept.home}/{place}/x") in str(e.value) and str(kept.top) not in str(e.value)
    (kept.top / part / "x/y").mkdir(parents=True)
    assert kept.open(f"{place}/x") == f"{kept.top}/{part}/x" and kept.open(f"{place}/x/y") == f"{kept.top}/{part}/x/y"
    asked = kept.asked
    for path in (place, f"{place}-too/x", os.path.dirname(place)):
        (kept.top / os.path.dirname(part) / f"{os.path.basename(part)}-too/x").mkdir(parents=True, exist_ok=True)
        with pytest.raises(broker.Refused, match="outside the directories") as e:
            kept.open(path)
        assert repr(f"{kept.home}/{path}".rstrip("/")) in str(e.value)
    assert kept.asked == asked, "Docker is asked where the volume lies for a path in it alone"


@pytest.mark.parametrize("path", ["", ".ssh", ".config/claude-sandbox", STATE, f"{STATE}/service.key", f"{STATE}/agent", f"{STATE}/credentials", f"{STATE}/credproxy", f"{STATE}/credproxy/runs/r/s/sandbox", f"{STATE}/delegation/run-r", f"{STATE}/plugin-data"])
def test_SEC_118_nothing_else_of_the_home_directory_or_of_the_volume_is_mounted(kept, path):
    (kept.home / path).mkdir(parents=True, exist_ok=True)
    if path.startswith(STATE):
        (kept.top / f"state{path[len(STATE):]}").mkdir(parents=True, exist_ok=True)
    with pytest.raises(broker.Refused, match="outside the directories"):
        kept.open(path)


def test_SEC_118_a_place_of_the_volume_on_the_host_is_no_source(kept):
    (kept.top / "workspaces/x").mkdir()
    for path in (kept.top, kept.top / "workspaces/x"):
        with pytest.raises(broker.Refused, match="outside the directories"):
            broker.Sources([], home=str(kept.home), inside=broker.MOUNTED).open(str(path), ME, kept.lies)


def test_SEC_118_a_link_in_the_volume_leads_nowhere(kept):
    """Whoever has the sandbox service may make one."""
    (kept.top / "state/plugin-data").mkdir()
    (kept.top / "workspaces/x").symlink_to("../state/plugin-data")
    (kept.top / "workspaces/up").symlink_to("../state")
    for path in ("x", "up/plugin-data"):
        with pytest.raises(broker.Refused, match="symlink"):
            kept.open(f".agent-workspaces/{path}")


def test_SEC_118_the_broker_asks_docker_once_for_each_container_where_the_volume_lies(kept, monkeypatch):
    for one in ("workspaces/a", "data/b"):
        (kept.top / one).mkdir()
    asked = []

    class Asking(broker.Connection):
        def run(self, argv):
            asked.append(argv)
            return f"{kept.top}\n"
    b = broker.Broker({ME}, broker.Sources([], home=str(kept.home), inside=broker.MOUNTED), stage_dir="/nonexistent", binding=False)
    mounts = [{"source": f"{kept.home}/{path}"} for path in (".agent-workspaces/a", ".local/share/claude-sandbox/b")]
    assert Asking(b, None, ME).stage(mounts) == [m["source"] for m in mounts]
    assert asked == [["volume", "inspect", "--format", "{{.Mountpoint}}", f"claude-sandbox-{ME}"]]


@pytest.mark.parametrize("more, allowed", [([], False), (["--allow-root", "{tmp}"], True)])
def test_SEC_118_the_brokers_own_words_say_where_from(tmp_path, monkeypatch, more, allowed):
    """main(): the home directory that the containers have, whoever --user is and whatever HOME says, and --allow-root; no other place, --user's own home among them."""
    made = []
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(broker.pwd, "getpwnam", lambda name: broker.pwd.struct_passwd((name, "x", ME, ME, "", "/home/of-the-unit", "")))
    monkeypatch.setattr(broker.Broker, "prepare", lambda self: made.append(self.sources))
    monkeypatch.setattr(broker, "listener", lambda path, uid: None)
    monkeypatch.setattr(broker.Broker, "serve", lambda self, listener, of_the_stack=False: None)
    monkeypatch.setattr(broker.signal, "signal", lambda *a: None)
    broker.main(["--user", "u", *(m.format(tmp=tmp_path) for m in more)])
    [sources] = made
    assert set(sources.inside) == {f"/home/sandbox/{d}" for d in broker.MOUNTED} and set(sources.roots) == ({str(tmp_path)} if allowed else set())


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
    fd = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", ME)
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
    fd = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", 0)
    target = stage.add(fd, f"{tmp_path}/w")
    os.close(fd)
    assert os.listdir(target) == ["mine"]
    stage.release()
    assert os.listdir(tmp_path / "stage") == []


@pytest.mark.parametrize("more, sockets", [([], ["/run/claude-sandbox/broker.sock", "/run/claude-sandbox-host/stack.sock"]), (["--socket", "/x/b"], ["/x/b"]), (["--socket", "/x/b", "--stack-socket", "/x/s"], ["/x/b", "/x/s"])])
def test_SEC_123_the_stacks_socket_is_the_machines_brokers_and_a_tests_where_it_is_named(tmp_path, monkeypatch, more, sockets):
    """Regression: a broker with a socket of its own took the machine's for the stack's operations, or did not start."""
    import pwd
    served = []
    monkeypatch.setattr(broker, "handed", dict)
    monkeypatch.setattr(broker, "listener", lambda path, uid: path)
    monkeypatch.setattr(broker.Broker, "serve", lambda self, listener, of_the_stack=False: served.append((listener, of_the_stack)))
    monkeypatch.setattr(broker.signal, "signal", lambda *a: None)
    broker.main(["--user", pwd.getpwuid(os.getuid()).pw_name, "--stage-dir", str(tmp_path / "stage"), "--no-bind", *more])
    for _ in range(200):
        if len(served) == len(sockets):
            break
        time.sleep(0.01)
    assert sorted(served) == sorted((path, n == 1) for n, path in enumerate(sockets))


def test_the_sockets_of_systemd_are_known_by_their_files(tmp_path, monkeypatch):
    import socket
    made = []
    for name in ("stack.sock", "broker.sock"):
        made.append(socket.socket(socket.AF_UNIX))
        made[-1].bind(str(tmp_path / name))
    real = socket.socket
    monkeypatch.setenv("LISTEN_PID", str(os.getpid()))
    monkeypatch.setenv("LISTEN_FDS", "2")
    monkeypatch.setattr(broker.socket, "socket", lambda fileno: real(fileno=os.dup(made[fileno - 3].fileno())))
    assert {name: s.getsockname() for name, s in broker.handed().items()} == {n: str(tmp_path / n) for n in ("stack.sock", "broker.sock")}
    monkeypatch.setenv("LISTEN_PID", "1")
    assert broker.handed() == {}
