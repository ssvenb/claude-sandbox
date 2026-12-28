"""src/orchestration/host/docker.py, the runtime port's Docker adapter: where LocalDocker finds Docker's
API for a create (#84), the port's terms on the sandbox API and back, over a stand-in `docker`
(support.harness), and what a command that is ended leaves."""
import os
import signal
import threading
import time

import pytest

from orchestration.host import Failed, NotFound, Overflow, Refused, docker
from orchestration.host.image import REPOSITORY
from orchestration.host.runtime import Runtime


class Local(docker.LocalDocker):
    """The docker CLI stood in for: `context inspect` answers `endpoint` (None: it fails)."""

    def __init__(self, env, endpoint=None):
        super().__init__(env)
        self.endpoint, self.asked = endpoint, []

    def run(self, argv):
        self.asked.append(argv)
        if self.endpoint is None:
            raise docker.DockerFailed("no context")
        return self.endpoint + "\n"


def test_docker_host_comes_first():
    local = Local({"DOCKER_HOST": "unix:///run/user/1000/docker.sock"}, "unix:///elsewhere.sock")
    assert local.engine_socket() == "/run/user/1000/docker.sock" and local.asked == []


def test_else_the_current_contexts_endpoint_as_the_docker_cli_finds_it():
    local = Local({}, "unix:///home/u/.docker/desktop/docker.sock")  # Docker Desktop's
    assert local.engine_socket() == "/home/u/.docker/desktop/docker.sock"
    assert local.asked == [["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]]


def test_else_the_default_socket():
    assert Local({}).engine_socket() == "/var/run/docker.sock"
    assert Local({}, "").engine_socket() == "/var/run/docker.sock"


@pytest.mark.parametrize("host", ["tcp://10.0.0.2:2376", "ssh://me@box"])
def test_a_docker_not_on_a_unix_socket_is_refused_not_given_the_env_on_a_command_line(host):
    with pytest.raises(docker.DockerFailed, match="unix socket"):
        Local({"DOCKER_HOST": host}).engine_socket()


def test_a_create_goes_to_that_socket(monkeypatch):
    sent = []
    monkeypatch.setattr(docker.api, "engine_create", lambda *a: sent.append(a) or "c1")
    local = Local({"DOCKER_HOST": "unix:///d.sock"})
    assert local.op("sandbox.create", {"name": "sandbox-x", "image": f"{REPOSITORY}:c", "env": {"T": "s3cret"}}) == {"id": "c1"}
    [(socket, name, body)] = sent
    assert (socket, name, body["Env"]) == ("/d.sock", "sandbox-x", ["T=s3cret"]) and local.asked == []


# --- the port's terms ----------------------------------------------------------------------------------

@pytest.fixture
def on(sb):
    """`on(**docker)`: (the port over a stand-in docker so made, that docker)."""
    def go(**how):
        fake = sb.docker(**how)
        return Runtime(sb._env({"CLAUDE_SANDBOX_BROKER": ""})), fake
    return go


GOOD = {"name": "sandbox-x", "image": f"{REPOSITORY}:x"}


def test_a_workload_left_alone_is_a_plain_container(on):
    runtime, fake = on()
    assert runtime.ask("workload.run", GOOD) == "sandbox-x"
    [body] = fake.created()
    assert body["HostConfig"] == {"NetworkMode": "none", "Binds": [], "LogConfig": docker.api.LOG}
    assert (body["Tty"], body["OpenStdin"], body["Labels"]) == (False, False, {"claude-sandbox.owner": str(os.getuid())})


def test_a_workload_that_cannot_start_leaves_no_container(on, monkeypatch):
    """There is no state between made and started: what was made goes again."""
    runtime, fake = on()
    op = docker.LocalDocker.op

    def failing(self, name, args, **io):
        if name == "sandbox.start":
            raise docker.DockerFailed("no such device")
        return op(self, name, args, **io)
    monkeypatch.setattr(docker.LocalDocker, "op", failing)
    with pytest.raises(Failed, match="no such device"):
        runtime.ask("workload.run", GOOD)
    assert fake.calls("rm") and runtime.ask("workload.list") == []


@pytest.mark.parametrize("op, more", [("workload.inspect", {}), ("workload.log", {}), ("workload.exec", {"command": ["x"]})])
def test_RTM_04_another_users_container_is_not_found(on, op, more):
    import json
    runtime, fake = on()
    fake.running("sandbox-x")
    file = fake.dir / "containers.json"
    file.write_text(file.read_text().replace(f'"{os.getuid()}"', '"99999"'))
    assert json.loads(file.read_text())[0]["Config"]["Labels"]["claude-sandbox.owner"] == "99999"
    with pytest.raises(NotFound):
        runtime.ask(op, {"name": "sandbox-x", **more})
    assert runtime.ask("workload.remove", {"name": "sandbox-x"}) is False and not fake.calls("rm")


def test_a_command_in_a_container_that_does_not_run_fails(on):
    runtime, fake = on()
    runtime.ask("workload.run", GOOD)
    file = fake.dir / "containers.json"
    file.write_text(file.read_text().replace("running", "exited"))
    with pytest.raises(Failed, match="does not run"):
        runtime.ask("workload.exec", {"name": "sandbox-x", "command": ["true"]})


@pytest.mark.parametrize("ended_by", ["limit", "gone"])
def test_SBX_12_a_command_ended_is_ended_in_its_container_too(on, tmp_path, ended_by):
    """Docker leaves a command be whose client is gone: past the limit, or once its caller hung up, what
    carries the command's mark in its environment is killed in the container."""
    runtime, fake = on(on_exec='case "$*" in *environ*) exit 0;; esac; exec cat /dev/zero\n' if ended_by == "limit"
                       else 'case "$*" in *environ*) exit 0;; esac; exec sleep 30\n')
    fake.running("sandbox-x")
    how = {"limit": 1 << 20} if ended_by == "limit" else {"gone": lambda: bool(fake.calls("exec"))}  # once it has started
    began = time.monotonic()
    with pytest.raises(Overflow):
        runtime.ask("workload.exec", {"name": "sandbox-x", "command": ["yes"]}, **how)
    assert time.monotonic() - began < 15
    run, kill = fake.calls("exec")
    [mark] = [w for w in run if w.startswith(docker.MARK)]
    assert run[-1] == "yes" and kill[-1] == mark and kill[kill.index("--user") + 1] == "0"


def test_the_script_that_ends_a_command_kills_what_carries_its_mark_and_nothing_else(monkeypatch):
    """The script itself, run here in place of a container."""
    import subprocess
    marked = subprocess.Popen(["sleep", "60"], env={**os.environ, docker.MARK: "a1"})
    other = subprocess.Popen(["sleep", "60"], env={**os.environ, docker.MARK: "a12"})
    try:
        ran = []
        monkeypatch.setattr(docker.Adapter, "_captured", lambda self, op, args, *a: ran.append(subprocess.run(args["command"], timeout=30)))
        docker.Adapter({})._end("c", f"{docker.MARK}=a1")
        assert ran and marked.wait(5) == -signal.SIGKILL and other.poll() is None
    finally:
        for p in (marked, other):
            p.kill()
            p.wait()


def test_an_images_build_from_no_directory_is_refused(on):
    runtime, fake = on()
    with pytest.raises(Refused, match="there is no directory"):
        runtime.ask("image.build", {"name": "claude-sandbox-x", "context": "/no/such/directory"})
    assert not fake.calls("build")


def test_LOG_26_what_a_build_prints_is_told_as_it_comes(on, tmp_path):
    runtime, fake = on(on_build="echo one; echo two >&2; exit 3\n")
    said = []
    assert runtime.ask("image.build", {"name": "claude-sandbox-x", "context": str(tmp_path)}, said=lambda *part: said.append(part)) == {"exit": 3, "output": ""}
    assert b"".join(data for which, data in said if which == "out") == b"one\n" and (("err", b"two\n") in said)
    assert runtime.ask("image.build", {"name": "claude-sandbox-x", "context": str(tmp_path)})["output"]  # held, where nobody hears it


@pytest.mark.parametrize("target", [None, "runs"])
def test_STK_39_of_a_recipe_with_several_stages_the_one_that_is_named_is_built(on, tmp_path, target):
    runtime, fake = on()
    runtime.ask("image.build", {"name": "claude-sandbox-x", "context": str(tmp_path), **({"target": target} if target else {})})
    [asked] = fake.calls("build")
    assert (asked[asked.index("--target") + 1] if "--target" in asked else None) == target


def test_a_build_nobody_waits_for_is_ended(on, tmp_path):
    runtime, fake = on(on_build="echo started; exec sleep 60\n")
    said, began = [], time.monotonic()
    with pytest.raises(Failed, match="nobody waits for it any more"):
        runtime.ask("image.build", {"name": "claude-sandbox-x", "context": str(tmp_path)}, said=lambda *part: said.append(part), gone=lambda: bool(said))
    assert time.monotonic() - began < 20


def test_an_output_longer_than_it_answers_is_failed_not_held(on, monkeypatch):
    runtime, fake = on()
    fake.running("sandbox-x")
    monkeypatch.setattr(docker, "KEPT", 10)

    def printing(self, op, args, stdout=1, **io):
        if op == "sandbox.inspect":
            return found(self, op, args)
        os.write(stdout, b"x" * 100)
        return 0
    found = docker.LocalDocker.op
    monkeypatch.setattr(docker.LocalDocker, "op", printing)
    with pytest.raises(Failed, match="tail"):
        runtime.ask("workload.log", {"name": "sandbox-x"})


# --- an image's build on its caller's output (stack.py's), and signals ------------------------------------

def test_a_signal_while_an_image_is_built_is_handed_on_once_to_docker(on, tmp_path):
    """A signal that comes twice at once (to the process group, and handed on) is one."""
    log = tmp_path / "log"
    runtime, _ = on(on_build=f'trap "echo term >>{log}" TERM; echo up >"{tmp_path}/up"; i=0; '
                             'while [ $i -lt 20 ]; do sleep 0.1; i=$((i+1)); done; exit 9\n')
    before = signal.getsignal(signal.SIGTERM)

    def send():
        while not (tmp_path / "up").exists():
            time.sleep(0.05)
        for _ in range(2):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.05)
    sent = []
    popen = docker.subprocess.Popen

    class Watched(popen):
        def send_signal(self, sig):
            sent.append(sig)
    docker.subprocess.Popen = Watched
    try:
        threading.Thread(target=send, daemon=True).start()
        assert runtime.attached("image.build", {"name": "claude-sandbox-x", "recipe": "FROM scratch\n"}) == 9
    finally:
        docker.subprocess.Popen = popen
    assert sent == [signal.SIGTERM] and signal.getsignal(signal.SIGTERM) is before


def test_no_workload_is_run_on_its_callers_output(on):
    runtime, fake = on()
    with pytest.raises(Refused, match="image.build alone"):
        runtime.attached("workload.run", GOOD)
    assert not fake.created()
