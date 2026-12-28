"""Acceptance tests of REQUIREMENTS.md › Services › The credential proxy (CPX-01..CPX-05), the
route sets of a plugin as they are the credential proxy's, and the
service-wide requirements as they hold of it (SVC-02, SVC-41; SECURITY.md's SEC-81).

The credential proxy's daemon is started as its container starts it (src/services/credproxy/service.json's
command), in a checkout of the test's own (acceptance/checkout.py: a plugin `prov` and an agent `mine`
whose provider.py the routes name), and spoken to at its address as any client would
(acceptance/credproxy.py): a run opened by the driver (`open_run`), its route set served by a plugin or
the agent of the run (`serve` {name, routes, env}) and stopped (`stop` {name}); then HTTP requests on its
routes, each over a tunnel of the run's agent's container (CPX-07), to upstreams and an HTTP proxy of the test's.
The tunnels themselves, and whose a route is: test_tunnels.py.

A provider is a route's `auth.provider` (a .py file of an agent's or a plugin's, with `auth.options`),
as today's routes name it: `provider(options, core)` returning what has `headers()`. The test's provider
logs, as JSON lines in the file its options name, each time its module is loaded, `provider` is called
and `headers` asked: its process, its session and the caller its token names."""
import json
import os
import time
from pathlib import Path

import pytest

from acceptance.credproxy import (Upstream, call, close_run, declared, missing, ok, open_run, request, serve, served)
from acceptance import entered, services
from acceptance.services import CREDPROXY, EXECUTOR, SANDBOX, Daemon, Processes, RunsExecutor, UsersExecutor, has_executor, holds, manifest, stand_in_docker, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"

PROVIDER = '''
import json, os, sys, time

def _chain():
    found, pid = [], os.getpid()
    while pid > 1:
        found.append(pid)
        pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    return found

def _log(options, what):
    tok = os.environ.get("SANDBOX_SERVICE_TOKEN", "")
    with open(options["log"], "a") as f:
        f.write(json.dumps({"what": what, "pid": os.getpid(), "sid": os.getsid(0), "chain": _chain(),
                            "caller": tok.rsplit(".", 1)[0] if tok else None}) + "\\n")

def _mode(options):
    try:
        return open(options["mode"]).read().strip()
    except OSError:
        return "ok"

_LOADED = True

def provider(options, core):
    _log(options, "load")
    class Headers:
        def headers(self):
            _log(options, "headers")
            mode = _mode(options)
            if mode == "fail":
                raise RuntimeError("the provider broke")
            if mode == "said":
                raise RuntimeError("Your login lapsed: sign in again on the dashboard")
            if mode == "slow":
                time.sleep(120)
            if options.get("credential"):
                return {"Authorization": "Bearer " + core.credential(options["credential"], ("an-agent-token",), {"an-agent-token": ["token"]})["token"]}
            return {"Authorization": "Bearer from-provider"}

        def reuse(self):
            return {"seconds": 3000, "files": {}} if options.get("credential") else None
    return Headers()
'''


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """A checkout of the test's own: a plugin `prov` and an agent `mine`, each with provider.py."""
    from acceptance.checkout import stood_in
    copy = stood_in(tmp_path_factory.mktemp("credproxy") / "checkout")
    copy.plugin("prov", {"priority": 50, "scope": "project", "authTypes": {
        "api-key": {"required": ["key"], "optional": [], "secrets": ["key"]},
        "oauth2-client": {"required": ["tokenUrl", "clientId", "clientSecret"], "optional": ["audience"], "secrets": ["clientSecret"]}}}, "def register(api):\n    pass\n")
    (copy.plugins / "prov" / "provider.py").write_text(PROVIDER)
    mine = copy.agents / "mine"
    mine.mkdir()
    (mine / "provider.py").write_text(PROVIDER)
    return copy


@pytest.fixture
def proxyd(home, tree):
    """The credential proxy's daemon in `home`, of the checkout `tree`, with only PATH and HOME (and
    what a test adds with `.start(**extra)` again); not started where it has no service.json."""
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0], root=tree.root)
    if manifest(CREDPROXY[0], tree.root) is not None:
        d.start()
    yield d
    d.stop()


@pytest.fixture
def upstream():
    u = Upstream(b'{"from": "upstream"}')
    yield u
    u.close()


@pytest.fixture
def other_upstream():
    u = Upstream(b'{"from": "other"}')
    yield u
    u.close()


def up(d):
    assert d.proc is not None, missing()
    return d


def run_env(home, **more) -> dict:
    return {"HOME": str(home), "PATH": os.environ["PATH"], **more}


def route(name="api", upstream="http://upstream.test", **extra) -> dict:
    return {"name": name, "port": 18080, "upstream": upstream, "containers": "sandbox", **extra}


def opened(d, run=RUN, **env):
    open_run(up(d).home, run, run_env(d.home, **env))


def log_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# --- SVC-02, CPX-01: the daemon and its ops --------------------------------------------------------

def test_CPX_01_hello_offers_serve_and_stop_to_a_runs_plugins_and_agent_alone(proxyd):
    """CPX-01: the credential proxy's control is on the service interface: `serve` and `stop`, which a
    plugin or the agent of a run may call (credential_proxy_serve is both theirs), and no polling job
    or run's container; open_run and close_run the driver's alone (SVC-34)."""
    home = up(proxyd).home
    for op in ("serve", "stop"):
        callers = set(declared(home, CREDPROXY[1], op).get("callers") or [])
        assert callers == {"plugin", "agent"}, f"CPX-01: {op} callable by {sorted(callers)}"
    for op in ("open_run", "close_run"):
        assert declared(home, CREDPROXY[1], op).get("callers") == ["driver"], op


def test_CPX_01_UPX_24_a_runs_route_set_is_served_until_the_run_closes(proxyd, upstream):
    """CPX-01, SVC-31: the run closes (close_run, the driver's): its route set is no longer served, whose container is refused as one of a run
    that is not open; nor is it once the run is opened anew, which has served none."""
    opened(proxyd)
    home = proxyd.home
    door = served(home, f"plugin:prov@{RUN}", "a-set", [route(upstream=upstream.url)], run_env(home))["api"]
    assert request(door).status == 200
    close_run(home, RUN)
    assert door.ask().get("error", {}).get("kind") == "refused", f"CPX-01: {door.ask()}"
    opened(proxyd)
    assert door.ask().get("error", {}).get("kind") == "not_found", f"the run opened anew has the routes of before: {door.ask()}"


def test_CPX_01_a_caller_of_a_run_not_open_may_not_serve(proxyd, upstream):
    """CPX-01 (SVC-31): a plugin of a run that is not open on the credential proxy is refused `serve`,
    and nothing is served."""
    home = up(proxyd).home
    said, made = serve(home, "plugin:prov@0f0f0f-00000000", "a-set", [route(upstream=upstream.url)],
                       run_env(home))
    assert isinstance(said, dict) and said.get("error", {}).get("kind") == "refused", said
    assert not made, made


def test_UPX_24_two_runs_with_the_same_routes_each_get_a_route_set_of_their_own(proxyd, upstream):
    """two runs of the same project serve the same routes with the same environment: each gets
    a route set of its own, and a run stopping its set leaves the other's served."""
    home = proxyd.home
    opened(proxyd, RUN)
    opened(proxyd, OTHER)
    routes = [route(upstream=upstream.url)]
    a = served(home, f"plugin:prov@{RUN}", "a-set", routes, run_env(home))["api"]
    b = served(home, f"plugin:prov@{OTHER}", "a-set", routes, run_env(home))["api"]
    assert request(a, "GET", "/first").status == 200
    ok(call(home, CREDPROXY[1], "stop", {"name": "a-set"}, f"plugin:prov@{RUN}"), "stop")
    assert request(b, "GET", "/still").status == 200
    assert a.ask().get("error", {}).get("kind") == "not_found", f"{a.ask()}"


# --- CPX-02: the serving run's environment --------------------------------------------

def test_CPX_02_UPX_25_a_routes_VARs_expand_from_the_serving_runs_environment_never_the_daemons(
        home, tree, proxyd, upstream, other_upstream):
    """CPX-02: the daemon's own environment sets UPX_UPSTREAM to one upstream, each of two runs
    to another: each run's route set reaches the upstream of the run that served it."""
    third = Upstream(b"{}")
    try:
        if proxyd.proc is not None:
            proxyd.start(UPX_UPSTREAM=third.url)
        opened(proxyd, RUN, UPX_UPSTREAM=upstream.url)
        opened(proxyd, OTHER, UPX_UPSTREAM=other_upstream.url)
        routes = [route(upstream="${UPX_UPSTREAM}")]
        a = served(home, f"plugin:prov@{RUN}", "a-set", routes, run_env(home, UPX_UPSTREAM=upstream.url))["api"]
        b = served(home, f"plugin:prov@{OTHER}", "a-set", routes,
                   run_env(home, UPX_UPSTREAM=other_upstream.url))["api"]
        assert request(a, "GET", "/a").status == 200 and request(b, "GET", "/b").status == 200
        assert [s["path"] for s in upstream.seen] == ["/a"], "the first run's upstream"
        assert [s["path"] for s in other_upstream.seen] == ["/b"], "the second run's upstream"
        assert third.seen == [], "CPX-02: the daemon's own environment was used"
    finally:
        third.close()


def test_CPX_02_UPX_41_HTTP_PROXY_of_the_serving_run_carries_its_requests(proxyd):
    """CPX-02: the serving run's environment sets HTTP_PROXY (the daemon's does not): a request
    to its http upstream goes through that proxy, naming the upstream's host alone."""
    via = Upstream(b'{"via": "proxy"}')
    try:
        home = up(proxyd).home
        env = run_env(home, HTTP_PROXY=via.url, http_proxy=via.url, NO_PROXY="", no_proxy="")
        opened(proxyd, RUN, **{k: v for k, v in env.items() if k not in ("HOME", "PATH")})
        door = served(home, f"plugin:prov@{RUN}", "a-set", [route(upstream="http://upstream.test")], env)["api"]
        assert request(door, "GET", "/through").status == 200
        assert [s["absolute_host"] for s in via.seen] == ["upstream.test"], via.seen
    finally:
        via.close()


def test_CPX_02_UPX_41_the_daemons_own_proxy_variables_are_never_used(home, tree, proxyd, upstream):
    """CPX-02: the daemon's own environment sets HTTP_PROXY, the serving run's sets none: the
    request goes to the upstream itself, not through the daemon's proxy."""
    via = Upstream(b'{"via": "proxy"}')
    try:
        if proxyd.proc is not None:
            proxyd.start(HTTP_PROXY=via.url, http_proxy=via.url)
        opened(proxyd, RUN)
        door = served(home, f"plugin:prov@{RUN}", "a-set", [route(upstream=upstream.url)], run_env(home))["api"]
        assert request(door, "GET", "/direct").status == 200
        assert [s["path"] for s in upstream.seen] == ["/direct"]
        assert via.seen == [], f"CPX-02: the daemon's own HTTP_PROXY carried it: {via.seen}"
    finally:
        via.close()


# --- CPX-09: which authentications a run's routes may use ----------------------------------------------------------------

def refused(said, *named) -> str:
    """`serve` refused with a message that names all of `named`."""
    assert isinstance(said, dict) and isinstance(said.get("error"), dict), f"served: {said}"
    message = said["error"]["message"]
    assert said["error"]["kind"] == "refused" and all(n in message for n in named), f"not refused naming {named}: {said}"
    return message


class Kept:
    """The services that keep what the user has entered, and the stack's executor, which has it from them, in `home`: `.enter(entries)` the authentications there are from now on."""

    def __init__(self, home, tree, docker: dict):
        self.home, env = home, {**os.environ, "HOME": str(home)}
        self.daemons = [Daemon(home, {**env, **docker}, name=SANDBOX[1], folder=SANDBOX[0], root=tree.root).start(), Daemon(home, env, root=tree.root).start()]
        self.executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=tree.root).start()
        self.entries = {"mine": {"type": "api-key", "key": "of-the-run"}, "nobodys": {"type": "api-key", "key": "of-another-project"}}
        self.enter()

    def enter(self, **more) -> None:
        self.entries = {name: entry for name, entry in {**self.entries, **more}.items() if entry is not None}
        folder = self.home / ".config/claude-sandbox"
        new = folder / "auth.json.new"
        new.write_text(json.dumps(self.entries))
        new.chmod(0o600)
        new.replace(folder / "auth.json")
        entered.enter(self.home, folder)

    def close(self) -> None:
        for one in (self.executor, *self.daemons):
            one.stop()


@pytest.fixture
def users(home, tree, proxyd):
    with stand_in_docker() as docker:
        kept = Kept(home, tree, docker)
        yield kept
        kept.close()


@pytest.mark.parametrize("by", ["credential", "provider"])
@pytest.mark.parametrize("who", [f"plugin:prov@{RUN}", f"agent:mine@{RUN}"])
def test_CPX_09_a_route_on_an_authentication_the_runs_configuration_does_not_name_is_refused(home, tree, proxyd, users, upstream, by, who):
    """CPX-09, SVC-33: the run was opened with the one authentication its configuration names (`user.entries`). Its code asks to serve a route that names another one of the user's, by `auth.credential` or in its provider's
    options, beside a sound route: refused, naming the route and the entry; none of the routes is served, and the stack's executor is asked for nothing: it is not there, and the refusal does not wait for it (JOB-06); the sound route alone is served once it is back."""
    env = run_env(home)
    open_run(up(proxyd).home, RUN, env, entries=["mine"])
    auth = {"credential": "nobodys"} if by == "credential" else {"provider": str(tree.agents / "mine/provider.py"), "options": {"credential": "nobodys", "log": "/dev/null"}}
    sound = route("sound", upstream.url, auth={"credential": "mine"})
    users.executor.stop()
    began = time.monotonic()
    for routes in ([sound, route("theft", upstream.url, port=18081, auth=auth)], [route("theft", upstream.url, auth=auth)]):
        said, made = serve(home, who, "a-set", routes, env)
        refused(said, "theft", "nobodys")
        assert made == {}, f"CPX-09: served though refused: {made}"
    assert time.monotonic() - began < 8, "CPX-09: the stack's executor was waited for"
    users.executor.start()
    door = served(home, who, "a-set", [sound], env)["sound"]
    assert until(lambda: request(door).status == 200, 30, 0.5) and upstream.seen[-1]["headers"]["authorization"] == "Bearer of-the-run"


def test_CPX_09_a_run_whose_configuration_names_none_may_use_none(home, proxyd, users, upstream):
    """CPX-09: a run opened without a word of the user's authentications, or with none, or another run with the entry in its own: a route on an entry is refused to it."""
    env = run_env(home)
    from acceptance.services import open_run as opened_as
    ok(opened_as(up(proxyd).home, RUN, env, CREDPROXY[1]), "open_run")
    open_run(home, OTHER, env, entries=["mine"])
    routes = [route("api", upstream.url, auth={"credential": "mine"})]
    refused(serve(home, f"plugin:prov@{RUN}", "a-set", routes, env)[0], "api", "mine")
    door = served(home, f"plugin:prov@{OTHER}", "a-set", routes, env)["api"]
    assert until(lambda: request(door).status == 200, 30, 0.5)


def test_CPX_09_the_limit_holds_after_a_restart_of_the_service(home, proxyd, users, upstream):
    """CPX-09, SVC-37: the daemon killed and started again: the run it takes back may use what it might before, and no more."""
    env = run_env(home)
    open_run(up(proxyd).home, RUN, env, entries=["mine"])
    proxyd.kill()
    proxyd.start()
    refused(serve(home, f"plugin:prov@{RUN}", "a-set", [route("theft", upstream.url, auth={"credential": "nobodys"})], env)[0], "theft", "nobodys")


# --- CPX-10: what the proxy's container does not reach -----------------------------------------------------------------------

@pytest.mark.parametrize("address, host", [("http://127.0.0.1:9", "127.0.0.1"), ("http://127.8.9.10:9/v1", "127.8.9.10"), ("http://localhost:9", "localhost"), ("https://LocalHost", "ocal"),
                                           ("http://app.localhost:9", "app.localhost"), ("http://[::1]:9", "::1"), ("http://${WHERE}:${AT}", "127.0.0.1")])
def test_CPX_10_an_upstream_on_the_hosts_loopback_is_refused_with_the_remedy(home, proxyd, upstream, address, host):
    """CPX-10: a route whose upstream, its ${VAR}s expanded from the run's environment, is an address on the host's loopback, beside a sound one: refused, naming the route and the address, saying to have that service listen on an
    address of Docker's bridge too and to name it as host.docker.internal; none of the routes is served."""
    env = run_env(home, WHERE="127.0.0.1", AT="9")
    opened(proxyd, RUN, WHERE="127.0.0.1", AT="9")
    said, made = serve(home, f"plugin:prov@{RUN}", "a-set", [route("sound", upstream.url), route("local", address, port=18081)], env)
    refused(said, "local", host, "host.docker.internal", "bridge")
    assert made == {}, f"CPX-10: served though refused: {made}"


def test_CPX_10_an_authentication_whose_tokenUrl_is_on_the_hosts_loopback_is_refused(home, proxyd, users, upstream):
    """CPX-10: the authentication a route names mints its token at a `tokenUrl` on the host's loopback: refused with the remedy, naming the route and the address, and nothing of the entry's secret."""
    env = run_env(home)
    users.enter(minting={"type": "oauth2-client", "tokenUrl": "http://localhost:8099/token", "clientId": "c", "clientSecret": "s3cr3t-of-the-entry"})
    open_run(up(proxyd).home, RUN, env, entries=["minting"])
    said, made = serve(home, f"plugin:prov@{RUN}", "a-set", [route("api", upstream.url, auth={"credential": "minting"})], env)
    message = refused(said, "api", "localhost:8099", "host.docker.internal", "bridge")
    assert made == {} and "s3cr3t" not in message + proxyd.said()


@pytest.mark.parametrize("address", ["http://host.docker.internal:9", "http://localhost.example.org", "http://10.127.0.0:9", "https://notlocalhost"])
def test_CPX_10_an_upstream_elsewhere_is_served(home, proxyd, address):
    """CPX-10's other side: a service of the host's by the name NET-09 gives it, and names and addresses that only look like loopback's: served."""
    opened(proxyd, RUN)
    door = served(home, f"plugin:prov@{RUN}", "a-set", [route("api", address)], run_env(home))["api"]
    assert "ok" in door.ask(), f"CPX-10: {door.ask()}"


# --- CPX-03, CPX-05, SVC-41, SEC-81: a provider as a job -------------------------------------------------

@pytest.fixture
def jobs(home, tree, proxyd):
    """The job executor of the run RUN, of the checkout `tree` (JOB-02, JOB-05: here the credential proxy alone has
    jobs for it; no sandbox service answers, which would refuse it for good, JOB-13), started where the checkout has one."""
    ex = RunsExecutor(home, RUN, {"PATH": os.environ["PATH"]}, root=tree.root)
    assert has_executor(tree.root), f"JOB-01, CPX-05: no job executor ({EXECUTOR}) to run a provider's job"
    yield ex.start()
    ex.stop()


def provided(tree, home, who: str, tmp: Path):
    """The route of `who` (plugin prov, agent mine) whose auth is its provider.py, its log and mode files."""
    folder = tree.plugins / "prov" if who == "plugin" else tree.agents / "mine"
    log, mode = tmp / f"{who}.log", tmp / f"{who}.mode"
    return log, mode, {"provider": str(folder / "provider.py"), "options": {"log": str(log), "mode": str(mode)}}


@pytest.mark.parametrize("who", ["plugin", "agent"])
def test_CPX_03_CPX_05_SVC_41_SEC_81_a_provider_runs_as_a_job_of_the_run_never_in_the_daemon(
        proxyd, jobs, tree, upstream, short_tmp, who):
    """CPX-03, CPX-05, SVC-41, SEC-81: a route served by the run's plugin (or agent) names its provider:
    the request carries the credential the provider gave, and the provider's code was loaded and run
    only in processes other than the daemon's, each in a session of its own and started by the run's executor (JOB-01), as the plugin (or agent)
    of the run that served the route (its token's caller)."""
    home = up(proxyd).home
    identity = f"plugin:prov@{RUN}" if who == "plugin" else f"agent:mine@{RUN}"
    log, _mode, auth = provided(tree, home, who, short_tmp)
    opened(proxyd)
    door = served(home, identity, "an-agent" if who == "agent" else "a-set",
                  [route(upstream=upstream.url, auth=auth)], run_env(home))["api"]
    assert request(door, "POST", "/v1/messages", b"{}").status == 200
    assert upstream.seen[-1]["headers"].get("authorization") == "Bearer from-provider", upstream.seen
    seen = log_of(log)
    assert seen and any(e["what"] == "headers" for e in seen), f"the provider was never asked: {seen}"
    daemon = proxyd.proc.pid
    assert all(e["pid"] != daemon for e in seen), f"CPX-05, SEC-81: the provider ran in the daemon ({daemon}): {seen}"
    assert all(e["sid"] == e["pid"] for e in seen), f"SVC-41: a provider's job is in a session of its own: {seen}"
    assert all(jobs.proc.pid in e["chain"] and daemon not in e["chain"] for e in seen), \
        f"JOB-01, SEC-81: not started by the run's executor ({jobs.proc.pid}): {seen}"
    assert all(e["caller"] == identity for e in seen), f"CPX-03: the job runs as {identity}: {seen}"


def test_CPX_04_a_failing_provider_answers_502_without_relaying_and_runs_again_for_the_next_request(
        proxyd, jobs, tree, upstream, short_tmp):
    """CPX-04: the route's provider job fails: the request is answered 502 and not relayed;
    the next request runs the provider again, and once it gives a credential, the request is relayed."""
    home = up(proxyd).home
    log, mode, auth = provided(tree, home, "plugin", short_tmp)
    mode.write_text("fail")
    opened(proxyd)
    door = served(home, f"plugin:prov@{RUN}", "a-set", [route(upstream=upstream.url, auth=auth)],
                  run_env(home))["api"]
    assert request(door, "GET", "/one").status == 502
    first = len([e for e in log_of(log) if e["what"] == "headers"])
    assert request(door, "GET", "/two").status == 502
    second = len([e for e in log_of(log) if e["what"] == "headers"])
    assert upstream.seen == [], f"CPX-04: relayed without its credential: {upstream.seen}"
    assert second > first >= 1, f"CPX-04: the provider was not run again for the next request: {log_of(log)}"
    assert all(e["pid"] != proxyd.proc.pid for e in log_of(log)), "CPX-05: the provider ran in the daemon"
    mode.write_text("ok")
    assert request(door, "GET", "/three").status == 200
    assert [s["path"] for s in upstream.seen] == ["/three"]


def test_CPX_06_a_provider_failing_with_a_message_answers_502_with_that_message_in_error(
        proxyd, jobs, tree, upstream, short_tmp):
    """CPX-06: the route's provider job fails with a message for the user: each request needing its
    credential is answered 502, the JSON body's `error` field that message, not the generic one."""
    home = up(proxyd).home
    _log, mode, auth = provided(tree, home, "agent", short_tmp)
    mode.write_text("said")
    opened(proxyd)
    door = served(home, f"agent:mine@{RUN}", "an-agent", [route(upstream=upstream.url, auth=auth)], run_env(home))["api"]
    for path in ("/one", "/two"):
        got = request(door, "POST", path, b"{}")
        assert got.status == 502, got
        body = json.loads(got.body)
        assert "Your login lapsed: sign in again on the dashboard" in body.get("error", ""), \
            f"CPX-06: the provider's message is not the answer's error: {body}"
        assert "could not obtain upstream credentials" not in body["error"], body
    assert upstream.seen == []


def test_CPX_04_a_provider_running_past_30_s_answers_502_without_relaying(proxyd, jobs, tree, upstream, short_tmp):
    """CPX-04: the route's provider job runs longer than 30 s: the request is answered 502 (within the
    30 s and a margin), not relayed, and the provider's process is killed (SVC-42)."""
    home = up(proxyd).home
    log, mode, auth = provided(tree, home, "plugin", short_tmp)
    mode.write_text("slow")
    opened(proxyd)
    door = served(home, f"plugin:prov@{RUN}", "a-set", [route(upstream=upstream.url, auth=auth)],
                  run_env(home))["api"]
    began = time.monotonic()
    answer = request(door, "GET", "/slow", timeout=100)
    took = time.monotonic() - began
    assert answer.status == 502, answer
    assert 25 <= took < 50, f"CPX-04: answered after {took:.0f} s"
    assert upstream.seen == []
    ran = {e["pid"] for e in log_of(log)}
    assert ran and proxyd.proc.pid not in ran, f"CPX-05: {log_of(log)}"
    assert until(lambda: not any(services.alive(p) for p in ran), 10), f"SVC-42: the provider's job {ran} was not killed"


# --- CPX-03: a provider whose options name an authentication ------------------------------------------------------------

def test_CPX_03_USR_05_a_changed_entry_goes_with_the_very_next_request_and_an_unchanged_one_asks_no_provider(home, tree, proxyd, users, jobs, upstream, short_tmp):
    """CPX-03, USR-04, USR-05: a route's provider whose options name an authentication (`credential`), which says that its credential holds for 50 minutes: it is handed the entry as the credentials service keeps it, and reused for as long as that is the same;
    saved anew, the very next request goes with the new one, each time; gone, a request is answered 502 and nothing relayed. The token is on no command line, in no environment and in nothing the proxy or the executor says."""
    tokens = [f"secret-{os.urandom(12).hex()}" for _ in range(3)]
    env = run_env(home)
    log, _mode, auth = provided(tree, home, "agent", short_tmp)
    with Processes() as seen:
        users.enter(tok={"type": "an-agent-token", "token": tokens[0]})
        open_run(up(proxyd).home, RUN, env, entries=["tok"])
        ok(services.open_run(home, RUN, env, SANDBOX[1], agent="mine", plugins=[]), "open_run on the sandbox service, which else refuses the run's executor for good (JOB-13)")
        jobs.start()  # anew: the one that the fixture started may have asked that service before the run was open there
        door = served(home, f"agent:mine@{RUN}", "an-agent", [route(upstream=upstream.url, auth={**auth, "options": {**auth["options"], "credential": "tok"}})], env)["api"]
        assert until(lambda: request(door).status == 200, 30, 0.5), f"CPX-03: {request(door)}"
        for n, held in enumerate(tokens):
            users.enter(tok={"type": "an-agent-token", "token": held}, other={"type": "api-key", "key": f"k{n}"})
            assert request(door).status == 200 and upstream.seen[-1]["headers"]["authorization"] == f"Bearer {held}", f"CPX-03: the request after the entry changed (the {n}. time) goes with the token of before"
            asked = len(log_of(log))
            assert request(door).status == 200 and len(log_of(log)) == asked, "CPX-03: the provider is asked again though its entry is the same"
        relayed = len(upstream.seen)
        users.enter(tok=None)
        assert request(door).status == 502 and len(upstream.seen) == relayed, "CPX-03: relayed though the entry is gone"
    everywhere = "\n".join([*seen.lines, *seen.environs, proxyd.said(), users.executor.said(), jobs.said()])
    for held in tokens:
        assert not holds(everywhere, held), "SEC-91: the token is on a command line, in an environment or in a log"
