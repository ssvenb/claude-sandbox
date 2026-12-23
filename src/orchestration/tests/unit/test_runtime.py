"""src/orchestration/host/runtime.py: the runtime port's checks (RTM-03) and its command line, install.sh's.
What each operation does on Docker is in test_docker_adapter.py."""
import json

import pytest

from orchestration.host import Failed, Refused, docker, runtime

GOOD = {"name": "sandbox-x", "image": "claude-agent:x"}


def test_a_whole_workload_is_taken_as_it_is():
    full = {**GOOD, "labels": {"claude-sandbox.x": "1"}, "command": "find", "args": ["/m"], "env": {"A": ""}, "user": "1000:1000",
            "workdir": "/w", "mounts": [{"source": {"host_path": "/h"}, "target": "/m", "readonly": True}], "features": ["kvm"],
            "network": "none", "ports": [{"port": 80, "host_ip": "::1", "host_port": 8080}], "terminal": True, "input": True,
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
    ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "v"}, "target": "/m"}]}, "mounts: source: there is no field 'volume'"),
    ("workload.run", {**GOOD, "mounts": [{"source": {"host_path": "/a:b"}, "target": "/m"}]}, "host_path"),
    ("workload.run", {**GOOD, "ports": [{"port": 80, "host_port": 80}]}, "host_port"),
    ("workload.run", {**GOOD, "terminal": 1}, "terminal"),
    ("workload.run", "x", "a map"),
    ("workload.exec", {"name": "x", "command": []}, "command"),
    ("workload.log", {"name": "x", "tail": True}, "tail"),
    ("image.build", {"name": "x"}, "context or recipe"),
    ("image.build", {"name": "x", "context": "/c", "recipe": "FROM x"}, "context or recipe"),
    ("image.build", {"name": "x", "context": "c"}, "context"),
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
