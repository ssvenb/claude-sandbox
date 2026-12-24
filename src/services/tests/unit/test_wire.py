"""src/services/interface/wire.py: a caller's token and a service's proof (SVC-29, SEC-97), the files that hold a secret
(SVC-30, SEC-100), where a service is (SVC-71, SVC-72), and what goes over a connection."""
import os
import socket

import pytest

from acceptance.services import proof as expected_proof
from services.interface import wire

KEY = b"k" * 32
NONCE = "0f" * 32


# --- a token, and the proof ---------------------------------------------------------------------------

def test_a_token_is_its_identity_and_its_hmac_and_only_that_verifies():
    good = wire.sign("plugin:p@0a1b2c", KEY)
    assert good.startswith("plugin:p@0a1b2c.") and len(good.rsplit(".", 1)[1]) == 64
    assert wire.verify(good, KEY) == "plugin:p@0a1b2c"
    for bad in (good.upper(), "plugin:q@0a1b2c." + good.rsplit(".", 1)[1], wire.sign("plugin:p@0a1b2c", b"x" * 32),
                "plugin:p@0a1b2c", "x", "nobody:p." + "0" * 64, good + "\n", "", None, 7):
        assert wire.verify(bad, KEY) is None


@pytest.mark.parametrize("identity, ok", [
    ("driver", True), ("executor", True), ("executor@0a1b2c-1", True), ("holder@0a1b2c3d", True), ("container@0a1b2c", True),
    ("plugin:vs-code", True), ("agent:claude@0a1b2c", True), ("driver@0a1b2c", False), ("holder", False), ("container", False),
    ("plugin:", False), ("plugin:p@", False), ("plugin:p@a@b", False), ("executor@../x", False), ("root", False), ("", False)])
def test_SVC_25_the_identities_there_are(identity, ok):
    """One that is none is no caller, though the key signed it."""
    assert (wire.verify(wire.sign(identity, KEY), KEY) == identity) is ok


def test_SEC_97_the_proof_is_of_the_service_the_nonce_and_the_identitys_token():
    tok = wire.sign("plugin:p@0a1b2c", KEY)
    right = wire.proof(tok, "poll", NONCE)
    assert right == expected_proof(tok, "poll", NONCE) and wire.NONCE.fullmatch(right)
    others = [wire.proof(tok, "agent", NONCE), wire.proof(tok, "poll", "00" * 32), wire.proof(wire.sign("driver", KEY), "poll", NONCE),
              wire.proof(wire.sign("plugin:p@0a1b2c", b"x" * 32), "poll", NONCE)]
    assert right not in others and len(set(others)) == 4
    assert tok.rpartition(".")[2] not in right


# --- a file that holds a secret -----------------------------------------------------------------------

@pytest.fixture
def secret(tmp_path):
    file = tmp_path / "x.token"
    file.write_bytes(b"driver.mac")
    file.chmod(0o600)
    return file


def test_a_secret_of_the_users_alone_is_read(secret):
    assert wire.secret(secret) == b"driver.mac"
    secret.chmod(0o400)
    assert wire.secret(secret) == b"driver.mac"


def _link(file):
    file.rename(file.with_name("real"))
    file.symlink_to(file.with_name("real"))


def _folder(file):
    file.unlink()
    file.mkdir(mode=0o700)


@pytest.mark.parametrize("make, why", [
    (os.unlink, "is missing"), (_link, "is a link"),
    (_folder, "is not a regular file"),
    (lambda f: f.chmod(0o640), r"is open to its group or others \(mode 0640\)"),
    (lambda f: f.chmod(0o604), r"is open to its group or others \(mode 0604\)"), (lambda f: f.write_bytes(b""), "is empty"),
    (lambda f: f.unlink() or os.mkfifo(f, 0o600), "is not a regular file")],
    ids=["missing", "a link", "a directory", "open to its group", "open to others", "empty", "a fifo"])
def test_SEC_100_an_unsafe_secret_is_not_taken_naming_it_and_install_sh(secret, make, why):
    make(secret)
    with pytest.raises(wire.Unsafe, match=why) as e:
        wire.secret(secret)
    assert str(secret) in str(e.value) and "./install.sh" in str(e.value)


def test_SEC_100_a_secret_of_another_user_is_not_taken(secret, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(wire.Unsafe, match="is not yours"):
        wire.secret(secret)


# --- what goes over it --------------------------------------------------------------------------------

def test_a_line_that_is_no_value_is_a_ValueError_however_it_fails():
    """Regression: one nested too deep was a RecursionError, which nobody who reads a line catches."""
    for line in (b"[" * 200_000, b"{", b"\xff", b"1" * 10_000):
        with pytest.raises(ValueError):
            wire.decode(line)


def test_a_text_that_is_no_UTF_8_goes_over_as_it_is():
    """A file's name of odd bytes, say, in an error's message: it raised in whoever answered."""
    value = {"message": "caf\udce9 é"}
    line = wire.encode(value)
    assert line.endswith(b"\n") and wire.decode(line) == value
    assert wire.encode({"a": "é"}) == '{"a":"é"}\n'.encode()


# --- where a service is -------------------------------------------------------------------------------

def test_SVC_71_an_address_is_its_entry_else_the_manifests_port_on_loopback():
    env = {wire.ADDRESSES: "sandbox=127.0.0.1:1024,poll=localhost:18,agent=[::1]:65535"}
    assert wire.address("sandbox", env) == ("127.0.0.1", 1024) and wire.address("poll", env) == ("localhost", 18)
    assert wire.address("agent", env) == ("::1", 65535) and str(wire.address("agent", env)) == "[::1]:65535"
    for name in wire.SERVICES:
        for none in ({}, {wire.ADDRESSES: ""}):
            assert wire.address(name, none) == ("127.0.0.1", wire.manifest(name)["port"])
    assert wire.address("credentials", env).port == wire.manifest("credentials")["port"]  # not named there
    assert len({wire.address(name, {}) for name in wire.SERVICES}) == len(wire.SERVICES)


@pytest.mark.parametrize("value, entry, why", [
    ("poll", "poll", "is not <service>=<host>:<port>"), ("poll=17816", "poll=17816", "is not"), ("poll=h:0", "poll=h:0", "is not"),
    ("poll=h:65536", "poll=h:65536", "is not"), ("poll=::1:17", "poll=::1:17", "is not"), ("poll=h:1,", "", "is not"),
    ("poll=h:1, agent=h:2", " agent=h:2", "is not"), ("poll=h:-1", "poll=h:-1", "is not"), ("poll=:1", "poll=:1", "is not"),
    ("sessions=h:1", "sessions=h:1", "names no service"), ("poll=h:1,poll=h:2", "poll=h:2", "names a service a second time")])
def test_SVC_72_a_wrong_entry_fails_naming_the_variable_and_it_whichever_service_is_looked_up(value, entry, why):
    for name in ("poll", "credentials"):
        with pytest.raises(wire.Error) as e:
            wire.address(name, {wire.ADDRESSES: value})
        assert e.value.kind == "failed" and e.value.message.startswith(f"CLAUDE_SANDBOX_SERVICES: the entry '{entry}' {why}")


# --- a connection -------------------------------------------------------------------------------------

def test_SVC_79_a_connection_is_kept_alive_so_that_a_gone_end_is_noticed_within_10_s():
    with socket.socket() as conn:
        assert wire.kept_alive(conn) is conn

        def of(name, level=socket.IPPROTO_TCP):
            return conn.getsockopt(level, getattr(socket, name))
        assert of("SO_KEEPALIVE", socket.SOL_SOCKET)
        assert of("TCP_KEEPIDLE") + of("TCP_KEEPINTVL") * of("TCP_KEEPCNT") <= 10 and of("TCP_USER_TIMEOUT") <= 10_000


def test_lines_are_read_one_at_a_time_however_they_come():
    ours, theirs = socket.socketpair()
    with ours, theirs:
        theirs.sendall(b'{"a":1}\n{"b"')
        lines = wire.Lines(ours)
        assert lines.readline() == b'{"a":1}\n'
        theirs.sendall(b':2}\nabcdef\nrest')
        assert lines.readline() == b'{"b":2}\n' and lines.readline(3) == b"abc" and lines.readline(4) == b"def\n"
        theirs.shutdown(socket.SHUT_WR)
        assert lines.read1(2) == b"re" and lines.readline() == b"st" and lines.readline() == b""


def test_a_value_is_one_line_of_utf_8_and_what_is_none_is_said():
    assert wire.encode({"é": "a\nb"}) == '{"é":"a\\nb"}\n'.encode()
    assert wire.decode(wire.encode({"é": "a\nb"})) == {"é": "a\nb"}
    with pytest.raises(ValueError):
        wire.decode(b'{"a": "\xff"}\n')


def test_an_error_of_no_kind_the_wire_has_is_failed():
    assert wire.Error("weird", "x").answer() == {"error": {"kind": "failed", "message": "x"}}
