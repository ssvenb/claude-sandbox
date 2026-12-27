"""plugins/upstream-proxy/plugin.py: the project's routes, served by the core credential proxy
(src/interfaces/service/host/credproxy.py) as a route set of the run's own (CPX-01, UPX-24), and what it
hands the sandbox."""
import importlib.util
import json
import subprocess

import pytest
from support.harness import REPO
from support.routes import served
from support.stages import handed

# --- upstream-proxy ------------------------------------------------------------------------

def test_its_description_says_how_the_agent_reaches_the_routes():
    """Through tunnels to the credential proxy (CPX-08): no socket is mounted."""
    said = json.loads((REPO / "plugins/upstream-proxy/plugin.json").read_text())["description"]
    assert "socket" not in said and "tunnels" in said


@pytest.fixture
def proxy_sb(sb, short_tmp):
    sb.env["TMPDIR"] = str(short_tmp)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # auth.json, and the sandbox's files sb.config writes (AUTH-01)
    return sb


AT = "/run/credential-proxy/upstream-proxy"  # where a container finds which port is which route (CPX-08)


def its_routes(run) -> str:
    """That file as the sandbox is handed it, and nothing beside it."""
    assert [e.split(":")[1] for e in run.spec if not e.startswith("env:")] == [AT] and set(run.files[AT]) == {"routes"}
    return run.files[AT]["routes"].decode()


def routes(port=18080, **extra):
    return [{"name": "api", "port": port, "upstream": "http://192.0.2.1:9", **extra}]


def test_upstream_proxy_without_routes_does_nothing(proxy_sb):
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.spec == [] and "no routes configured" in run.out
    assert not (proxy_sb.home / ".local/state/claude-sandbox/credproxy").exists()  # nor is the run opened on the credential proxy


def test_upstream_proxy_routes_must_be_a_list(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": {"name": "api"}}}})
    proxy_sb.plugin("upstream-proxy").dies("must be an array")


def test_upstream_proxy_has_its_routes_served_and_hands_over_only_which_they_are_and_env(proxy_sb):
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(
        auth={"credential": "api"},
        containerEnv={"API_URL": "http://127.0.0.1:18080", "FROM_HOST": "${HOST_ONLY}", "MISSING": "x${NOPE}y"},
        credentialEnv=["API_KEY"])}}})
    seen = []
    run = proxy_sb.plugin("upstream-proxy", during=lambda stage: seen.extend(served(proxy_sb.home)), HOST_ONLY="h").ok()
    assert [name for _, name in seen] == ["upstream-proxy"] and its_routes(run) == "18080 api 1\n"
    assert run.env == {"API_URL": "http://127.0.0.1:18080",
                       "FROM_HOST": "h", "MISSING": "xy", "API_KEY": "proxied-on-the-host"}
    assert not any("hunter2" in a for a in run.spec)
    assert served(proxy_sb.home) == {}  # the run's end stops its route set


def test_upstream_proxy_reads_a_routes_named_credential_itself(proxy_sb):
    """auth.credential: the proxy is handed the authentications file and checks the entry at
    startup; the key never reaches run.sh's stage or the container."""
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"openai": {"type": "api-key", "key": "sk-hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "openai"})}}})
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.env == {} and its_routes(run) == "18080 api 1\n"
    assert not any("hunter2" in a for a in run.spec)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "nobody"})}}})
    died = proxy_sb.plugin("upstream-proxy").dies("route 'api': auth.credential 'nobody'")
    assert "has no authentication of that name" in died.err and "Traceback" not in died.err


def test_upstream_proxy_runs_each_get_a_route_set_of_their_own(proxy_sb):
    """UPX-24: a run of the project while another still goes, with the same routes: its own route set."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    seen = {}

    def second(stage):
        proxy_sb.plugin("upstream-proxy", RUN_ID="def456", during=lambda stage: seen.update(served(proxy_sb.home))).ok()
        seen["then"] = served(proxy_sb.home)
    proxy_sb.plugin("upstream-proxy", during=second).ok()
    then = seen.pop("then")
    assert [(run[:6], name) for run, name in sorted(seen)] == [("abc123", "upstream-proxy"), ("def456", "upstream-proxy")]
    assert [run[:6] for run, _ in then] == ["abc123"]  # the end of the one leaves the other's


def test_upstream_proxy_reports_routes_that_cannot_be_served(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(allowMethods=[])}}})
    proxy_sb.plugin("upstream-proxy").dies("the routes cannot be served")


def test_upstream_proxy_hands_each_container_only_its_own_routes(proxy_sb):
    """containers: the sandbox is told of its routes alone, and gets their env alone, and a sibling (the
    demo) through sibling_pass those of its own — two routes may share a port, one per side."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": [
        {"name": "shared", "port": 18081, "upstream": "http://192.0.2.1:9", "containerEnv": {"S": "1"}},
        {"name": "agent", "port": 18080, "upstream": "http://192.0.2.1:9", "containers": "sandbox",
         "containerEnv": {"API_URL": "agent"}, "credentialEnv": ["AGENT_KEY"]},
        {"name": "demo", "port": 18080, "upstream": "http://192.0.2.1:9", "containers": "siblings",
         "containerEnv": {"API_URL": "demo"}, "credentialEnv": ["DEMO_KEY"]}]}}})
    siblings = {}

    def during(stage):
        siblings.update(spec=stage.spec.spec_of("upstream-proxy"))
        siblings.update(files=handed(siblings["spec"], stage.env))
    run = proxy_sb.plugin("upstream-proxy", during=during).ok()
    assert its_routes(run) == "18081 shared 1\n18080 agent 1\n"
    assert run.env == {"S": "1", "API_URL": "agent",
                       "AGENT_KEY": "proxied-on-the-host"}
    assert siblings["files"] == {AT: {"routes": b"18081 shared 1\n18080 demo 1\n"}}
    assert [e for e in siblings["spec"] if not e.startswith("secret:")] == ["env:S=1", "env:API_URL=demo", "env:DEMO_KEY=proxied-on-the-host"]


def took(stage):
    """What a sibling takes of upstream-proxy (plugin_spec), counted."""
    print(f"took {len(stage.spec.spec_of('upstream-proxy'))}")


def test_upstream_proxy_without_routes_for_a_container_hands_it_nothing(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(containers="siblings")}}})
    run = proxy_sb.plugin("upstream-proxy", during=took).ok()
    assert run.spec == [] and "took 1" in run.out
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(containers="sandbox")}}})
    run = proxy_sb.plugin("upstream-proxy", during=took).ok()
    assert len(run.spec) == 1 and "took 0" in run.out


def test_upstream_proxy_takes_a_routes_credential_methods_and_paths(proxy_sb):
    """A route is started as it is: what it says of a credential, methods and paths is what the
    proxy enforces."""
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(
        auth={"credential": "api", "header": "x-api-key"}, allowMethods=["GET"], allowPaths=["/v1/"])}}})
    run = proxy_sb.plugin("upstream-proxy", during=lambda stage: print(json.dumps([*served(proxy_sb.home).values()])),
                          SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert json.loads(run.out.splitlines()[-1]) == [[{"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9",
                                                     "auth": {"credential": "api", "header": "x-api-key"},
                                                     "allowMethods": ["GET"], "allowPaths": ["/v1/"]}]]
    assert run.env == {}


def test_upstream_proxy_refuses_a_project_file_that_still_holds_grants(proxy_sb):
    """Grants used to carry a route's credential and allowlists. Started without them, a route
    would relay every method and path with no credential: the start fails and says where they go."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(),
                                                    "grants": [{"route": "api", "allowMethods": ["GET"]}]}}})
    proxy_sb.plugin("upstream-proxy").dies("grants are gone")
    assert served(proxy_sb.home) == {}


@pytest.mark.parametrize("auth", [
    {"provider": "agents/claude/host/credentials.py", "options": {"source": "login", "credentials": "/x"}},
    {"credential": "api", "options": {}}, "a key"])
def test_upstream_proxy_refuses_a_route_whose_auth_is_more_than_a_credential(proxy_sb, auth):
    """A provider is code the proxy runs on this machine: an agent's or a plugin's to name, never a
    project file's."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth=auth)}}})
    proxy_sb.plugin("upstream-proxy").dies("holds only credential, header and accessBoundary")
    assert served(proxy_sb.home) == {}


@pytest.mark.parametrize("route", ["api", {"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9", "auth": []}])
def test_upstream_proxy_refuses_a_route_that_is_not_an_object_or_whose_auth_is_not(proxy_sb, route):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": [route]}}})
    proxy_sb.plugin("upstream-proxy").dies("holds only credential, header and accessBoundary")
    assert served(proxy_sb.home) == {}


@pytest.mark.parametrize("route", [
    '{"name": "api", "port": 18080, "upstream": "https://é.example/${X}", "auth": false, '
    '"containerEnv": {"A": "1 2", "B": "\\t\\"q\\"", "DEL": "x\\u007fy", "RAW": "x\u007fy"}, "maxBodyBytes": 1000}',
    '{"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9", "maxBodyBytes": 1.000, "z": 1E+3, "e": 1e-2}'])
def test_upstream_proxy_hands_the_proxy_the_routes_as_jq_writes_them(route):
    """The proxy is keyed on the routes' text, which a project's runs share it by: the very text
    jq -c writes over PROJECT_CONFIG_JSON, U+007F escaped and
    number literals kept as jq 1.7 keeps them, not Python's rewriting of them."""
    upstream = importlib.util.spec_from_file_location("upstream_proxy_plugin", REPO / "plugins/upstream-proxy/plugin.py")
    module = importlib.util.module_from_spec(upstream)
    upstream.loader.exec_module(module)
    config = '{"plugins": {"upstream-proxy": {"routes": [' + route + ']}}}'
    served = []
    run = type("Run", (), {"env": {"PROJECT_CONFIG_JSON": config},
                           "config": lambda self, f, d=None: json.loads(config)["plugins"]["upstream-proxy"].get(f.lstrip("."), d),
                           "credential_proxy_serve": lambda self, name, routes: served.append((name, routes)),
                           "die": lambda self, m: pytest.fail(m)})()
    module.start(run)
    jq = subprocess.run(["jq", "-c", "--arg", "p", "upstream-proxy", "(.plugins[$p] // {}) | (.routes)"],
                        input=config, capture_output=True, text=True, check=True)
    assert served == [("upstream-proxy", jq.stdout.removesuffix("\n"))]
    assert served[0][1] != json.dumps(json.loads(config)["plugins"]["upstream-proxy"]["routes"],
                                      ensure_ascii=False, separators=(",", ":"))  # where Python's own would differ
