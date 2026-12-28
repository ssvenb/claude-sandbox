"""Acceptance tests of the credential proxy's container side: the loopback port of each route in a container the route is for, and the tunnel behind each connection there (REQUIREMENTS.md › Services › The credential proxy: CPX-08; › The service interface's wire:
SVC-81, SVC-87; › Service daemons: SVC-08; SECURITY.md: SEC-15, SEC-97, SEC-98). The container's own programs run on this machine with what a container is handed (acceptance/credproxy.py's Forwarding); at the credential proxy's address is the real one or, where a
test has to see what comes to it, one of the test's own (a Rogue of acceptance/sealed.py that has the key, or has not). In real containers: tests/acceptance/test_stack_tunnels.py; as the image boots them: tests/e2e/acceptance/test_route_ports.py."""
import contextlib
import http.client
import json
import os
import socket
import threading
import time

import pytest

from acceptance import sealed
from acceptance.credproxy import NAME, Forwarding, Upstream, call, ok, open_run, served
from acceptance.services import BLOCKS, CREDPROXY, PORTS, Daemon, address_of, reachable, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN = "0a1b2c-1a2b3c4d"
SET = "upstream-proxy"
PLUGIN = f"plugin:upstream-proxy@{RUN}"


@pytest.fixture
def ports():
    """Ports of the test's own, past its services', for the routes."""
    first = BLOCKS[-1].first + len(PORTS)
    return first, first + 1, first + 2


@pytest.fixture
def proxyd(home):
    d = Daemon(home, {"PATH": os.environ["PATH"]}, name=CREDPROXY[1], folder=CREDPROXY[0]).start()
    open_run(home, RUN, env(home))
    yield d
    d.stop()


@pytest.fixture
def upstream():
    u = Upstream(b'{"from": "upstream"}')
    yield u
    u.close()


def env(home) -> dict:
    return {"HOME": str(home), "PATH": os.environ["PATH"]}


def route(upstream, name: str, port: int, containers: str = "both", **more) -> dict:
    return {"name": name, "port": port, "upstream": upstream.url, "containers": containers, **more}


def get(port: int, path: str = "/", timeout: float = 60) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path)
        answer = conn.getresponse()
        answer.read()
        return answer.status
    finally:
        conn.close()


def listens(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), 5).close()
        return True
    except OSError:
        return False


def rest(conn) -> bytes:
    """What comes on a socket until the other end ends it, however it does."""
    data = b""
    with contextlib.suppress(ConnectionResetError):
        while more := conn.recv(1 << 16):
            data += more
    return data


class Proxy(sealed.Rogue):
    """In the credential proxy's place, with its key: it does the handshake, says hello, answers `tunnel` with `answer` and, where that is an ok, hands the tunnel to `carries(line, reader)`. `.asked`: (the caller, its requests) of each connection."""

    def __init__(self, home, carries, answer: dict | None = None, at_once: bytes = b""):
        super().__init__(address_of(home, NAME), self._does)
        self.home, self.carries, self.answer, self.at_once, self.asked = home, carries, answer or {"ok": None}, at_once, []

    def _does(self, conn):
        named = []
        line = sealed.server(conn, lambda who: named.append(who) or sealed.key(token(self.home, who), NAME))
        reader, requests = line.makefile("rb"), []
        self.asked.append((named, requests))
        hello = {"service": NAME, "v": 2, "ops": {n: {"args": {a: {"type": "string", "required": True} for a in args}, "stream": False, "tunnel": n == "tunnel", "callers": ["container", "sibling"]}
                                                  for n, args in (("hello", ()), ("ping", ()), ("tunnel", ("name", "route")))}}
        for said in reader:
            requests.append(json.loads(said))
            if requests[-1]["op"] == "tunnel":
                break
            line.sendall(json.dumps({"ok": hello if requests[-1]["op"] == "hello" else "pong"}).encode() + b"\n")
        line.sendall(json.dumps(self.answer).encode() + b"\n" + self.at_once)
        if "ok" in self.answer:
            self.carries(line, reader)
            with contextlib.suppress(OSError):
                line.end()


# --- CPX-08: the ports ------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["container", "sibling"])
def test_CPX_08_each_route_answers_at_its_port_of_the_loopback_address_alone(home, proxyd, upstream, ports, who):
    """CPX-08, UPX-03: of two route sets with three routes each has its port on 127.0.0.1, at which a request is answered by that route's upstream; at another address of the machine nothing listens there. For the agent's container and for one beside it, each with its own token."""
    one, two, three = ports
    served(home, PLUGIN, SET, [route(upstream, "one", one), route(upstream, "two", two)], env(home))
    served(home, PLUGIN, "more", [route(upstream, "three", three)], env(home))
    with Forwarding(home, RUN, {SET: f"{one} one 1\n{two} two 0\n", "more": f"{three} three 1\n"}, who).ok():
        for name, port in (("one", one), ("two", two), ("three", three)):
            assert get(port, f"/{name}") == 200, f"CPX-08: the port of {name}"
        assert [s["path"] for s in upstream.seen] == ["/one", "/two", "/three"]
        assert not [p for p in ports if listens(reachable(), p)], "CPX-08: a route's port listens at another address than loopback's"


def test_CPX_08_CPX_07_each_connection_is_a_tunnel_of_its_own_with_the_containers_key(home, ports):
    """CPX-08, SEC-97, SVC-32: three connections, two to one route's port and one to another's: each comes to the credential proxy as one connection of its own, made with the key of the container's token, asks for hello and for a tunnel to that route of that set, and sends no token."""
    with Proxy(home, lambda line, reader: line.sendall(reader.readline())) as proxy, \
            Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n", "more": f"{ports[1]} two 1\n"}).ok():
        for port in (ports[0], ports[0], ports[1]):
            with socket.create_connection(("127.0.0.1", port), 60) as conn:
                conn.sendall(b"back again\n")
                assert rest(conn) == b"back again\n"
        tunnels = [(who[-1], *(r["args"] for r in requests if r["op"] == "tunnel")) for who, requests in proxy.asked if any(r["op"] == "tunnel" for r in requests)]
        assert tunnels == [(f"container@{RUN}", {"name": SET, "route": "one"})] * 2 + [(f"container@{RUN}", {"name": "more", "route": "two"})], f"CPX-08: {tunnels}"
        assert all(set(r) == {"v", "op", "args"} for _, requests in proxy.asked for r in requests)
        digits = token(home, f"container@{RUN}").rpartition(".")[2]
        assert digits not in json.dumps(proxy.asked) and digits.encode() not in b"".join(h.sent for h in proxy.heard), "SEC-97: the token was sent"


def test_CPX_08_a_connection_that_waits_holds_up_no_other(home, proxyd, upstream, ports):
    """CPX-08: a connection to a route's port that says nothing, and one in the middle of its request: a third is answered meanwhile."""
    served(home, PLUGIN, SET, [route(upstream, "one", ports[0])], env(home))
    with Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        with socket.create_connection(("127.0.0.1", ports[0]), 60), socket.create_connection(("127.0.0.1", ports[0]), 60) as half:
            half.sendall(b"POST /half HTTP/1.1\r\nHost: h\r\nContent-Length: 10\r\n\r\nhalf")
            assert get(ports[0], "/now") == 200
            half.sendall(b" of it")
            assert half.recv(1 << 16).startswith(b"HTTP/1.1 200 ")


# --- SVC-87: the bytes, on this side ----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SVC_87_CPX_08_each_byte_goes_unchanged_both_ways_the_first_ones_too(home, ports):
    """SVC-87, CPX-08: what the proxy sends right behind its answer, in one piece with it, reaches the client before all else; then 2 MiB of every byte go there and back as they were."""
    first, sent = b'{"ok":"the first bytes"}\n\x00', bytes(range(256)) * 8192

    def echoes(line, reader):
        while data := reader.read1(1 << 16):
            line.sendall(data)
    with Proxy(home, echoes, at_once=first), Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            sending = threading.Thread(target=lambda: (conn.sendall(sent), conn.shutdown(socket.SHUT_WR)), daemon=True)
            sending.start()
            got = rest(conn)
            sending.join(60)
    assert got[:len(first)] == first, f"SVC-87: the first bytes were lost: {got[:60]!r}"
    assert got[len(first):] == sent, f"SVC-87: {len(got) - len(first)} bytes of {len(sent)} came back, or others"


@pytest.mark.parametrize("ends", ["the client", "the proxy"])
def test_SVC_87_CPX_08_one_sides_end_is_passed_on_and_the_other_direction_goes_on(home, ports, ends):
    """SVC-87: the client ends its sending: the proxy hears of that end, and what it says from then on still comes, until it ends too. The same with the sides changed. Neither side waits for a clock: each speaks once it has heard the other's end."""
    heard = []

    def carries(line, reader):
        if ends == "the client":
            heard.append(reader.read())  # until its end
            line.sendall(b"after your end")
        else:
            line.sendall(b"all I have")
            line.end()
            heard.append(reader.read())
    with Proxy(home, carries), Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            if ends == "the client":
                conn.sendall(b"all I have")
                conn.shutdown(socket.SHUT_WR)
                assert rest(conn) == b"after your end", "SVC-87: the other direction did not go on"
                assert heard == [b"all I have"]
            else:
                assert rest(conn) == b"all I have"
                conn.sendall(b"after your end")
                conn.shutdown(socket.SHUT_WR)
                assert until(lambda: heard, 60) == [b"after your end"], f"SVC-87: the other direction did not go on: {heard}"


def test_SVC_87_CPX_08_a_client_that_is_gone_ends_the_tunnel_and_a_proxy_that_is_gone_the_connection(home, ports):
    """SVC-87: the client's connection is reset: the tunnel's ends at the proxy; the proxy goes in the middle of what it says: the client's connection ends."""
    ended = threading.Event()

    def carries(line, reader):
        if reader.readline() == b"go away\n":
            line.sendall(b"half of i")
            line.sock.close()
            return
        with contextlib.suppress(OSError):
            while reader.read1(1 << 16):
                pass
        ended.set()
    with Proxy(home, carries), Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            conn.sendall(b"stay\n")
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
        assert ended.wait(60), "SVC-87: the client is gone, and its tunnel is not"
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            conn.sendall(b"go away\n")
            assert rest(conn) in (b"", b"half of i"), "SVC-87: the proxy is gone, and the client's connection is not"


def test_SVC_81_CPX_08_a_tunnel_that_is_silent_for_longer_than_a_handshake_may_take_goes_on(home, proxyd, upstream, ports):
    """SVC-81, SEC-102: a tunnel has no limit after its first answer: over one connection to a route's port, a request, 13 s of nothing (longer than the 10 s that a connect and a handshake have on either side), and another: both are answered. The 600 s of an op's answer nobody waits out here."""
    served(home, PLUGIN, SET, [route(upstream, "one", ports[0])], env(home))
    with Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        conn = http.client.HTTPConnection("127.0.0.1", ports[0], timeout=60)
        for path in ("/first", "/second"):
            conn.request("GET", path)
            answer = conn.getresponse()
            assert answer.status == 200 and answer.read(), f"SVC-81: {path}"
            conn.auto_open = 0  # the same connection, or none
            if path == "/first":
                time.sleep(13)
        conn.close()


# --- SEC-15, SEC-98: who answers there ------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SEC_15_SEC_97_what_has_not_the_key_gets_nothing_of_a_request(home, ports):
    """SEC-15, SEC-97, SEC-98: at the credential proxy's address answers another container: one that speaks plainly, and one that does the handshake with a key that is not the proxy's: a client's connection to the route's port ends with no answer, and nothing of what it sent crossed. Then the real key's holder: answered."""
    def wrong(conn):
        sealed.server(conn, lambda who: os.urandom(32))
    for does in (wrong, sealed.says(b'{"ok":{"service":"credproxy","v":2,"ops":{}}}\n{"ok":null}\nHTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n')):
        with sealed.Rogue(address_of(home, NAME), does) as rogue, Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
            with socket.create_connection(("127.0.0.1", ports[0]), 120) as conn:
                conn.sendall(b"GET /SECRETPATH HTTP/1.1\r\nHost: h\r\nCookie: SECRETCOOKIE\r\n\r\n")
                assert rest(conn) == b"", "SEC-15: another's answer was handed on"
            crossed = b"".join(h.sent for h in rogue.heard)
            assert rogue.heard and b"SECRET" not in crossed, f"SEC-97: {crossed[:300]!r}"
    with Proxy(home, lambda line, reader: line.sendall(b"mine")), Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok():
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            assert rest(conn) == b"mine"


def test_CPX_08_CPX_07_a_refused_tunnel_ends_the_connection_and_the_port_serves_on(home, proxyd, upstream, ports):
    """CPX-08, CPX-07, LOG-14: the run stops one of two sets: a connection to its route's port is ended without an answer, nothing of the refusal is handed to the client, and the log names the route; the other set's port answers on. Served again, so does the first's."""
    one = [route(upstream, "one", ports[0])]
    served(home, PLUGIN, SET, one, env(home))
    served(home, PLUGIN, "more", [route(upstream, "two", ports[1])], env(home))
    with Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n", "more": f"{ports[1]} two 1\n"}).ok() as there:
        assert get(ports[0]) == 200
        ok(call(home, NAME, "stop", {"name": SET}, PLUGIN))
        with socket.create_connection(("127.0.0.1", ports[0]), 60) as conn:
            conn.sendall(b"GET / HTTP/1.1\r\nHost: h\r\n\r\n")
            assert b"not_found" not in (said := rest(conn)) and b" 200 " not in said, f"CPX-08: {said!r}"
        assert until(lambda: "one" in there.log(), 30), f"LOG-14: {there.log()!r}"
        assert get(ports[1]) == 200
        served(home, PLUGIN, SET, one, env(home))
        assert get(ports[0]) == 200


# --- SVC-08, NET-06: a proxy that is away ----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SVC_08_CPX_08_the_ports_serve_on_once_a_proxy_that_was_away_is_back(home, proxyd, upstream, ports):
    """CPX-08, SVC-37: the container boots while the credential proxy is away: its ports are there all the same; once the proxy is back the same ports answer, and again after it was killed and came back, with nothing in the container started anew."""
    served(home, PLUGIN, SET, [route(upstream, "one", ports[0])], env(home))
    proxyd.kill()
    with Forwarding(home, RUN, {SET: f"{ports[0]} one 1\n"}).ok() as there:
        assert listens("127.0.0.1", ports[0])
        before = there.processes()

        def answers():
            with contextlib.suppress(OSError, http.client.HTTPException):
                return get(ports[0]) == 200
        for _ in range(2):
            proxyd.start()
            assert until(answers, 60, 0.5), f"CPX-08: the port does not answer once the proxy is back: {there.log()}"
            proxyd.kill()
        assert before and there.processes() == before


def test_CPX_08_without_routes_nothing_listens_and_the_boot_goes_on(home, ports):
    """CPX-08: a container with no route set, and one whose set's file has no line: `credential_proxy_forward` ends well and leaves no process."""
    for sets in ({}, {SET: ""}):
        with Forwarding(home, RUN, sets).ok() as there:
            assert there.processes() == []
