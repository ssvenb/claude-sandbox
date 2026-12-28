"""src/services/sandbox/host/daemon.py: what it keeps for the driver interface (SBX-17, SBX-18), the sweep (SBX-19),
the plugins of an open run, and the service client's wrappers of them; the service in this process."""
import pytest
from support.poll import until

from acceptance.services import token
from interfaces.service.host.client import Client as ServiceClient, Error
from interfaces.service.host.sandbox import Client, Records, RunSandbox
from services.sandbox.host import daemon as sandbox_daemon

RUN = "abc123-0f0f0f0f"


@pytest.fixture
def served(env, serve, monkeypatch):
    monkeypatch.setattr(sandbox_daemon, "LIVE", 0.05)
    service = serve(sandbox_daemon.Sandbox())
    service.asks = env
    return service


def refused(call, kind) -> str:
    with pytest.raises(Error) as e:
        call()
    assert e.value.kind == kind, e.value
    return e.value.message


def test_a_record_is_put_got_listed_and_removed_by_its_version(served):
    k = Records(served.asks)
    assert k.get("run-records", "0a1b2c") is None and k.list("run-records") == []
    first = k.put("run-records", "0a1b2c", {"n": 1}, None)
    assert k.get("run-records", "0a1b2c") == {"value": {"n": 1}, "version": first}
    refused(lambda: k.put("run-records", "0a1b2c", {}, None), "conflict")
    second = k.put("run-records", "0a1b2c", {"n": 2}, first)
    refused(lambda: k.remove("run-records", "0a1b2c", first), "conflict")
    assert k.put("offers", "offers", {}) and k.list("run-records") == [{"key": ["0a1b2c"], "value": {"n": 2}, "version": second}]
    assert k.remove("run-records", "0a1b2c", second) is True and k.remove("run-records", "0a1b2c") is False


def test_no_other_collection_and_no_op_of_another_shape_is_the_drivers(served):
    k = Records(served.asks)
    assert "run-records and offers, not 'sessions'" in refused(lambda: k.list("sessions"), "refused")
    refused(lambda: k.client.call("records", op="record.get"), "refused")
    refused(lambda: k.client.call("records", op="record.get", args={"collection": ["offers"], "key": ["offers"]}), "refused")
    refused(lambda: k.client.call("records", op="log.read", args={"collection": "offers", "key": ["offers"]}), "refused")
    assert "'op'" in refused(lambda: k.client.call("records", op="record.get", args={"collection": "offers", "key": ["offers"], "op": "x"}), "refused")  # a field there is not


def test_the_sweep_is_one_callers_until_it_lets_go_of_it(served):
    k = Records(served.asks)
    with k.sweep():
        refused(k.sweep, "conflict")
    until(lambda: not served.sweeping)
    k.sweep().close()


def test_the_plugins_of_an_open_run_are_the_names_it_was_opened_with_alone(served):
    held, run = Client(env=served.asks), RunSandbox(None, served.asks)
    assert held.run_plugins(RUN) is None and held.run_plugins("") is None
    run.open_run(RUN, {"ENABLED_PLUGINS": "a-plugin  another-plugin", "GH_TOKEN": "hunter2"}, agent="a", plugins=[])
    assert held.run_plugins(RUN) == ["a-plugin", "another-plugin"]
    run.open_run("0b0b0b-1", {"ENABLED_PLUGINS": ""}, agent="a", plugins=[])
    run.open_run("0c0c0c-1", {}, agent="a", plugins=[])
    assert held.run_plugins("0b0b0b-1") == [] and held.run_plugins("0c0c0c-1") is None
    who = f"plugin:p@{RUN}"
    assert f"{who} may not call run_plugins" in refused(lambda: RunSandbox(token(served.home, who), served.asks).call("run_plugins", run=RUN), "refused")
    run.close_run(RUN)
    assert held.run_plugins(RUN) is None


def test_what_the_storage_port_refuses_of_a_session_is_said_in_words(served, monkeypatch):
    """A disk that is full as a session starts: the port's message, no exception's name; nothing of it is left."""
    from storage import files
    monkeypatch.setattr(files, "_write", lambda fd, data: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    message = refused(lambda: Client(env=served.asks).service.call("start", argv=["x"]), "failed")
    assert message.endswith(": No space left on device") and "Failed" not in message
    assert [p.name for p in served.dir.iterdir()] == []


def test_SEC_141_a_runs_executor_is_not_the_stacks_and_reads_no_settings_though_its_run_is_open(served, home):
    """Regression (review of #568): the two were one kind of caller."""
    RunSandbox(None, served.asks).open_run(RUN, dict(served.asks), plugins=[], agent="a")
    its = ServiceClient("sandbox", token(home, f"executor@{RUN}"), served.asks)
    for ask in (lambda: its.call("entered"), lambda: its.stream("changes", names=["system"])):
        assert f"executor@{RUN} may not call" in refused(ask, "refused")
    assert ServiceClient("sandbox", token(home, "executor"), served.asks).call("entered") == {"held": {}, "versions": {}}
