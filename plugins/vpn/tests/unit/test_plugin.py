"""plugins/vpn/plugin.py: the services listed (their types), the authentication file and the entry
each service's auth names, the tun device, and each service started after all were checked."""
import json
import re

import pytest
from support.harness import load

vpn = load("plugins/vpn/plugin.py")


def auth_file(sb, entries: dict, mode: int = 0o600) -> str:
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(mode)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)
    return str(path)


class Died(Exception):
    pass


class Run:
    tun = True  # whether the runtime's host has a tun device

    def __init__(self, env, config):
        self.env, self._config, self.spec = env, config, []

    def config(self, filter=".", default=None):
        value = self._config.get(filter.lstrip("."))
        return default if value is None else value

    def die(self, message):
        raise Died(message)

    def runtime(self, op):
        assert op == "runtime.info"
        return {"tun": self.tun}

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")


class Service:
    """A stand-in service module: what check() and start() were handed, in order."""

    def __init__(self, kind, log, fail=None):
        self.kind, self.log, self.fail = kind, log, fail

    def check(self, run, service, name, entry):
        self.log.append(("check", self.kind, name))
        if self.fail == "check":
            raise ValueError(f"{self.kind} check failed")
        return {"service": service}

    def start(self, run, checked):
        self.log.append(("start", self.kind))
        if self.fail == "start":
            raise ValueError(f"{self.kind} start failed")


@pytest.fixture
def services(sb, monkeypatch):
    """start(run) with .services `listed`, stand-in service modules (`fail`: {kind: "check"|"start"})
    and a tun device: (its Run, what the services were asked)."""
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "k"}, "thm": {"type": "anyconnect-password",
                                                                     "username": "u", "password": "p"}})

    def run(listed, fail=None):
        log = []
        monkeypatch.setattr(vpn, "SERVICES", {k: Service(k, log, (fail or {}).get(k)) for k in ("netbird", "anyconnect")})
        r = Run(dict(sb.env), {"services": listed})
        try:
            vpn.start(r)
        except Died as e:
            return r, log, str(e)
        return r, log, None
    return run


NB = {"type": "netbird", "auth": "nb"}
AC = {"type": "anyconnect", "auth": "thm"}


# --- the services ----------------------------------------------------------------------------

def test_every_service_is_checked_before_any_is_started_each_in_the_order_listed(services):
    run, log, died = services([AC, NB])
    assert died is None
    assert log == [("check", "anyconnect", "thm"), ("check", "netbird", "nb"), ("start", "anyconnect"), ("start", "netbird")]
    assert run.spec == ["feature:tun", "env:VPN_SERVICES=anyconnect netbird"]


def test_a_service_failing_its_check_starts_none(services):
    _, log, died = services([NB, AC], fail={"anyconnect": "check"})
    assert died == "anyconnect check failed"
    assert not [e for e in log if e[0] == "start"]


def test_a_service_failing_to_start_stops_the_run(services):
    _, _, died = services([NB], fail={"netbird": "start"})
    assert died == "netbird start failed"


@pytest.mark.parametrize("listed, message", [
    ([{"type": "wireguard"}], "entry 1 of .* has the type \"wireguard\""),
    ([NB, {"type": "openvpn"}], "entry 2 of .* has the type \"openvpn\""),
    ([{"auth": "nb"}], "entry 1 of .* has the type null"),
    ([NB, NB], "entry 2 of .* has the type 'netbird', as entry 1 has"),
    ([AC, NB, AC], "entry 3 of .* has the type 'anyconnect', as entry 1 has"),
    (["netbird"], "entry 1 of .* is not an object"),
    ({"type": "netbird"}, "must be a list of services"),
])
def test_VPN_03_an_unknown_or_repeated_type_stops_the_run_naming_the_entry(services, listed, message):
    _, log, died = services(listed)
    assert re.search(message, died), died
    assert not log


@pytest.mark.parametrize("listed", [None, [], ""])
def test_no_services_hand_nothing(services, listed):
    run, log, died = services(listed)
    assert (run.spec, log, died) == ([], [], None)


@pytest.mark.parametrize("service, message", [
    ({"type": "netbird", "auth": "thm"}, "the netbird service's auth 'thm' in .* is a anyconnect-password, not a netbird-pat or netbird-setup-key"),
    ({"type": "anyconnect", "auth": "nb"}, "the anyconnect service's auth 'nb' in .* is a netbird-pat, not a anyconnect-password"),
    ({"type": "anyconnect", "auth": "nobody"}, "the anyconnect service's auth 'nobody': no authentication 'nobody'"),
    ({"type": "netbird"}, "the netbird service .* names no authentication"),
    ({"type": "netbird", "auth": 7}, "the netbird service .* names no authentication in its auth \\(7\\)"),
])
def test_VPN_04_an_auth_of_no_entry_or_of_another_type_stops_the_run_naming_service_and_auth(services, service, message):
    _, log, died = services([service])
    assert re.search(message, died), died
    assert not log


def test_VPN_06_no_tun_device_stops_the_run_naming_it(services, monkeypatch):
    """The runtime's host's (RTM-05), never one looked for here."""
    monkeypatch.setattr(Run, "tun", False)
    _, log, died = services([NB])
    assert died == "the vpn plugin needs /dev/net/tun on the host (load the 'tun' kernel module)."
    assert not log


# --- the authentication file -----------------------------------------------------------------

def test_AUTH_19_reads_auth_json_in_the_settings_directory_not_SANDBOX_AUTH_FILE(sb):
    """AUTH-02, AUTH-19: the file is auth.json in SANDBOX_SETTINGS_DIR; no other variable names it."""
    path = auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "from-the-settings-dir"}})
    decoy = sb.tmp / "decoy.json"
    decoy.write_text(json.dumps({"nb": {"type": "netbird-setup-key", "key": "decoy"}}))
    decoy.chmod(0o600)
    file, entries = vpn.read_auth({**sb.env, "SANDBOX_AUTH_FILE": str(decoy)})
    assert (file, entries["nb"]["key"]) == (path, "from-the-settings-dir")


def test_refuses_an_auth_file_others_can_read(sb):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "k"}}, mode=0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        vpn.read_auth(sb.env)


@pytest.mark.parametrize("text, message", [(None, "there are no authentications at"), ("{", "are not valid JSON"),
                                           ("[]", "are not valid JSON")])
def test_refuses_a_missing_or_broken_auth_file(sb, text, message):
    path = sb.tmp / "auth.json"
    if text is not None:
        path.write_text(text)
        path.chmod(0o600)
    with pytest.raises(ValueError, match=message):
        vpn.read_auth({**sb.env, "SANDBOX_SETTINGS_DIR": str(path.parent)})


def test_refuses_without_a_settings_dir_rather_than_falling_back_to_home(sb, tmp_path):
    home = tmp_path / "home"
    (home / ".config/claude-sandbox").mkdir(parents=True)
    fallback = home / ".config/claude-sandbox/auth.json"
    fallback.write_text(json.dumps({"nb": {"type": "netbird-pat", "key": "k"}}))
    fallback.chmod(0o600)
    env = {k: v for k, v in sb.env.items() if k != "SANDBOX_SETTINGS_DIR"}
    with pytest.raises(ValueError, match="SANDBOX_SETTINGS_DIR is not set"):
        vpn.read_auth({**env, "HOME": str(home)})


@pytest.mark.parametrize("entry, message", [
    ({"key": "x"}, "is a entry without a type, not a netbird-pat"),
    (False, "no authentication 'nb'"),
])
def test_refuses_an_entry_without_a_type_or_no_entry(entry, message):
    with pytest.raises(ValueError, match=message):
        vpn.auth_of({"type": "netbird", "auth": "nb"}, {"nb": entry}, "auth.json")

