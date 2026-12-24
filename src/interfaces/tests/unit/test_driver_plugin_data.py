"""src/interfaces/driver/host/plugin_data.py: a run opened on the plugin data service and closed
(SVC-34, SVC-35), and a run deleted for good on every service by the ids kept with its record
(config.keep_service_run, SVC-36); agents.forget_run tells them."""
import threading
import types

import pytest
from support.records import keep

from common.host import Die
from interfaces.driver.host import agents, config, kept, plugin_data
from interfaces.service.host.client import Client
from services.interface.wire import Error


class Service:
    """A service's client as the driver reaches it, stood in for: what it was asked, in `asked`;
    every call failing with `fails` where set; what forget_run answers in `said`."""
    asked: list = []
    fails: dict = {}
    said: dict = {}

    def __init__(self, token, env):
        assert token is None  # the driver's

    def forget_run(self, run):
        name = type(self).__name__
        Service.asked.append([name, "forget_run", run])
        if name in Service.fails:
            raise Error("failed", Service.fails[name])
        return Service.said.get(name)


class PluginData(Service):
    pass


class Credentials(Service):
    pass


class AgentService(Service):
    pass


@pytest.fixture
def services(monkeypatch):
    Service.asked, Service.fails, Service.said = [], {}, {}
    monkeypatch.setattr(plugin_data, "AgentService", AgentService)
    monkeypatch.setattr(plugin_data, "SERVICES", (("credentials service", Credentials), ("plugin data service", PluginData),
                                                  ("agent service", AgentService)))
    return Service


@pytest.mark.parametrize("name, made", [("plugin-data", plugin_data.RunPluginData), ("agent", plugin_data.RunAgent),
                                        ("credproxy", plugin_data.RunCredentialProxy)])
def test_a_run_opens_once_on_each_service_is_held_there_and_closes(services_home, run_service, name, made):
    """SVC-34, SVC-76, SVC-35: opened once, with the run's environment and no process ID of the driver's (SVC-82), and held on
    a connection of its own until it is closed there."""
    service = run_service(name)
    run = made(types.SimpleNamespace(env=services_home.env), "0a1b2c-00000000")
    run.close()  # never opened: nothing to close
    assert service.heard == []
    assert run.open() == {"dir": "/d"} and run.open() == {"dir": "/d"}
    assert run.hold.thread.is_alive()
    run.close()
    assert not run.hold.thread.is_alive()
    assert [(r["op"], r["args"]) for r in service.heard if r["op"] != "hello"] == [
        ("open_run", {"run": "0a1b2c-00000000", "env": services_home.env}), ("hold_run", {"run": "0a1b2c-00000000"}),
        ("close_run", {"run": "0a1b2c-00000000"})]
    assert {r["token"].rpartition(".")[0] for r in service.heard if r["op"] != "hello"} == {"driver"}


def test_a_plugin_data_service_that_does_not_answer_stops_the_run_and_a_failed_close_is_said(services_home, run_service, monkeypatch, capsys):
    """SVC-09: its message, the run stopped; a close that fails is said, the run over all the same."""
    run = plugin_data.RunPluginData(types.SimpleNamespace(env=services_home.env), "0a1b2c-00000000")
    run.service.client.wait = 0
    with pytest.raises(Die, match="the plugin-data service does not answer at .*systemctl --user status"):
        run.open()
    assert run.opened is None and run.hold is None
    run_service("plugin-data", fails={"close_run": Error("failed", "its disk is full")})
    run.open()
    monkeypatch.setattr("interfaces.driver.host.holds.LAST", 0.1)  # nothing ends the hold there
    run.close()
    assert "⚠️  sandbox: closing the run on a service failed: its disk is full" in capsys.readouterr().err


def test_a_run_a_service_takes_its_time_to_close_is_no_run_it_lost(services_home, stand_in, monkeypatch, capsys):
    """SVC-78, SVC-35: the service ends the hold as the run closes there, and answers close_run once all of it is done (its jobs
    ended, its files gone): meanwhile it has the run no more, which its user is not warned of."""
    monkeypatch.setattr("interfaces.driver.host.holds.AGAIN", 0.02)
    closing, asked_again = threading.Event(), threading.Event()

    def answer(request):
        if request["op"] == "open_run":
            return {"ok": {"dir": "/d"}}
        if request["op"] == "hold_run":
            if closing.is_set():
                asked_again.set()
                return Error("not_found", "run 0a1b2c-00000000 is not open on the plugin-data service").answer()
            return holding()
        closing.set()
        asked_again.wait(1)
        return {"ok": None}

    def holding():
        yield {"ok": {}}
        closing.wait(30)
        yield {"end": True}
    stand_in("plugin-data", answer)
    run = plugin_data.RunPluginData(types.SimpleNamespace(env=services_home.env), "0a1b2c-00000000")
    run.open()
    run.close()
    assert "lost the run" not in capsys.readouterr().err


def test_a_runs_ids_on_the_services_are_kept_with_its_record_each_once(tmp_path):
    env = {"HOME": str(tmp_path)}
    assert config.service_runs(env, "0a1b2c") == []
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-22222222")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    assert config.service_runs(env, "0a1b2c") == ["0a1b2c-22222222", "0a1b2c-11111111"]  # the one opened last, last (pages.py)
    config.pin({**env, "RUN_DATE": "20261217"}, "0a1b2c", config.Project("", config={}, agent="claude", profile=""))
    assert config.service_runs(env, "0a1b2c") == ["0a1b2c-22222222", "0a1b2c-11111111"]  # a new pin keeps them
    keep(env, "0a1b2c", {"services": ["ok-1", 3]})
    assert config.service_runs(env, "0a1b2c") == ["ok-1"]


def test_a_run_deleted_for_good_is_forgotten_on_each_service_by_each_of_its_ids(services, tmp_path):
    """SVC-36: forget_run on each service, each id kept; what failed said as "<service>: why", the others told all
    the same, and what the agents' forget-run hooks failed with as the agent service says it (AGT-81)."""
    env = {"HOME": str(tmp_path)}
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    config.keep_service_run(env, "0a1b2c", "0a1b2c-22222222")
    services.fails["Credentials"] = "no credentials service"
    services.said["AgentService"] = ["claude: files owned by root"]
    assert plugin_data.forget(env, "0a1b2c") == ["credentials service: no credentials service", "claude: files owned by root"] * 2
    assert services.asked == [[name, "forget_run", run] for run in ("0a1b2c-11111111", "0a1b2c-22222222")
                              for name in ("Credentials", "PluginData", "AgentService")]


def test_a_run_that_was_never_open_on_the_services_is_forgotten_by_the_agents_alone(services, tmp_path):
    """AGS-12: the agent service, which has the agents' forget-run hooks run, is told its RUN_ID."""
    assert plugin_data.forget({"HOME": str(tmp_path)}, "0a1b2c") == []
    assert services.asked == [["AgentService", "forget_run", "0a1b2c"]]


def test_agents_forget_run_forgets_the_run_on_the_services_before_its_record_goes(services, tmp_path, monkeypatch):
    """The drivers' delete path (agents.forget_run): the services told first, with the ids its record
    keeps, then the record gone; a service's failure among what failed."""
    env = {"HOME": str(tmp_path)}
    config.keep_service_run(env, "0a1b2c", "0a1b2c-11111111")
    services.fails["PluginData"] = "gone"
    there = []
    monkeypatch.setattr(AgentService, "forget_run", lambda self, run: there.append(kept.run(env, "0a1b2c")))
    assert agents.forget_run("0a1b2c", env) == ["plugin data service: gone"]
    assert services.asked == [["Credentials", "forget_run", "0a1b2c-11111111"], ["PluginData", "forget_run", "0a1b2c-11111111"]]
    assert there == [{"services": ["0a1b2c-11111111"]}] and kept.run(env, "0a1b2c") is None


def test_a_run_is_ready_where_each_service_answers_its_open_run_the_credentials_service_asked_first(tmp_path, monkeypatch):
    """SVC-08, SVC-09, SVC-49: each service's hello asked in turn, its open_run checked against it (each service's own
    ops take what the run opens it with); the first that does not answer or take it stops the run, naming it."""
    from importlib import import_module
    asked, away = [], ["agent"]
    real = {name: getattr(import_module(f"services.{module}.host.daemon"), made)().hello() for name, module, made in (
        ("credentials", "credentials", "Credentials"), ("plugin-data", "plugin_data", "PluginData"), ("agent", "agent", "Agent"),
        ("credproxy", "credproxy", "CredentialProxy"), ("sandbox", "sandbox", "Sandbox"))}

    def hello(self):
        asked.append(self.service)
        if self.service in away:
            raise Error("failed", f"the {self.service} service does not answer: see systemctl --user status claude-sandbox-{self.service}.service")
        return real[self.service]
    monkeypatch.setattr(Client, "hello", hello)
    env = {"HOME": str(tmp_path)}
    with pytest.raises(Die, match="claude-sandbox-agent.service"):
        plugin_data.ready(env, "0a1b2c-00000000")
    assert asked == ["credentials", "plugin-data", "agent"]
    away.clear()
    asked.clear()
    plugin_data.ready(env, "0a1b2c-00000000")
    assert asked == ["credentials", "plugin-data", "agent", "credproxy", "sandbox"]
    monkeypatch.setattr(Client, "hello", lambda self: {"ops": {}})
    with pytest.raises(Die, match="no op open_run"):
        plugin_data.ready(env, "0a1b2c-00000000")
