"""src/orchestration/host/sandbox_docker.py's LocalDocker: where it finds Docker's API for a create (#84)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
import sandbox_docker  # noqa: E402


class Local(sandbox_docker.LocalDocker):
    """The docker CLI stood in for: `context inspect` answers `endpoint` (None: it fails)."""

    def __init__(self, env, endpoint=None):
        super().__init__(env)
        self.endpoint, self.asked = endpoint, []

    def run(self, argv):
        self.asked.append(argv)
        if self.endpoint is None:
            raise sandbox_docker.DockerFailed("no context")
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
    with pytest.raises(sandbox_docker.DockerFailed, match="unix socket"):
        Local({"DOCKER_HOST": host}).engine_socket()


def test_a_create_goes_to_that_socket(monkeypatch):
    sent = []
    monkeypatch.setattr(sandbox_docker.api, "engine_create", lambda *a: sent.append(a) or "c1")
    local = Local({"DOCKER_HOST": "unix:///d.sock"})
    assert local.create(name="sandbox-x", image="claude-agent:c", env={"T": "s3cret"}) == "c1"
    [(socket, name, body)] = sent
    assert (socket, name, body["Env"]) == ("/d.sock", "sandbox-x", ["T=s3cret"]) and local.asked == []
