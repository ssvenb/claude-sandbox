"""src/interfaces/driver/host/plugin_data.py: a run opened on the plugin data service and closed
(SVC-34, SVC-35), and a run deleted for good on every service by the ids kept with its record
(config.keep_service_run, SVC-36); agents.forget_run tells them."""
import json
import os
import types

import pytest

from common.host import Die
from interfaces.driver.host import agents, config, plugin_data
from services.interface.wire import Error


class Service:
    """A service's client as the driver reaches it, stood in for: what it was asked, in `asked`;
    every call failing with `fails` where set."""
    asked: list = []
    fails: dict = {}

    made: list = []

    def __init__(self, token, env):
        assert token is None  # the driver's
        self.env = env
        self.client = types.SimpleNamespace(wait=10.0)
        Service.made.append(self)

    def call(self, op, *args):
        Service.asked.append([type(self).__name__, op, *args])
        if type(self).__name__ in Service.fails:
            raise Error("failed", Service.fails[type(self).__name__])
        return {"dir": "/d"} if op == "open_run" else None

    def open_run(self, run, pid, env):
        return self.call("open_run", run, pid == os.getpid())

    def close_run(self, run):
        return self.call("close_run", run)

    def forget_run(self, run):
        return self.call("forget_run", run)


class PluginData(Service):
    pass


class Credentials(Service):
    pass


class AgentService(Service):
    pass


@pytest.fixture
def services(monkeypatch):
    Service.asked, Service.fails = [], {}
    monkeypatch.setattr(plugin_data, "PluginData", PluginData)
    monkeypatch.setattr(plugin_data, "AgentService", AgentService)
    monkeypatch.setattr(plugin_data, "SERVICES", (("credentials service", Credentials), ("plugin data service", PluginData)))
    return Service


def test_a_run_opens_once_on_the_plugin_data_service_and_closes(services, tmp_path):
    run = plugin_data.RunPluginData(types.SimpleNamespace(env={"HOME": str(tmp_path)}), "0a1b2c-00000000")
    run.close()  # never opened: nothing to close
    assert run.open() == {"dir": "/d"} and run.open() == {"dir": "/d"}
    run.close()
    assert services.asked == [["PluginData", "open_run", "0a1b2c-00000000", True], ["PluginData", "close_run", "0a1b2c-00000000"]]


def test_a_plugin_data_service_that_does_not_answer_stops_the_run_and_a_failed_close_is_said(services, tmp_path, capsys):
    """SVC-09: its message, the run stopped; a close that fails is said, the run over all the same."""
    run = plugin_data.RunPluginData(types.SimpleNamespace(env={"HOME": str(tmp_path)}), "0a1b2c-00000000")
    services.fails["PluginData"] = "the plugin-data service does not answer"
    with pytest.raises(Die, match="the plugin-data service does not answer"):
        run.open()
    run.opened = {"dir": "/d"}
    run.close()
    assert "⚠️  sandbox: closing the run on a service failed: the plugin-data service does not answer" in capsys.readouterr().err


def test_a_runs_ids_on_the_services_are_kept_with_its_record_each_once(tmp_path):
    env = {"HOME": str(tmp_path)}
    assert config.service_runs(env, "0a1b2c") == []
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-22222222")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    assert config.service_runs(env, "0a1b2c") == ["0a1b2c-11111111", "0a1b2c-22222222"]
    file = config.pinned_file(env, "0a1b2c")
    file.write_text(json.dumps({**json.loads(file.read_text()), "agent": "claude", "profile": ""}))
    config.pin({**env, "RUN_DATE": "20261217"}, "0a1b2c", config.Project("", config={}, agent="claude", profile=""))
    assert config.service_runs(env, "0a1b2c") == ["0a1b2c-11111111", "0a1b2c-22222222"]  # a new pin keeps them
    file.write_text(json.dumps({"services": ["ok-1", 3]}))
    assert config.service_runs(env, "0a1b2c") == ["ok-1"]


def test_a_run_deleted_for_good_is_forgotten_on_each_service_by_each_of_its_ids(services, tmp_path):
    """SVC-36: forget_run on the credentials service and the plugin data service, each id kept; what
    failed said as "<service>: why", the others told all the same."""
    env = {"HOME": str(tmp_path)}
    assert plugin_data.forget(env, "0a1b2c") == [] and services.asked == []  # a run that never opened on the services
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-22222222")
    services.fails["Credentials"] = "no credentials service"
    assert plugin_data.forget(env, "0a1b2c") == ["credentials service: no credentials service"] * 2
    assert services.asked == [["Credentials", "forget_run", "0a1b2c-11111111"], ["PluginData", "forget_run", "0a1b2c-11111111"],
                              ["Credentials", "forget_run", "0a1b2c-22222222"], ["PluginData", "forget_run", "0a1b2c-22222222"]]


def test_agents_forget_run_forgets_the_run_on_the_services_before_its_record_goes(services, tmp_path, monkeypatch):
    """The drivers' delete path (agents.forget_run): the services told first, with the ids its record
    keeps, then the record gone; a service's failure among what failed."""
    monkeypatch.setattr(agents, "agent_root", lambda: tmp_path / "agents")
    env = {**os.environ, "HOME": str(tmp_path)}
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    services.fails["PluginData"] = "gone"
    assert agents.forget_run("0a1b2c", env) == ["plugin data service: gone"]
    assert [a[:2] for a in services.asked] == [["Credentials", "forget_run"], ["PluginData", "forget_run"]]
    assert not config.pinned_file(env, "0a1b2c").exists()


def test_a_run_is_ready_where_each_service_answers_its_open_run_the_credentials_service_asked_first(tmp_path, monkeypatch):
    """SVC-08, SVC-09, SVC-49: each service's hello asked in turn, its open_run checked against it; the
    first that does not answer or take it stops the run, naming it."""
    from interfaces.service.host.client import Client
    asked = []

    def hello(self):
        asked.append(self.service)
        if self.service == "agent":
            raise Error("failed", "the agent service does not answer: see systemctl --user status claude-sandbox-agent.service")
        return {"ops": {"open_run": {"args": {"run": {"type": "string", "required": True}, "pid": {"type": "integer", "required": True},
                                              "env": {"type": "object", "required": True}, "job": {"type": "array", "required": False},
                                              "credentials": {"type": "array", "required": False},
                                              "providers": {"type": "array", "required": False},
                                              "plugins": {"type": "array", "required": False},
                                              "agent": {"type": "string", "required": False}}}}}
    monkeypatch.setattr(Client, "hello", hello)
    with pytest.raises(Die, match="claude-sandbox-agent.service"):
        plugin_data.ready({"HOME": str(tmp_path)}, "0a1b2c-00000000", ["job"])
    assert asked == ["credentials", "plugin-data", "agent"]
    monkeypatch.setattr(Client, "hello", lambda self: {"ops": {}})
    with pytest.raises(Die, match="no op open_run"):
        plugin_data.ready({"HOME": str(tmp_path)}, "0a1b2c-00000000", ["job"])


def test_SVC_67_a_plugins_page_command_is_handed_its_token_of_the_run_as_last_opened(tmp_path):
    """The variable a job finds its token in (SVC-32), for the run's id on the services its record keeps last;
    nothing for a run that never was open there, or without the service key."""
    from interfaces.service.host.client import sign
    env = {"HOME": str(tmp_path)}
    state = tmp_path / ".local/state/claude-sandbox"
    (state / "runs").mkdir(parents=True)
    (state / "runs/abc123.json").write_text(json.dumps({"services": ["abc123-00000000", "abc123-11111111"]}))
    assert plugin_data.handed(env, "p", "abc123") == {}
    (state / "service.key").write_bytes(b"k" * 32)
    assert plugin_data.handed(env, "p", "abc123") == {"SANDBOX_SERVICE_TOKEN": sign("plugin:p@abc123-11111111", env)}
    assert plugin_data.handed(env, "p", "def456") == {}
