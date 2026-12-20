"""src/services/sandbox/host: a run's image and container (sandbox.py), around a stand-in for the
host's Docker, and the Docker a plugin's own host script gets (docker.py)."""
import json
import os
import signal

import pytest
from support.harness import REPO

from common.host import Die
from services.sandbox.host import docker as helper, sandbox
import sandbox_docker  # noqa: E402  (the sandbox service put layer 2's flat module on the path)

ARGS = ["--build-arg", "AGENT=claude", "--build-arg", "ENABLED_PLUGINS=demo"]


TAG = sandbox.image_tag("claude", "project", "app")


class Docker:
    """The host's Docker as sandbox.py asks it: what it was asked in .calls, an image labelled
    .label already there, .built the images the sandbox's run built (image.list's, built=True),
    .codes for the build, the container and the removal of old images."""

    def __init__(self, label="", build=0, run=0):
        self.calls, self.label, self.codes, self.built = [], label, {"build": build, "run": run}, []

    def describe(self):
        return "a stand-in"

    def images(self, reference=None, built=False):
        self.calls.append(("built",) if built else ("images", reference))
        if built:
            return self.built
        return [{"tags": [reference], "labels": {sandbox.INPUTS_LABEL: self.label}}] if self.label else []

    def build(self, tag, **kw):
        self.calls.append(("build", tag, kw))
        return self.codes["build"]

    def remove_images(self, ids):
        self.calls.append(("remove", list(ids)))
        if self.codes.get("remove"):
            raise sandbox_docker.DockerFailed("no daemon")
        return list(ids)

    def create(self, **kw):
        self.calls.append(("create", kw))
        return "c" * 64

    def start(self, cid, **kw):
        self.calls.append(("start", cid, kw))
        return self.codes["run"]


@pytest.fixture
def host(monkeypatch, tmp_path):
    """A Host over a Docker stand-in (host.docker), its build lock under tmp_path."""
    env = {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    asked = []
    monkeypatch.setattr(sandbox, "connect", lambda e: asked.append(e) or Docker())
    made = sandbox.Host(env)
    assert asked == [env]  # chosen once, from the stage's environment
    return made


def run(host, **kw):
    return host.run("0a1b2c", **{"agent": "claude", "kind": "project", "name": "app", "current": lambda k, n, f: True,
                                 "build_args": ARGS, "spec": [], "env": {}, "tty": True, **kw})


def names(host):
    return [c[0] for c in host.docker.calls]


def test_a_host_says_which_docker_it_is(host):
    assert host.describe() == "a stand-in"


def test_a_run_builds_the_sessions_image_and_starts_its_container_attached(host):
    assert run(host, spec=["env:FROM_STAGE=1", "feature:tun"], env={"RUN_ID": "0a1b2c"}) == 0
    image = TAG
    [(_, asked), (_, tag, build), _, (_, create), (_, cid, start), _] = host.docker.calls
    assert asked == tag == image
    # INST-133: on the newest base images; labelled whose it is (INST-138).
    assert build == {"context": str(REPO), "pull": True,
                     "labels": {sandbox.INPUTS_LABEL: sandbox.image_inputs(REPO, ARGS), sandbox.AGENT_LABEL: "claude",
                                sandbox.KIND_LABEL: "project", sandbox.NAME_LABEL: "app"},
                     "build_args": {"AGENT": "claude", "ENABLED_PLUGINS": "demo"}}
    assert create == {"name": "sandbox-0a1b2c", "image": image, "env": {"RUN_ID": "0a1b2c", "FROM_STAGE": "1"},
                      "mounts": [], "features": ["tun"], "ports": [], "interactive": True, "tty": True,
                      "remove": True, "host_gateway": True, "init": True}  # AGT-89: an init process as PID 1
    assert (cid, start) == ("c" * 64, {"attach": True, "interactive": True})


def test_what_the_stage_hands_over_wins_over_the_cores_own_environment(host):
    run(host, spec=["env:AGENT_UI=terminal"], env={"AGENT_UI": "chat", "RUN_ID": "0a1b2c"})
    create = next(c[1] for c in host.docker.calls if c[0] == "create")
    assert create["env"] == {"AGENT_UI": "terminal", "RUN_ID": "0a1b2c"}


def test_a_chat_gets_no_terminal(host):
    run(host, tty=False)
    assert next(c[1] for c in host.docker.calls if c[0] == "create")["tty"] is False


def test_an_image_built_from_the_same_inputs_is_not_built_again(host, capsys):
    host.docker.label = sandbox.image_inputs(REPO, ARGS)
    assert run(host) == 0
    assert names(host) == ["images", "built", "create", "start", "built"]  # old images looked for all the same
    assert f"🧱 Image up to date: {TAG}" in capsys.readouterr().out


def test_a_run_says_as_its_build_and_its_container_begin_and_how_long_each_took(host, capsys):
    """LOG-04: a line as the image's build and the container's start begin; LOG-26: the build's end
    and the run's start (from `began`) each say how long they took, in seconds."""
    import re
    import time
    run(host, began=time.monotonic() - 7)
    out = capsys.readouterr().out
    assert f"🔨 Building the image {TAG}\n" in out and re.search(rf"🧱 Image built in \d+ s: {re.escape(TAG)}\n", out)
    assert re.search(r"📦 Starting the container sandbox-0a1b2c \(the run's start took ([7-9]|1\d) s\)\n", out), out


def test_an_image_built_from_other_inputs_is_built_again(host):
    host.docker.label = "another digest"
    run(host)
    assert names(host) == ["images", "build", "built", "create", "start", "built"]


def test_a_kept_build_arg_left_empty_takes_the_value_the_image_was_built_with(host, capsys):
    """SET-72: no version named (the registry unreachable): the image under its tag was built with
    9.9.9, which it records; the run takes that, and so needs no build."""
    pinned = ARGS + ["--build-arg", "AGENT_VERSION=9.9.9"]
    run(host, build_args=pinned, keep=("AGENT_VERSION",))
    build = next(c[2] for c in host.docker.calls if c[0] == "build")
    assert build["labels"][sandbox.arg_label("AGENT_VERSION")] == "9.9.9"
    host.docker.calls.clear()
    host.docker.label = sandbox.image_inputs(REPO, pinned)
    original = host.docker.images
    host.docker.images = lambda reference=None, built=False: [
        {**i, "labels": {**i["labels"], sandbox.arg_label("AGENT_VERSION"): "9.9.9"}} for i in original(reference, built)]
    assert run(host, build_args=ARGS + ["--build-arg", "AGENT_VERSION="], keep=("AGENT_VERSION",)) == 0
    assert "build" not in names(host) and f"🧱 Image up to date: {TAG}" in capsys.readouterr().out


def test_a_kept_build_arg_left_empty_stays_empty_without_an_image_to_take_it_from(host):
    run(host, build_args=ARGS + ["--build-arg", "AGENT_VERSION="], keep=("AGENT_VERSION",))
    build = next(c[2] for c in host.docker.calls if c[0] == "build")
    assert build["build_args"]["AGENT_VERSION"] == ""


def built(tags, agent="claude", kind="project", name="app", **labels):
    """An image the sandbox's run built, as image.list answers it."""
    owner = {sandbox.AGENT_LABEL: agent, sandbox.KIND_LABEL: kind, sandbox.NAME_LABEL: name} if agent else {}
    return {"id": f"sha256:{len(tags)}{agent}{kind}{name}", "tags": tags,
            "labels": {sandbox.INPUTS_LABEL: "d", **owner, **labels}}


def test_old_images_are_removed_and_no_other(host):
    """INST-136, INST-138: untagged, or of a project or group no
    longer there; not the current tag's image of a project that is, nor another user's."""
    gone = []
    host.docker.built = [
        current := built([TAG]),
        untagged := built([]),
        group := built([sandbox.image_tag("claude", "group", "team")], kind="group", name="team"),
        deleted := built([sandbox.image_tag("copilot", "project", "old")], agent="copilot", name="old"),
        built([], **{sandbox.OWNER: str(os.getuid() + 1)}),  # another user's
        mine := built([], **{sandbox.OWNER: str(os.getuid())}),
    ]
    run(host, current=lambda k, n, f: gone.append((k, n, f)) or (k, n) in {("project", "app"), ("group", "team")})
    removed = [c[1] for c in host.docker.calls if c[0] == "remove"]
    assert removed == [[i["id"] for i in (untagged, deleted, mine)]] * 2  # at the start, and once it ended
    assert current["id"] not in removed[0] and group["id"] not in removed[0]
    assert ("project", "old", "") in gone


def test_a_projects_image_names_its_file_and_is_asked_about_by_it(host):
    """INST-138: a project's file may be outside the projects' directory: its image names it."""
    run(host, file="/elsewhere/project.json")
    [build] = [c[2] for c in host.docker.calls if c[0] == "build"]
    assert build["labels"][sandbox.FILE_LABEL] == "/elsewhere/project.json"
    asked = []
    host.docker.built = [built([TAG], **{sandbox.FILE_LABEL: "/elsewhere/project.json"})]
    run(host, current=lambda k, n, f: asked.append((k, n, f)) or True)
    assert asked == [("project", "app", "/elsewhere/project.json")] * 2 and "remove" not in names(host)


def test_old_images_left_in_place_do_not_stop_the_run(host, capsys):
    host.docker.built, host.docker.codes["remove"] = [built([])], 1
    assert run(host) == 0
    assert "⚠️  sandbox: old sandbox images not removed: no daemon" in capsys.readouterr().err


def test_a_failed_build_is_the_runs_exit_status_and_starts_nothing(host):
    """INST-130, INST-46: and old images go all the same."""
    host.docker.codes["build"] = 5
    assert run(host) == 5
    assert names(host) == ["images", "build", "built"]


@pytest.mark.parametrize("code, status", [(3, 3), (-signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_containers_and_a_signals_is_128_more(host, code, status):
    host.docker.codes["run"] = code
    assert run(host) == status


def test_the_image_builds_and_old_images_go_under_the_hosts_build_lock_and_the_container_starts_outside_it(host, monkeypatch, tmp_path):
    held = []

    class Lock:
        def __init__(self, path, say=None, wait=True):
            self.path, self.wait = path, wait

        def __enter__(self):
            held.append(("taken", str(self.path), self.wait, names(host)))
            return not held_elsewhere

        def __exit__(self, *exc):
            held.append(("released", names(host)))
    monkeypatch.setattr(sandbox, "build_lock", Lock)
    held_elsewhere = False
    run(host)
    path = str(tmp_path / "state/claude-sandbox/build.lock")
    assert held == [("taken", path, True, []), ("released", ["images", "build", "built"]),
                    # INST-137: once the container ended, not waited for
                    ("taken", path, False, ["images", "build", "built", "create", "start"]),
                    ("released", ["images", "build", "built", "create", "start", "built"])]
    held.clear()
    host.docker.calls.clear()
    held_elsewhere = True  # another session holds it then: its removal follows, none of this one's
    run(host)
    assert names(host)[-1] == "start"


@pytest.mark.parametrize("failure", [sandbox_docker.Refused("nothing more"), sandbox_docker.DockerFailed("no daemon")])
@pytest.mark.parametrize("at", ["images", "build", "create", "start"])
def test_a_refusal_of_dockers_is_a_refusal_of_the_runs(host, monkeypatch, failure, at):
    def refuse(*a, **kw):
        if kw.get("built"):  # the removal of old images says it, and goes on
            return []
        raise failure
    monkeypatch.setattr(host.docker, at, refuse)
    with pytest.raises(Die, match=f"Docker: {failure}"):
        run(host)


# --- without a run ---------------------------------------------------------------------------

def test_a_runs_container_is_named_by_its_run_id_and_removed_by_it(monkeypatch):
    removed = []

    class Removing:
        def remove(self, name, force):
            removed.append((name, force))
            if name == "sandbox-bad000":
                raise sandbox_docker.Refused("refused: no")
            return name != "sandbox-gone00"
    monkeypatch.setattr(sandbox, "connect", Removing)
    assert sandbox.container_name("0a1b2c") == "sandbox-0a1b2c"
    assert sandbox.remove("0a1b2c") is True and sandbox.remove("gone00") is False  # whether there was one
    with pytest.raises(Die, match="refused: no"):
        sandbox.remove("bad000")
    assert removed == [("sandbox-0a1b2c", True), ("sandbox-gone00", True), ("sandbox-bad000", True)]


@pytest.mark.parametrize("failure", [sandbox_docker.DockerFailed("Cannot connect to the Docker daemon"),
                                     sandbox_docker.Refused("no"), OSError("no socket")])
def test_docker_is_ready_once_it_answers(monkeypatch, failure):
    answers = [failure, {"runtimes": ["runc"]}]

    class Asked:
        def info(self):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
    monkeypatch.setattr(sandbox, "connect", Asked)
    assert sandbox.ready() is False and sandbox.ready() is True


# --- docker.py: the host's Docker for a plugin's own host script -------------------------------

def test_a_plugins_script_gets_layer_twos_docker_through_the_service():
    assert helper.connect is sandbox_docker.connect and helper.spec is sandbox_docker.spec
    assert (helper.Refused, helper.DockerFailed, helper.NoSuchContainer) == \
        (sandbox_docker.Refused, sandbox_docker.DockerFailed, sandbox_docker.NoSuchContainer)


def test_the_stage_helper_runs_layer_twos_docker_from_where_the_service_is():
    """Regression: the stage helpers moved out of layer 2, and `sandbox_docker` must still find the
    client there, not beside itself."""
    from services.sandbox.host import spec
    assert spec._SANDBOX_DOCKER == REPO / "src/orchestration/host/sandbox_docker.py"
    h = spec.Helpers(spec.Spec(), "Plugin 'demo'", {"PATH": os.environ["PATH"]})
    assert json.loads(h.sandbox_docker("spec", ["env:A=1"]))["env"] == {"A": "1"}
