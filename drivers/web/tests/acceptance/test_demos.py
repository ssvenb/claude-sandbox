"""Acceptance tests of how a session's demo is reached (REQUIREMENTS.md › Web UI › Demo servers behind sign-in: WEB-22, WEB-24, WEB-25, WEB-249, WEB-330, WEB-331; SECURITY.md › Web UI ›
Network exposure: SEC-75, SEC-112): through the web UI server alone, by the demo's name, or, where the server listens off loopback without a login, at a port of its own for each demo.

The server is a process as its unit starts it (test_access.py's `home` and `server`), asked over HTTP and by WebSockets with the Host and Origin a browser would send. The demo is one of a
session that runs (vscode_run.py's Running), listed by a plugin of the tests' own (`listing`; the one that starts demos: tests/real/acceptance/pages/test_demos.py), and a server on this machine in its container's place, which the web UI server finds as it finds
that one, by the container's name. That a real demo's container is reached so: tests/real/acceptance/stack/test_stack_web.py; the links the page shows: web/tests/e2e/acceptance/test_demo_links.py."""
import json
import os

import pytest
from support.harness import load

from acceptance import demos
from acceptance.checkout import stood_in
from acceptance.demos import asked, demos_answer, echoed, listening
from acceptance.entered import Kept
from acceptance.services import until

access = load("drivers/web/tests/acceptance/test_access.py")
vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")
home, ask = access.home, access.ask  # the first a fixture, by name

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
RUN, OTHER = "0a1b2c", "0d1e2f"
WITHIN = 60  # seconds an effect is waited for: no requirement's limit
PORTS = range(17840, 17872)  # WEB-331


class Session:
    """A session of run `run_id` with a demo, up in HOME and listed by the web UI server at `port` of `address`."""

    def __init__(self, home, env, port, run_id, address, listing):
        self.home, self.run_id, self.demo = home, run_id, demos.Demo(f"the demo of {run_id}")
        self.running = vscode_run.Running(home, env, run_id=run_id, root=listing.root, wait=lambda sid: vscode_run.listed(lambda path: json.loads(ask(port, path, host=f"{address}:{port}", address=address)[1]), sid))
        self.listing = listing
        listing.show(self)

    def named(self, name: str) -> str:
        return f"{self.run_id}-{self.demo.port}.{name}"

    def demo_over(self):
        """The demo's item gone, as the plugin takes it away; what served it answers on."""
        self.listing.over(self)

    def close(self):
        self.demo.close()


server_as_it_is = access.server  # a fixture, by name


@pytest.fixture
def server(server_as_it_is):  # noqa: F811
    """test_access.py's, on the network of the demos' containers: it knows each by its name (demos.names)."""
    return lambda *args, env=None, **how: server_as_it_is(*args, env={**demos.names({RUN: demos.ADDRESS, OTHER: demos.ADDRESS}), **(env or {})}, **how)


SHOWS = """import json, pathlib

def register(api):
    api.source("demos", 2, lambda view: {{"live": json.loads(pathlib.Path({file!r}).read_text())}})
"""


@pytest.fixture
def listing(home):  # noqa: F811
    """What lists the demos: the plugin `shows` of a checkout of the test's own (`.root`), `.plugin` its name: `.show(session)` its demo, `.over(session)` no more."""
    copy, file, shown = stood_in(home / "listing"), home / "demos.json", {}

    def write():
        new = file.with_name("demos.new")
        new.write_text(json.dumps(list(shown.values())))
        new.replace(file)

    class Listing:
        root, plugin = copy.root, "shows"

        @staticmethod
        def show(s):
            shown[s.run_id] = demos.item(s.run_id, s.demo.port)
            write()

        @staticmethod
        def over(s):
            del shown[s.run_id]
            write()
    write()
    copy.plugin("shows", {"name": "shows", "description": "Lists demos.", "scope": "project", "priority": 50}, SHOWS.format(file=str(file)))
    access.polling_from(home, copy.root)
    return Listing


@pytest.fixture
def session(home, listing):  # noqa: F811  the fixture, by name
    """`session(port, run_id=RUN, address="127.0.0.1")`: a Session, with the project's `listing` plugin on."""
    docker = home / "bin/docker"
    docker.parent.mkdir()
    docker.write_text(vscode_run.DOCKER)
    docker.chmod(0o755)
    env = {"PATH": f"{home}/bin:{os.environ['PATH']}", "HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_run.engine(docker)}
    (home / "engine.sock").symlink_to(env["DOCKER_HOST"].removeprefix("unix://"))
    (Kept(home) / "projects/proj.json").write_text(json.dumps(
        {"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {listing.plugin: {"enabled": True}}}))
    started = []

    def go(port, run_id=RUN, address="127.0.0.1"):
        started.append(Session(home, env, port, run_id, address, listing))
        return started[-1]
    yield go
    for s in started:
        s.close()


@pytest.fixture
def loopback(server):  # noqa: F811
    """The server on loopback, not behind the sign-in, with a name of the user's own (WEB-05) and any under .example.com (WEB-122)."""
    started = server("--port", 0, "--allow-host", "a.test", "--allow-host", ".example.com")
    assert started.port, started.said
    return started


@pytest.fixture
def behind_sign_in(server):  # noqa: F811
    """The server as it runs behind the sign-in: its public name allowed (WEB-337), relaying demos."""
    started = server("--port", 0, "--bind", "127.0.0.1", "--allow-host", "box.example.com", env={"SANDBOX_WEB_SUBDOMAINS": "1"})
    assert started.port, started.said
    return started


def reached(port, host, says, **kw) -> dict:
    """What the demo answered through the server, once the project's view has the demo (it comes with the polling service's look at it): 502 until then, and nothing else."""
    last = []

    def there():
        try:
            last[:] = asked(port, host, **kw)
        except OSError as e:
            last[:] = None, f"no answer: {e!r}"
        return last[0] != 502
    until(there, WITHIN)
    got = demos_answer(last[1]) if last[0] == 200 else None
    assert got and got["says"] == says, f"a request for {host} is not relayed to the demo: {last[0]} {last[1][:400]}"
    return got


# --- WEB-330: by the demo's name, without a sign-in -----------------------------------------------------------------------------------------------------------------------

def test_WEB_330_WEB_24_a_live_demo_is_reached_by_its_name_under_each_name_of_the_servers(loopback, session):
    """WEB-330: not behind the sign-in, a request whose Host, without its port, is <RUN_ID>-<port>.<name> for a name the server accepts (localhost, 127.0.0.1, one of --allow-host) is relayed
    to that run's demo, whatever port the Host names (one forwarded over SSH is another); with its path. WEB-24: the demo gets the Host as it came."""
    s = session(loopback.port)
    for name in (f"localhost:{loopback.port}", "localhost", "localhost:9443", f"127.0.0.1:{loopback.port}", "a.test", "a.test:8443"):
        got = reached(loopback.port, s.named(name), s.demo.says, path="/some/page?q=1")
        assert (got["host"], got["path"]) == (s.named(name), "/some/page?q=1"), f"WEB-24: {got}"


def test_WEB_330_a_demos_websocket_is_relayed(loopback, session):
    """WEB-330: a WebSocket to the demo's name, from the demo's own page, is relayed to it, both ways."""
    s = session(loopback.port)
    host = s.named(f"localhost:{loopback.port}")
    reached(loopback.port, host, s.demo.says)
    assert echoed(loopback.port, host) == f"{s.demo.says}: hello"


def test_WEB_330_SEC_75_the_servers_guard_does_not_stand_in_a_demos_way(loopback, session):
    """SEC-75 (but for a request that WEB-330 relays): a demo's page is of an origin of its own, and what the demo makes of another's request is the demo's to say: a request, and a WebSocket,
    with an Origin that is not its Host's reaches the demo, as it came. The same Origin to the server's own name is answered 403."""
    s = session(loopback.port)
    host, origin = s.named(f"localhost:{loopback.port}"), "https://elsewhere.example"
    assert reached(loopback.port, host, s.demo.says, Origin=origin)["origin"] == origin
    assert echoed(loopback.port, host, origin=origin) == f"{s.demo.says}: hello"
    assert ask(loopback.port, host=f"localhost:{loopback.port}", origin=origin)[0] == 403


# --- WEB-249, SEC-112: a demo's name with no live demo ---------------------------------------------------------------------------------------------------------------------

PATHS = ("/", "/chat", "/api/state", "/api/projects", "/plugins/a-plugin/0a1b2c/")


def never_the_servers_own(port, host, run_id, demo_port):
    """Whatever is asked under the demo's name is answered 502, which names the run and the port."""
    for path in PATHS:
        status, said, _ = ask(port, path, host=host)
        assert status == 502, f"SEC-112: {path} of {host} is answered {status}: {said[:300]}"
        assert run_id in said and str(demo_port) in said, f"WEB-249: the answer does not say so: {said[:300]}"


@pytest.mark.parametrize("name", ["localhost", "localhost:{port}", "127.0.0.1", "a.test", "a.test:8443", "box.example.com"])
def test_WEB_249_SEC_112_a_demos_name_with_no_live_demo_is_answered_502_never_with_the_web_uis_own(loopback, name):
    """WEB-249, SEC-112: not behind the sign-in, <RUN_ID>-<port>.<name>, `name` one the server accepts, that no live session's demo has, is answered 502, saying so: neither a page nor the API
    of the web UI's own, whatever its Origin (SEC-75 leaves it to WEB-249); nothing asked so is acted on, and no WebSocket is opened."""
    host = f"0a1b2c-3000.{name.format(port=loopback.port)}"
    never_the_servers_own(loopback.port, host, "0a1b2c", 3000)
    for origin in (f"http://{host}", "https://elsewhere.example"):
        status, said, _ = ask(loopback.port, "/api/sessions", host=host, origin=origin, method="POST", body={"project": "proj", "kind": "run"})
        assert status == 502, f"WEB-249: {status} {said[:300]}"
    status, said, _ = ask(loopback.port, "/api/state")
    assert status == 200 and json.loads(said)["sessions"] == [], f"SEC-112: acted on: {said[:300]}"
    assert echoed(loopback.port, host) in (403, 502), "WEB-249: a WebSocket was opened"


@pytest.mark.parametrize("host", ["0a1b2c-3000.evil.example", "0a1b2c-3000.a.test.evil.example"])
def test_SEC_75_a_demos_name_under_a_name_the_server_does_not_accept_is_answered_403(loopback, host):
    """SEC-75, WEB-249: only under a name the server accepts is it a demo's: any other is refused as every foreign Host."""
    assert ask(loopback.port, host=host)[0] == 403


def test_WEB_249_a_live_demos_run_with_another_port_and_another_run_are_answered_502(loopback, session):
    """WEB-249: the run and the port are both the demo's, or it is none."""
    s = session(loopback.port)
    reached(loopback.port, s.named("localhost"), s.demo.says)
    never_the_servers_own(loopback.port, f"{RUN}-1.localhost", RUN, 1)
    never_the_servers_own(loopback.port, f"{OTHER}-{s.demo.port}.localhost", OTHER, s.demo.port)


@pytest.mark.parametrize("end", ["the plugin takes it away", "the session is over, its item left behind"])
def test_WEB_249_SEC_112_a_demo_that_has_ended_is_answered_502(loopback, session, end):
    """WEB-249, SEC-112: a demo's page still open once its demo has ended gets 502, no page of the web UI's own: where the plugin took the demo's item away, and where the session has
    ended and its item is there still, as after a run whose process was killed; what answers at the address the demo had is then no demo of a session's."""
    s = session(loopback.port)
    host = s.named(f"localhost:{loopback.port}")
    reached(loopback.port, host, s.demo.says)
    if end == "the plugin takes it away":
        s.demo_over()
    else:
        s.running.stop()
    last = []
    assert until(lambda: last.__setitem__(slice(None), asked(loopback.port, host)) or last[0] == 502, WITHIN), f"WEB-249: {end}: {last[0]} {last[1][:300]}"
    never_the_servers_own(loopback.port, host, RUN, s.demo.port)


def test_WEB_249_SEC_112_a_demo_whose_container_is_gone_and_still_listed_is_answered_502_whatever_its_name_leads_to_elsewhere(server_as_it_is, session):  # noqa: F811
    """WEB-249, SEC-112: a demo that ended without its exit hooks: its session runs and lists it, and its container is gone, so the network knows it no more; the host's name server answers every name of the host's search domain,
    the container's among them, and at that address something listens at the demo's port. Asked for by the container's name as the network alone answers it (ARCHITECTURE.md, The runs' networks: with a dot at its end), the demo is reached nowhere: 502, and
    nothing of what is at the other address."""
    started = server_as_it_is("--port", 0, env=demos.names({}, {demos.container(RUN): "127.0.0.3"}))
    assert started.port, started.said
    s = session(started.port)
    stranger = demos.Demo("somebody else's", "127.0.0.3", s.demo.port)
    try:
        assert until(lambda: f"{RUN}-{s.demo.port}." in ask(started.port, "/api/state")[1], WITHIN), "the check itself: the server never lists the demo"
        for path in PATHS:
            status, said = asked(started.port, s.named("localhost"), path)
            assert status == 502, f"WEB-249: {path} is answered {status}: {said[:300]}"
        assert echoed(started.port, s.named("localhost")) in (403, 502), "WEB-249: a WebSocket was opened"
    finally:
        stranger.close()


# --- WEB-25: the server as a session's demo itself ------------------------------------------------------------------------------------------------------------------------

def test_WEB_25_a_server_that_is_a_demo_itself_answers_on_its_own_subdomain_alone(server):  # noqa: F811
    """WEB-25: with SANDBOX_DEMO_NAME=<RUN_ID>-<port> in its environment, as a demo's container has it, the server takes a Host <RUN_ID>-<port>.<name> of that run and port for its own, for each
    name it accepts (WEB-242, WEB-05); its guard holds there (SEC-75). Another run's or port's is no name of its own (WEB-249)."""
    started = server("--port", 0, "--allow-host", "a.test", env={"SANDBOX_DEMO_NAME": "0a1b2c-5173"})
    assert started.port, started.said
    for host in ("0a1b2c-5173.localhost", "0a1b2c-5173.localhost:9443", "0a1b2c-5173.127.0.0.1", "0a1b2c-5173.a.test:8443"):
        status, said, _ = ask(started.port, host=host, origin=f"https://{host}")
        assert status == 200 and "projects" in json.loads(said), (host, status, said[:300])
        assert ask(started.port, host=host, origin="https://elsewhere.example")[0] == 403, f"SEC-75: {host}"
    assert ask(started.port, host="0a1b2c-5173.evil.example")[0] == 403
    never_the_servers_own(started.port, "0a1b2c-3000.localhost", "0a1b2c", 3000)
    never_the_servers_own(started.port, "0d1e2f-5173.a.test", "0d1e2f", 5173)


# --- WEB-331: a port of its own for each demo, off loopback -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("everywhere", [False, True], ids=["one address", "0.0.0.0"])
def test_WEB_331_off_loopback_each_live_demo_has_a_port_of_its_own_for_as_long_as_it_is_live(server, session, everywhere):  # noqa: F811
    """WEB-331: with --bind HOST off loopback and --insecure-no-login, the server listens, for each live demo, on a port more of that address, one from 17840 to 17871, and relays every connection there to that demo: a
    page, whatever Host and Origin it is asked with, and a WebSocket. Two demos have one each, none the other's. A demo over, its port is closed, and the other's is not."""
    address = demos.own_address()
    if address is None:
        pytest.skip("this machine has no IPv4 address off loopback")
    bind = "0.0.0.0" if everywhere else address
    started = server("--port", 0, "--bind", bind, "--insecure-no-login")
    assert started.port, started.said
    its_own = listening(started.proc.pid)
    assert its_own == {(bind, started.port)}, f"the check itself: the server listens on {its_own}"

    def opened(but=frozenset()):
        return listening(started.proc.pid) - its_own - but
    first = session(started.port, address=address)
    assert until(opened, WITHIN), "WEB-331: the server listens on no port for the live demo"
    ports = opened()
    second = session(started.port, OTHER, address)
    assert until(lambda: opened(ports), WITHIN), "WEB-331: the server listens on no port for the second demo"
    of = {first: ports, second: opened(ports)}
    assert all(len(found) == 1 and {at for at, _ in found} == {bind} for found in of.values()), f"WEB-331: not one port of {bind} for each demo: {of.values()}"
    of = {s: port for s, [(_, port)] in of.items()}
    assert all(port in PORTS for port in of.values()), f"WEB-331: not from {PORTS[0]} to {PORTS[-1]}, which alone the stack publishes: {sorted(of.values())}"
    for s, port in of.items():
        host = f"{address}:{port}"
        assert reached(port, host, s.demo.says, address=address)["host"] == host
        reached(port, "a.name.of-the-users:1", s.demo.says, address=address, Origin="https://elsewhere.example")
        assert echoed(port, host, address=address) == f"{s.demo.says}: hello"
    first.demo_over()
    assert until(lambda: (bind, of[first]) not in opened(), WITHIN), "WEB-331: the demo is over, and its port is open still"
    assert opened() == {(bind, of[second])}
    reached(of[second], f"{address}:{of[second]}", second.demo.says, address=address)
    second.running.stop()  # its session over, its item left behind: no live demo either
    assert until(lambda: not opened(), WITHIN), "WEB-331: the session is over, and its demo's port is open still"


def test_WEB_331_a_demo_gets_the_port_that_is_free_and_one_for_which_none_is_gets_it_once_it_is(server, session):  # noqa: F811
    """WEB-331: 31 of the 32 ports are taken by other programs (so it is in the server's process alone: every other test has them): the first demo gets the one that is free. The second gets none, neither the first's nor one that the stack does not
    publish, and the first goes on; where it has none and why is on the page (web/tests/e2e/acceptance/test_demo_links.py). The first over, the second gets its port."""
    address = demos.own_address()
    if address is None:
        pytest.skip("this machine has no IPv4 address off loopback")
    free = PORTS[-1]
    started = server("--port", 0, "--bind", address, "--insecure-no-login", env=demos.taken([p for p in PORTS if p != free], demos.names({RUN: demos.ADDRESS, OTHER: demos.ADDRESS})))
    assert started.port, started.said
    its_own = {(address, started.port)}
    if not demos.vacant(address, free):
        pytest.skip(f"another program of this machine has {address}:{free}")
    first = session(started.port, address=address)
    assert until(lambda: listening(started.proc.pid) - its_own, WITHIN), "WEB-331: the server listens on no port for the live demo"
    assert listening(started.proc.pid) - its_own == {(address, free)}, f"WEB-331: not at the one that is free, {free}: {listening(started.proc.pid) - its_own}"
    second = session(started.port, OTHER, address)
    assert until(lambda: "unavailable" in ask(started.port, "/api/state", host=f"{address}:{started.port}", address=address)[1], WITHIN), "WEB-331: the server does not say of the second demo that it is unavailable"
    assert listening(started.proc.pid) == {*its_own, (address, free)}, "WEB-331: more ports than the one that is free"
    reached(free, f"{address}:{free}", first.demo.says, address=address)
    first.demo_over()
    last = []
    assert until(lambda: last.__setitem__(slice(None), _tried(free, address)) or second.demo.says in last[1], WITHIN), f"WEB-331: the port is free again, and the second demo is not there: {last}"


def _tried(port, address) -> tuple:
    try:
        return asked(port, f"{address}:{port}", address=address)
    except OSError as e:
        return None, repr(e)


@pytest.mark.parametrize("which", ["loopback", "behind_sign_in"])
def test_WEB_331_SEC_75_on_loopback_no_port_more_is_opened_for_a_demo(request, session, which):
    """WEB-331's other side: a server that listens on loopback, with or without the sign-in in front of it, has no port for a demo: it is there by its name on the one port."""
    started = request.getfixturevalue(which)
    s = session(started.port)
    reached(started.port, s.named("localhost" if which == "loopback" else "box.example.com"), s.demo.says)
    assert listening(started.proc.pid) == {("127.0.0.1", started.port)}


# --- Behind the sign-in ------------------------------------------------------------------------------------------------------------------------------------------------------

def test_WEB_22_SEC_75_a_demo_gets_its_request_without_the_sign_ins_cookies(behind_sign_in, session):
    """WEB-22: behind the sign-in, a request for a demo's subdomain is relayed to that demo after removing every cookie whose name begins with _oauth2_proxy (the sign-in's, its split parts,
    its CSRF cookie); the others reach it. SEC-75: the guard does not stand in its way (the demo's page is on an origin of its own)."""
    s = session(behind_sign_in.port)
    host = s.named("box.example.com")
    cookies = "_oauth2_proxy=signed; theirs=1; _oauth2_proxy_1=part; _oauth2_proxy_csrf=c; _oauth2_proxy_0=p; other=2"
    got = reached(behind_sign_in.port, host, s.demo.says, Cookie=cookies, Origin=f"https://{host}")
    assert got["host"] == host  # WEB-24: the Host as it came
    kept = [c.strip() for c in (got["cookie"] or "").split(";") if c.strip()]
    assert sorted(kept) == ["other=2", "theirs=1"], got
    # Only the sign-in's cookies: no cookie at all reaches the demo as none.
    assert not reached(behind_sign_in.port, host, s.demo.says, Cookie="_oauth2_proxy=signed")["cookie"]


def test_WEB_249_a_demo_subdomain_of_no_live_demo_is_answered_502(behind_sign_in):
    """WEB-249: behind the sign-in, a request for a demo's subdomain naming a run and port that no live session's demo has is answered 502, saying so."""
    never_the_servers_own(behind_sign_in.port, "0a1b2c-3000.box.example.com", "0a1b2c", 3000)
