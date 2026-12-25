"""The credential proxy's daemon (src/services/credproxy/host/daemon.py), served in this process, and
its typed wrappers (client.py, SVC-48): a run's route sets served and stopped (CPX-01, UPX-24), their
`${VAR}`s and proxy variables from the serving run's environment (CPX-02, UPX-25, UPX-41), a
provider's headers from a job of the run's, reused as its answer says (CPX-03..CPX-05)."""
import http.client
import io
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from acceptance.services import prepare, reachable, token
from interfaces.driver.host import views
from support.poll import until
from services.credproxy.host import daemon as proxy_daemon
from services.credproxy.host import proxy
from interfaces.service.host.credproxy import CredentialProxy, Error
from services.interface.server import jobs

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"


class Upstream(ThreadingHTTPServer):
    """An upstream at an address of this machine that is not loopback's (CPX-10): each request it is asked (method, target, headers), answered 200;
    also a plain HTTP proxy: its absolute target kept as it came."""
    daemon_threads = True

    def __init__(self):
        self.seen = []
        super().__init__((reachable(), 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return "http://%s:%s" % self.server_address[:2]

    def close(self):
        self.shutdown()
        self.server_close()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):  # noqa: N802
            self.server.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")


@pytest.fixture
def upstream():
    u = Upstream()
    yield u
    u.close()


@pytest.fixture
def home():
    """A HOME so deep that the daemon's sockets' paths are past AF_UNIX's 108 bytes: every one of them is
    bound and reached through its directory's descriptor."""
    top = Path(tempfile.mkdtemp(prefix="cp-", dir="/tmp"))
    deep = top / ("deep-" + "d" * 100)
    prepare(deep, {"PATH": os.environ["PATH"]})
    yield deep
    shutil.rmtree(top, ignore_errors=True)


@pytest.fixture
def svc(home, env, serve, play):
    """The daemon and its callers; `svc.jobs`, each provider job its runs' executors were handed; `svc.answer`, what such a
    job answers (or a function of it), or raises."""
    svc = types.SimpleNamespace(home=home, env=env, jobs=[], answer={"headers": {"Authorization": "Bearer p"}})

    def job(start):
        svc.jobs.append(start)
        if isinstance(svc.answer, BaseException):
            raise svc.answer
        return svc.answer

    def open_run(run=RUN):
        svc.driver.open_run(run, {**env, "RUN_ENV": run}, {"entries": ["k", "mine"]})
        play("credproxy", job, f"executor@{run}")

    def start():
        svc.service = serve(proxy_daemon.CredentialProxy())
    start()
    svc.start, svc.open = start, open_run
    svc.driver = CredentialProxy(None, env)
    svc.as_ = lambda identity: CredentialProxy(token(home, identity), env)
    yield svc
    for run in list(svc.service.runs.values()):
        svc.service.closing(run)  # its route sets' servers closed: none left per test


def get(sock: str, path: str = "/x", timeout: float = 10):
    """A GET over a route's socket (through its folder's descriptor: AF_UNIX paths are short)."""
    folder = os.open(os.path.dirname(sock), os.O_PATH | os.O_DIRECTORY)
    conn = http.client.HTTPConnection("127.0.0.1", timeout=timeout)
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        conn.sock = s
        s.connect(f"/proc/self/fd/{folder}/{os.path.basename(sock)}")
        conn.request("GET", path, headers={"Host": "127.0.0.1:18080"})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()
        os.close(folder)


def route(upstream_url, **extra):
    return {"name": "api", "port": 18080, "upstream": upstream_url, "containers": "sandbox", **extra}


# --- CPX-01: serve, stop, the run's close -------------------------------------------------------------

def test_a_route_sets_sockets_past_af_unixs_108_bytes_are_served(svc, upstream):
    svc.open()
    said = svc.as_(f"plugin:up@{RUN}").serve("upstream-proxy", [route(upstream.url, name="n" * 64)], svc.env)
    sock = said["sandbox"] + "/" + "n" * 64 + ".sock"
    assert len(sock.encode()) > 108 and Path(sock).is_socket()
    assert get(sock)[0] == 200


def test_hello_offers_serve_and_stop_to_a_runs_plugins_and_agent_alone(svc):
    ops = svc.driver.client.hello()["ops"]
    assert ops["serve"]["callers"] == ["plugin", "agent"] and ops["stop"]["callers"] == ["plugin", "agent"]
    assert ops["serve"]["args"] == {"name": {"type": "string", "required": True},
                                    "routes": {"type": "array", "required": True},
                                    "env": {"type": "object", "required": True}}


def test_serve_makes_the_route_set_in_a_directory_of_the_runs_own_until_stop(svc, upstream):
    svc.open()
    said = svc.as_(f"plugin:up@{RUN}").serve("upstream-proxy", [route(upstream.url)], svc.env)
    directory = Path(said["dir"])
    assert directory.parent == svc.service.run_dir(RUN) and directory.name.startswith("upstream-proxy-")
    assert said == {"dir": str(directory), "sandbox": str(directory / "sandbox")}
    assert json.loads((directory / "routes.json").read_text()) == [route(upstream.url)]
    assert (directory / "routes.json").stat().st_mode & 0o777 == 0o600
    assert (directory / "sandbox/routes").read_text() == "18080 api 1\n"
    assert sorted(os.listdir(directory / "sandbox")) == ["api.sock", "routes"]  # nothing of the run's but these
    assert get(said["sandbox"] + "/api.sock", "/v1/a")[0] == 200
    assert [s[1] for s in upstream.seen] == ["/v1/a"]
    svc.as_(f"plugin:up@{RUN}").stop("upstream-proxy")
    assert not directory.exists()
    with pytest.raises(OSError):
        get(said["sandbox"] + "/api.sock")


def test_each_serve_and_each_run_gets_a_route_set_of_its_own(svc, upstream):
    """UPX-24: two runs of the same routes never share one; the one stopped leaves the other served."""
    svc.open(RUN)
    svc.open(OTHER)
    a = svc.as_(f"plugin:up@{RUN}").serve("upstream-proxy", [route(upstream.url)], svc.env)
    b = svc.as_(f"plugin:up@{OTHER}").serve("upstream-proxy", [route(upstream.url)], svc.env)
    assert a["dir"] != b["dir"]
    svc.as_(f"plugin:up@{RUN}").stop("upstream-proxy")
    assert get(b["sandbox"] + "/api.sock")[0] == 200


def test_the_runs_close_stops_its_route_sets(svc, upstream):
    svc.open()
    said = svc.as_(f"agent:claude@{RUN}").serve("claude", [route(upstream.url)], svc.env)
    svc.driver.close_run(RUN)
    assert not Path(said["dir"]).exists()
    with pytest.raises(OSError):
        get(said["sandbox"] + "/api.sock")


def test_a_route_set_its_runs_record_does_not_name_goes_with_the_run(svc):
    """SVC-35, SVC-36: one a daemon killed as it served it had made, whether or not the run is open."""
    svc.open()
    for forget in (lambda: svc.driver.close_run(RUN), lambda: svc.driver.forget_run(RUN)):
        folder = svc.service.run_dir(RUN) / "mine-0a1b2c3d/sandbox"
        folder.mkdir(parents=True)
        forget()
        assert not folder.exists() and not svc.service.run_dir(RUN).exists()


def test_a_restarted_daemon_serves_an_open_runs_route_sets_again_where_they_were(svc, upstream):
    """SVC-37: the run's process still runs: its route set, in the directory its container has mounted."""
    svc.open()
    said = svc.as_(f"plugin:up@{RUN}").serve("upstream-proxy", [route(upstream.url)], svc.env)
    old = svc.service
    old.stop()
    for kept in old.sets.values():  # the old daemon's servers gone, as with its process
        for server in kept.servers:
            server.shutdown()
            server.server_close()
    svc.start()
    assert get(said["sandbox"] + "/api.sock")[0] == 200


def test_a_restart_keeps_the_directory_a_running_container_has_mounted(svc, upstream):
    """SVC-37: a container's bind mount holds the directory itself, not its path: across a restart its
    route set is bound anew in the very directory it had (held here by a descriptor, as a mount holds
    it), its routes file still there."""
    svc.open()
    said = svc.as_(f"plugin:up@{RUN}").serve("upstream-proxy", [route(upstream.url)], svc.env)
    mounted = os.open(said["sandbox"], os.O_PATH | os.O_DIRECTORY)
    try:
        old = svc.service
        old.stop()
        for kept in old.sets.values():
            for server in kept.servers:
                server.shutdown()
                server.server_close()
        svc.start()
        assert get(f"/proc/self/fd/{mounted}/api.sock")[0] == 200
        assert (Path(f"/proc/self/fd/{mounted}") / "routes").read_text() == "18080 api 1\n"
    finally:
        os.close(mounted)


@pytest.mark.parametrize("name, routes, message", [
    ("Up", [{"name": "api"}], "is no route set's name"),
    ("up", [], "a non-empty array of routes"),
    ("up", ["api"], "a non-empty array of routes"),
    ("up", [{"name": "a b", "upstream": "http://x"}], "a name takes"),
    ("up", [{"name": "api", "upstream": "ftp://x"}], "absolute http(s) URL"),
    ("up", [{"name": "api", "upstream": "http://x"}, {"name": "api", "upstream": "http://y"}], "have one name"),
    ("up", [{"name": "api", "upstream": "http://x", "auth": {"provider": "relative.py"}}], "is not a provider"),
])
def test_routes_that_cannot_be_served_are_a_bad_request_and_nothing_is_served(svc, name, routes, message):
    svc.open()
    with pytest.raises(Error) as e:
        svc.as_(f"plugin:up@{RUN}").serve(name, routes, svc.env)
    assert e.value.kind == "bad_request" and message in e.value.message
    assert os.listdir(svc.service.run_dir(RUN)) == ["run.json"]


def test_an_agents_routes_are_the_sandboxs_alone(svc):
    svc.open()
    with pytest.raises(Error, match="an agent's routes are the sandbox's alone"):
        svc.as_(f"agent:claude@{RUN}").serve("claude", [route("http://x", containers="both")], svc.env)


def test_a_route_set_another_of_the_run_serves_is_its_own(svc, upstream):
    svc.open()
    svc.as_(f"plugin:up@{RUN}").serve("shared", [route(upstream.url)], svc.env)
    for op, args in (("serve", ("shared", [route(upstream.url)], svc.env)), ("stop", ("shared",))):
        with pytest.raises(Error) as e:
            getattr(svc.as_(f"plugin:other@{RUN}"), op)(*args)
        assert e.value.kind == "conflict" and "plugin:up@" in e.value.message


def test_a_caller_whose_run_is_not_open_may_not_serve(svc, upstream):
    with pytest.raises(Error) as e:
        svc.as_(f"plugin:up@{RUN}").serve("up", [route(upstream.url)], svc.env)
    assert e.value.kind == "refused"


# --- CPX-02: the serving run's environment ---------------------------------------------------------------

def test_a_routes_variables_and_proxy_come_from_the_serving_runs_environment(svc, upstream, monkeypatch):
    """CPX-02, UPX-25, UPX-41: ${VAR} from serve's env; its HTTP_PROXY carries the request (the
    upstream, a proxy too, sees the absolute target); the daemon's own variables are never used."""
    monkeypatch.setenv("UP", "http://daemon.invalid")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    svc.open()
    env = {**svc.env, "UP": "http://upstream.test", "HTTP_PROXY": upstream.url, "NO_PROXY": ""}
    said = svc.as_(f"plugin:up@{RUN}").serve("up", [route("${UP}")], env)
    assert get(said["sandbox"] + "/api.sock", "/via")[0] == 200
    assert [s[1] for s in upstream.seen] == ["http://upstream.test/via"]


@pytest.mark.parametrize("env, expected", [
    ({"HTTPS_PROXY": "http://p:1"}, "http://p:1"),
    ({"https_proxy": "http://lower:1", "HTTPS_PROXY": "http://upper:1"}, "http://lower:1"),
    ({"HTTP_PROXY": "http://p:1"}, None),  # another scheme's
    ({"HTTPS_PROXY": "http://p:1", "NO_PROXY": "api.example.com"}, None),
    ({"HTTPS_PROXY": "http://p:1", "no_proxy": ".example.com"}, None),
    ({"HTTPS_PROXY": "http://p:1", "NO_PROXY": "other.com"}, "http://p:1"),
    ({}, None),
])
def test_the_proxy_for_an_upstream_is_its_environments(env, expected):
    assert proxy.proxy_for("https://api.example.com/v1", env) == expected


@pytest.mark.parametrize("value, expected", [
    ("http://${HOST}:$PORT/x", "http://h:1/x"), ("${UNSET}/x", "${UNSET}/x"), ("$UNSET", "$UNSET"), ("plain", "plain"),
])
def test_an_upstreams_variables_expand_from_the_environment_named(value, expected):
    assert proxy.expand_vars(value, {"HOST": "h", "PORT": "1"}) == expected


# --- CPX-03..CPX-05: a provider, as a job of the run's --------------------------------------------------

def provided(svc, upstream, identity=f"agent:mine@{RUN}", options=None):
    svc.open()
    auth = {"provider": "/checkout/agents/mine/provider.py", "options": options or {"a": 1}}
    said = svc.as_(identity).serve("mine", [route(upstream.url, auth=auth)], svc.env)
    return said["sandbox"] + "/api.sock"


def test_a_providers_headers_come_from_a_job_of_the_run_as_the_caller_that_served_it(svc, upstream):
    sock = provided(svc, upstream)
    assert get(sock)[0] == 200
    assert upstream.seen[-1][2]["authorization"] == "Bearer p"
    [job] = svc.jobs
    assert (job["kind"], job["args"]) == ("credential-provider", ["/checkout/agents/mine/provider.py", '{"a": 1}'])
    assert job["env"]["RUN_ENV"] == RUN  # the run's environment, as open_run handed it (SVC-44)
    assert job["tokens"] == {f"agent:mine@{RUN}": token(svc.home, f"agent:mine@{RUN}")} and job["timeout"] == 30


def test_a_provider_whose_runs_executor_is_not_there_answers_502_relaying_nothing(svc, upstream, monkeypatch):
    """JOB-06, CPX-04: nothing else runs the provider: not this daemon, not another run's executor."""
    monkeypatch.setattr(jobs, "CONNECT", 0.2)
    svc.open(OTHER)
    svc.driver.open_run(RUN, svc.env)
    auth = {"provider": "/checkout/agents/mine/provider.py"}
    said = svc.as_(f"agent:mine@{RUN}").serve("mine", [route(upstream.url, auth=auth)], svc.env)
    assert get(said["sandbox"] + "/api.sock")[0] == 502
    assert upstream.seen == [] and svc.jobs == []


def test_a_provider_answering_no_reuse_runs_for_each_request(svc, upstream):
    sock = provided(svc, upstream)
    get(sock)
    get(sock)
    assert len(svc.jobs) == 2


def test_a_providers_credential_is_reused_until_its_time_is_up_or_a_file_it_names_changes(svc, upstream, play):
    """CPX-03, AGT-13, USR-05: reused for the time its answer gives, but not once the user's executor told that its login file changed."""
    files = play("credproxy", None).executor.files
    svc.answer = {"headers": {"Authorization": "Bearer p"}, "reuse": 600, "files": {"/login.json": files.other}}
    sock = provided(svc, upstream)
    get(sock)
    get(sock)
    assert len(svc.jobs) == 1
    changed(svc, files, "/login.json", "two")
    get(sock)
    assert len(svc.jobs) == 2
    svc.answer = {"headers": {"Authorization": "Bearer p"}, "reuse": 0.2, "files": {}}
    changed(svc, files, "/login.json", "three")
    get(sock)
    time.sleep(0.3)
    get(sock)
    assert len(svc.jobs) == 4


def changed(svc, files, path, version):
    """The user's executor has told the service that the file is another."""
    before = svc.service.files.mark()
    until(lambda: files.watched == {path})
    files.changed(path, version)
    until(lambda: svc.service.files.mark() > before)


def test_UPX_29_a_providers_authentication_is_handed_it_with_each_request_and_another_ends_the_reuse(svc, upstream, play):
    """USR-05 too: the entry its options name is the user's executor's to read, as it is now; its job has it on its input alone."""
    files, key = play("credproxy", None).executor.files, ["one"]
    files.gives = lambda name: {"get": name, "entry": {"type": "claude-token", "token": key[0]}, "files": {}, "host_files": {}}
    svc.answer = {"headers": {"Authorization": "Bearer p"}, "reuse": 600}
    sock = provided(svc, upstream, options={"credential": "mine"})
    get(sock)
    get(sock)
    assert len(svc.jobs) == 1 and files.gets == ["mine", "mine"]
    assert json.loads(svc.jobs[0]["input"])["entry"]["token"] == "one" and "one" not in json.dumps([svc.jobs[0]["args"], svc.jobs[0]["env"]])
    key[0] = "two"
    get(sock)
    assert len(svc.jobs) == 2 and json.loads(svc.jobs[1]["input"])["entry"]["token"] == "two"


@pytest.mark.parametrize("answer", [Error("timeout", "the job ran longer than 30 s"), Error("failed", "it broke"),
                                    {"no": "headers"}, {"headers": {"Authorization": 1}}])
def test_a_provider_that_fails_answers_502_relaying_nothing_and_runs_again_next_time(svc, upstream, answer):
    """CPX-04."""
    svc.answer = answer
    sock = provided(svc, upstream)
    assert get(sock)[0] == 502
    assert get(sock)[0] == 502
    assert upstream.seen == [] and len(svc.jobs) == 2
    svc.answer = {"headers": {"Authorization": "Bearer p"}}
    assert get(sock)[0] == 200


def test_a_provider_failing_with_a_message_answers_502_with_that_message(svc, upstream):
    """CPX-06: the job's own message is the 502's error; the generic one where the job said none."""
    svc.answer = SystemExit("sign in again")
    sock = provided(svc, upstream)
    status, body = get(sock)[:2]
    assert status == 502 and json.loads(body) == {"error": "sign in again"}
    svc.answer = Error("timeout", "the job ran longer than 30 s")
    status, body = get(sock)[:2]
    assert status == 502 and json.loads(body) == {"error": "sandbox proxy could not obtain upstream credentials"}


def test_no_provider_is_loaded_in_the_daemons_process(svc, upstream, monkeypatch):
    """CPX-05, SEC-81."""
    monkeypatch.setattr(proxy, "load_provider", lambda *a: pytest.fail("a provider loaded in the daemon"))
    assert get(provided(svc, upstream))[0] == 200


def test_the_job_answers_a_providers_headers_and_how_long_they_hold(monkeypatch, tmp_path):
    """The driver interface's job (views.py job credential-provider PATH OPTIONS): the provider loaded
    there, with the run's authentications file, its headers and its reuse()."""
    from interfaces.driver.host import jobs as kinds, run_jobs as job
    from interfaces.service.host import provider
    from support.harness import REPO
    for name in ("AUTH_FILE", "GIVEN", "login", "in_job"):  # what the job sets for its process: as it was again after this test
        monkeypatch.setattr(provider, name, getattr(provider, name))
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"max": {"type": "claude-token", "token": "oat"}}))
    auth.chmod(0o600)
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    said = job.credential_provider(str(REPO / "agents/claude/host/credentials.py"),
                                   json.dumps({"source": "token", "credential": "max"}))
    assert said == {"headers": {"Authorization": "Bearer oat"}, "reuse": 300, "files": {}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"entry": {"type": "claude-token", "token": "newer"}})))  # as it is now (UPX-29)
    said = job.credential_provider(str(REPO / "agents/claude/host/credentials.py"), json.dumps({"source": "token", "credential": "max"}))
    assert said["headers"] == {"Authorization": "Bearer newer"}
    assert kinds.JOBS["credential-provider"][1] is job.credential_provider
    with pytest.raises(ValueError, match="is not a provider"):
        job.credential_provider("/etc/passwd", "{}")


def test_the_job_as_a_process_answers_on_stdout_alone_and_fails_on_stderr(tmp_path):
    """views.py job credential-provider: its answer one JSON line, a failure's first line on stderr (SVC-46)."""
    import subprocess
    from support.harness import REPO
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"max": {"type": "claude-token", "token": "oat"}}))
    auth.chmod(0o600)
    env = {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(tmp_path), "HOME": str(tmp_path)}
    command = [*views.JOB, "credential-provider"]
    done = subprocess.run([*command, str(REPO / "agents/claude/host/credentials.py"),
                           json.dumps({"source": "token", "credential": "max"})], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"headers": {"Authorization": "Bearer oat"}, "reuse": 300, "files": {}}
    done = subprocess.run([*command, "/etc/passwd", "{}"], env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (1, "") and "is not a provider" in done.stderr


# --- CPX-09, CPX-10: which authentications a run's routes may use, and where they lead ------------------------------------------

@pytest.mark.parametrize("auth", [{"credential": "nobodys"}, {"provider": "/checkout/agents/mine/provider.py", "options": {"credential": "nobodys"}}])
def test_CPX_09_a_route_on_an_authentication_the_run_does_not_name_is_refused_with_all_beside_it(svc, upstream, play, auth):
    files = play("credproxy", None).executor.files
    svc.open()
    with pytest.raises(Error, match="the route theft names the authentication 'nobodys'") as e:
        svc.as_(f"plugin:p@{RUN}").serve("up", [route(upstream.url, auth={"credential": "k"}), route(upstream.url, name="theft", auth=auth)], svc.env)
    assert e.value.kind == "refused" and files.gets == [] and [p.name for p in svc.service.run_dir(RUN).iterdir()] == ["run.json"]


@pytest.mark.parametrize("url, there", [
    ("http://127.0.0.1:9", True), ("http://127.1:9", True), ("https://LOCALHOST./x", True), ("http://a.localhost", True), ("http://[::1]:9", True), ("http://[::ffff:127.0.0.1]", True),
    ("http://user:pw@localhost:9", True), ("http://localhost.example.org", False), ("http://host.docker.internal:9", False), ("http://128.0.0.1", False), ("http://notlocalhost", False),
    ("http://127.0.0.1.example.org", False), ("http://[::2]", False), ("http://[bad", False)])
def test_CPX_10_what_is_the_hosts_loopback(url, there):
    assert proxy.on_loopback(url) is there


def test_CPX_10_a_refusal_says_where_the_route_leads_and_no_password_in_it(svc):
    svc.open()
    with pytest.raises(Error, match="host.docker.internal") as e:
        svc.as_(f"plugin:p@{RUN}").serve("up", [route("http://me:hunter2@127.0.0.1:9/v1?key=hunter2")], svc.env)
    assert "http://127.0.0.1:9/v1" in e.value.message and "hunter2" not in e.value.message


def test_a_route_set_that_was_served_is_served_again_after_an_update_that_would_refuse_it_now(svc, upstream):
    """STK-12: a session runs on through the update that brings CPX-09 and CPX-10: its record names no authentications."""
    svc.open()
    said = svc.as_(f"plugin:p@{RUN}").serve("up", [route(upstream.url)], svc.env)
    at = {"collection": "runs", "key": [RUN]}
    record = svc.service.store.ask("record.get", at)["value"]
    svc.service.stop()
    del record["args"]["user"]
    record["state"]["sets"]["up"]["routes"] += [route("http://127.0.0.1:9", name="local"), route(upstream.url, name="k", auth={"credential": "k"})]
    svc.service.store.ask("record.put", {**at, "value": record})
    svc.start()
    assert get(f"{said['sandbox']}/api.sock")[0] == 200 and Path(f"{said['sandbox']}/k.sock").is_socket()
    with pytest.raises(Error, match="does not name"):
        svc.as_(f"plugin:p@{RUN}").serve("up", [route(upstream.url, auth={"credential": "k"})], svc.env)
