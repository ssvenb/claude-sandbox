"""Acceptance tests of the sealed connection at a service's address (SECURITY.md › Services: SEC-97, SEC-102, SEC-104; REQUIREMENTS.md
› Services: SVC-23, SVC-28, SVC-75, SVC-86; ARCHITECTURE.md › The handshake), against each service's daemon, started as its
container starts it: a client that holds a caller's key, one that does not, one that speaks something else, and what a stranger on the way
reads and may change. What a client does with a service that is not the user's is in src/interfaces' test_service_client_faults.py.

Pinned here (ARCHITECTURE.md gives the rest): the key is the HMAC's 32 bytes, not their hexadecimal digits; a service answers what is
not sealed with nothing, or a TLS alert."""
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time

import pytest

from support.harness import REPO

from acceptance import sealed
from acceptance.services import DATA, KEY, Daemon, Wire, address_of, ask, close_run, data_folder, open_run, shown, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
RUN = "0a1b2c-1a2b3c4d"
SERVICES = [("sandbox", "sessions"), ("agent", "agent"), ("credentials", "credentials"), (data_folder(), "plugin-data"),
            ("credproxy", "credproxy"), ("delegation", "delegation"), ("poll", "poll")]
NAMES = ["sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"]
SECRET = "what-the-plugin-keeps-7f3a"  # what a request brings and an answer gives back
PLUGIN = f"plugin:p@{RUN}"


@pytest.fixture(params=SERVICES, ids=NAMES)
def each(home, request):
    """Each service's daemon in turn."""
    folder, name = request.param
    d = Daemon(home, name=name, folder=folder)
    yield d.start()
    d.stop()


@pytest.fixture
def debugging(home):
    """The credentials service, its diagnostics at debug."""
    file = home / ".config/claude-sandbox/environment"
    file.write_text(file.read_text() + "CLAUDE_SANDBOX_LOG=debug\n")
    d = Daemon(home)
    yield d.start()
    d.stop()


def raw(d) -> socket.socket:
    return socket.create_connection(tuple(d.address), timeout=30)


def rest(sock, within: float = 30) -> bytes:
    """What comes on `sock` until the service ends it; AssertionError where it does not `within` seconds."""
    found, end = b"", time.monotonic() + within
    while True:
        sock.settimeout(max(end - time.monotonic(), 0.01))
        try:
            data = sock.recv(1 << 16)
        except socket.timeout:
            raise AssertionError(f"the service did not end the connection within {within:g} s (it said {found[:200]!r})") from None
        except OSError:
            return found
        if not data:
            return found
        found += data


def nothing_said(data: bytes, what: str) -> None:
    """The service answered nothing: at most TLS's own words, no handshake of its own done."""
    assert b"{" not in data or data[:1] in (b"\x15", b"\x16"), f"{what}: it was answered {data[:200]!r}"
    if data:
        kinds = [k for k, _ in sealed.records(data)]
        assert kinds == [sealed.ALERT] * len(kinds), f"{what}: more than an alert: {kinds}"


def hands_shaken(d, context: ssl.SSLContext) -> bool:
    """Whether the service does the handshake with a client of `context` and answers its hello."""
    try:
        with raw(d) as sock:
            tls = sealed.Sealed(sock, context)
            tls.sendall(b'{"v":2,"op":"hello","args":{}}\n')
            return bool(tls.makefile().readline())
    except OSError:
        return False


# --- SEC-97, SVC-86 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("identity", ["driver", "executor", PLUGIN, "holder@0a1b2c3d"])
def test_SEC_97_a_service_does_the_handshake_with_each_callers_key(each, identity):
    """SEC-97: TLS 1.3 with the pre-shared key HMAC-SHA256(the service's name) under the 64 hexadecimal digits that end the
    caller's token, whose identity it goes by; no run needs to be open; then hello is answered inside it (SVC-15)."""
    digits = hmac.new((each.home / KEY).read_bytes(), identity.encode(), hashlib.sha256).hexdigest()
    psk = hmac.new(digits.encode(), each.service.encode(), hashlib.sha256).digest()
    with raw(each) as sock:
        tls = sealed.Sealed(sock, sealed.client_context(identity, psk))
        assert tls.tls.version() == "TLSv1.3", tls.tls.version()
        tls.sendall(b'{"v":2,"op":"hello","args":{}}\n')
        said = json.loads(tls.makefile().readline())
    assert said["ok"]["service"] == each.service and "proof" not in said["ok"], said
    assert digits not in json.dumps(said), "SEC-97: the token's digits are in the answer"


def test_SEC_97_each_connection_has_a_key_exchange_of_its_own_even_where_a_client_would_go_without(daemon):
    """SEC-97: an ephemeral key exchange (psk_dhe_ke), so that whoever learns a token later reads nothing recorded before: the
    service's own hello, in the clear, gives a key share, another on each connection, also to a client that allows and
    prefers the handshake without one (psk_ke)."""
    shares = set()
    for more in (0, 0, (1 << 10) | (1 << 35)):  # SSL_OP_ALLOW_NO_DHE_KEX, SSL_OP_PREFER_NO_DHE_KEX
        context = sealed.client_context("driver", sealed.key(daemon.token("driver"), "credentials"))
        context.options |= more
        heard = sealed.Heard()
        with raw(daemon) as sock:
            sealed.Sealed(sealed.Kept(sock, heard), context)
        extensions = sealed.hello_of(heard.sent)["extensions"]  # `sent`: what came on this end
        assert sealed.PRE_SHARED_KEY in extensions, "SEC-97: the service's hello takes no pre-shared key"
        assert extensions.get(sealed.KEY_SHARE), "SEC-97: a handshake without an ephemeral key exchange"
        shares.add(extensions[sealed.KEY_SHARE])
    assert len(shares) == 3, "SEC-97: a key share was used again"


def test_SVC_86_the_wires_two_halves_load_and_speak_with_python_3_13s_standard_library_alone(daemon):
    """SVC-86: a client of the sandbox's own in a Python with no site-packages (-I -S) reaches a service: nothing but the
    standard library, whose ssl has TLS 1.3 with external pre-shared keys from 3.13 on."""
    assert sys.version_info >= (3, 13) and ssl.HAS_PSK, f"these tests need Python 3.13's ssl: {sys.version}, {ssl.OPENSSL_VERSION}"
    code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom interfaces.service.host.client import Client\n"
            "print(json.dumps(Client('credentials').hello()['v']))\n"
            "print([m.__file__ for m in list(sys.modules.values()) if 'site-packages' in (getattr(m, '__file__', None) or '')])\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(REPO / "src")], env={**os.environ, "HOME": str(daemon.home)},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"SVC-86: {done.stderr[-2000:]}"
    assert done.stdout.split("\n")[:2] == ["2", "[]"], f"SVC-86, SVC-15: {done.stdout}"


# --- SVC-28: a key that is not the identity's ------------------------------------------------------------------

def keys_of(home) -> dict:
    """What is no caller's key at the credentials service: {what: (identity, key)}."""
    good = token(home, PLUGIN)
    right = sealed.key(good, "credentials")
    return {"another key": (PLUGIN, secrets.token_bytes(32)),
            "another service's key": (PLUGIN, sealed.key(good, "poll")),
            "the key of another identity": ("driver", right),
            "the digits in place of the key": (PLUGIN, good.rpartition(".")[2].encode()),
            "the key's digits": (PLUGIN, right.hex().encode()),
            "an empty key's": (PLUGIN, hmac.new(b"", b"credentials", hashlib.sha256).digest()),
            **{f"signed, but no identity: {name!r}": (name, sealed.key(token(home, name), "credentials"))
               for name in ("driver@0a1b2c", "executor:x", "holder", "container", "sibling", "root", "plugin:@a", "driver ", "driver\n")}}


def test_SVC_28_a_key_that_is_not_the_identitys_ends_the_connection_unanswered(debugging):
    """SVC-28, SEC-97: a wrong key, another service's, another identity's, the token's digits themselves, and a key well made for a
    name that is none of SVC-25's identities: the service ends the connection, and answers nothing; it logs each, at debug alone,
    naming the service and that the key is not valid, and never a key; and goes on serving."""
    d, before = debugging, len(debugging.said())
    cases = keys_of(d.home)
    for what, (identity, psk) in cases.items():
        heard = sealed.Heard()
        with raw(d) as sock:
            try:
                sealed.Sealed(sealed.Kept(sock, heard), sealed.client_context(identity, psk))
                shaken = True
            except OSError:
                shaken = False
            assert not shaken, f"SVC-28: the service did the handshake with {what}"
            nothing_said(heard.sent + rest(sock), f"SVC-28: {what}")
    lines = until(lambda: found if len(found := [ln for ln in d.said()[before:].splitlines() if re.search(r"\bkey\b.*not valid", ln)]) >= len(cases)
                  else None, 10) or []
    assert len(lines) >= len(cases), f"SVC-28: not each said that its key is not valid:\n{d.said()[before:]}"
    assert all(" DEBUG " in ln and "credentials" in ln for ln in lines), f"SVC-28: {lines}"
    for _, (_, psk) in cases.items():
        assert psk.hex() not in d.said(), "SEC-86: a key in the diagnostics"
    with d.wire() as w:
        assert "ok" in w.call("hello")


def test_SVC_28_a_wrong_key_is_no_line_above_debug(daemon):
    """SVC-28: without debug, whoever knocks with a wrong key fills no log."""
    before = daemon.said()
    for _ in range(3):
        with raw(daemon) as sock, pytest.raises(OSError):
            sealed.Sealed(sock, sealed.client_context("driver", secrets.token_bytes(32)))
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
    assert daemon.said() == before, f"SVC-28: {daemon.said()[len(before):]}"


# --- SVC-75: what begins no such handshake -----------------------------------------------------------------------

def other_clients(d) -> dict:
    """TLS clients that hold the driver's key, or none, and are not the wire's: {what: context}."""
    psk = sealed.key(d.token("driver"), d.service)
    older = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    older.check_hostname, older.verify_mode = False, ssl.CERT_NONE
    older.maximum_version = ssl.TLSVersion.TLSv1_2
    older.set_ciphers("PSK")
    older.set_psk_client_callback(lambda hint: ("driver", psk))
    bare = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    bare.check_hostname, bare.verify_mode = False, ssl.CERT_NONE
    return {"TLS 1.2 with the right key": older, "TLS without a pre-shared key": bare}


def test_SVC_75_plain_json_is_ended_without_an_answer_and_carries_nothing_out(each):
    """SVC-75, SVC-14: stage 3's wire, plain JSON with the driver's own token: ended, nothing answered and nothing done; so is
    TLS that offers no pre-shared key, and TLS 1.2 with the right one (SEC-97: 1.3 alone)."""
    op, args = ("open_run", {"run": RUN, "env": {}}) if each.service != "poll" else ("get", {"project": "none"})
    lines = b"".join(json.dumps({"v": v, "op": o, "args": a, **t}).encode() + b"\n" for v in (1, 2) for o, a, t in
                     (("hello", {}, {}), ("ping", {}, {}), (op, args, {"token": each.token("driver")})))
    with raw(each) as sock:
        sock.sendall(lines)
        nothing_said(rest(sock, 15), "SVC-75: plain JSON")
    for what, context in other_clients(each).items():
        assert not hands_shaken(each, context), f"SVC-75: the service answered {what}"
    if each.service != "poll":
        with each.wire() as w:  # the run is not open: a hold on it finds none (SVC-78)
            assert "ok" in w.call("hello")
            assert w.call("hold_run", {"run": RUN})["error"]["kind"] == "not_found", "SVC-75: the plain request was carried out"


# --- SEC-102 ------------------------------------------------------------------------------------------------------

def test_SEC_102_a_connection_without_a_handshake_within_10_s_is_ended_and_one_with_goes_on(daemon):
    """SEC-102: one that says nothing, one that sends half a client's hello, one that sends a byte of it every half a second, one
    that sends it whole and never finishes: each ended by the service about 10 s after it was opened, none before (a slow client has
    that long); one that did its handshake and then said nothing, and one that asked and then said nothing, live on past them."""
    heard = sealed.Heard()

    class Nobody:  # a socket that keeps what a client's hello would be, and answers nothing
        def sendall(self, data):
            heard.back += data

        def recv(self, size):
            raise ConnectionResetError
    with pytest.raises(OSError):
        sealed.Sealed(Nobody(), sealed.client_context("driver", sealed.key(daemon.token("driver"), "credentials")))
    hello = heard.back
    assert len(hello) > 60
    ways = {"says nothing": [], "sends half a hello": [hello[:len(hello) // 2]],
            "sends its hello a byte at a time": [hello[i:i + 1] for i in range(60)],
            "sends its hello and then nothing": [hello]}
    known = {"asked nothing": Wire(daemon.address, daemon.token("driver"), 60), "asked": Wire(daemon.address, daemon.token("driver"), 60)}
    took, said = {}, {}

    def one(name, parts):
        began = time.monotonic()
        with raw(daemon) as sock:
            stop = threading.Event()

            def send():
                for part in parts:
                    if len(parts) > 1 and stop.wait(0.5):
                        return
                    try:
                        sock.sendall(part)
                    except OSError:
                        return
            threading.Thread(target=send, daemon=True).start()
            try:
                said[name] = rest(sock, 40)
                took[name] = time.monotonic() - began
            except AssertionError:
                pass
            stop.set()
    try:
        assert "ok" in known["asked"].call("hello")
        threads = [threading.Thread(target=one, args=way, daemon=True) for way in ways.items()]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        for name in ways:
            assert name in took, f"SEC-102: a connection that {name} is not ended after 40 s"
            assert 9.5 <= took[name] < 25, f"SEC-102: a connection that {name} was ended after {took[name]:.1f} s"
            assert b'"' not in said[name] or name.startswith("sends its hello and"), f"SEC-102: {name}: {said[name][:200]!r}"
        time.sleep(1)
        assert "ok" in known["asked nothing"].call("hello"), "SEC-102: a connection that did its handshake was ended for being idle"
        assert known["asked"].call("ping") == {"ok": "pong"}, "SEC-102: a connection was ended for being idle"
    finally:
        for w in known.values():
            w.close()


def test_SEC_102_the_connections_that_do_no_handshake_keep_no_caller_waiting(daemon):
    """SEC-102, SVC-28: forty connections that say nothing, open at once: a caller is answered meanwhile as ever."""
    idle = [raw(daemon) for _ in range(40)]
    try:
        began = time.monotonic()
        with daemon.wire() as w:
            assert "ok" in w.call("hello")
        assert time.monotonic() - began < 8, "SEC-102: a caller waited for connections that said nothing"
    finally:
        for sock in idle:
            sock.close()


# --- SEC-104: what stands between -----------------------------------------------------------------------------------

@pytest.fixture
def between(data, home):
    """`between(change, change_back)`: a sealed.Relay between a caller and the plugin data service, on a port of its own (the poll
    service's of the test's block, which nothing else here uses), and `between.caller(tok)`: a connection through it."""
    if data.proc is None:
        data.start()
    relays = []

    def go(change=None, change_back=None):
        relays.append(sealed.Relay(address_of(home, "poll"), data.address, change, change_back).__enter__())
        return relays[-1]
    assert "ok" in open_run(home, RUN, name=DATA)
    yield go
    for relay in relays:
        relay.__exit__()
    close_run(home, RUN, DATA)


def through(relay, home, identity: str = PLUGIN) -> Wire:
    """A caller that takes the relay for the plugin data service."""
    where = type(address_of(home, DATA))(relay.address, DATA)
    return Wire(where, token(home, identity), timeout=20)


def kept(home, key: str = "k"):
    """The plugin's entry as the service has it, asked for without the relay: its data, or None."""
    said = ask(home, "get", {"scope": "run", "key": key}, PLUGIN)
    return said.get("ok")


def test_SEC_104_whoever_passes_a_connection_on_reads_no_token_no_key_no_request_and_no_answer(between, home):
    """SEC-104, SEC-97: a relay that passes everything on, as stage 3's attacker did: the call goes through, and what
    crossed in either direction holds no token, no digits or key of one, no op and nothing of a request's args or of
    an answer: TLS records alone, whose one word is the caller's identity."""
    relay = between()
    with through(relay, home) as w:
        assert "ok" in w.call("hello")
        assert "ok" in w.call("put", {"scope": "run", "key": "k", "data": SECRET})
        assert w.call("get", {"scope": "run", "key": "k"})["ok"] == SECRET
    [heard] = relay.heard
    crossed = heard.sent + heard.back
    tok = token(home, PLUGIN)
    digits, psk = tok.rpartition(".")[2], sealed.key(tok, DATA)
    for what, needle in {"the token": tok.encode(), "its digits": digits.encode(), "its digits' bytes": bytes.fromhex(digits), "the key": psk,
                         "the key's digits": psk.hex().encode(), "the service key": (home / KEY).read_bytes(), "a request's args": SECRET.encode(),
                         "an op": b'"op"', "an answer": b'"ok"', "hello's answer": b"open_run"}.items():
        assert needle not in crossed, f"SEC-104: {what} crossed in the clear"
    assert {k for k, _ in sealed.records(heard.sent)} <= {20, 21, 22, 23}
    extensions = sealed.hello_of(heard.sent)["extensions"]
    assert sealed.identities(extensions[sealed.PRE_SHARED_KEY]) == [PLUGIN], "SEC-97: the key's identity is the caller's"


def twice(record: bytes, n: int) -> bytes:
    return record + record


def swapped():
    """The second record held back until the third has gone."""
    held = []

    def change(record, n):
        if n == 1:
            held.append(record)
            return b""
        return record + held.pop() if n == 2 and held else record
    return change


CHANGES = {"changed by a bit": lambda: lambda record, n: sealed.flipped(record) if n == 1 else record,
           "left out": lambda: lambda record, n: b"" if n == 1 else record,
           "sent in another order": swapped,
           "cut short": lambda: lambda record, n: record[:-4] if n == 1 else record,
           "given another length": lambda: lambda record, n: record[:3] + (len(record) - 6).to_bytes(2, "big") + record[5:-1] if n == 1 else record,
           "added to": lambda: lambda record, n: b'\x17\x03\x03\x00\x20' + b"\0" * 32 + record if n == 1 else record,
           "joined by plain JSON": lambda: lambda record, n: b'{"v":2,"op":"put","args":{}}\n' + record if n == 1 else record}


@pytest.mark.parametrize("how", CHANGES)
def test_SEC_104_a_request_a_relay_changes_ends_the_connection_and_is_not_carried_out(between, data, home, how):
    """SEC-104: the request's record changed, left out, put in another order, cut, or joined by one of the relay's own: the
    service takes nothing of it as a request, and ends the connection; another caller is served as before."""
    relay = between(CHANGES[how]())  # its record 0 is hello, 1 the put, 2 the ping behind it
    with through(relay, home) as w:
        assert "ok" in w.call("hello")
        answers = []
        try:
            w.send(w.request("put", {"scope": "run", "key": "k", "data": SECRET}))
            w.send(w.request("ping"))
            w.sock.settimeout(20)
            while (said := w.recv()) is not None:
                answers.append(said)
        except socket.timeout:
            raise AssertionError(f"SEC-104: the connection goes on after a record was {how}") from None
        except (OSError, AssertionError):
            pass  # reset, or ended within a line
    assert answers == [], f"SEC-104: a request {how} was answered {answers}"
    assert kept(home) is None, f"SEC-104: a request {how} was carried out"


def test_SEC_104_a_request_sent_a_second_time_is_carried_out_once(between, home):
    """SEC-104: the relay sends an `append`'s record twice: it is done once, and the connection ends."""
    relay = between(lambda record, n: twice(record, n) if n == 1 else record)
    with through(relay, home) as w:
        assert "ok" in w.call("hello")
        try:
            w.send(w.request("append", {"scope": "run", "key": "k", "line": "once"}))
            w.recv()  # the first one's answer, where it came before the connection's end
            assert w.recv() is None, "SEC-104: the record sent again was answered"
        except OSError:
            pass
    assert kept(home) == "once\n", f"SEC-104: {kept(home)!r}"


def test_SEC_104_a_connection_recorded_and_played_again_is_ended_and_does_nothing(between, data, home):
    """SEC-104: every byte a caller sent, sent once more on a connection of the stranger's own, as they were: no second
    handshake comes of it, and nothing is carried out."""
    relay = between()
    with through(relay, home) as w:
        assert "ok" in w.call("hello")
        assert "ok" in w.call("append", {"scope": "run", "key": "k", "line": "once"})
    [heard] = relay.heard
    with raw(data) as sock:
        sock.sendall(heard.sent)
        rest(sock, 20)
    assert kept(home) == "once\n", f"SEC-104: {kept(home)!r}"


def test_SEC_104_a_handshake_meant_for_another_service_is_refused_by_it(between, home):
    """SEC-104, SEC-97: a caller that takes the relay for the polling service is passed on to the plugin data service: no
    handshake comes of it, for each service's key is another."""
    relay = between()
    where = type(address_of(home, "poll"))(relay.address, "poll")
    for identity in ("driver", PLUGIN):
        with pytest.raises(OSError):
            Wire(where, token(home, identity), timeout=20).close()
    for heard in relay.heard:
        assert not [k for k, _ in sealed.records(heard.sent) if k == sealed.DATA], "SEC-98: the client sent something of a request"


# --- SVC-23, SVC-17: both ways at once -----------------------------------------------------------------------------------

def test_SVC_23_large_requests_and_answers_cross_whole_in_both_directions(data, home):
    """SVC-23, SVC-14: requests of several hundred KiB, more than a TLS record holds, sent one behind the other before the first
    answer is read: each answered in its order, whole."""
    if data.proc is None:
        data.start()
    assert "ok" in open_run(home, RUN, name=DATA)
    texts = [secrets.token_hex(100_000) for _ in range(4)]
    try:
        with data.wire(data.token(PLUGIN)) as w:
            assert "ok" in w.call("hello")

            def send():
                for i, text in enumerate(texts):
                    w.send(w.request("put", {"scope": "run", "key": f"k{i}", "data": text}))
                    w.send(w.request("get", {"scope": "run", "key": f"k{i}"}))
            sending = threading.Thread(target=send, daemon=True)
            sending.start()
            for i, text in enumerate(texts):
                assert "ok" in w.recv()
                assert w.recv() == {"ok": text}, f"SVC-23: the answer {i} is not what was put"
            sending.join(30)
    finally:
        close_run(home, RUN, DATA)


def test_SEC_97_no_service_says_a_token_at_its_start(each):
    """SEC-86, SVC-32: nothing of a token or the service key in what a daemon says as it serves its first callers."""
    with each.wire() as w:
        assert "ok" in w.call("hello")
    assert each.token("driver").rpartition(".")[2] not in each.said() and shown(each.address) in each.said()
