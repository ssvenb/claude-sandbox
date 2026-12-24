"""src/interfaces/service/host/credproxy.py: credential_proxy_serve, the core credential proxy any agent's
or plugin's host hook declares routes with. upstream-proxy's tests (plugins/upstream-proxy) cover
what a plugin's routes get; these, what is the core's own."""
import json
import os

import pytest

from interfaces.service.host import credproxy as serve
from interfaces.service.host.credproxy import Error
from interfaces.service.host.helpers import Helpers, Refused
from interfaces.driver.host.stage import Stage

ROUTE = {"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "sandbox"}


class Proxy:
    """The credential proxy's daemon, stood in for: each serve and stop it is asked, as whom; what
    serve answers (the route set's directories), or `refuse`."""

    def __init__(self, root):
        self.root, self.asked, self.refuse = root, [], None

    def __call__(self, token, env):
        proxy = self

        class Client:
            def serve(self, name, routes, env):
                proxy.asked.append(("serve", token, name, routes, env))
                if proxy.refuse:
                    raise proxy.refuse
                directory = proxy.root / f"{name}-0a0b0c0d"
                kinds = {r.get("containers") or "both" for r in routes}
                for k in ("sandbox", "siblings"):
                    (directory / k).mkdir(parents=True, exist_ok=True)
                return {"dir": str(directory),
                        **{k: str(directory / k) for k in ("sandbox", "siblings") if kinds & {k, "both"}}}

            def stop(self, name):
                proxy.asked.append(("stop", token, name))
        return Client()


@pytest.fixture
def proxy(monkeypatch, tmp_path):
    stood = Proxy(tmp_path / "credproxy")
    monkeypatch.setattr(serve, "CredentialProxy", stood)
    monkeypatch.setattr(serve, "token_of", lambda identity, env: f"{identity}.sig")
    return stood


@pytest.fixture
def stage(tmp_path):
    s = Stage({"PATH": os.environ["PATH"], "HOME": str(tmp_path), "RUN_ID": "abc123"})
    yield s
    s.finish()


class Owned(Helpers):
    def identity(self):
        return f"{self.who.split()[0].lower()}:{self.who.split(chr(39))[1]}@abc123-0000"


def agent(stage):
    """The agent's owner: no say over the run's other containers."""
    return stage.spec.own("claude", "Agent 'claude'", siblings=False), Owned(stage.spec, "Agent 'claude'", stage.env)


def plugin(stage, name="upstream-proxy"):
    return stage.spec.own(name, f"Plugin '{name}'"), Owned(stage.spec, f"Plugin '{name}'", stage.env)


def test_an_agents_routes_are_served_as_its_route_set_and_reach_the_sandbox_with_placeholders(stage, proxy, capsys):
    """CPX-01: served by the credential proxy as the hook's agent of the run, with the run's
    environment (CPX-02); the sandbox gets the route set's socket directory and the placeholders."""
    owner, h = agent(stage)
    route = {**ROUTE, "containerEnv": {"BASE": "http://127.0.0.1:18080"}, "credentialEnv": ["TOKEN"]}
    with owner:
        directory = serve.credential_proxy_serve(h, "claude", [route])
    [(op, token, name, routes, env)] = proxy.asked
    assert (op, token, name, routes) == ("serve", "agent:claude@abc123-0000.sig", "claude", [route])
    assert env["RUN_ID"] == "abc123" and env["HOME"] == stage.env["HOME"]
    assert "🔒 claude: api (sandbox) proxied from the host" in capsys.readouterr().out
    assert stage.spec.entries == [f"mount:ro:/run/credential-proxy/claude:{directory}/sandbox",
                                  "env:BASE=http://127.0.0.1:18080", "env:TOKEN=proxied-on-the-host"]
    stage.finish()
    assert proxy.asked[-1] == ("stop", "agent:claude@abc123-0000.sig", "claude")  # the run's exit stops it


def test_a_plugins_routes_reach_a_sibling_on_their_own_not_as_a_copy(stage, proxy):
    owner, h = plugin(stage)
    routes = [{**ROUTE, "containers": "both", "containerEnv": {"URL": "http://127.0.0.1:${PORT_OF}"}},
              {**ROUTE, "name": "demo", "port": 18082, "containers": "siblings", "credentialEnv": ["KEY"]}]
    with owner:
        h.env["PORT_OF"] = "18080"
        directory = serve.credential_proxy_serve(h, "upstream-proxy", json.dumps(routes))
    assert stage.spec.entries == [f"mount:ro:/run/credential-proxy/upstream-proxy:{directory}/sandbox",
                                  "env:URL=http://127.0.0.1:18080"]
    assert stage.spec.spec_of("upstream-proxy") == [
        f"mount:ro:/run/credential-proxy/upstream-proxy:{directory}/siblings",
        "env:URL=http://127.0.0.1:18080", "env:KEY=proxied-on-the-host"]


def test_an_agents_routes_reach_no_other_container(stage, proxy):
    """Siblings take a plugin's routes through sibling_pass; an agent's host stage has none."""
    for containers in ("both", "siblings", None):
        route = {**ROUTE, "containers": containers} if containers else {k: v for k, v in ROUTE.items() if k != "containers"}
        owner, h = agent(stage)
        with owner, pytest.raises(Refused, match="Agent 'claude': only a plugin's routes reach the run's other containers"):
            serve.credential_proxy_serve(h, "claude", [route])
    assert proxy.asked == []


@pytest.mark.parametrize("instance, routes, message", [
    ("Claude", [ROUTE], "is not a credential proxy's name"),
    ("../x", [ROUTE], "is not a credential proxy's name"),
    ("claude", [], "takes a non-empty JSON array of routes"),
    ("claude", {"name": "api"}, "takes a non-empty JSON array of routes"),
    ("claude", "not json", "takes a non-empty JSON array of routes"),
    ("claude", ["api"], "takes a non-empty JSON array of routes"),
])
def test_what_is_not_a_proxy_is_refused(stage, proxy, instance, routes, message):
    owner, h = plugin(stage)
    with owner, pytest.raises(Refused, match=message):
        serve.credential_proxy_serve(h, instance, routes)
    assert proxy.asked == []


def test_routes_whose_credential_cannot_be_used_stop_the_run_before_they_are_served(stage, proxy, tmp_path):
    """UPX-08: taken as the proxy takes them, with the run's environment, before `serve`."""
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"k": {"type": "api-key"}}))
    auth.chmod(0o600)
    stage.env["SANDBOX_SETTINGS_DIR"] = str(tmp_path)
    owner, h = plugin(stage)
    with owner, pytest.raises(Refused, match="(?s)Plugin 'upstream-proxy': the routes cannot be served.*auth.credential 'k' lacks key"):
        serve.credential_proxy_serve(h, "upstream-proxy", [{**ROUTE, "auth": {"credential": "k"}}])
    assert proxy.asked == []


def test_a_provider_that_is_no_agents_or_plugins_stops_the_run(stage, proxy):
    owner, h = agent(stage)
    with owner, pytest.raises(Refused, match="(?s)Agent 'claude': the routes cannot be served.*is not a provider"):
        serve.credential_proxy_serve(h, "claude", [{**ROUTE, "auth": {"provider": "/etc/passwd"}}])
    assert proxy.asked == []


def test_what_the_credential_proxy_refuses_stops_the_run_saying_why(stage, proxy):
    proxy.refuse = Error("refused", "plugin:upstream-proxy@abc123-0000 may not call serve: its run is not open")
    owner, h = plugin(stage)
    with owner, pytest.raises(Refused, match="Plugin 'upstream-proxy': the credential proxy: .*its run is not open"):
        serve.credential_proxy_serve(h, "upstream-proxy", [ROUTE])
    assert stage.spec.entries == []


def test_the_run_is_opened_on_the_credential_proxy_first_where_it_is_not_yet(stage, proxy):
    opened = []
    stage.spec.state[serve.OPEN] = lambda: opened.append(len(proxy.asked))
    owner, h = plugin(stage)
    with owner:
        serve.credential_proxy_serve(h, "upstream-proxy", [ROUTE])
    assert opened == [0] and [a[0] for a in proxy.asked] == ["serve"]


@pytest.mark.parametrize("value, expanded", [
    ("http://${HOST}:${PORT}/x", "http://h:1/x"),
    ("${UNSET}-x", "-x"),
    ("plain", "plain"),
    ("open ${HOST", "open HOST"),  # no `}`: kept, but its `${`
    ("$HOST {HOST}", "$HOST {HOST}"),
])
def test_a_container_env_value_takes_the_runs_variables(value, expanded):
    assert serve.expand(value, {"HOST": "h", "PORT": "1"}) == expanded
