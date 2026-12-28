"""src/orchestration/host/runtime.py: the runtime port's checks (RTM-03) and its command line, install.sh's.
What each operation does on Docker is in test_docker_adapter.py."""
import json

import pytest

from orchestration.host import Failed, Refused, docker, runtime
from orchestration.host.image import REPOSITORY

GOOD = {"name": "sandbox-x", "image": f"{REPOSITORY}:x"}


def test_a_whole_workload_is_taken_as_it_is():
    full = {**GOOD, "labels": {"claude-sandbox.x": "1"}, "command": "find", "args": ["/m"], "env": {"A": ""}, "user": "1000:1000",
            "workdir": "/w", "mounts": [{"source": {"volume": "data/q"}, "target": "/m", "readonly": True}, {"source": {"volume": "data/p", "path": "a/b"}, "target": "/v"},
                                      {"source": {"secret": "sandbox/x", "keys": ["k"]}, "target": "/s"}], "features": ["kvm"],
            "networks": [{"name": "n", "aliases": ["a"]}, {"name": "m"}], "terminal": True, "input": True,
            "unprivileged": True, "reaper": True, "cleanup": True, "host_services": True}
    assert set(full) == set(runtime.WORKLOAD)
    assert runtime.check("workload.run", full) == full
    assert runtime.check("workload.run", GOOD) == GOOD  # what is left out stays out: its meaning is the backend's


@pytest.mark.parametrize("op, args, said", [
    ("workload.stop", {}, "no operation 'workload.stop'"),
    ("workload.run", {"name": "x"}, "'image' is missing"),
    ("workload.run", {**GOOD, "name": "-x"}, "name"),
    ("workload.run", {**GOOD, "user": 1000}, "user"),  # always a string
    ("workload.run", {**GOOD, "workdir": "w"}, "workdir"),
    ("workload.run", {**GOOD, "network": "outbound"}, "no field 'network'"),
    ("workload.run", {**GOOD, "networks": [{"name": "n", "kind": "x"}]}, "networks: there is no field 'kind'"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "v"}, "target": "/m"}]}, "mounts: source: volume"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "data/../x"}, "target": "/m"}]}, "mounts: source: volume"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "data/x", "secret": "sandbox/x"}, "target": "/m"}]}, "mounts: source: a source is one of"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"secret": "sandbox/x", "path": "k"}, "target": "/m"}]}, "mounts: source: there is no field 'path'"),
    ("workload.attach", {"name": "x", "eof": True}, "no field 'eof'"),
    ("network.create", {"name": "n", "outbound": True, "host_access": False}, "no field 'host_access'"),
    ("network.create", {"name": "n", "subnet": "10.0.0.0/8"}, "no field 'subnet'"),
    ("volume.create", {"name": "/etc"}, "name"),
    ("secret.remove", {"name": "sandbox/x", "key": "../y"}, "key"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"host_path": "/etc"}, "target": "/m"}]}, "mounts: source: a source is one of"),  # RTM-19
    ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "data/x", "host_path": "/etc"}, "target": "/m"}]}, "mounts: source: there is no field 'host_path'"),
    ("workload.run", {**GOOD, "ports": [{"port": 80, "host_ip": "127.0.0.1"}]}, "no field 'ports'"),
    ("workload.run", {**GOOD, "ports": []}, "no field 'ports'"),
    ("workload.run", {**GOOD, "terminal": 1}, "terminal"),
    ("workload.run", "x", "a map"),
    ("workload.exec", {"name": "x", "command": []}, "command"),
    ("workload.log", {"name": "x", "tail": True}, "tail"),
    ("image.build", {"name": "x"}, "context or recipe"),
    ("image.build", {"name": "x", "context": "/c", "recipe": "FROM x"}, "context or recipe"),
    ("image.build", {"name": "x", "context": "c"}, "context"),
    ("image.build", {"name": "x", "context": "/c", "target": "--push"}, "target"),
    ("image.remove", {"ids": "x"}, "ids"),
    ("runtime.info", {"x": 1}, "no field 'x'"),
])
def test_RTM_03_what_the_vocabulary_has_not_is_refused_naming_it(op, args, said):
    with pytest.raises(Refused) as refused:
        runtime.check(op, args)
    assert said in str(refused.value) and refused.value.kind == "refused"


@pytest.mark.parametrize("env", [{"TOKEN": "hunter2\0"}, {"TOKEN": ["hunter2"]}])
def test_SEC_92_a_refused_environment_is_refused_without_its_value(env):
    with pytest.raises(Refused) as refused:
        runtime.check("workload.run", {**GOOD, "env": env})
    assert "TOKEN" in str(refused.value) and "hunter2" not in str(refused.value)


@pytest.mark.parametrize("data", ["s3cret", b"s3cret" * 110_000, None])
def test_SEC_92_a_secrets_value_that_is_refused_is_not_repeated(data):
    with pytest.raises(Refused) as refused:
        runtime.check("secret.put", {"name": "sandbox/x", "key": "k", "data": data})
    assert "data: bytes, at most 640 KiB" in str(refused.value) and "s3cret" not in str(refused.value)


def test_a_refused_request_asks_the_backend_nothing(monkeypatch):
    monkeypatch.setattr(docker, "connect", lambda env: pytest.fail("asked"))
    with pytest.raises(Refused):
        runtime.Runtime({}).ask("workload.run", {**GOOD, "privileged": True})


def test_the_command_line_says_what_the_runtime_offers_or_fails(monkeypatch, capsys):
    monkeypatch.setattr(docker.Adapter, "runtime_info", lambda self, given: {"nested_containers": True})
    assert runtime.main() == 0 and json.loads(capsys.readouterr().out) == {"nested_containers": True}

    def failing(self, given):
        raise Failed("Cannot connect")
    monkeypatch.setattr(docker.Adapter, "runtime_info", failing)
    assert runtime.main() == 1 and "Cannot connect" in capsys.readouterr().err
