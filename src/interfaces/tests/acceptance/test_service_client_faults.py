"""REQUIREMENTS.md › Services › The client half (SVC-08, SVC-71, SVC-72, SVC-80, SVC-81) and SECURITY.md › Services (SEC-97, SEC-98,
SEC-100, SEC-101, SEC-104): what the service client does where a service is not there, is not the user's, goes before it answers
or does not answer, and where the driver's token is not sound.

The client runs in a process of its own, in a HOME as install.sh leaves it, as the driver interface uses it
(`interfaces.service.host.client.Client(service, token, env)`: `call`, `stream`; no token: the driver); what answers at the
service's address is a stand-in of the test's (acceptance/services.py's StandIn), which keeps every request it is sent, or an
attacker (acceptance/sealed.py's Rogue and Relay), who keeps every byte."""
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance import sealed
from acceptance.services import (ADDRESSES, DATA, KEY, TOKENS, Daemon, StandIn, address_of, close_run, data_folder, open_run, prepare, shown, token,
                                 where_to_look)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OPS = {"note": {"args": {"text": {"type": "string", "required": True}}, "stream": False, "callers": ["driver", "plugin"]},
       "watch": {"args": {}, "stream": True, "callers": ["driver"]}}
CLIENT = """
import json, sys, time
sys.path.insert(0, sys.argv[1])
from interfaces.service.host.client import Client, Error
asked = json.loads(sys.argv[2])
began = time.monotonic()
try:
    client = Client(asked["service"], sys.stdin.readline().strip() or None, **asked.get("how", {}))
    if asked.get("stream"):
        got = []
        for said in client.stream(asked["op"], **asked["args"]):
            got.append(said)
            if len(got) == asked["stream"]:
                break
        out = {"ok": got}
    else:
        out = {"ok": client.call(asked["op"], **asked["args"])}
except Error as e:
    out = {"kind": e.kind, "message": e.message}
print(json.dumps({**out, "took": time.monotonic() - began}))
"""


@pytest.fixture
def home():
    path = Path(tempfile.mkdtemp(prefix="sbf-", dir="/tmp"))
    prepare(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


def ask(home, service="poll", op="note", args=None, tok: str = "", env: dict | None = None, **more) -> dict:
    """The client's call in a process of its own: {"ok"} or {"kind", "message"}, and the seconds it `took`."""
    asked = {"service": service, "op": op, "args": {"text": "what-the-caller-says"} if args is None else args, **more}
    done = subprocess.run([sys.executable, "-c", CLIENT, str(REPO / "src"), json.dumps(asked)], input=tok + "\n",
                          env={**os.environ, "HOME": str(home), **(env or {})}, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def failed(said: dict, kind: str, *named) -> str:
    assert said.get("kind") == kind, f"not the kind {kind}: {said}"
    for n in named:
        assert n in said["message"], f"the message does not name {n}: {said['message']}"
    return said["message"]


# --- SVC-08 -------------------------------------------------------------------------------------------------

def test_SVC_08_SVC_71_a_service_nobody_answers_for_fails_within_10_s_naming_it_its_address_and_where_to_look(home):
    """SVC-08: nothing listens at the service's address: tried for 10 s, then an error message naming the service, its
    address and the two commands that say more, the stack's unit and the service's lines in the host's journal (STK-11); no user unit
    of the service is named, since there is none; no daemon is started."""
    where = address_of(home, DATA)
    said = ask(home, DATA)
    message = failed(said, "failed", "plugin-data", shown(where), *where_to_look("plugin-data"))
    assert "systemctl --user" not in message, f"SVC-08: {message}"
    assert 9 <= said["took"] < 40, f"SVC-08: it gave up after {said['took']:.1f} s"


def test_SVC_71_without_the_variable_a_client_looks_at_127_0_0_1_and_the_manifests_port(home):
    """SVC-71: CLAUDE_SANDBOX_SERVICES names no plugin data service: the client looks for it at 127.0.0.1:17813, which its
    error names, whether nothing answers there or, on a machine with services of its own, one that is not this HOME's
    (SEC-98)."""
    failed(ask(home, DATA, env={ADDRESSES: "poll=127.0.0.1:1"}), "failed", "plugin-data", "127.0.0.1:17813")


# --- SVC-72 -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ["poll", "poll=127.0.0.1", "poll=127.0.0.1:x", "polling=127.0.0.1:2000", "again"])
def test_SVC_72_a_malformed_unknown_or_repeated_entry_fails_the_call_connecting_to_nothing(home, entry):
    """SVC-72: the client that looks up a service's address fails, naming the variable and the entry, and connects to
    nothing, though the entry for the service it wants is sound."""
    good = f"poll={shown(address_of(home, 'poll'))}"
    value = f"{good},{good}" if entry == "again" else f"{good},{entry}"
    with StandIn(home, "poll", OPS) as service:
        said = ask(home, env={ADDRESSES: value})
        assert "kind" in said, f"SVC-72: {value!r} was taken: {said}"
        assert ADDRESSES in said["message"] and (good if entry == "again" else entry) in said["message"], said
        assert service.tries == 0, f"SVC-72: it connected: {service.heard}"


# --- SEC-97 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tok", ["driver", "plugin:p@0a1b2c"])
def test_SEC_97_SVC_14_a_client_connects_with_its_tokens_key_and_sends_no_token(home, tok):
    """SEC-97, SVC-14, SVC-25: the client goes by its token's identity in the handshake, and each request it then sends is
    {"v": 2, "op", "args"}: no token, and nothing of one, though the service has proven itself."""
    mine = token(home, tok)
    with StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"}) as service:
        for _ in range(2):
            said = ask(home, tok="" if tok == "driver" else mine)
            assert said.get("ok") == "noted", said
        assert service.callers == [tok] * 2, f"SEC-97: {service.callers}"
        assert [r["op"] for r in service.heard] == ["hello", "note"] * 2, service.heard
        for request in service.heard:
            assert set(request) == {"v", "op", "args"} and request["v"] == 2, f"SVC-14: {request}"
            assert mine.rpartition(".")[2] not in json.dumps(request), f"SEC-97: it sent its token: {request}"


def test_SEC_97_the_clients_first_word_offers_tls_1_3_its_identity_and_an_ephemeral_exchange_alone(home):
    """SEC-97: the client's hello, which crosses in the clear, offers TLS 1.3 and no version before it, the pre-shared key of its one
    identity, with a key exchange (psk_dhe_ke) and never without one, and no early data (which a stranger could play again);
    each connection's its own."""
    with sealed.Rogue(address_of(home, "poll"), lambda conn: conn.recv(1 << 16)) as theirs:
        ask(home, how={"wait": 1})
        heard = [h.sent for h in theirs.heard if h.sent]
    assert len(heard) >= 2, "SVC-08: it did not try again"
    for data in heard:
        assert data[:1] == b"\x16", f"SEC-98: the client's first word is no handshake: {data[:80]!r}"
        extensions = sealed.hello_of(data)["extensions"]
        versions = extensions.get(sealed.SUPPORTED_VERSIONS, b"\0")[1:]
        assert versions == sealed.TLS13.to_bytes(2, "big"), f"SEC-97: it offers the versions {versions.hex()}"
        assert extensions.get(sealed.KEY_MODES) == b"\1\1", f"SEC-97: its key exchange modes: {extensions.get(sealed.KEY_MODES)}"
        assert extensions.get(sealed.KEY_SHARE), "SEC-97: no key share"
        assert sealed.identities(extensions.get(sealed.PRE_SHARED_KEY, b"\0\0")) == ["driver"], "SEC-97: not its one identity"
        assert sealed.EARLY_DATA not in extensions, "SEC-104: early data"
    assert len({sealed.hello_of(d)["random"] for d in heard}) == len(heard)


# --- SEC-98 ---------------------------------------------------------------------------------------------------

def trusting(home) -> dict:
    """The client's environment where its machine trusts the rogue's certificate: OpenSSL's own variables."""
    return {"SSL_CERT_FILE": str(home / "certificate.pem"), "SSL_CERT_DIR": str(home)}


def with_certificate(home, conn, version=ssl.TLSVersion.TLSv1_3) -> None:
    """A server that offers a certificate of its own making, and answers whoever takes it."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.maximum_version = version
    context.load_cert_chain(home / "certificate.pem")
    sealed.answers_all(conn, context)


def with_key(home, conn, older: bool) -> None:
    """A server that holds the right key, and speaks TLS 1.2 (`older`); or one that takes any identity, with a key of its own."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if older:
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.set_ciphers("PSK")
    else:
        context.load_cert_chain(home / "certificate.pem")  # and a certificate, should the client take that instead
    right = sealed.key(token(home, "driver"), "poll")
    context.set_psk_server_callback(lambda identity: right if older else b"a key of the rogue's own, 32 bytes")
    sealed.answers_all(conn, context)


HELLO = b'{"ok":{"service":"poll","v":2,"ops":{"note":{"args":{"text":{"type":"string","required":true}},"stream":false,"callers":["driver"]}}}}\n'
ROGUES = {"a certificate it made itself": with_certificate,
          "a certificate and TLS 1.2": lambda home, conn: with_certificate(home, conn, ssl.TLSVersion.TLSv1_2),
          "another key and a certificate": lambda home, conn: with_key(home, conn, False),
          "the right key and TLS 1.2": lambda home, conn: with_key(home, conn, True),
          "a hello in plain JSON": lambda home, conn: sealed.says(HELLO)(conn),
          "stage 3's refusal, in plain JSON": lambda home, conn: sealed.says(b'{"error":{"kind":"refused","message":"the run is over"}}\n')(conn),
          "a web server's answer": lambda home, conn: sealed.says(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")(conn),
          "a TLS alert": lambda home, conn: sealed.says(b"\x15\x03\x03\x00\x02\x02\x28")(conn),
          "its hang-up": lambda home, conn: conn.recv(1 << 16),
          "nothing": lambda home, conn: sealed.silent(conn),
          "a byte at a time": lambda home, conn: sealed.dribbles(conn)}


@pytest.mark.parametrize("answer", ROGUES)
def test_SEC_98_what_does_not_complete_the_handshake_is_sent_nothing_and_named_after_10_s(home, answer):
    """SEC-98, SEC-97: what answers at the service's address with anything but the handshake, among it a certificate
    that this machine's OpenSSL is told to trust, an older TLS with the right key, plain JSON, and nothing at all or a
    byte at a time: the client ends each connection 10 s after its opening at the latest, having sent no request on
    it, sealed or not, tries again for the 10 s of SVC-08, never in another way, then fails, naming the service and
    its address and saying that what answers there is not the user's service."""
    sealed.certificate(home)
    with sealed.Rogue(address_of(home, "poll"), lambda conn: ROGUES[answer](home, conn)) as theirs:
        said = ask(home, env=trusting(home))
        message = failed(said, "failed", "poll", shown(theirs.address))
        heard = list(theirs.heard)
        time.sleep(0.2)  # its last connection's end
    assert re.search(r"not (the user's|your)", message), f"SEC-98: {message}"
    assert "the run is over" not in message or answer.startswith("stage"), message
    assert 9 <= said["took"] < 30, f"SEC-98, SVC-08: it gave up after {said['took']:.1f} s"
    slow = answer in ("nothing", "a byte at a time")
    assert len(heard) >= (1 if slow else 2), f"SEC-98: it did not try again: {len(heard)}"
    secret = token(home, "driver").rpartition(".")[2].encode()
    for h in heard:
        assert h.opened == b"", f"SEC-98: it sent a request to a server with {answer}: {h.opened[:200]!r}"
        assert h.sent[:1] == b"\x16", f"SEC-98: it began otherwise than with a handshake: {h.sent[:80]!r}"
        assert secret not in h.sent and b"what-the-caller-says" not in h.sent and b'"op"' not in h.sent, "SEC-98: a request in the clear"
        assert h.ended is None or h.ended - h.began < 12, f"SEC-98: a connection lasted {h.ended - h.began:.1f} s"


@pytest.mark.parametrize("holds", ["wrong", "another"])
def test_SEC_98_a_service_with_another_key_is_sent_nothing(home, holds):
    """SEC-98: a server that does the handshake with a key of its own, or with another service's right one (a client led to
    the wrong service, SEC-104): no request comes to it."""
    with StandIn(home, "poll", OPS, holds=holds) as service:
        said = ask(home)
        message = failed(said, "failed", "poll", shown(service.address))
        assert service.heard == [], f"SEC-98: it was sent {service.heard}"
        assert service.tries >= 2, "SEC-98: it did not try again"
    assert re.search(r"not (the user's|your)", message), f"SEC-98: {message}"


def test_SEC_98_SVC_08_once_the_users_service_answers_there_within_10_s_the_call_goes_through(home):
    """SEC-98, SVC-08: another's program holds the address as the client first tries, and the user's service a few seconds
    later: the call is answered."""
    theirs = StandIn(home, "poll", OPS, holds="none").__enter__()
    mine = StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"})

    def change():
        while not theirs.tries:
            time.sleep(0.05)
        theirs.__exit__()
        mine.__enter__()
    changing = threading.Thread(target=change, daemon=True)
    changing.start()
    try:
        said = ask(home)
        changing.join(10)
        assert said.get("ok") == "noted", said
        assert not theirs.heard and len(mine.asked("note")) == 1
    finally:
        changing.join(10)
        mine.__exit__()


# --- SEC-104: a relay between the sandbox's own client and the real service ---------------------------------------------

@pytest.fixture
def relayed(home):
    """`relayed(change, change_back)`: the plugin data service's daemon, and a relay to it that the client takes for it: `.relay`,
    `.put(data)` a plugin's put through the relay, `.kept()` what the service has."""
    d = Daemon(home, name=DATA, folder=data_folder()).start()
    relays = []
    assert "ok" in open_run(home, "0a1b2c", name=DATA)

    class Relayed:
        def __init__(self, change=None, change_back=None):
            self.relay = sealed.Relay(address_of(home, "poll"), d.address, change, change_back).__enter__()
            relays.append(self.relay)

        def put(self, data):
            return ask(home, DATA, "put", {"scope": "run", "key": "k", "data": data}, tok=token(home, PLUGIN),
                       env={ADDRESSES: f"plugin-data={shown(self.relay.address)}"})

        def kept(self):
            from acceptance.services import ask as asked
            return asked(home, "get", {"scope": "run", "key": "k"}, PLUGIN).get("ok")
    yield Relayed
    for r in relays:
        r.__exit__()
    close_run(home, "0a1b2c", DATA)
    d.stop()


PLUGIN = "plugin:p@0a1b2c"


def test_SEC_104_a_relay_to_the_real_service_reads_no_token_and_nothing_of_a_request(relayed, home):
    """SEC-104: stage 3's attack: a process that took the service's port passes the client's connection on to the real service. The
    call goes through, and the relay has read no token, no key and nothing of the request or its answer: the identity alone."""
    between = relayed()
    said = between.put("what-the-caller-says")
    assert "ok" in said, said
    crossed = b"".join(h.sent + h.back for h in between.relay.heard)
    tok = token(home, PLUGIN)
    for needle in (tok.rpartition(".")[2].encode(), sealed.key(tok, DATA), sealed.key(tok, DATA).hex().encode(), b"what-the-caller-says",
                   b'"op"', b'"ok"', b'"v"'):
        assert crossed and needle not in crossed, f"SEC-104: {needle!r} crossed in the clear"
    assert between.kept() == "what-the-caller-says"


def test_SEC_104_an_answer_a_relay_changes_is_not_taken_for_one(relayed):
    """SEC-104, SVC-80: the service's records changed on their way back: the client takes none for an answer, and its
    call fails: never `ok`."""
    between = relayed(change_back=lambda record, n: sealed.flipped(record))
    said = between.put("x")
    assert "ok" not in said and said.get("kind") == "failed", f"SEC-104: {said}"


def test_SEC_104_a_request_a_relay_changes_is_not_carried_out_and_not_sent_again_in_the_clear(relayed):
    """SEC-104, SEC-98: the client's request (the record behind its hello) changed on its way: the service does nothing of it, the
    client's call fails, and nothing the client sends after that is anything but sealed."""
    between = relayed(change=lambda record, n: sealed.flipped(record) if n == 1 else record)
    said = between.put("what-the-caller-says")
    assert "ok" not in said and said.get("kind") == "failed", f"SEC-104: {said}"
    assert between.kept() is None, "SEC-104: a changed request was carried out"
    for h in between.relay.heard:
        sealed.records(h.sent)  # TLS records from its first byte to its last
        assert b"what-the-caller-says" not in h.sent


# --- SEC-100, SEC-101 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "a link", "open to its group", "open to others"])
def test_SEC_100_a_drivers_token_file_that_is_not_sound_fails_the_call_connecting_to_nothing(home, how):
    """SEC-100: driver.token missing, a link, or open to its group or others: the driver's call fails with an error
    message naming the file and ./install.sh, connecting to no service."""
    file = home / TOKENS["driver"]
    if how == "missing":
        file.unlink()
    elif how == "a link":
        shutil.move(file, home / "real.token")
        file.symlink_to(home / "real.token")
    else:
        file.chmod(0o640 if how == "open to its group" else 0o604)
    with StandIn(home, "poll", OPS) as service:
        said = ask(home)
        assert "kind" in said and str(file) in said["message"] and "./install.sh" in said["message"], f"SEC-100: {said}"
        assert service.tries == 0, f"SEC-100: it connected: {service.heard}"


def test_SEC_101_the_driver_reads_its_own_token_and_never_the_service_key(home):
    """SEC-101: with no service key in HOME, and a driver.token there, the driver's call goes through, its key made from that token."""
    with StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"}) as service:  # it has read the service key by now
        (home / KEY).unlink()
        said = ask(home)
        assert said.get("ok") == "noted", f"SEC-101: {said}"
        assert service.callers == ["driver"]


# --- SVC-80, SVC-81 -----------------------------------------------------------------------------------------

def test_SVC_80_a_connection_that_ends_before_the_answer_fails_saying_so_and_is_not_asked_again(home):
    """SVC-80: the service goes once it has the request: the kind `failed`, naming the service and the op and saying that
    the op may have been carried out; the request was sent once."""
    with StandIn(home, "poll", OPS, answer=lambda r: None) as service:
        message = failed(ask(home), "failed", "poll", "note")
        assert re.search(r"may (already )?have been (carried out|done)", message), f"SVC-80: {message}"
        assert len(service.asked("note")) == 1, f"SVC-80: sent {len(service.asked('note'))} times"


def test_SVC_81_a_request_not_answered_in_time_ends_the_connection_and_fails_with_the_kind_timeout(home):
    """SVC-81: not answered within the time given (here 1 s, as an op's typed wrapper gives one): the kind `timeout`,
    naming the service and the op, and the connection ended; and 600 s where none is given."""
    with StandIn(home, "poll", OPS, answer=lambda r: []) as service:
        said = ask(home, how={"timeout": 1})
        failed(said, "timeout", "poll", "note")
        assert 1 <= said["took"] < 20, said
        assert len(service.asked("note")) == 1
    given = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1])\n"
                            "from interfaces.service.host.client import Client\nprint(Client('poll').timeout)", str(REPO / "src")],
                           env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=60)
    assert given.returncode == 0 and float(given.stdout) == 600, f"SVC-81: {given.stdout}{given.stderr[-1000:]}"


def test_SVC_81_a_stream_has_no_limit_after_its_first_answer(home):
    """SVC-81: with 1 s for an answer, a stream's event that comes 3 s after its first answer is read all the same; a
    stream whose first answer does not come is a `timeout`."""
    def late():
        yield {"ok": "first"}
        time.sleep(3)
        yield {"event": "late"}

    with StandIn(home, "poll", OPS, answer=lambda r: late()) as service:
        said = ask(home, op="watch", args={}, stream=2, how={"timeout": 1})
        assert said.get("ok") == [{"ok": "first"}, {"event": "late"}], f"SVC-81: {said}"
        service.reply = lambda r: []
        failed(ask(home, op="watch", args={}, stream=1, how={"timeout": 1}), "timeout", "poll", "watch")


# --- the real thing -------------------------------------------------------------------------------------------

def test_SVC_08_SEC_97_the_driver_reaches_a_service_started_after_its_first_try(home):
    """SVC-08, SEC-97: the plugin data service started some seconds after the client's first try (its unit still coming
    up): the driver's call is answered by it."""
    d = Daemon(home, name=DATA, folder=data_folder())
    d.place()  # the checkout it runs from, copied now: no part of the 10 s the client gives it
    starting = threading.Timer(2, lambda: d.start(wait=False))
    starting.start()
    try:
        said = ask(home, DATA, "forget_run", {"run": "0a1b2c"})
        assert "ok" in said, f"SVC-08: {said}\n{d.said()}"
    finally:
        starting.join()
        d.stop()
