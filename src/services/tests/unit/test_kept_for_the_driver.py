"""src/services/sandbox/host/daemon.py: what it keeps for the driver interface (SBX-17, SBX-18), the sweep (SBX-19),
the plugins of an open run (WEB-305), and the service client's wrappers of them; the service in this process."""
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest

from acceptance.services import prepare
from interfaces.service.host.client import Error, sign
from interfaces.service.host.sandbox import Client, Records, RunSandbox
from services.sandbox.host import daemon as sandbox_daemon

RUN = "abc123-0f0f0f0f"


@pytest.fixture
def served(monkeypatch):
    monkeypatch.setattr(sandbox_daemon, "LIVE", 0.05)
    home = Path(tempfile.mkdtemp(prefix="sbk-", dir="/tmp"))
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    prepare(home, env)
    service = sandbox_daemon.Sandbox()
    service.start(dict(env))
    service.asks = env
    threading.Thread(target=service.serve, daemon=True).start()
    yield service
    service.stop()
    shutil.rmtree(home, ignore_errors=True)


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
    until = time.monotonic() + 5
    while served.sweeping and time.monotonic() < until:
        time.sleep(0.02)
    k.sweep().close()


def test_the_plugins_of_an_open_run_are_the_names_it_was_opened_with_alone(served):
    held, run = Client(env=served.asks), RunSandbox(None, served.asks)
    assert held.run_plugins(RUN) is None and held.run_plugins("") is None
    run.open_run(RUN, os.getpid(), {"ENABLED_PLUGINS": "token-auth  github", "GH_TOKEN": "hunter2"}, agent="a", plugins=[])
    assert held.run_plugins(RUN) == ["token-auth", "github"]
    run.open_run("0b0b0b-1", os.getpid(), {"ENABLED_PLUGINS": ""}, agent="a", plugins=[])
    run.open_run("0c0c0c-1", os.getpid(), {}, agent="a", plugins=[])
    assert held.run_plugins("0b0b0b-1") == [] and held.run_plugins("0c0c0c-1") is None
    who = f"plugin:p@{RUN}"
    assert f"{who} may not call run_plugins" in refused(lambda: RunSandbox(sign(who, served.asks), served.asks).call("run_plugins", run=RUN), "refused")
    run.close_run(RUN)
    assert held.run_plugins(RUN) is None


def test_what_the_storage_port_refuses_of_a_session_is_said_in_words(served, monkeypatch):
    """A disk that is full as a session starts: the port's message, no exception's name; nothing of it is left."""
    from storage import files
    monkeypatch.setattr(files, "_write", lambda fd, data: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    message = refused(lambda: Client(env=served.asks).service.call("start", argv=["x"], cwd="/"), "failed")
    assert message.endswith(": No space left on device") and "Failed" not in message
    assert [p.name for p in served.dir.iterdir()] == ["daemon.sock"]
