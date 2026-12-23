"""The credential proxy's daemon (src/services/credproxy/host/daemon.py), served in this process, and
its typed wrappers (client.py, SVC-48): a run's route sets served and stopped (CPX-01, UPX-24), their
`${VAR}`s and proxy variables from the serving run's environment (CPX-02, UPX-25, UPX-41), a
provider's headers from a job of the run's, reused as its answer says (CPX-03..CPX-05)."""
import http.client
import json
import os
import shutil
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from interfaces.driver.host import installer
from services.credproxy.host import daemon as proxy_daemon
from services.credproxy.host import proxy
from interfaces.service.host.credproxy import CredentialProxy, Error
from services.interface import wire
from services.interface.server import jobs

KEY = b"k" * 32
RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"


class Upstream(ThreadingHTTPServer):
    """An upstream on 127.0.0.1: each request it is asked (method, target, headers), answered 200;
    also a plain HTTP proxy: its absolute target kept as it came."""
    daemon_threads = True

    def __init__(self):
        self.seen = []
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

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
def svc(monkeypatch):
    """The daemon in a HOME so deep that its sockets' paths are past AF_UNIX's 108 bytes: every one
    of them is bound and reached through its directory's descriptor."""
    top = Path(tempfile.mkdtemp(prefix="cp-", dir="/tmp"))
    home = top / ("deep-" + "d" * 100)
    (home / ".config/claude-sandbox").mkdir(parents=True)
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={os.environ['PATH']}\n")
    (home / ".config/claude-sandbox/environment").chmod(0o600)
    (home / wire.STATE).mkdir(parents=True, mode=0o700)
    (home / wire.STATE / wire.KEY).write_bytes(KEY)
    (home / wire.STATE / wire.KEY).chmod(0o600)
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    jobs = []  # each provider job asked: (argv, env, token)

    def job(argv, job_env, token, timeout, **_):
        jobs.append((argv, job_env, token, timeout))
        answer = svc.answer(argv) if callable(svc.answer) else svc.answer
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(proxy_daemon.jobs, "run", job)

    class Svc:
        pass
    svc = Svc()
    svc.answer = {"headers": {"Authorization": "Bearer p"}}
    svc.jobs, svc.home, svc.env = jobs, home, env

    def start(job=("unit-job",)):
        svc.service = proxy_daemon.CredentialProxy(list(job))  # the job command its unit's command line gives
        svc.service.start(env)
        threading.Thread(target=svc.service.serve, daemon=True).start()
    svc.start = start
    start()
    svc.driver = CredentialProxy(None, env)
    svc.as_ = lambda identity: CredentialProxy(wire.sign(identity, KEY), env)
    svc.open = lambda run=RUN, job=None: svc.driver.open_run(run, os.getpid(), {**env, "RUN_ENV": run}, job)
    yield svc
    svc.service.stop()
    for run in list(svc.service.runs.values()):
        svc.service.closing(run)  # its route sets' servers closed: none left per test
    shutil.rmtree(top, ignore_errors=True)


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

def provided(svc, upstream, identity=f"agent:mine@{RUN}", job=None):
    svc.open(job=job)
    auth = {"provider": "/checkout/agents/mine/provider.py", "options": {"a": 1}}
    said = svc.as_(identity).serve("mine", [route(upstream.url, auth=auth)], svc.env)
    return said["sandbox"] + "/api.sock"


def test_a_providers_headers_come_from_a_job_of_the_run_as_the_caller_that_served_it(svc, upstream):
    sock = provided(svc, upstream, job=["run-job"])
    assert get(sock)[0] == 200
    assert upstream.seen[-1][2]["authorization"] == "Bearer p"
    [(argv, env, token, timeout)] = svc.jobs
    assert argv == ["run-job", "credential-provider", "/checkout/agents/mine/provider.py", '{"a": 1}']
    assert env["RUN_ENV"] == RUN  # the run's environment, as open_run handed it (SVC-44)
    assert wire.verify(token, KEY) == f"agent:mine@{RUN}" and timeout == 30


def test_without_open_runs_job_command_the_one_its_unit_gives_runs_it(svc, upstream):
    """SVC-41, rule 35: the job command open_run handed, else the one its unit's command line gives
    (the installer's, layer 5's: service.json's `jobs`); the service names none itself."""
    sock = provided(svc, upstream)
    get(sock)
    assert svc.jobs[0][0] == ["unit-job", "credential-provider", "/checkout/agents/mine/provider.py", '{"a": 1}']


def test_a_provider_route_with_no_job_command_at_all_is_refused(svc, upstream):
    """With neither open_run's job command nor its unit's, a provider route is refused at serve,
    and nothing is served."""
    svc.service.stop()
    svc.start(job=())
    svc.open()
    auth = {"provider": "/checkout/agents/mine/provider.py", "options": {"a": 1}}
    with pytest.raises(Error) as refused:
        svc.as_(f"agent:mine@{RUN}").serve("mine", [route(upstream.url, auth=auth)], svc.env)
    assert refused.value.kind == "bad_request" and "job command" in refused.value.message
    assert svc.jobs == []


def test_a_provider_answering_no_reuse_runs_for_each_request(svc, upstream):
    sock = provided(svc, upstream)
    get(sock)
    get(sock)
    assert len(svc.jobs) == 2


def test_a_providers_credential_is_reused_until_its_time_is_up_or_a_file_it_names_changes(svc, upstream, tmp_path):
    """CPX-03, AGT-13: reused for the time its answer gives, but not once its login file changed."""
    login = tmp_path / "login.json"
    login.write_text("one")
    svc.answer = {"headers": {"Authorization": "Bearer p"}, "reuse": 600, "files": [str(login)]}
    sock = provided(svc, upstream)
    get(sock)
    get(sock)
    assert len(svc.jobs) == 1
    login.write_text("two")
    get(sock)
    assert len(svc.jobs) == 2
    svc.answer = {"headers": {"Authorization": "Bearer p"}, "reuse": 0.2, "files": []}
    login.write_text("three")
    get(sock)
    time.sleep(0.3)
    get(sock)
    assert len(svc.jobs) == 4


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
    svc.answer = jobs.Failed("failed", "sign in again")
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
    from interfaces.driver.host import credentials as job
    from support.harness import REPO
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"max": {"type": "claude-token", "token": "oat"}}))
    auth.chmod(0o600)
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    said = job.credential_provider(str(REPO / "agents/claude/host/credentials.py"),
                                   json.dumps({"source": "token", "credential": "max"}))
    assert said == {"headers": {"Authorization": "Bearer oat"}, "reuse": 300, "files": [str(auth)]}
    assert job.RUN_JOBS["credential-provider"] == (job.credential_provider, 2)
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
    command = [*installer.job_command(REPO), "credential-provider"]
    done = subprocess.run([*command, str(REPO / "agents/claude/host/credentials.py"),
                           json.dumps({"source": "token", "credential": "max"})], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"headers": {"Authorization": "Bearer oat"}, "reuse": 300, "files": [str(auth)]}
    done = subprocess.run([*command, "/etc/passwd", "{}"], env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (1, "") and "is not a provider" in done.stderr
