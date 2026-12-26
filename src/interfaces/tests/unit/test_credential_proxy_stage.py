"""src/interfaces/service/host/credproxy.py: credential_proxy_serve, the core credential proxy any agent's
or plugin's host hook declares routes with. upstream-proxy's tests (plugins/upstream-proxy) cover
what a plugin's routes get; these, what is the core's own."""
import base64
import json
import os

import pytest

from interfaces.service.host import credproxy as serve
from interfaces.service.host.credproxy import Error
from interfaces.service.host.helpers import Helpers, Refused
from interfaces.driver.host.stage import Stage

ROUTE = {"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9", "containers": "sandbox"}


class Proxy:
    """The credential proxy's daemon, stood in for: each serve and stop it is asked, as whom; what
    serve answers (each kind of container's routes), or `refuse`."""

    def __init__(self):
        self.asked, self.refuse = [], None

    def __call__(self, token, env):
        proxy = self

        class Client:
            def serve(self, name, routes, env):
                proxy.asked.append(("serve", token, name, routes, env))
                if proxy.refuse:
                    raise proxy.refuse
                mine = {k: [{"name": r["name"], "port": r.get("port"), "brief": r.get("brief", True)} for r in routes
                            if (r.get("containers") or "both") in (k, "both")] for k in ("sandbox", "siblings")}
                return {k: v for k, v in mine.items() if v}

            def stop(self, name):
                proxy.asked.append(("stop", token, name))
        return Client()


@pytest.fixture
def proxy(monkeypatch):
    stood = Proxy()
    monkeypatch.setattr(serve, "CredentialProxy", stood)
    monkeypatch.setattr(serve, "token_of", lambda identity, env: f"{identity}.sig")
    return stood


@pytest.fixture
def files(stage):
    """What pass_files hands each container, in secrets s0, s1, … of the sandbox service's, stood in for: {the secret: (by which helper, its files)}."""
    kept = {}

    class Client:
        def pass_files(self, container_dir, files):
            return self._put("pass_files", files)

        def sibling_pass(self, helper=None, args=()):
            return self._put(f"sibling_pass {helper}", args[1]) if helper == "pass_files" else None

        def _put(self, how, files):
            kept[f"s{len(kept)}"] = (how, {n: base64.b64decode(d).decode() for n, d in files.items()})
            return f"s{len(kept) - 1}"

        def __getattr__(self, op):
            return lambda *args, **more: None
    stage.spec.remote = lambda helpers: Client()
    return kept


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


def test_an_agents_routes_are_served_as_its_route_set_and_reach_the_sandbox_with_placeholders(stage, proxy, files, capsys):
    """CPX-01: served by the credential proxy as the hook's agent of the run, with the run's
    environment (CPX-02); the sandbox gets the file of its routes and the placeholders (CPX-08), and no path of the host."""
    owner, h = agent(stage)
    route = {**ROUTE, "containerEnv": {"BASE": "http://127.0.0.1:18080"}, "credentialEnv": ["TOKEN"]}
    with owner:
        serve.credential_proxy_serve(h, "claude", [route])
    [(op, token, name, routes, env)] = proxy.asked
    assert (op, token, name, routes) == ("serve", "agent:claude@abc123-0000.sig", "claude", [route])
    assert env["RUN_ID"] == "abc123" and env["HOME"] == stage.env["HOME"]
    assert "🔒 claude: api (sandbox) proxied from the host" in capsys.readouterr().out
    assert files == {"s0": ("pass_files", {"routes": "18080 api 1\n"})}
    assert stage.spec.entries == ["secret:/run/credential-proxy/claude:s0",
                                  "env:BASE=http://127.0.0.1:18080", "env:TOKEN=proxied-on-the-host"]
    stage.finish()
    assert proxy.asked[-1] == ("stop", "agent:claude@abc123-0000.sig", "claude")  # the run's exit stops it


def test_a_plugins_routes_reach_a_sibling_on_their_own_not_as_a_copy(stage, proxy, files):
    """UPX-11: a file of its own for each kind, two routes on one port among them; a route without a port has none there either."""
    owner, h = plugin(stage)
    routes = [{**ROUTE, "containers": "both", "containerEnv": {"URL": "http://127.0.0.1:${PORT_OF}"}},
              {**ROUTE, "name": "demo", "port": 18082, "containers": "siblings", "brief": False, "credentialEnv": ["KEY"]},
              {**{k: v for k, v in ROUTE.items() if k != "port"}, "name": "portless", "containers": "siblings"},
              {**ROUTE, "name": "agents", "port": 18082}]
    with owner:
        h.env["PORT_OF"] = "18080"
        serve.credential_proxy_serve(h, "upstream-proxy", json.dumps(routes))
    assert files == {"s0": ("pass_files", {"routes": "18080 api 1\n18082 agents 1\n"}),
                     "s1": ("sibling_pass pass_files", {"routes": "18080 api 1\n18082 demo 0\n"})}
    assert stage.spec.entries == ["secret:/run/credential-proxy/upstream-proxy:s0",
                                  "env:URL=http://127.0.0.1:18080"]
    assert stage.spec.spec_of("upstream-proxy") == [
        "secret:/run/credential-proxy/upstream-proxy:s1",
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


def test_the_run_is_opened_on_the_credential_proxy_first_where_it_is_not_yet(stage, proxy, files):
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
