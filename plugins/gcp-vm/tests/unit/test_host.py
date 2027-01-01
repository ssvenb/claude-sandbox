"""plugins/gcp-vm/plugin.py: the broker it starts, what it hands the sandbox, what it refuses, how it takes the broker's end, and the
VMs it shows the web UI. The run is a stand-in; with the services and the broker: ../acceptance, tests/real/acceptance/stack/test_stack_gcp_vm.py."""
import json
import types

import pytest
from acceptance.services import until
from common.host import Die
from interfaces.driver.host import auth as host_auth
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
plugin = load("plugins/gcp-vm/plugin.py")

SA = "vms@p.iam.gserviceaccount.com"
BROKER = "claude-sandbox-plugin-5e55-gcp-vm-broker"


class Error(Exception):
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


class Run:
    """The run's context as the hook has it. The broker's container: `.state` (None: there is none), `.exit`, `.printed`; `.serves` whether it logs that it serves
    as it is started; `.data` the run's entries, {(scope, key): text}; `.passed`, `.asked` (start_process), `.exits`; `.away` the sandbox service's error, if any."""

    def __init__(self, **env):
        self.env = {"RUN_ID": "abc123", "GCP_VM_AUTH": "vms", "GCP_VM_SERVICE_ACCOUNT": SA, "GCP_VM_REGION": fake.REGION, **env}
        self.state, self.exit, self.printed, self.serves, self.away = None, None, "", True, None
        self.entries, self.passed, self.asked, self.exits = {}, {}, [], []
        self.data = types.SimpleNamespace(
            get=lambda scope, key: self.entries.get((scope, key)), append=lambda scope, key, line: self.entries.update({(scope, key): self.entries.get((scope, key), "") + line}),
            remove=lambda scope, key: self.entries.pop((scope, key), None), list=lambda scope: [k for s, k in self.entries if s == scope])
        self.pass_value, self.on_exit = self.passed.__setitem__, self.exits.append

    def die(self, why):
        raise Die(why)

    def start_process(self, name, command, files=(), serves=None):
        self.asked.append((name, command, tuple(files), serves))
        self.state = "running" if self.state is None else self.state
        self.entries.update({("run", "broker.json"): "{}", ("plugin", "brokers/abc123"): "", ("run", "agent_ed25519"): "PRIVATE KEY"})
        self.data.append("run", "broker.log", "INFO gcp-vm: serving abc123's VM\n" if self.serves else "ERROR gcp-vm: Compute Engine is not reachable\n")
        return BROKER

    def runtime(self, op, args):
        assert args["name"] == BROKER
        if self.away is not None:
            raise self.away
        if self.state is None:
            raise Error("not_found")
        return {"state": self.state, "exit": self.exit} if op == "workload.inspect" else "\n".join(self.printed.splitlines()[-args["tail"]:]) + "\n"

    def ends(self, status):
        self.exit, self.state = status, "ended"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(plugin, "LOOK", 0.01)
    monkeypatch.setattr(plugin, "WATCH", 0.02)


@pytest.fixture
def started():
    """started(**env): the run once the plugin's hook has returned; after the test its session is over."""
    runs = []

    def start(**env):
        runs.append(Run(**env))
        plugin.start(runs[-1])
        return runs[-1]
    yield start
    for run in runs:
        run.state = run.away = None
        for fn in run.exits:
            fn()


def option(run, flag: str) -> str | None:
    [(_, command, _, _)] = run.asked
    return command[command.index(flag) + 1] if flag in command else None


def test_VM_58_SBX_39_it_starts_the_runs_broker_as_a_process_of_its_own_that_serves_the_agent(started, capfd):
    run = started()
    [(name, command, files, serves)] = run.asked
    assert (name, command[0], serves) == ("broker", "host/broker.py", plugin.PORT) and option(run, "--port") == str(plugin.PORT)
    assert (REPO / "plugins/gcp-vm" / command[0]).stat().st_mode & 0o111
    assert files == ("GCP_VM_CREDENTIAL_FILE",)  # VM-59
    assert (option(run, "--run-id"), option(run, "--project"), option(run, "--region"), option(run, "--service-account")) == ("abc123", "p", fake.REGION, SA)
    assert run.passed == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}  # VM-101: nothing of the broker
    assert "one n2-standard-4 VM on demand in p/europe-west4" in capfd.readouterr().out


def test_bin_vm_knows_the_brokers_address():
    assert f'BROKER = ("gcp-vm", {plugin.PORT})' in (REPO / "plugins/gcp-vm/bin/gcp").read_text()


def test_the_settings_and_the_vms_own_service_account_go_to_the_broker(started, tmp_path):
    credential = tmp_path / "credential"
    credential.write_text("{}")
    run = started(GCP_VM_MACHINE_TYPE="n2-standard-8", GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM="reader@p.iam.gserviceaccount.com", GCP_VM_BRIEFING="b", GCP_VM_CREDENTIAL_FILE=str(credential))
    assert option(run, "--machine-type") == "n2-standard-8" and option(run, "--vm-service-account") == "reader@p.iam.gserviceaccount.com" and option(run, "--credential-file") == str(credential)
    assert run.passed == {"GCP_VM_MACHINE_TYPE": "n2-standard-8", "GCP_VM_BRIEFING": "b"}  # the container is not told the account
    assert option(started(), "--vm-service-account") is None


@pytest.mark.parametrize("env,message", [
    ({"GCP_VM_VM_AUTH": "reader", "GCP_VM_SERVICE_ACCOUNT_VM": "reader@example.com"},
     "authentication 'reader' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be a gcp-service-account with a serviceAccount"),
    ({"GCP_VM_VM_AUTH": "reader"}, "authentication 'reader' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be"),
    ({"GCP_VM_SERVICE_ACCOUNT": "me@example.com"}, "must be a gcp-service-account with a serviceAccount"),
    ({"GCP_VM_REGION": "europe-west4-a"}, "is not a region"),
    ({"GCP_VM_REGION": ""}, "set .plugins[\"gcp-vm\"].region"),
    ({"GCP_VM_SERVICE_ACCOUNT": "x@developer.gserviceaccount.com"}, "cannot tell the project"),
    ({"GCP_VM_CREDENTIAL_FILE": "/nonexistent"}, "credentialFile of authentication 'vms' is not readable"),
])
def test_refuses_what_it_cannot_run_with_before_it_starts_the_broker(env, message):
    run = Run(**env)
    with pytest.raises(Die) as e:
        plugin.start(run)
    assert message in str(e.value) and run.asked == []


def fails(run) -> str:
    with pytest.raises(Die) as e:
        plugin.start(run)
    return str(e.value)


def test_VM_117_a_broker_that_exits_as_it_starts_stops_the_run_with_its_log_and_its_last_lines():
    run = Run()
    run.serves, run.state, run.exit, run.printed = False, "ended", 2, "Traceback: what it could not log"
    said = fails(run)
    assert "the broker exited during startup (status 2)" in said and "Compute Engine is not reachable" in said and "what it could not log" in said
    run.exits[0]()
    assert run.entries == {}  # its exit hook runs all the same (SEC-73)


def test_VM_117_one_that_says_nothing_stops_the_run_naming_its_port(monkeypatch):
    monkeypatch.setattr(plugin, "READY", 0.1)
    run = Run()
    run.serves = False
    assert f"the broker did not answer on its port {plugin.PORT} in 0.1 s" in fails(run)


def test_that_a_broker_of_before_served_says_nothing_of_this_one(monkeypatch):
    monkeypatch.setattr(plugin, "READY", 0.1)
    run = Run()
    run.serves, run.entries[("run", "broker.log")] = False, "INFO gcp-vm: serving abc123's VM\n"
    assert "did not answer" in fails(run)


def test_LOG_25_a_broker_that_exits_after_it_serves_is_logged_and_its_user_warned(started, capfd):
    """Its exit status and last 5 lines in broker.log; LOG-05: the run's user warned; what it said of itself removed, with which its chip goes (VM-72) and its VM is
    another broker's to delete (VM-83)."""
    run = started()
    run.printed = "\n".join(f"line {n}." for n in range(9))
    run.ends(137)
    said = []
    assert until(lambda: said.append(capfd.readouterr().err) or "⚠️  gcp-vm: the broker exited (status 137)" in "".join(said), 10)
    log = run.entries[("run", "broker.log")]
    assert " INFO gcp-vm: run abc123: the broker failed (exit 137)" in log and "line 4." in log and "line 3." not in log
    assert ("run", "broker.json") not in run.entries and ("plugin", "brokers/abc123") not in run.entries


@pytest.mark.parametrize("how", ["with status 0", "its container is gone", "the run is closed"])
def test_a_broker_that_ends_with_the_session_is_no_news(started, capfd, how):
    run = started()
    run.away = Error("refused") if how == "the run is closed" else None
    if how == "with status 0":
        run.ends(0)
        assert until(lambda: ("run", "broker.json") not in run.entries, 10)
    elif how == "its container is gone":
        run.state = None
    assert until(lambda: "broker" not in [t.name for t in plugin.threading.enumerate()], 10)
    assert "the broker exited" not in capfd.readouterr().err and "failed" not in run.entries[("run", "broker.log")]


def test_a_sandbox_service_that_is_away_is_no_end_of_the_broker(started, capfd):
    run = started()
    run.away = Error("failed")
    plugin.time.sleep(0.2)
    assert "broker" in [t.name for t in plugin.threading.enumerate()] and ("run", "broker.json") in run.entries and "exited" not in capfd.readouterr().err


def test_SEC_73_the_exit_hook_removes_the_runs_entries_once_the_broker_which_writes_them_is_gone(started):
    run = started()
    [stop] = run.exits
    hook = plugin.threading.Thread(target=stop, daemon=True)
    hook.start()
    hook.join(0.2)
    assert hook.is_alive() and ("run", "agent_ed25519") in run.entries
    run.state = None
    hook.join(10)
    assert not hook.is_alive() and run.entries == {}


def test_the_exit_hook_waits_for_one_that_hangs_no_longer_than_it_has(started, monkeypatch):
    monkeypatch.setattr(plugin, "ENDS", 0.1)
    run = started()
    run.exits[0]()
    assert run.entries == {}


def test_where_the_vms_run_is_the_groups_and_what_vm_the_projects(sb, started):
    """auth, vmAuth, region, project and network are set once for a project group; the switch and the
    VM's size per project. Each authentication's service account fills the stage's variable."""
    reader = "reader@p.iam.gserviceaccount.com"
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"vms": {"type": "gcp-service-account", "serviceAccount": SA},
                                "reader": {"type": "gcp-service-account", "serviceAccount": reader}}))
    auth.chmod(0o600)
    project = sb.config({"plugins": {"gcp-vm": {"enabled": True, "auth": "vms", "vmAuth": "reader",
                                                "region": fake.REGION, "machineType": "n2-standard-8"}}})
    group = json.loads((sb.tmp / "groups" / "test.json").read_text())
    assert group["plugins"]["gcp-vm"] == {"auth": "vms", "vmAuth": "reader", "region": fake.REGION}
    assert json.loads(project.read_text())["plugins"]["gcp-vm"] == {"enabled": True, "machineType": "n2-standard-8"}
    # run.sh fills the authentication's fields in (the driver interface's auth.py), then sources the stage.
    env = {"SANDBOX_SETTINGS_DIR": str(sb.tmp), "GCP_VM_AUTH": "vms", "GCP_VM_VM_AUTH": "reader"}
    host_auth.apply_auth(env, [("gcp-vm", json.loads((REPO / "plugins/gcp-vm/plugin.json").read_text())["settings"])])
    assert env["GCP_VM_SERVICE_ACCOUNT"] == SA and env["GCP_VM_SERVICE_ACCOUNT_VM"] == reader
    assert env["GCP_VM_CREDENTIAL_FILE"] == f"{sb.tmp}/auth-files/vms/credential"  # USR-12: the plan has it there
    run = started(**{**env, "GCP_VM_CREDENTIAL_FILE": __file__})
    assert option(run, "--service-account") == SA and option(run, "--vm-service-account") == reader


def test_the_source_shows_no_chip_of_a_run_whose_broker_no_longer_runs():
    """VM-72, DATA-13: a run's entry items shown while the run is open and has a broker (its entry broker.json); not one whose
    entry is gone (the broker ended), nor of a run that is closed (its process killed, the broker's removal of the chip
    refused), or that the service does not say is open. Entries that are not ours to read are left out."""
    chip = lambda run: json.dumps([{"run_id": run}, "not an item"])  # noqa: E731
    entries = {"a-1": {"items": chip("a"), "broker.json": "{}"}, "b-1": {"items": chip("b")},
               "c-1": {"items": chip("c"), "broker.json": "{}"}, "d-1": {"broker.json": "{}"},
               "e-1": {"items": "not json", "broker.json": "{}"}, "f-1": {"items": "{}", "broker.json": "{}"},
               "g-1": {"items": chip("g"), "broker.json": "{}"}}
    data = types.SimpleNamespace(list=lambda scope: {r: sorted(e) for r, e in entries.items()},
                           get=lambda scope, key, run=None: entries[run].get(key),
                           runs=lambda: {run: run != "c-1" for run in entries if run != "g-1"})
    assert plugin.vms(types.SimpleNamespace(data=data)) == {"live": [{"run_id": "a"}]}
