"""The sealed connection of the service interface's wire (SECURITY.md › Services: SEC-97, SEC-98, SEC-102, SEC-104;
ARCHITECTURE.md › The handshake) as any client or service in any language has it, and as an attacker meets it:

    key(token, service)          the pre-shared key: the HMAC-SHA256 (its 32 bytes) of the service's name under the 64
                                 hexadecimal digits, as text, that end the token; its identity: the token's (identity_of)
    client(sock, token, service) `sock`, connected, sealed as a client: a Sealed
    server(sock, keys)           `sock`, accepted, sealed as a service: `keys(identity)` the key's bytes, or None
    Sealed                       what stands in for the socket then: sendall, recv, makefile("rb"), settimeout, shutdown, close; end(): it sends no more, and may read on
    Rogue                        a server that takes a service's address and does as the test says
    Relay                        one that takes it and passes everything on to the real service, or changes it

TLS 1.3 alone, `psk_dhe_ke`. A Sealed runs TLS over memory (ssl.MemoryBIO), its one lock never held while it waits for the network,
so that one thread may read while another writes (an OpenSSL connection takes no two at once)."""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import socket
import ssl
import struct
import subprocess
import threading
import time
from pathlib import Path

HANDSHAKE, ALERT, DATA = 22, 21, 23  # a TLS record's type
KEY_SHARE, SUPPORTED_VERSIONS, KEY_MODES, PRE_SHARED_KEY, EARLY_DATA, CERTIFICATES = 51, 43, 45, 41, 42, 13  # extensions
TLS13 = 0x0304


def identity_of(token: str) -> str:
    return token.rpartition(".")[0]


def key(token: str, service: str) -> bytes:
    """The pre-shared key of the token's identity with the service named `service` (SEC-97)."""
    return hmac.new(token.rpartition(".")[2].encode(), service.encode(), hashlib.sha256).digest()


def client_context(identity: str | None, psk: bytes) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED  # a certificate is no proof: no authority is trusted
    context.set_psk_client_callback(lambda hint: (identity, psk))
    return context


def server_context(keys) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.set_psk_server_callback(lambda identity: keys(identity) or b"")
    return context


class Sealed:
    """A socket whose other end proved that it holds the key; ssl.SSLError (an OSError) where it did not."""

    def __init__(self, sock, context: ssl.SSLContext, server_side: bool = False):
        self.sock, self.lock, self.reading = sock, threading.RLock(), threading.Lock()
        self.into, self.out, self.ahead = ssl.MemoryBIO(), ssl.MemoryBIO(), bytearray()  # `ahead`: read by end()
        self.tls = context.wrap_bio(self.into, self.out, server_side=server_side)
        while True:
            try:
                self.tls.do_handshake()
                break
            except ssl.SSLWantReadError:
                self._flush()
                self._more()
            except ssl.SSLError:
                with contextlib.suppress(OSError):
                    self._flush()  # its alert
                raise
        self._flush()

    def _flush(self) -> None:
        with self.lock:
            if data := self.out.read():
                self.sock.sendall(data)

    def _more(self) -> None:
        data = self.sock.recv(1 << 16)
        with self.lock:
            self.into.write(data) if data else self.into.write_eof()

    def sendall(self, data) -> None:
        with self.lock:
            view = memoryview(bytes(data))
            while view:
                view = view[self.tls.write(view):]
            self._flush()

    def recv(self, size: int = 1 << 16) -> bytes:
        with self.reading:
            while True:
                with self.lock:
                    if self.ahead:
                        found = bytes(self.ahead[:size])
                        del self.ahead[:size]
                        return found
                    try:
                        found = self.tls.read(size)
                        self._flush()
                        return found
                    except ssl.SSLWantReadError:
                        self._flush()
                    except ssl.SSLZeroReturnError:
                        return b""
                    except ssl.SSLEOFError:  # the connection ended without TLS's own goodbye, as at a process's end
                        return b""
                self._more()

    def end(self) -> None:
        """This side sends no more, and says so as TLS does (its goodbye, which nobody on the way can put in its place) and as TCP does; what the other side still sends is there to read."""
        with self.lock:
            with contextlib.suppress(ssl.SSLError):  # what has come already, first: OpenSSL would drop it as it looks for the other side's goodbye
                while data := self.tls.read(1 << 16):
                    self.ahead += data
            with contextlib.suppress(ssl.SSLError):  # it wants the other side's goodbye, which comes when that has ended too
                self.tls.unwrap()
            self._flush()
        self.sock.shutdown(socket.SHUT_WR)

    def makefile(self, mode: str = "rb"):
        outer = self

        class Raw(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, into):
                data = outer.recv(len(into))
                into[:len(data)] = data
                return len(data)
        return io.BufferedReader(Raw())

    def __getattr__(self, name):  # settimeout, shutdown, close, fileno, getsockname, getpeername
        return getattr(self.sock, name)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sock.close()


def client(sock, token: str, service: str) -> Sealed:
    return Sealed(sock, client_context(identity_of(token), key(token, service)))


def server(sock, keys) -> Sealed:
    return Sealed(sock, server_context(keys), server_side=True)


# --- what crosses, as a stranger reads it -------------------------------------------------------------------

def records(data: bytes) -> list[tuple[int, bytes]]:
    """The TLS records of a byte stream, (type, body); AssertionError where it is no such stream. The last may be cut."""
    found, at = [], 0
    while at + 5 <= len(data):
        kind, version, size = struct.unpack("!BHH", data[at:at + 5])
        assert kind in (20, ALERT, HANDSHAKE, DATA) and version >> 8 == 3 and size <= (1 << 14) + 256, f"no TLS record at byte {at}: {data[at:at + 80]!r}"
        found.append((kind, data[at + 5:at + 5 + size]))
        at += 5 + size
    return found


def hello_of(data: bytes) -> dict:
    """The first hello (a client's or a service's) of a stream, in the clear: {"random", "extensions": {type: bytes}}."""
    body = b"".join(b for k, b in records(data) if k == HANDSHAKE)
    assert body[:1] in (b"\1", b"\2"), f"no hello: {body[:20]!r}"
    client_ = body[0] == 1
    body = body[4:4 + int.from_bytes(body[1:4], "big")]
    random, at = body[2:34], 34
    at += 1 + body[at]  # the session's id
    at += 2 + int.from_bytes(body[at:at + 2], "big") if client_ else 2  # the cipher suites, or the one
    at += 1 + body[at] if client_ else 1
    end, extensions = at + 2 + int.from_bytes(body[at:at + 2], "big"), {}
    at += 2
    while at < end:
        kind, size = struct.unpack("!HH", body[at:at + 4])
        extensions[kind] = body[at + 4:at + 4 + size]
        at += 4 + size
    return {"random": random, "extensions": extensions}


def identities(extension: bytes) -> list[str]:
    """The identities a client's pre_shared_key extension offers."""
    size, at, found = int.from_bytes(extension[:2], "big"), 2, []
    while at < 2 + size:
        n = int.from_bytes(extension[at:at + 2], "big")
        found.append(extension[at + 2:at + 2 + n].decode("utf-8", "replace"))
        at += 2 + n + 4
    return found


# --- who takes a service's address ---------------------------------------------------------------------------

class Heard:
    """One connection a Rogue or a Relay took: `.sent` what its client sent, `.back` what it was sent, `.began`, `.ended`
    (time.monotonic(), None while it lasts)."""

    def __init__(self):
        self.sent, self.back, self.began, self.ended = b"", b"", time.monotonic(), None
        self.opened, self.asked = b"", False  # what a rogue with a key or a certificate read; whether a request was on its way


class _Server:
    def __init__(self, address):
        self.address, self.heard, self.conns, self.server = tuple(address), [], [], None

    def __enter__(self):
        self.server = socket.create_server(self.address)
        self.address = self.server.getsockname()[:2]
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_):
        with contextlib.suppress(OSError):
            self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()
        for conn in list(self.conns):
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)

    def _accept(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            heard = Heard()
            self.heard.append(heard)
            self.conns.append(conn)
            threading.Thread(target=self._one, args=(conn, heard), daemon=True).start()

    def _one(self, conn, heard):
        try:
            with contextlib.suppress(OSError, ValueError, AssertionError):
                self.serve(conn, heard)
        finally:
            heard.ended = time.monotonic()
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)
            conn.close()


class Kept:
    """A socket that keeps in `heard` what crosses it."""

    def __init__(self, sock, heard: Heard):
        self.sock, self.heard = sock, heard

    def recv(self, size):
        data = self.sock.recv(size)
        self.heard.sent += data
        return data

    def sendall(self, data):
        self.heard.back += bytes(data)
        self.sock.sendall(data)

    def __getattr__(self, name):
        return getattr(self.sock, name)


class Rogue(_Server):
    """A server at `address` that is not the user's service: `does(conn)` is what it does with each connection (a Kept), after
    which it hangs up; `.heard` the bytes of each."""

    def __init__(self, address, does):
        super().__init__(address)
        self.does = does

    def serve(self, conn, heard):
        self.does(Kept(conn, heard))


def silent(conn) -> None:
    """Takes what comes, and says nothing."""
    while conn.recv(1 << 16):
        pass


def dribbles(conn) -> None:
    """The start of a TLS record a byte at a time, for as long as its client stays."""
    conn.recv(1 << 16)
    conn.sendall(b"\x16\x03\x03\x40\x00")
    while True:
        conn.sendall(b"\2")
        time.sleep(0.5)


def says(data: bytes):
    """Whatever comes, it is answered `data` at once."""
    def does(conn):
        conn.recv(1 << 16)
        conn.sendall(data)
        conn.settimeout(3)
        silent(conn)
    return does


def answers_all(conn, context: ssl.SSLContext) -> None:
    """TLS as `context` has it, whoever comes: once its handshake is done, a hello and an answer to each line."""
    with Sealed(conn, context, server_side=True) as tls:
        for line in tls.makefile():
            conn.heard.opened += line
            tls.sendall(b'{"ok":{"service":"poll","v":2,"ops":{"note":{"args":{"text":{"type":"string","required":true}},"stream":false,"callers":["driver"]}}}}\n')


class Relay(_Server):
    """What stands between a client and the service that listens at `real`: each connection passed on both ways, `.heard` all that
    crossed. `change(record, n)`, where given, is asked for each TLS record the client sends once the handshake's own are over
    (n: 0, 1, …) what goes on in its place: bytes, or None to end the connection."""

    def __init__(self, address, real, change=None, change_back=None):
        super().__init__(address)
        self.real, self.change, self.change_back = tuple(real), change, change_back

    def serve(self, conn, heard):
        with socket.create_connection(self.real, timeout=60) as onward:
            def back():
                self._pass(onward, conn, heard, "back", self.change_back)
                with contextlib.suppress(OSError):
                    conn.shutdown(socket.SHUT_RDWR)
            returning = threading.Thread(target=back, daemon=True)
            returning.start()
            self._pass(conn, onward, heard, "sent", self.change)
            with contextlib.suppress(OSError):
                onward.shutdown(socket.SHUT_WR)
            returning.join(60)

    def _pass(self, source, target, heard, which, change):
        """A record at a time. The first record of type DATA a client sends still belongs to the handshake (TLS 1.3 hides its type:
        its Finished): `change` counts from after it; what the service sends counts once the client's next is on its way."""
        kept, n, finished = b"", 0, False
        with contextlib.suppress(OSError):
            while data := source.recv(1 << 16):
                setattr(heard, which, getattr(heard, which) + data)
                kept += data
                while len(kept) >= 5 and len(kept) >= (end := 5 + int.from_bytes(kept[3:5], "big")):
                    record, kept = kept[:end], kept[end:]
                    if record[0] == DATA and which == "sent" and not finished:
                        finished = True
                    elif record[0] == DATA and (which == "sent" or heard.asked):
                        heard.asked = True
                        if change is not None:
                            record, n = change(record, n), n + 1
                        if record is None:
                            return
                    target.sendall(record)
                if len(kept) >= 5 and kept[0] not in (20, ALERT, HANDSHAKE, DATA):  # no TLS: as it is
                    target.sendall(kept)
                    kept = b""


def flipped(record: bytes) -> bytes:
    """The record with one bit of its middle changed."""
    middle = 5 + (len(record) - 5) // 2
    return record[:middle] + bytes([record[middle] ^ 1]) + record[middle + 1:]


def certificate(folder) -> str:
    """A certificate for localhost and 127.0.0.1 that signed itself, made in `folder`, with its key: its file, for a rogue."""
    file, private = Path(folder) / "certificate.pem", Path(folder) / "private.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout",
                    str(private), "-out", str(file), "-days", "30", "-subj", "/CN=localhost", "-addext",
                    "subjectAltName=DNS:localhost,IP:127.0.0.1"], check=True, capture_output=True, timeout=60)
    file.write_text(file.read_text() + private.read_text())
    return str(file)
