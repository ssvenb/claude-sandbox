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


class Docker:
    """The host's Docker as sandbox.py asks it: what it was asked in .calls, an image labelled
    .label already there, .codes for the build and the container."""

    def __init__(self, label="", build=0, run=0):
        self.calls, self.label, self.codes = [], label, {"build": build, "run": run}

    def describe(self):
        return "a stand-in"

    def images(self, reference):
        self.calls.append(("images", reference))
        return [{"tags": [reference], "labels": {sandbox.INPUTS_LABEL: self.label}}] if self.label else []

    def build(self, tag, **kw):
        self.calls.append(("build", tag, kw))
        return self.codes["build"]

    def prune(self):
        self.calls.append(("prune",))
        if self.codes.get("prune"):
            raise sandbox_docker.DockerFailed("in use")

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
    return host.run("0a1b2c", **{"variant": "claude", "build_args": ARGS, "spec": [], "env": {}, "tty": True, **kw})


def test_a_host_says_which_docker_it_is(host):
    assert host.describe() == "a stand-in"


def test_a_run_builds_the_variants_image_and_starts_its_container_attached(host):
    assert run(host, spec=["env:FROM_STAGE=1", "feature:tun"], env={"RUN_ID": "0a1b2c"}) == 0
    image = sandbox.image_tag("claude")
    [(_, asked), (_, tag, build), _, (_, create), (_, cid, start)] = host.docker.calls
    assert asked == tag == image
    assert build == {"context": str(REPO), "labels": {sandbox.INPUTS_LABEL: sandbox.image_inputs(REPO, ARGS)},
                     "build_args": {"AGENT": "claude", "ENABLED_PLUGINS": "demo"}}
    assert create == {"name": "sandbox-0a1b2c", "image": image, "env": {"RUN_ID": "0a1b2c", "FROM_STAGE": "1"},
                      "mounts": [], "features": ["tun"], "ports": [], "interactive": True, "tty": True,
                      "remove": True, "host_gateway": True}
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
    assert [c[0] for c in host.docker.calls] == ["images", "create", "start"]
    assert f"🧱 Image up to date: {sandbox.image_tag('claude')}" in capsys.readouterr().out


def test_an_image_built_from_other_inputs_is_built_again(host):
    host.docker.label = "another digest"
    run(host)
    assert [c[0] for c in host.docker.calls] == ["images", "build", "prune", "create", "start"]  # the old one gone


def test_old_images_left_in_place_do_not_stop_the_run(host, capsys):
    host.docker.label, host.docker.codes["prune"] = "another digest", 1
    assert run(host) == 0
    assert "Old sandbox images not pruned: in use" in capsys.readouterr().out


def test_a_failed_build_is_the_runs_exit_status_and_starts_nothing(host):
    host.docker.codes["build"] = 5
    assert run(host) == 5
    assert [c[0] for c in host.docker.calls] == ["images", "build"]


@pytest.mark.parametrize("code, status", [(3, 3), (-signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_containers_and_a_signals_is_128_more(host, code, status):
    host.docker.codes["run"] = code
    assert run(host) == status


def test_the_image_builds_under_the_hosts_build_lock_and_the_container_starts_outside_it(host, monkeypatch, tmp_path):
    held = []

    class Lock:
        def __init__(self, path, say):
            self.path = path

        def __enter__(self):
            held.append(("taken", str(self.path), [c[0] for c in host.docker.calls]))

        def __exit__(self, *exc):
            held.append(("released", [c[0] for c in host.docker.calls]))
    monkeypatch.setattr(sandbox, "build_lock", Lock)
    run(host)
    assert held == [("taken", str(tmp_path / "state/claude-sandbox/build.lock"), []), ("released", ["images", "build", "prune"])]


@pytest.mark.parametrize("failure", [sandbox_docker.Refused("nothing more"), sandbox_docker.DockerFailed("no daemon")])
@pytest.mark.parametrize("at", ["images", "build", "create", "start"])
def test_a_refusal_of_dockers_is_a_refusal_of_the_runs(host, monkeypatch, failure, at):
    def refuse(*a, **kw):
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
