"""src/services/interface/sealed.py, both halves in this process over a pair of sockets (SEC-97, SEC-104): who comes together with whom,
what one thread reads while another writes, and what is made of an end, a wrong word and a waiting client."""
import socket
import ssl
import threading
import time

import pytest

from services.interface import sealed, wire

KEY = b"k" * 32
WHO = "plugin:p@0a1b2c"


def key_of(service="poll", key=KEY):
    return lambda identity: wire.key(wire.sign(identity, key), service) if wire.IDENTITY.fullmatch(identity) else None


def met(token, service="poll", keys=None, within=5.0):
    """A client with `token` that means `service`, and a service: (client's end or error, service's end or error)."""
    a, b = socket.socketpair()
    until, ends = time.monotonic() + within, {}

    def go(which, fn, sock, *args):
        try:
            ends[which] = fn(sock, *args, until)
        except OSError as e:
            ends[which] = e
            sock.close()
    sides = [threading.Thread(target=go, args=("client", sealed.client, a, service, token)),
             threading.Thread(target=go, args=("server", sealed.server, b, keys or key_of()))]
    for side in sides:
        side.start()
    for side in sides:
        side.join(10)
    return ends["client"], ends["server"]


@pytest.fixture
def pair():
    client, (server, identity) = met(wire.sign(WHO, KEY))
    assert identity == WHO
    yield client, server
    client.close()
    server.close()


@pytest.mark.parametrize("token, service", [(wire.sign(WHO, b"x" * 32), "poll"), (wire.sign(WHO, KEY), "agent"),
                                            ("driver." + wire.sign(WHO, KEY).rpartition(".")[2], "poll"), (wire.sign("nobody", KEY), "poll")],
                         ids=["another key", "another service", "another identity's digits", "no identity"])
def test_a_handshake_meant_for_another_comes_to_nothing_on_either_side(token, service):
    client, server = met(token, service)
    assert isinstance(client, OSError) and isinstance(server, sealed.Unsealed) and server.identity == token.rpartition(".")[0]


def test_nothing_is_said_in_the_clear_and_no_session_can_be_resumed(pair):
    client, _ = pair
    assert client.tls.version() == "TLSv1.3" and not client.tls._sslobj.session.has_ticket


def test_what_is_sent_comes_whole_both_ways_at_once_with_a_reader_and_a_writer_on_each_end(pair):
    """More than the sockets hold: an end that waited to send while nobody could read would never come to an end."""
    sent = [bytes([n]) * (3 << 20) for n in (1, 2)]
    got = [b"", b""]

    def read(n, end):
        while len(got[n]) < 3 << 20:
            got[n] += end.recv()
    work = [threading.Thread(target=read, args=(0, pair[1]), daemon=True), threading.Thread(target=read, args=(1, pair[0]), daemon=True),
            threading.Thread(target=pair[0].sendall, args=(sent[0],), daemon=True), threading.Thread(target=pair[1].sendall, args=(sent[1],), daemon=True)]
    for t in work:
        t.start()
    for t in work:
        t.join(30)
    assert got == sent


def test_two_threads_that_send_at_once_do_not_mix_their_words(pair):
    client, server = pair
    lines = [bytes([65 + n]) * (sealed.PIECE + 100) + b"\n" for n in range(4)]
    for line in lines:
        threading.Thread(target=client.sendall, args=(line,), daemon=True).start()
    reader = wire.Lines(server)
    assert sorted(reader.readline(until=time.monotonic() + 30) for _ in lines) == lines


@pytest.mark.parametrize("how", ["closes", "shuts its writing"])
def test_an_end_that_went_is_the_end_of_what_is_read(pair, how):
    client, server = pair
    client.sendall(b"last")
    client.close() if how == "closes" else client.shutdown(socket.SHUT_WR)
    assert [server.recv(), server.recv(), server.recv()] == [b"last", b"", b""]


def test_an_end_that_sends_no_more_is_still_told(pair):
    """Regression: TLS took a socket shut on one side for a failure, and the last word of a service that stops went nowhere."""
    client, server = pair
    server.shutdown(socket.SHUT_RD)
    assert server.recv() == b""
    server.sendall(b"taken: 4")
    assert client.recv() == b"taken: 4"


def test_what_was_changed_on_its_way_is_an_error_not_data(pair):
    client, server = pair
    client.sock.sendall(b"\x17\x03\x03\x00\x20" + b"\0" * 32)
    with pytest.raises(ssl.SSLError):
        server.recv()


def test_hung_up_tells_a_client_that_waits_from_one_that_went_and_loses_nothing_it_sent(pair):
    client, server = pair
    assert not server.hung_up()
    client.sendall(b"its next request")
    assert not server.hung_up() and not server.hung_up()
    client.close()
    assert server.hung_up() and server.hung_up()
    assert [server.recv(3), server.recv(), server.recv()] == [b"its", b" next request", b""]


def test_hung_up_does_not_wait_for_a_thread_that_reads(pair):
    threading.Thread(target=pair[1].recv, daemon=True).start()
    time.sleep(0.05)
    began = time.monotonic()
    assert not pair[1].hung_up() and time.monotonic() - began < 1


@pytest.mark.parametrize("half", ["client", "server"])
def test_a_handshake_has_until_then_however_its_other_end_spends_it(half):
    a, b = socket.socketpair()
    over = threading.Event()

    def dribble():
        try:
            b.sendall(b"\x16\x03\x03\x40\x00")
            while not over.wait(0.02):
                b.sendall(b"\2")
        except OSError:
            pass
    threading.Thread(target=dribble, daemon=True).start()
    began = time.monotonic()
    with a, b, pytest.raises(OSError):
        if half == "client":
            sealed.client(a, "poll", wire.sign(WHO, KEY), began + 0.4)
        else:
            sealed.server(a, key_of(), began + 0.4)
    over.set()
    assert 0.3 < time.monotonic() - began < 5
