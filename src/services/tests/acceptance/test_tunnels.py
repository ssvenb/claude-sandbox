"""Acceptance tests of tunnels: an op after whose answer the connection carries bytes both ways (REQUIREMENTS.md › Services › The service interface's wire: SVC-15, SVC-87; › Runs: SVC-35; › The credential proxy: CPX-01, CPX-07; SECURITY.md:
SEC-15, SEC-103, SVC-12, SVC-26, SVC-27, SVC-31), on the credential proxy, whose routes are what there is to tunnel to. Its daemon is started as its container starts it, two runs are opened on it by the driver, a plugin of each serves its routes, and this process is
each container of theirs: it has the containers' tokens (acceptance/credproxy.py's Door). The container's own programs: test_forwarder.py; the containers and their networks: tests/acceptance/test_stack_tunnels.py."""
import json
import os
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from acceptance import sealed, services
from acceptance.credproxy import NAME, Closed, Door, Tunnel, Upstream, call, close_run, declared, exchange, ok, open_run, request, served
from acceptance.services import CREDPROXY, Daemon, Wire, address_of, reachable, token

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN, OTHER, CLOSED = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b", "0f0f0f-00000000"
SET = "upstream-proxy"
PLUGIN = f"plugin:upstream-proxy@{RUN}"


@pytest.fixture
def proxyd(home):
    """The credential proxy's daemon, both runs open on it."""
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    for run in (RUN, OTHER):
        open_run(home, run, env(home))
    yield d
    d.stop()


@pytest.fixture
def upstream():
    u = Upstream(b'{"from": "upstream"}')
    yield u
    u.close()


@pytest.fixture
def another():
    u = Upstream(b'{"from": "another"}')
    yield u
    u.close()


def env(home) -> dict:
    return {"HOME": str(home), "PATH": os.environ["PATH"]}


def route(upstream, name="api", containers="both", port=18080, **more) -> dict:
    return {"name": name, "port": port, "upstream": upstream if isinstance(upstream, str) else upstream.url, "containers": containers, **more}


def refused(answer: dict, kind: str, *named) -> None:
    error = answer.get("error") or {}
    assert error.get("kind") == kind and all(n in error.get("message", "") for n in named), f"not {kind}, naming {named}: {answer}"


class Raw:
    """An upstream of the test's that speaks no HTTP of its own: `does(conn)` with each connection, at an address the proxy may relay to (CPX-10)."""

    def __init__(self, does):
        self.server = socket.create_server((reachable(), 0))
        self.url = "http://%s:%s" % self.server.getsockname()[:2]
        self.does = does
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        with conn:
            try:
                self.does(conn)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.close()


def asked(conn) -> bytes:
    """A request's head and what came with it."""
    data = b""
    while b"\r\n\r\n" not in data and (more := conn.recv(1 << 16)):
        data += more
    return data


# --- SVC-15, SVC-26, SVC-27: the op ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_SVC_15_SVC_26_hello_describes_the_tunnel_and_no_other_op_as_one(home, proxyd):
    """SVC-15, SVC-26, CPX-07: the credential proxy's hello gives `tunnel` the args `name` and `route`, texts both required, says that it is a tunnel and streams nothing, and names a run's container and one beside it as its callers, and nobody else; of every other op it says that it is none."""
    op = declared(home, NAME, "tunnel")
    assert op["args"] == {n: {"type": "string", "required": True} for n in ("name", "route")}, f"CPX-07: {op}"
    assert op.get("tunnel") is True and op["stream"] is False and set(op["callers"]) == {"container", "sibling"}, f"SVC-15: {op}"
    with proxyd.wire() as w:
        others = {n: o for n, o in w.call("hello")["ok"]["ops"].items() if n != "tunnel"}
    assert others and all(o.get("tunnel") is False for o in others.values()), f"SVC-15: {others}"


@pytest.mark.parametrize("who", ["driver", PLUGIN, f"agent:claude@{RUN}", "plugin:upstream-proxy", f"executor@{RUN}", "executor"])
def test_SVC_27_nobody_but_a_container_of_a_run_opens_a_tunnel(home, proxyd, upstream, who):
    """SVC-27: the driver, the plugin that serves the route itself, the run's agent's code, code without a run, and an executor are each refused `tunnel`, naming the caller and the op."""
    served(home, PLUGIN, SET, [route(upstream)], env(home))
    with Wire(address_of(home, NAME), token(home, who)) as w:
        assert "ok" in w.call("hello")
        refused(w.call("tunnel", {"name": SET, "route": "api"}), "refused", who, "tunnel")
        assert w.call("ping") == {"ok": "pong"}
    assert upstream.seen == []


# --- CPX-01, CPX-07: whose a route is --------------------------------------------------------------------------------------------------------------------------------------------------

def test_CPX_01_serve_answers_each_kind_of_container_its_routes(home, proxyd, upstream):
    """CPX-01 (ARCHITECTURE.md, the ops of the services): `serve` answers, for `sandbox` and for `siblings`, the routes for that one, each with its name, its port and whether an agent is told of it, no directory; and nothing for a kind that no route is for."""
    routes = [route(upstream, "both", port=18081), route(upstream, "mine", "sandbox"), route(upstream, "theirs", "siblings", brief=False)]
    said = ok(call(home, NAME, "serve", {"name": SET, "routes": routes, "env": env(home)}, PLUGIN))
    assert set(said) == {"sandbox", "siblings"}, f"CPX-01: {said}"
    told = {kind: [(r["name"], r["port"], bool(r["brief"])) for r in said[kind]] for kind in said}
    assert told == {"sandbox": [("both", 18081, True), ("mine", 18080, True)], "siblings": [("both", 18081, True), ("theirs", 18080, False)]}, f"CPX-01: {said}"
    said = ok(call(home, NAME, "serve", {"name": "only", "routes": [route(upstream, containers="sandbox")], "env": env(home)}, PLUGIN))
    assert set(k for k, v in said.items() if v) == {"sandbox"}, f"CPX-01: {said}"


@pytest.mark.parametrize("containers, has", [("sandbox", {"container"}), ("siblings", {"sibling"}), ("both", {"container", "sibling"}), (None, {"container", "sibling"})])
def test_CPX_07_SEC_16_UPX_10_a_route_is_had_by_the_containers_it_is_for_and_by_no_other(home, proxyd, upstream, containers, has):
    """CPX-07, CPX-01, UPX-10, SEC-16: a route for the sandbox, for its siblings, for both, and one that does not say: a container it is for has its request answered over a tunnel; the other is refused with the kind `not_found`, naming the route, and nothing of its is relayed."""
    its = route(upstream)
    its.update(containers=containers) if containers else its.pop("containers")
    door = served(home, PLUGIN, SET, [its], env(home))["api"]
    for who in ("container", "sibling"):
        before = len(upstream.seen)
        if who in has:
            got = request(door.but(who=who), "GET", f"/of-the-{who}")
            assert got.status == 200 and [s["path"] for s in upstream.seen[before:]] == [f"/of-the-{who}"], f"CPX-07: {who}: {got}, {upstream.seen[before:]}"
        else:
            refused(door.but(who=who).ask(), "not_found", "api")
            assert len(upstream.seen) == before


def test_CPX_07_a_route_the_run_does_not_serve_is_not_found_and_the_connection_goes_on(home, proxyd, upstream):
    """CPX-07, SVC-87 (its last clause): a route there is none of in the set, a route of a set there is none of, and one named with a path in it: `not_found`, naming the route; the connection it was asked on carries later requests as before, a tunnel to the route there is among them."""
    door = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"]
    with door.wire() as w:
        for wrong in (door.but(route="none-such"), door.but(name="none-such"), door.but(route="../api"), door.but(route="")):
            refused(w.call("tunnel", {"name": wrong.name, "route": wrong.route}), "not_found", wrong.route)
            assert w.call("ping") == {"ok": "pong"}, "SVC-87: the connection is no longer served"
        refused(w.call("tunnel", {"name": SET}), "bad_request", "route")
        assert exchange(door.on(w), "GET", "/then").status == 200
    assert [s["path"] for s in upstream.seen] == ["/then"]


def test_SEC_15_SEC_103_two_runs_with_the_same_routes_each_have_their_own_by_their_key(home, proxyd, upstream, another):
    """SEC-15, SEC-103, UPX-24: two runs serve a set and a route of the same names, each to an upstream of its own; the second a set more. Whatever address a container's connection comes from, it has its own run's, by its key; the other's set is `not_found`, as one there is none of is."""
    mine = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"]
    theirs = served(home, f"plugin:upstream-proxy@{OTHER}", SET, [route(another)], env(home))["api"]
    more = served(home, f"plugin:upstream-proxy@{OTHER}", "more", [route(another, "theirs-alone")], env(home))["theirs-alone"]
    for n, source in enumerate(("127.0.0.1", "127.0.0.2", "127.0.0.3")):
        for door, own, others in ((mine, upstream, another), (theirs, another, upstream)):
            before = len(others.seen)
            with from_(source, door) as w:
                assert exchange(door.on(w), "GET", f"/{n}").status == 200
            assert own.seen[-1]["path"] == f"/{n}" and len(others.seen) == before, f"SEC-15: from {source} {door.run} reached the other's upstream"
    assert request(more).status == 200
    here, nowhere = more.but(run=RUN).ask(), more.but(run=RUN, name="none").ask()
    refused(here, "not_found", "theirs-alone")
    assert json.dumps(here).replace("more", "none") == json.dumps(nowhere), f"SEC-15: that another run has such a set is told: {here}, {nowhere}"


def from_(source: str, door: Door) -> Wire:
    """A connection of the door's container's, hello said, that comes from the address `source`."""
    raw = socket.socket()
    raw.settimeout(60)
    raw.bind((source, 0))
    raw.connect(tuple(address_of(door.home, NAME)))
    w = Wire.__new__(Wire)
    w.sock = sealed.client(raw, token(door.home, door.identity), NAME)
    w.file = w.sock.makefile("rb")
    assert "ok" in w.call("hello")
    return w


@pytest.mark.parametrize("who", ["container", "sibling"])
def test_SVC_31_a_container_of_a_run_that_is_not_open_has_no_tunnel(home, proxyd, upstream, who):
    """SVC-31: a container of a run that was never open on the service, and of one that has closed: `refused`, naming the caller and the op."""
    door = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"].but(who=who)
    assert request(door).status == 200
    refused(door.but(run=CLOSED).ask(), "refused", f"{who}@{CLOSED}", "tunnel")
    close_run(home, RUN)
    refused(door.ask(), "refused", door.identity, "tunnel")
    assert len(upstream.seen) == 1


# --- CPX-01, SVC-35: until when ----------------------------------------------------------------------------------------------------------------------------------------------------------

def over(tunnel, within: float = 30) -> bool:
    """Whether the service ends the connection, whatever it says before."""
    tunnel.settimeout(within)
    try:
        tunnel.rest()
        return True
    except TimeoutError:
        return False
    except OSError:
        return True


def test_CPX_01_a_route_set_that_was_stopped_serves_no_tunnel_not_one_that_is_open(home, proxyd, upstream):
    """CPX-01: two sets are served; the run stops one: a tunnel to it is `not_found`, and one that was open relays no request any more; the other set's go on, an open one too."""
    door = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"]
    kept = served(home, PLUGIN, "kept", [route(upstream)], env(home))["api"]
    with door.tunnel() as open_, kept.tunnel() as beside:
        assert exchange(open_, "GET", "/before").status == exchange(beside, "GET", "/before").status == 200
        ok(call(home, NAME, "stop", {"name": SET}, PLUGIN))
        refused(door.ask(), "not_found", "api")
        with pytest.raises(OSError):  # ended, or ended as it is asked
            assert exchange(open_, "GET", "/after").status != 200, "CPX-01: a route set that was stopped is served"
            raise OSError("answered with a refusal")
        assert exchange(beside, "GET", "/kept").status == request(kept, "GET", "/kept").status == 200
    assert [s["path"] for s in upstream.seen] == ["/before", "/before", "/kept", "/kept"]


def test_CPX_01_a_set_served_anew_leads_its_tunnels_to_the_new_routes(home, proxyd, upstream):
    """CPX-01, CPX-07: a set is served again under its name, with another route: a tunnel to that one reaches it, and one to a route only the first had is `not_found`."""
    door = served(home, PLUGIN, SET, [route(upstream), route(upstream, "gone", port=18081)], env(home))["gone"]
    assert request(door).status == 200
    again = served(home, PLUGIN, SET, [route(upstream, "new")], env(home))["new"]
    with pytest.raises(Closed) as why:
        door.tunnel()
    assert why.value.kind == "not_found" and "gone" in why.value.message
    assert request(again).status == 200


def test_SVC_35_a_run_that_closes_has_its_connections_ended_and_another_runs_go_on(home, proxyd, upstream):
    """SVC-35, CPX-01: of a run that closes, the tunnels that are open, idle or with a request under way, and the connections of its containers and its plugin that asked for nothing yet are ended by the service; the other run's tunnel, open since before, goes on."""
    held, free = threading.Event(), threading.Event()

    def slow(conn):
        asked(conn)
        held.set()
        free.wait(120)
    with Raw(slow) as never:
        mine = served(home, PLUGIN, SET, [route(upstream), route(never, "slow")], env(home))
        theirs = served(home, f"plugin:upstream-proxy@{OTHER}", SET, [route(upstream)], env(home))["api"]
        api, slow_ = mine["api"], mine["slow"]
        kept = theirs.tunnel()
        assert exchange(kept, "GET", "/theirs").status == 200
        used = api.tunnel()
        assert exchange(used, "GET", "/mine").status == 200
        waiting = slow_.tunnel()
        waiting.sendall(b"GET /waits HTTP/1.1\r\nHost: h\r\n\r\n")
        assert held.wait(60), "the check itself: the request did not reach its upstream"
        plugins = Wire(address_of(home, NAME), token(home, PLUGIN), 60)
        assert "ok" in plugins.call("hello")
        open_ = {"an idle tunnel of the agent's container": used, "a tunnel nothing was asked over": api.tunnel(), "an idle tunnel of one beside it": api.but(who="sibling").tunnel(), "a tunnel with a request under way": waiting,
                 "a connection of the agent's container without a tunnel": Tunnel(api.wire()), "one of a container beside it": Tunnel(api.but(who="sibling").wire()), "one of its plugin's": Tunnel(plugins)}
        try:
            close_run(home, RUN)
            with ThreadPoolExecutor(len(open_)) as looking:  # side by side: where they go on, each is waited for
                left = [what for what, ended in zip(open_, looking.map(over, open_.values())) if not ended]
            assert not left, f"SVC-35: once the run has closed there go on: {left}"
            assert exchange(kept, "GET", "/after").status == 200, "SVC-35: another run's tunnel was ended"
        finally:
            free.set()
            for t in (*open_.values(), kept):
                t.close()


def test_SVC_37_a_service_that_starts_again_has_the_tunnels_to_the_routes_it_had(home, proxyd, upstream):
    """SVC-37, CPX-01: the daemon killed and started again: an open tunnel has ended, and a new one, with the token and the names of before, reaches the route."""
    door = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"]
    with door.tunnel() as open_:
        assert exchange(open_, "GET", "/before").status == 200
        proxyd.kill()
        assert over(open_)
    proxyd.start()
    for who in ("container", "sibling"):
        assert request(door.but(who=who), "GET", "/again").status == 200
    assert [s["path"] for s in upstream.seen] == ["/before", "/again", "/again"]


# --- SVC-87: the bytes -------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SVC_87_each_byte_goes_unchanged_and_in_order_both_ways(home, proxyd):
    """SVC-87: a body of 3 MiB of every byte there is, sent in pieces of odd sizes with line ends and JSON among them, reaches the upstream as it was, and as large an answer the client; twice over one tunnel, and a plain request after."""
    sent = (bytes(range(256)) + b'\n{"v":2,"op":"ping","args":{}}\n' + os.urandom(733)) * ((3 << 20) // 1020)
    back = os.urandom(3 << 20)
    upstream = Upstream(back)
    try:
        door = served(home, PLUGIN, SET, [route(upstream, rewriteUrls=False)], env(home))["api"]
        with door.tunnel(120) as tunnel:
            for _ in range(2):
                tunnel.sendall(f"POST /all HTTP/1.1\r\nHost: h\r\nContent-Type: application/octet-stream\r\nContent-Length: {len(sent)}\r\n\r\n".encode())
                at = 0
                for size in (1, 2, 16383, 16384, 16385, 65537, len(sent)):
                    tunnel.sendall(sent[at:at + size])
                    at += size
                answer = tunnel.makefile()
                head = {}
                assert b" 200 " in answer.readline()
                while (line := answer.readline().strip()):
                    name, _, value = line.decode().partition(":")
                    head[name.lower()] = value.strip()
                assert answer.read(int(head["content-length"])) == back, "SVC-87: the answer is another"
            assert exchange(tunnel, "GET", "/after").status == 200
        assert [s["body"] == sent for s in upstream.seen] == [True, True, False], "SVC-87: the body is another"
    finally:
        upstream.close()


def test_SVC_87_UPX_40_a_request_cut_short_by_the_clients_end_still_gets_its_answer(home, proxyd, upstream):
    """SVC-87, UPX-40: the client ends its sending in the middle of a body: the proxy hears of the end, answers 400 on the direction that is still open and relays nothing; then the connection ends."""
    door = served(home, PLUGIN, SET, [route(upstream)], env(home))["api"]
    with door.tunnel() as tunnel:
        tunnel.sendall(b"POST /cut HTTP/1.1\r\nHost: h\r\nContent-Length: 100\r\n\r\n" + b"x" * 50)
        tunnel.end()
        answer = tunnel.rest()
    assert answer.startswith(b"HTTP/1.1 400 "), f"UPX-40: {answer[:300]!r}"
    assert upstream.seen == []


def test_SVC_87_a_client_that_has_sent_all_it_had_gets_the_whole_answer_and_then_the_end(home, proxyd):
    """SVC-87: the client ends its sending behind a whole request, whose upstream answers only once that end is told to it: the answer comes, all of it, then the end of the connection."""
    ended, body = threading.Event(), os.urandom(1 << 20)

    def answers(conn):
        asked(conn)
        ended.wait(120)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
    with Raw(answers) as slow:
        door = served(home, PLUGIN, SET, [route(slow)], env(home))["api"]
        with door.tunnel(120) as tunnel:
            tunnel.sendall(b"GET /all HTTP/1.1\r\nHost: h\r\nConnection: close\r\n\r\n")
            tunnel.end()
            ended.set()
            answer = tunnel.rest()
    assert answer.startswith(b"HTTP/1.1 200 ") and answer.endswith(body), f"SVC-87: {len(answer)} bytes came: {answer[:200]!r}"


def test_SVC_87_a_client_that_is_gone_ends_what_the_tunnel_led_to(home, proxyd):
    """SVC-87: "end the connection once … either is gone": an upstream whose answer has no end is being read over a tunnel; the client goes without a word: the proxy lets go of the upstream, whose next bytes nobody takes."""
    let_go = threading.Event()

    def endless(conn):
        asked(conn)
        try:
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nConnection: close\r\n\r\n")
            while True:
                conn.sendall(b"x" * 65536)
        except OSError:
            let_go.set()
    with Raw(endless) as up:
        door = served(home, PLUGIN, SET, [route(up, stream=True)], env(home))["api"]
        tunnel = door.tunnel()
        tunnel.sendall(b"GET /endless HTTP/1.1\r\nHost: h\r\n\r\n")
        assert tunnel.recv()
        tunnel.close()
        assert let_go.wait(60), "SVC-87: the client is gone, and its upstream is read on"


def test_SVC_87_a_tunnel_that_waits_holds_up_no_other(home, proxyd, upstream):
    """SVC-87, CPX-07: while five tunnels of a run each wait for an upstream that does not answer, a sixth, of the same container, has its request answered, and so has another op's caller."""
    free = threading.Event()
    waiting = threading.Semaphore(0)

    def waits(conn):
        asked(conn)
        waiting.release()
        free.wait(120)
    with Raw(waits) as never:
        mine = served(home, PLUGIN, SET, [route(upstream), route(never, "never", port=18081)], env(home))
        tunnels = [mine["never"].tunnel() for _ in range(5)]
        try:
            for t in tunnels:
                t.sendall(b"GET /waits HTTP/1.1\r\nHost: h\r\n\r\n")
            for _ in tunnels:
                assert waiting.acquire(timeout=60), "the check itself: a request did not reach its upstream"
            assert request(mine["api"], "GET", "/now").status == 200
            assert "ok" in declared_ping(home)
        finally:
            free.set()
            for t in tunnels:
                t.close()


def declared_ping(home) -> dict:
    return services.ask(home, "ping", name=NAME)


# --- SVC-12: where it listens -------------------------------------------------------------------------------------------------------------------------------------------------------------------

def listening(pid: int) -> tuple[set, list]:
    """The TCP ports a process listens at, and the unix sockets it does (their addresses)."""
    mine = {os.readlink(fd) for fd in Path(f"/proc/{pid}/fd").iterdir() if fd.is_symlink()}
    tcp = {int(w[1].rpartition(":")[2], 16) for file in ("tcp", "tcp6") for w in map(str.split, Path(f"/proc/{pid}/net/{file}").read_text().splitlines()[1:]) if w[3] == "0A" and f"socket:[{w[9]}]" in mine}
    unix = [" ".join(w[7:]) or "(unnamed)" for w in map(str.split, Path(f"/proc/{pid}/net/unix").read_text().splitlines()[1:]) if int(w[3], 16) & 0x10000 and f"socket:[{w[6]}]" in mine]
    return tcp, unix


def test_SVC_12_with_routes_served_the_service_listens_at_its_port_alone_and_on_no_unix_socket(home, proxyd, upstream):
    """SVC-12: with route sets of two runs served, for each kind of container, and used: the daemon listens at its port and nowhere else, on no unix socket, and there is none in its directory."""
    for run in (RUN, OTHER):
        doors = served(home, f"plugin:upstream-proxy@{run}", SET, [route(upstream), route(upstream, "mine", "sandbox", 18081), route(upstream, "theirs", "siblings", 18081)], env(home))
        assert request(doors["api"]).status == 200
    tcp, unix = listening(proxyd.proc.pid)
    assert tcp == {address_of(home, NAME)[1]}, f"SVC-12: it listens at {tcp}"
    assert unix == [], f"SVC-12: it listens on the unix sockets {unix}"
    left = [str(p) for p in proxyd.directory.rglob("*") if p.is_socket()]
    assert left == [], f"SVC-12: {left}"
