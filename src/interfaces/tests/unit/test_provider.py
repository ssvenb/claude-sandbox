"""src/interfaces/service/host/provider.py: what a route's provider is given and run with (CPX-03, UPX-29, AGS-13), the agent service stood in for."""
import json
import os

import pytest

from interfaces.service.host import provider
from interfaces.service.host.client import TOKEN_VARIABLE

CODE = '''
class Provider:
    def __init__(self, options, core):
        self.options, self.core = options, core
        assert core.in_job or not options.get("job")
    def headers(self):
        entry = self.core.credential(self.options["credential"], ("api-key",), {"api-key": ["key"]})
        return {"Authorization": entry["key"]}
    def reuse(self):
        return self.options.get("reuse")
def provider(options, core):
    return Provider(options, core)
'''


class Stream:
    def __init__(self, service, first):
        self.service, self.first = service, first

    def close(self):
        self.service.log.append("let go")


class Service:
    """AgentService, stood in for: .log what it was asked, whose token it was given."""
    log: list = []

    def __init__(self, token, env):
        self.log.append(token)

    def login_lock(self, path):
        self.log.append(("lock", path))
        return Stream(self, {"file": "{}", "version": "v1", "fixed": None})

    def agent_login_put(self, path, key, value, entry):
        self.log.append(("put", path, key, value, entry))
        return {"version": "v2"}


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr("interfaces.service.host.agent.AgentService", Service)
    monkeypatch.setattr(Service, "log", [])
    monkeypatch.setenv(TOKEN_VARIABLE, "agent:a@r.sig")
    for name in ("AUTH_FILE", "GIVEN", "login", "in_job"):  # provide() is one job's process
        monkeypatch.setattr(provider, name, getattr(provider, name))
    return Service


@pytest.fixture
def code(tmp_path, monkeypatch):
    monkeypatch.setattr(provider.proxy, "PROVIDER_ROOTS", (f"{os.path.realpath(tmp_path)}/",))
    (tmp_path / "provider.py").write_text(CODE)
    return str(tmp_path / "provider.py")


@pytest.mark.parametrize("reuse, said", [(None, {}), ({"seconds": 5, "files": {"/f": [1]}}, {"reuse": 5, "files": {"/f": [1]}}),
                                         ({"seconds": 5, "files": ["/f"]}, {"reuse": 5, "files": ["/f"]}), ({"seconds": 5}, {"reuse": 5, "files": {}})])
def test_UPX_29_a_provider_has_the_entry_its_job_was_given_not_the_plans(service, code, monkeypatch, tmp_path, reuse, said):
    (tmp_path / "auth.json").write_text(json.dumps({"k": {"type": "api-key", "key": "the plan's"}}))
    (tmp_path / "auth.json").chmod(0o600)
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    options = {"credential": "k", "job": True, "reuse": reuse}
    assert provider.provide(code, options, {"entry": {"type": "api-key", "key": "now"}}) == {"headers": {"Authorization": "now"}, **said}
    assert provider.provide(code, options) == {"headers": {"Authorization": "the plan's"}, **said}


def test_what_the_entry_it_was_given_lacks_is_refused_as_that_of_the_file(service, code):
    with pytest.raises(ValueError, match="'k' is a claude-token; a route takes an api-key"):
        provider.provide(code, {"credential": "k"}, {"entry": {"type": "claude-token"}})


def test_AGS_13_a_login_is_the_agent_services_as_the_caller_this_job_is(service):
    with provider.Login("/home/.claude/l.json") as held:
        assert (held.text, held.version, held.fixed) == ("{}", "v1", None)
        held.put("key", {"a": 1}, "entry")
        assert held.version == "v2"
    assert service.log == ["agent:a@r.sig", ("lock", "/home/.claude/l.json"), ("put", "/home/.claude/l.json", "key", {"a": 1}, "entry"), "let go"]
    service.log.clear()
    assert provider.read_login("/l") == ("{}", "v1") and service.log[-1] == "let go"


@pytest.mark.parametrize("token", ["agent:a@r.other", None])
def test_a_program_that_a_hook_starts_has_its_token_on_a_descriptor(service, monkeypatch, token):
    monkeypatch.setattr(provider, "login", None)
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", "/plan/settings")
    fd = None
    if token:
        fd, w = os.pipe()
        os.write(w, token.encode())
        os.close(w)
    provider.for_a_hook(fd)
    assert provider.AUTH_FILE == "/plan/settings/auth.json" and (provider.login is provider.Login) is (token is not None)
    if token:
        provider.login("/l")
        assert service.log[0] == token
        with pytest.raises(OSError):
            os.fstat(fd)
